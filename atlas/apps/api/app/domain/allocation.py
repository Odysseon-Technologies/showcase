"""
Budget-constrained order allocation.

This module provides three allocation algorithms for distributing a limited budget
across multiple SKU candidates to minimize weighted shortage exposure.

Decision Variables
------------------
For each candidate i, the decision is the number of packs n_i >= 0 (integer).
The order quantity q_i = n_i * pack_qty_i must satisfy the conditional MOQ:
    q_i == 0  or  q_i >= moq_i

Objective (units: priority-weighted shortage units)
--------------------------------------------------
Minimize sum_i priority_i * unmet_i
where unmet_i = max(0, raw_qty_i - q_i)  [units of shortage exposure]

Tie-break: lower total cost (currency units).

Constraints
-----------
- Total cost sum_i (q_i * unit_cost_i) <= budget  [currency units]
- q_i = n_i * pack_qty_i, n_i integer >= 0
- q_i == 0 or q_i >= moq_i

All monetary values use Decimal for exact arithmetic.
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, replace
from decimal import Decimal
from heapq import heappop, heappush
from itertools import product
from typing import Dict, List, Optional, Sequence, Tuple


@dataclass(frozen=True, slots=True)
class Candidate:
    """
    A candidate SKU/site/supplier combination for allocation.

    Attributes
    ----------
    key: Unique identifier for the candidate.
    raw_qty: Desired quantity (units) before pack/MOQ rounding.
    pack_qty: Quantity per pack (units). Order must be multiple of this.
    moq: Minimum order quantity (units). If > 0, any non-zero order must be >= moq.
         Must be a multiple of pack_qty (or 0).
    unit_cost: Cost per unit (currency units).
    shortage_units_if_zero: Shortage exposure if zero units ordered (units).
                            Typically equals raw_qty.
    priority: Weight for shortage exposure in objective (dimensionless).
              Higher priority = more important to cover.
    """
    key: str
    raw_qty: int
    pack_qty: int
    moq: int
    unit_cost: Decimal
    shortage_units_if_zero: int
    priority: int = 1

    def __post_init__(self) -> None:
        if self.pack_qty <= 0:
            raise ValueError("pack_qty must be positive")
        if self.moq < 0:
            raise ValueError("moq must be non-negative")
        if self.moq > 0 and self.moq % self.pack_qty != 0:
            raise ValueError("moq must be a multiple of pack_qty")
        if self.unit_cost < 0:
            raise ValueError("unit_cost must be non-negative")
        if self.raw_qty < 0:
            raise ValueError("raw_qty must be non-negative")
        if self.shortage_units_if_zero < 0:
            raise ValueError("shortage_units_if_zero must be non-negative")
        if self.priority <= 0:
            raise ValueError("priority must be positive")


@dataclass(frozen=True, slots=True)
class AllocationResult:
    """
    Result of an allocation run.

    Attributes
    ----------
    status: One of 'optimal', 'feasible', 'infeasible', 'limit_reached'.
    lines: Mapping from candidate key to allocated quantity (units).
    total_cost: Total cost of allocation (currency units).
    unmet_units: Total unmet units across all candidates (units).
    objective: Value of the objective function (priority-weighted shortage units).
    """
    status: str
    lines: Dict[str, int]
    total_cost: Decimal
    unmet_units: int
    objective: int


def _validate_budget(budget: Decimal) -> None:
    if budget < 0:
        raise ValueError("budget must be non-negative")


MAX_OPTIONS = 2_000  # order sizes tried per candidate
MAX_STEP_WORK = 2_000_000  # combinations built for one candidate
MAX_WORK = 40_000_000  # and for the whole plan, so that one request cannot hold the server


def _generate_options(cand: Candidate, budget: Optional[Decimal] = None) -> List[Tuple[int, Decimal, int]]:
    """
    Generate all feasible (quantity, cost, coverage) options for a candidate.

    Coverage = priority * min(qty, raw_qty)  [priority-weighted units covered]
    Objective contribution = priority * raw_qty - coverage

    Returns
    -------
    List of (qty, cost, coverage) tuples, including the zero option. Sizes above the budget are left out, and when
    more than MAX_OPTIONS remain, evenly spread ones are returned.
    """
    options: List[Tuple[int, Decimal, int]] = [(0, Decimal("0"), 0)]

    if cand.raw_qty == 0:
        return options

    # Maximum quantity that provides additional coverage
    max_cover_qty = cand.raw_qty
    # But if MOQ > raw_qty, we must consider MOQ as minimum non-zero
    min_nonzero_qty = cand.moq if cand.moq > 0 else cand.pack_qty

    # If MOQ > raw_qty, the only non-zero option that makes sense is MOQ
    # (buying more than MOQ doesn't increase coverage but increases cost)
    if min_nonzero_qty > max_cover_qty:
        qty = min_nonzero_qty
        cost = Decimal(str(qty)) * cand.unit_cost
        coverage = cand.priority * cand.raw_qty  # full coverage
        options.append((qty, cost, coverage))
        return options

    # Otherwise, generate multiples of pack_qty from min_nonzero_qty up to max_cover_qty (rounded up)
    start_k = (min_nonzero_qty + cand.pack_qty - 1) // cand.pack_qty
    end_k = (max_cover_qty + cand.pack_qty - 1) // cand.pack_qty

    if not cand.unit_cost:
        start_k = max(start_k, end_k)  # free units: only full cover makes sense
    elif budget is not None:
        end_k = min(end_k, int(budget / (cand.unit_cost * cand.pack_qty)))
    sizes: Sequence[int] = range(start_k, end_k + 1)
    if len(sizes) >= MAX_OPTIONS:  # with the zero option, a cut list is the only one longer than MAX_OPTIONS
        sizes = sorted({start_k + (end_k - start_k) * i // (MAX_OPTIONS - 1) for i in range(MAX_OPTIONS)})
    for k in sizes:
        qty = k * cand.pack_qty
        cost = Decimal(str(qty)) * cand.unit_cost
        coverage = cand.priority * min(qty, cand.raw_qty)
        options.append((qty, cost, coverage))

    return options


def greedy_allocate(candidates: List[Candidate], budget: Decimal) -> AllocationResult:
    """
    Greedy heuristic: repeatedly add the pack with the best priority-weighted
    unmet reduction per unit of money, respecting MOQ jumps.

    What a candidate offers next depends only on what it already has, and an order the remaining budget cannot pay
    can never be paid later. So the offers wait in a heap, and only the one just taken is replaced.

    Returns
    -------
    AllocationResult with status 'feasible': a heuristic plan is never reported as optimal.
    """
    _validate_budget(budget)

    quantities = [0] * len(candidates)
    unmet = [c.raw_qty for c in candidates]
    remaining = budget
    offers: List[Tuple[Decimal, Decimal, int]] = []  # (minus value per money, cost of the step, position): best first

    def offer(i: int) -> None:
        """Queue the next step of a candidate: its first order (MOQ or one pack), then single packs."""
        c = candidates[i]
        if unmet[i] == 0:
            return
        qty = (c.moq or c.pack_qty) if quantities[i] == 0 else c.pack_qty
        cost = c.unit_cost * qty
        value = Decimal(c.priority * min(qty, unmet[i])) / cost if cost else Decimal("Infinity")
        heappush(offers, (-value, cost, i))

    for i in range(len(candidates)):
        offer(i)
    # If no first order is affordable, the all-zero plan is the only feasible plan and therefore optimal.
    only_option = all(cost > budget for _, cost, _ in offers)

    while offers:
        _, cost, i = heappop(offers)
        if cost > remaining:
            continue
        c = candidates[i]
        qty = (c.moq or c.pack_qty) if quantities[i] == 0 else c.pack_qty
        if quantities[i]:
            # Whole packs that are fully needed all have the same value, so they are taken at once.
            packs = max(1, unmet[i] // c.pack_qty)
            qty *= min(packs, int(remaining / cost)) if cost else packs
        quantities[i] += qty
        unmet[i] = max(0, unmet[i] - qty)
        remaining -= c.unit_cost * qty
        offer(i)

    return AllocationResult(
        status="optimal" if only_option else "feasible",
        lines={c.key: qty for c, qty in zip(candidates, quantities)},  # every candidate listed, 0 when not ordered
        total_cost=budget - remaining,
        unmet_units=sum(unmet),
        objective=sum(c.priority * left for c, left in zip(candidates, unmet)),
    )


class _Bound:
    """Upper limit on the coverage that the remaining candidates can add for a given amount of money.

    It lets every unit be bought singly at its unit cost, ignoring packs and MOQ, so it never underestimates.
    """

    def __init__(self, candidates: List[Candidate], unit_costs: List[int]) -> None:
        self.free = 0
        self.spend, self.cover, self.rates = [0.0], [0.0], []
        paid = []
        for cand, cost in zip(candidates, unit_costs):
            if cost == 0:
                self.free += cand.priority * cand.raw_qty
            elif cand.raw_qty:
                paid.append((cand.priority / cost, cand.raw_qty * cost, cand.priority * cand.raw_qty))
        for rate, spend, cover in sorted(paid, reverse=True):
            self.rates.append(rate)
            self.spend.append(self.spend[-1] + spend)
            self.cover.append(self.cover[-1] + cover)

    def __call__(self, money: int) -> float:
        k = bisect_right(self.spend, money) - 1
        extra = (money - self.spend[k]) * self.rates[k] if k < len(self.rates) else 0.0
        return self.free + self.cover[k] + extra


def exact_allocate(
    candidates: List[Candidate],
    budget: Decimal,
    max_states: int = 20000,
    max_work: int = MAX_WORK,
) -> AllocationResult:
    """
    Exact dynamic programming (multiple-choice knapsack) over integer pack counts.

    A state is (cost, coverage) after deciding the first candidates. A state is dropped when another costs no
    more and covers no less, or when even the optimistic bound on the rest cannot reach the greedy plan.

    Returns
    -------
    AllocationResult with status 'optimal' if completed within max_states,
    'limit_reached' if the state limit was hit (the better of the plan found and the greedy plan, not proven optimal).
    """
    _validate_budget(budget)
    greedy = greedy_allocate(candidates, budget)
    incumbent = sum(c.priority * min(greedy.lines[c.key], c.raw_qty) for c in candidates)

    # Whole numbers of the smallest money step keep every sum exact and fast.
    step = min([0, *(int(x.as_tuple().exponent) for x in (budget, *(c.unit_cost for c in candidates)))])
    scale = Decimal(10) ** -step
    limit = int(budget * scale)
    # Best value first: the bound on what is left then becomes tight early.
    order = sorted(candidates, key=lambda c: (Decimal(c.priority) / c.unit_cost if c.unit_cost else Decimal("Infinity")), reverse=True)
    unit_costs = [int(c.unit_cost * scale) for c in order]

    states: List[Tuple[int, int]] = [(0, 0)]
    history: List[List[Tuple[int, int]]] = []  # per candidate, for each kept state: (previous state, quantity)
    limit_reached = False
    work = 0
    for n, (cand, unit_cost) in enumerate(zip(order, unit_costs)):
        options = [(qty, qty * unit_cost, coverage) for qty, _, coverage in _generate_options(cand, budget)]
        limit_reached |= len(options) > MAX_OPTIONS
        work += len(states) * len(options)
        if work > max_work or len(states) * len(options) > MAX_STEP_WORK:
            return replace(greedy, status="limit_reached")
        bound = _Bound(order[n + 1:], unit_costs[n + 1:])
        expanded = [
            (cost + extra, coverage + gain, i, qty)
            for i, (cost, coverage) in enumerate(states) for qty, extra, gain in options if cost + extra <= limit
        ]
        expanded.sort(key=lambda s: (s[0], -s[1]))
        kept: List[Tuple[int, int, int, int]] = []
        best = -1
        for state in expanded:
            # The small margin keeps rounding in the bound from dropping an equal plan that costs less.
            if state[1] > best and state[1] + bound(limit - state[0]) >= incumbent - 1e-6 * (1 + incumbent):
                kept.append(state)
                best = state[1]
        if len(kept) > max_states:
            limit_reached = True
            kept.sort(key=lambda s: s[1] + bound(limit - s[0]), reverse=True)
            kept = sorted(kept[:max_states])
        if not kept:  # only possible after states were cut: nothing left can beat the greedy plan
            return replace(greedy, status="limit_reached")
        states = [(cost, coverage) for cost, coverage, _, _ in kept]
        history.append([(previous, qty) for _, _, previous, qty in kept])

    best_index = max(range(len(states)), key=lambda i: (states[i][1], -states[i][0]))
    best_cost, best_coverage = states[best_index]
    if limit_reached and (incumbent, -greedy.total_cost * scale) > (best_coverage, -best_cost):
        return replace(greedy, status="limit_reached")

    lines = {c.key: 0 for c in candidates}
    for cand, kept_from in zip(reversed(order), reversed(history)):
        best_index, lines[cand.key] = kept_from[best_index]
    return AllocationResult(
        status="limit_reached" if limit_reached else "optimal",
        lines=lines,
        total_cost=sum((Decimal(lines[c.key]) * c.unit_cost for c in candidates), Decimal("0")),
        unmet_units=sum(max(0, c.raw_qty - lines[c.key]) for c in candidates),
        objective=sum(c.priority * c.raw_qty for c in candidates) - best_coverage,
    )


def brute_force_allocate(candidates: List[Candidate], budget: Decimal) -> AllocationResult:
    """
    Brute-force enumeration of all feasible combinations.
    Only practical for tiny instances (used for testing).
    """
    _validate_budget(budget)

    all_options = [_generate_options(c) for c in candidates]

    best_objective: Optional[int] = None
    best_cost = Decimal("0")
    best_alloc: Dict[str, int] = {}
    best_unmet = 0

    # Iterate over Cartesian product of options
    for combo in product(*all_options):
        total_cost = Decimal("0")
        total_coverage = 0
        alloc: Dict[str, int] = {}
        unmet = 0

        for cand, (qty, cost, coverage) in zip(candidates, combo):
            total_cost += cost
            total_coverage += coverage
            if qty > 0:
                alloc[cand.key] = qty
            unmet += max(0, cand.raw_qty - qty)

        if total_cost > budget:
            continue

        total_priority_raw = sum(c.priority * c.raw_qty for c in candidates)
        objective = total_priority_raw - total_coverage

        if best_objective is None or (objective, total_cost) < (best_objective, best_cost):
            best_objective = objective
            best_cost = total_cost
            best_alloc = alloc
            best_unmet = unmet

    assert best_objective is not None  # ordering nothing always fits the budget
    # Include zero allocations in lines for candidates with no allocation
    lines = {k: 0 for k in [c.key for c in candidates]}
    for k, v in best_alloc.items():
        lines[k] = v

    return AllocationResult(
        status="optimal",
        lines=lines,
        total_cost=best_cost,
        unmet_units=best_unmet,
        objective=best_objective,
    )
