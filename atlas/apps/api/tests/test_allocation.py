"""Tests for budget-constrained order allocation."""

import random
import time
from decimal import Decimal

import pytest

from app.domain.allocation import (
    AllocationResult,
    Candidate,
    brute_force_allocate,
    exact_allocate,
    greedy_allocate,
)


class TestCandidate:
    """Tests for Candidate dataclass."""

    def test_candidate_creation(self):
        c = Candidate(
            key="SKU1",
            raw_qty=100,
            pack_qty=10,
            moq=50,
            unit_cost=Decimal("25.50"),
            shortage_units_if_zero=100,
            priority=2,
        )
        assert c.key == "SKU1"
        assert c.raw_qty == 100
        assert c.pack_qty == 10
        assert c.moq == 50
        assert c.unit_cost == Decimal("25.50")
        assert c.shortage_units_if_zero == 100
        assert c.priority == 2

    def test_candidate_default_priority(self):
        c = Candidate(
            key="SKU1",
            raw_qty=100,
            pack_qty=10,
            moq=50,
            unit_cost=Decimal("25.50"),
            shortage_units_if_zero=100,
        )
        assert c.priority == 1


class TestAllocationResult:
    """Tests for AllocationResult dataclass."""

    def test_result_creation(self):
        r = AllocationResult(
            status="optimal",
            lines={"SKU1": 50, "SKU2": 0},
            total_cost=Decimal("1275.00"),
            unmet_units=50,
            objective=100,
        )
        assert r.status == "optimal"
        assert r.lines == {"SKU1": 50, "SKU2": 0}
        assert r.total_cost == Decimal("1275.00")
        assert r.unmet_units == 50
        assert r.objective == 100


class TestBudgetValidation:
    """Tests for budget validation."""

    def test_negative_budget_raises_greedy(self):
        cands = [
            Candidate("A", 10, 5, 5, Decimal("10"), 10),
        ]
        with pytest.raises(ValueError, match="budget must be non-negative"):
            greedy_allocate(cands, Decimal("-1"))

    def test_negative_budget_raises_exact(self):
        cands = [
            Candidate("A", 10, 5, 5, Decimal("10"), 10),
        ]
        with pytest.raises(ValueError, match="budget must be non-negative"):
            exact_allocate(cands, Decimal("-1"))

    def test_negative_budget_raises_brute(self):
        cands = [
            Candidate("A", 10, 5, 5, Decimal("10"), 10),
        ]
        with pytest.raises(ValueError, match="budget must be non-negative"):
            brute_force_allocate(cands, Decimal("-1"))


class TestBudgetZero:
    """Tests for zero budget edge case."""

    def test_zero_budget_greedy(self):
        cands = [
            Candidate("A", 100, 10, 50, Decimal("10"), 100, priority=1),
            Candidate("B", 50, 5, 25, Decimal("20"), 50, priority=2),
        ]
        result = greedy_allocate(cands, Decimal("0"))
        assert result.status == "optimal"
        assert result.lines == {"A": 0, "B": 0}
        assert result.total_cost == Decimal("0")
        assert result.unmet_units == 150
        assert result.objective == 100 * 1 + 50 * 2  # 200

    def test_zero_budget_exact(self):
        cands = [
            Candidate("A", 100, 10, 50, Decimal("10"), 100, priority=1),
            Candidate("B", 50, 5, 25, Decimal("20"), 50, priority=2),
        ]
        result = exact_allocate(cands, Decimal("0"))
        assert result.status == "optimal"
        assert result.lines == {"A": 0, "B": 0}
        assert result.total_cost == Decimal("0")
        assert result.unmet_units == 150
        assert result.objective == 200

    def test_zero_budget_brute(self):
        cands = [
            Candidate("A", 100, 10, 50, Decimal("10"), 100, priority=1),
            Candidate("B", 50, 5, 25, Decimal("20"), 50, priority=2),
        ]
        result = brute_force_allocate(cands, Decimal("0"))
        assert result.status == "optimal"
        assert result.lines == {"A": 0, "B": 0}
        assert result.total_cost == Decimal("0")


class TestMOQRespected:
    """Tests that MOQ constraint is always respected: no 0 < q < moq."""

    def _check_moq(self, result: AllocationResult, cands: list[Candidate]):
        for c in cands:
            q = result.lines.get(c.key, 0)
            assert q == 0 or q >= c.moq, f"MOQ violated for {c.key}: q={q}, moq={c.moq}"

    def test_greedy_respects_moq(self):
        cands = [
            Candidate("A", 100, 10, 50, Decimal("10"), 100),
            Candidate("B", 80, 20, 60, Decimal("15"), 80),
        ]
        for budget in [Decimal("0"), Decimal("100"), Decimal("500"), Decimal("1000"), Decimal("5000")]:
            result = greedy_allocate(cands, budget)
            self._check_moq(result, cands)

    def test_exact_respects_moq(self):
        cands = [
            Candidate("A", 100, 10, 50, Decimal("10"), 100),
            Candidate("B", 80, 20, 60, Decimal("15"), 80),
        ]
        for budget in [Decimal("0"), Decimal("100"), Decimal("500"), Decimal("1000"), Decimal("5000")]:
            result = exact_allocate(cands, budget)
            self._check_moq(result, cands)

    def test_brute_respects_moq(self):
        cands = [
            Candidate("A", 100, 10, 50, Decimal("10"), 100),
            Candidate("B", 80, 20, 60, Decimal("15"), 80),
        ]
        for budget in [Decimal("0"), Decimal("100"), Decimal("500"), Decimal("1000"), Decimal("5000")]:
            result = brute_force_allocate(cands, budget)
            self._check_moq(result, cands)


class TestCostNeverExceedsBudget:
    """Tests that total cost never exceeds budget."""

    def _check_budget(self, result: AllocationResult, budget: Decimal):
        assert result.total_cost <= budget + Decimal("0.001"), (
            f"Cost {result.total_cost} exceeds budget {budget}"
        )

    def test_greedy_budget(self):
        cands = [
            Candidate("A", 100, 10, 50, Decimal("10"), 100),
            Candidate("B", 80, 20, 60, Decimal("15"), 80),
        ]
        for budget in [Decimal("0"), Decimal("100"), Decimal("500"), Decimal("1000"), Decimal("5000")]:
            result = greedy_allocate(cands, budget)
            self._check_budget(result, budget)

    def test_exact_budget(self):
        cands = [
            Candidate("A", 100, 10, 50, Decimal("10"), 100),
            Candidate("B", 80, 20, 60, Decimal("15"), 80),
        ]
        for budget in [Decimal("0"), Decimal("100"), Decimal("500"), Decimal("1000"), Decimal("5000")]:
            result = exact_allocate(cands, budget)
            self._check_budget(result, budget)

    def test_brute_budget(self):
        cands = [
            Candidate("A", 100, 10, 50, Decimal("10"), 100),
            Candidate("B", 80, 20, 60, Decimal("15"), 80),
        ]
        for budget in [Decimal("0"), Decimal("100"), Decimal("500"), Decimal("1000"), Decimal("5000")]:
            result = brute_force_allocate(cands, budget)
            self._check_budget(result, budget)


class TestLargeBudgetZeroUnmet:
    """Tests that sufficiently large budget yields zero unmet."""

    def test_greedy_large_budget(self):
        cands = [
            Candidate("A", 100, 10, 50, Decimal("10"), 100),
            Candidate("B", 80, 20, 60, Decimal("15"), 80),
        ]
        # Budget enough for all raw_qty rounded up to pack multiples
        budget = Decimal("10000")
        result = greedy_allocate(cands, budget)
        assert result.unmet_units == 0

    def test_exact_large_budget(self):
        cands = [
            Candidate("A", 100, 10, 50, Decimal("10"), 100),
            Candidate("B", 80, 20, 60, Decimal("15"), 80),
        ]
        budget = Decimal("10000")
        result = exact_allocate(cands, budget)
        assert result.unmet_units == 0

    def test_brute_large_budget(self):
        cands = [
            Candidate("A", 100, 10, 50, Decimal("10"), 100),
            Candidate("B", 80, 20, 60, Decimal("15"), 80),
        ]
        budget = Decimal("10000")
        result = brute_force_allocate(cands, budget)
        assert result.unmet_units == 0


class TestExactMatchesBruteForce:
    """Tests that exact_allocate matches brute_force on random tiny instances."""

    def _random_candidate(self, rng: random.Random, idx: int) -> Candidate:
        key = f"SKU{idx}"
        raw_qty = rng.randint(1, 30)
        pack_qty = rng.randint(1, 10)
        moq = rng.randint(0, 30)
        # Ensure moq is multiple of pack or 0
        if moq > 0:
            moq = ((moq + pack_qty - 1) // pack_qty) * pack_qty
        unit_cost = Decimal(str(rng.randint(1, 20)))
        shortage = raw_qty
        priority = rng.randint(1, 5)
        return Candidate(key, raw_qty, pack_qty, moq, unit_cost, shortage, priority)

    def _compute_objective(self, result: AllocationResult, cands: list[Candidate]) -> int:
        total = 0
        for c in cands:
            q = result.lines.get(c.key, 0)
            unmet = max(0, c.raw_qty - q)
            total += c.priority * unmet
        return total

    def test_exact_matches_brute_30_instances(self):
        rng = random.Random(42)  # Fixed seed for reproducibility
        mismatches = 0
        for i in range(30):
            n_cands = rng.randint(2, 3)
            cands = [self._random_candidate(rng, j) for j in range(n_cands)]
            budget = Decimal(str(rng.randint(0, 200)))

            exact_result = exact_allocate(cands, budget, max_states=200000)
            brute_result = brute_force_allocate(cands, budget)

            exact_obj = self._compute_objective(exact_result, cands)
            brute_obj = self._compute_objective(brute_result, cands)

            if exact_obj != brute_obj:
                mismatches += 1
                print(f"Mismatch {i}: budget={budget}")
                print(f"  Candidates: {[(c.key, c.raw_qty, c.pack_qty, c.moq, c.unit_cost, c.priority) for c in cands]}")
                print(f"  Exact: obj={exact_obj}, lines={exact_result.lines}, cost={exact_result.total_cost}")
                print(f"  Brute: obj={brute_obj}, lines={brute_result.lines}, cost={brute_result.total_cost}")

        assert mismatches == 0, f"Found {mismatches} mismatches out of 30 instances"


class TestGreedyNeverBetterThanExact:
    """Tests that greedy objective >= exact objective (exact is never worse)."""

    def _compute_objective(self, result: AllocationResult, cands: list[Candidate]) -> int:
        total = 0
        for c in cands:
            q = result.lines.get(c.key, 0)
            unmet = max(0, c.raw_qty - q)
            total += c.priority * unmet
        return total

    def test_greedy_vs_exact_random(self):
        rng = random.Random(123)
        for _ in range(50):
            n_cands = rng.randint(2, 4)
            cands = []
            for j in range(n_cands):
                key = f"SKU{j}"
                raw_qty = rng.randint(1, 50)
                pack_qty = rng.randint(1, 10)
                moq = rng.randint(0, 50)
                if moq > 0:
                    moq = ((moq + pack_qty - 1) // pack_qty) * pack_qty
                unit_cost = Decimal(str(rng.randint(1, 30)))
                shortage = raw_qty
                priority = rng.randint(1, 5)
                cands.append(Candidate(key, raw_qty, pack_qty, moq, unit_cost, shortage, priority))

            budget = Decimal(str(rng.randint(0, 500)))

            greedy_result = greedy_allocate(cands, budget)
            exact_result = exact_allocate(cands, budget, max_states=200000)

            greedy_obj = self._compute_objective(greedy_result, cands)
            exact_obj = self._compute_objective(exact_result, cands)

            assert greedy_obj >= exact_obj, (
                f"Greedy better than exact! Greedy obj={greedy_obj}, Exact obj={exact_obj}\n"
                f"Cands: {[(c.key, c.raw_qty, c.pack_qty, c.moq, c.unit_cost, c.priority) for c in cands]}\n"
                f"Budget: {budget}\n"
                f"Greedy lines: {greedy_result.lines}, cost: {greedy_result.total_cost}\n"
                f"Exact lines: {exact_result.lines}, cost: {exact_result.total_cost}"
            )


class TestMaxStatesLimitReached:
    """Tests that exact_allocate returns 'limit_reached' when max_states is tiny."""

    def test_tiny_max_states(self):
        # Create a case with many possible states
        cands = [
            Candidate("A", 100, 1, 0, Decimal("1"), 100),
            Candidate("B", 100, 1, 0, Decimal("1"), 100),
            Candidate("C", 100, 1, 0, Decimal("1"), 100),
        ]
        budget = Decimal("150")
        # Very small max_states should trigger limit_reached
        result = exact_allocate(cands, budget, max_states=10)
        assert result.status == "limit_reached"

    def test_limited_search_is_never_worse_than_greedy(self):
        cands = [Candidate(str(k), 7 * k + 5, 6, 12, Decimal(3 * k + 2), 1, priority=1 + k % 2) for k in range(8)]
        limited = [exact_allocate(cands, Decimal(b), max_states=1) for b in range(100, 2000, 100)]
        assert "limit_reached" in {r.status for r in limited}
        for b, result in zip(range(100, 2000, 100), limited):
            assert result.objective <= greedy_allocate(cands, Decimal(b)).objective
            assert result.total_cost <= b


class TestInfeasibleStatus:
    """Tests for infeasible status when constraints conflict."""

    def test_infeasible_moq_exceeds_budget(self):
        # MOQ for each candidate exceeds budget individually
        cands = [
            Candidate("A", 100, 10, 100, Decimal("1000"), 100),  # MOQ cost = 100000
            Candidate("B", 50, 5, 50, Decimal("2000"), 50),       # MOQ cost = 100000
        ]
        budget = Decimal("50000")  # Less than any single MOQ cost
        result = exact_allocate(cands, budget)
        # Should be feasible with all zeros
        assert result.status in ("optimal", "feasible")
        assert result.lines == {"A": 0, "B": 0}

    def test_infeasible_no_zero_option(self):
        # This tests a case where zero is not allowed - but our model always allows zero
        # So infeasible should only happen if budget < 0 (already tested) or
        # if there's some other constraint. With current model, zero is always feasible.
        pass


class TestEdgeCases:
    """Additional edge case tests."""

    def test_single_candidate(self):
        cands = [
            Candidate("A", 100, 10, 50, Decimal("10"), 100),
        ]
        result = exact_allocate(cands, Decimal("500"))
        assert result.status in ("optimal", "feasible")
        assert result.total_cost <= Decimal("500")

    def test_moq_zero(self):
        cands = [
            Candidate("A", 100, 10, 0, Decimal("10"), 100),
        ]
        result = exact_allocate(cands, Decimal("50"))
        assert result.status in ("optimal", "feasible")
        # Can buy any multiple of pack
        q = result.lines.get("A", 0)
        assert q % 10 == 0

    def test_pack_qty_one(self):
        cands = [
            Candidate("A", 100, 1, 10, Decimal("10"), 100),
        ]
        result = exact_allocate(cands, Decimal("500"))
        assert result.status in ("optimal", "feasible")
        q = result.lines.get("A", 0)
        assert q == 0 or q >= 10

    def test_priority_weighting(self):
        cands = [
            Candidate("A", 100, 10, 50, Decimal("10"), 100, priority=10),  # High priority
            Candidate("B", 100, 10, 50, Decimal("10"), 100, priority=1),   # Low priority
        ]
        budget = Decimal("500")  # Enough for one MOQ (50*10=500)
        result = exact_allocate(cands, budget)
        # Should prefer A (high priority)
        assert result.lines.get("A", 0) >= 50
        assert result.lines.get("B", 0) == 0

    def test_greedy_tiebreak_lower_cost(self):
        # Two candidates with same priority-weighted unmet reduction per rupee
        # but different costs - should pick lower cost
        cands = [
            Candidate("A", 100, 10, 10, Decimal("10"), 100, priority=1),  # cost per pack = 100
            Candidate("B", 100, 10, 10, Decimal("20"), 100, priority=2),  # cost per pack = 200, but priority 2
        ]
        # Both give 10 unmet reduction per pack
        # A: 10 unmet * 1 priority / 100 cost = 0.1 per rupee
        # B: 10 unmet * 2 priority / 200 cost = 0.1 per rupee
        # Tie-break should prefer lower cost (A)
        budget = Decimal("100")
        result = greedy_allocate(cands, budget)
        assert result.lines.get("A", 0) == 10
        assert result.lines.get("B", 0) == 0


class TestBruteForceCorrectness:
    """Tests that brute_force_allocate finds the true optimum for tiny cases."""

    def _compute_objective(self, result: AllocationResult, cands: list[Candidate]) -> int:
        total = 0
        for c in cands:
            q = result.lines.get(c.key, 0)
            unmet = max(0, c.raw_qty - q)
            total += c.priority * unmet
        return total

    def test_brute_force_exhaustive(self):
        # Very small case where we can verify manually
        cands = [
            Candidate("A", 10, 5, 5, Decimal("10"), 10, priority=1),
            Candidate("B", 10, 5, 5, Decimal("10"), 10, priority=1),
        ]
        budget = Decimal("200")  # a pack is 5 units x 10 = 50, so 4 packs fit

        result = brute_force_allocate(cands, budget)
        obj = self._compute_objective(result, cands)

        # With budget 50, can buy 5 packs (50 units) total
        # Best is 5 packs to one SKU (covers 10, unmet 0) + 0 to other (unmet 10)
        # Or 3+2 = 15+10 = 25 units each, unmet 0+0? No, raw is 10 each.
        # Actually raw_qty=10, pack=5, moq=5. So 1 pack = 5 units (meets MOQ), 2 packs = 10 units.
        # Budget 50 = 5 packs * 10 cost = 50.
        # Can give 2 packs to A (10 units, unmet 0) + 2 packs to B (10 units, unmet 0) = 4 packs, cost 40.
        # Or 2+1 = 3 packs, cost 30, unmet 0+5=5.
        # Optimal is 2+2 = 4 packs, unmet 0.
        assert obj == 0
        assert result.lines.get("A", 0) >= 10
        assert result.lines.get("B", 0) >= 10


class TestAllocationResultFields:
    """Tests that all required fields are present in results."""

    def test_greedy_result_fields(self):
        cands = [Candidate("A", 10, 5, 5, Decimal("10"), 10)]
        result = greedy_allocate(cands, Decimal("100"))
        assert hasattr(result, "status")
        assert hasattr(result, "lines")
        assert hasattr(result, "total_cost")
        assert hasattr(result, "unmet_units")
        assert hasattr(result, "objective")
        assert result.status in ("optimal", "feasible", "infeasible", "limit_reached")

    def test_exact_result_fields(self):
        cands = [Candidate("A", 10, 5, 5, Decimal("10"), 10)]
        result = exact_allocate(cands, Decimal("100"))
        assert hasattr(result, "status")
        assert hasattr(result, "lines")
        assert hasattr(result, "total_cost")
        assert hasattr(result, "unmet_units")
        assert hasattr(result, "objective")
        assert result.status in ("optimal", "feasible", "infeasible", "limit_reached")

    def test_brute_result_fields(self):
        cands = [Candidate("A", 10, 5, 5, Decimal("10"), 10)]
        result = brute_force_allocate(cands, Decimal("100"))
        assert hasattr(result, "status")
        assert hasattr(result, "lines")
        assert hasattr(result, "total_cost")
        assert hasattr(result, "unmet_units")
        assert hasattr(result, "objective")
        assert result.status in ("optimal", "feasible", "infeasible", "limit_reached")


class TestReproducibility:
    """Tests that results are deterministic for same inputs."""

    def test_greedy_deterministic(self):
        cands = [
            Candidate("A", 100, 10, 50, Decimal("10"), 100, priority=2),
            Candidate("B", 80, 20, 60, Decimal("15"), 80, priority=1),
        ]
        budget = Decimal("500")
        r1 = greedy_allocate(cands, budget)
        r2 = greedy_allocate(cands, budget)
        assert r1.lines == r2.lines
        assert r1.total_cost == r2.total_cost
        assert r1.objective == r2.objective

    def test_exact_deterministic(self):
        cands = [
            Candidate("A", 100, 10, 50, Decimal("10"), 100, priority=2),
            Candidate("B", 80, 20, 60, Decimal("15"), 80, priority=1),
        ]
        budget = Decimal("500")
        r1 = exact_allocate(cands, budget)
        r2 = exact_allocate(cands, budget)
        assert r1.lines == r2.lines
        assert r1.total_cost == r2.total_cost
        assert r1.objective == r2.objective


def test_huge_orders_stay_fast():
    """A pack of one and a need of millions must not build millions of options."""
    many = [Candidate(f"S{i}", 5_000_000, 1, 0, Decimal("1.37") + i, 5_000_000, 1 + i % 2) for i in range(40)]
    start = time.perf_counter()
    result = exact_allocate(many, Decimal("90000000"))
    assert time.perf_counter() - start < 20
    assert result.status == "limit_reached"
    assert result.total_cost <= Decimal("90000000")
    assert result.objective <= greedy_allocate(many, Decimal("90000000")).objective


@pytest.mark.parametrize(("need", "cost"), [(1_998, 1), (1_999, 1), (5_000_000, 0)])
def test_a_complete_search_is_called_optimal(need, cost):
    result = exact_allocate([Candidate("A", need, 1, 0, Decimal(cost), need)], Decimal(need))
    assert (result.status, result.lines["A"]) == ("optimal", need)
