"""Inventory and replenishment domain logic."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP
from typing import Optional, List


@dataclass(frozen=True)
class Inbound:
    """Inbound stock with quantity and arrival date."""
    qty: int
    arrival: date


@dataclass(frozen=True)
class SupplierTerms:
    """Supplier terms for replenishment calculations."""
    lead_time_days: int
    review_interval_days: int
    pack_qty: int
    moq: int
    unit_cost: Decimal
    currency: str


@dataclass(frozen=True)
class OrderRecommendation:
    """Order recommendation with quantities, cost, and rationale."""
    target_stock: Decimal
    raw_qty: Decimal
    order_qty: int
    cost: Decimal
    currency: str
    reasons: List[str]


@dataclass(frozen=True)
class DayProjection:
    """Daily inventory projection with shortage tracking."""
    date: date
    opening: int
    arrivals: int
    demand: Decimal
    closing: int
    shortage_units: int


def _validate_terms(terms: SupplierTerms) -> None:
    """Validate numeric fields of SupplierTerms."""
    if terms.lead_time_days < 0:
        raise ValueError("lead_time_days cannot be negative")
    if terms.review_interval_days < 0:
        raise ValueError("review_interval_days cannot be negative")
    if terms.pack_qty <= 0:
        raise ValueError("pack_qty must be positive")
    if terms.moq < 0:
        raise ValueError("moq cannot be negative")
    if terms.unit_cost < 0:
        raise ValueError("unit_cost cannot be negative")


def _require_quantity(name: str, value: Decimal) -> None:
    """Reject negative, NaN and infinite quantities (NaN passes a plain `< 0` check on floats)."""
    if not value.is_finite() or value < 0:
        raise ValueError(f"{name} must be a finite, non-negative number")


def whole_units(quantity: Decimal) -> int:
    """Rounded up to whole units. Beyond three decimals, the precision of a forecast, there is only noise of the arithmetic.

    Without this limit a sum of 469.00000000000001 would become 470 and could add a whole pack.
    """
    return int(quantity.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP).to_integral_value(rounding=ROUND_CEILING))


def settle_reservations(start: int, inbound: List[Inbound]) -> tuple[int, List[Inbound]]:
    """Free stock at the start, and what is left of each arrival after the units that are already promised but not on the shelf."""
    owed, left = max(0, -start), []
    for inc in sorted(inbound, key=lambda i: i.arrival):
        taken = min(owed, inc.qty)
        owed -= taken
        left.append(Inbound(inc.qty - taken, inc.arrival))
    return max(0, start), left


def compute_inventory_position(
    on_hand: int,
    reserved: int,
    inbound: List[Inbound],
    planning_date: date,
    protection_end: date,
    unusable: int = 0,
) -> int:
    """
    Compute inventory position for periodic review policy.

    Usable on-hand = on_hand - unusable - reserved (reserved deducted once).
    Add only inbound arriving on or before protection_end.

    Raises ValueError on negative inputs.
    """
    if on_hand < 0:
        raise ValueError("on_hand cannot be negative")
    if reserved < 0:
        raise ValueError("reserved cannot be negative")
    if unusable < 0:
        raise ValueError("unusable cannot be negative")
    for inc in inbound:
        if inc.qty < 0:
            raise ValueError("inbound quantity cannot be negative")

    usable_on_hand = on_hand - unusable - reserved
    inbound_in_horizon = sum(
        inc.qty for inc in inbound if inc.arrival <= protection_end
    )
    return usable_on_hand + inbound_in_horizon


def protection_period_days(terms: SupplierTerms) -> int:
    """
    Calculate protection period as sum of lead time and review interval.
    """
    return terms.lead_time_days + terms.review_interval_days


def recommend_order(
    position: int,
    expected_demand: Decimal,
    safety_buffer: Decimal,
    terms: SupplierTerms,
) -> OrderRecommendation:
    """
    Recommend order quantity using periodic review order-up-to policy.

    target_stock = expected_demand + safety_buffer
    raw_qty = max(0, ceil(target - position))
    if raw == 0: order = 0 (MOQ not applied)
    else: order = max(raw, moq) rounded UP to multiple of pack_qty
    """
    _validate_terms(terms)
    _require_quantity("expected_demand", expected_demand)
    _require_quantity("safety_buffer", safety_buffer)

    target_stock = expected_demand + safety_buffer
    raw_qty = Decimal(max(0, whole_units(target_stock) - position))

    reasons: List[str] = []

    if raw_qty == 0:
        order_qty = 0
        cost = Decimal("0")
        reasons.append("Position adequate, no order required")
    else:
        # Ensure integer ordering quantities
        min_order = max(int(raw_qty), terms.moq)
        pack_multiple = (min_order + terms.pack_qty - 1) // terms.pack_qty
        order_qty = pack_multiple * terms.pack_qty
        cost = Decimal(order_qty) * terms.unit_cost
        if raw_qty < terms.moq:
            reasons.append(f"Raw shortage {int(raw_qty)} is below MOQ {terms.moq}; MOQ applied")
        else:
            reasons.append(f"Raw shortage {int(raw_qty)} meets MOQ {terms.moq}")
        reasons.append(
            f"Pack size {terms.pack_qty} rounds order to {order_qty}"
        )

    return OrderRecommendation(
        target_stock=target_stock,
        raw_qty=raw_qty,
        order_qty=order_qty,
        cost=cost,
        currency=terms.currency,
        reasons=reasons,
    )


def project_inventory(
    start_available: int,
    daily_demand: List[Decimal],
    inbound: List[Inbound],
    planning_date: date,
) -> List[DayProjection]:
    """
    Project daily inventory with lost sales (shortage_units recorded, closing never negative).

    - Validates non‑negative start_available, inbound quantities and demand values.
    - Rounds the running total of demand up to whole units, so fractions add up over the
      days and the whole period is at most one unit too high.
    - Arrivals are added before demand is satisfied.
    """
    if start_available < 0:
        raise ValueError("start_available cannot be negative")
    for inc in inbound:
        if inc.qty < 0:
            raise ValueError("inbound quantity cannot be negative")
        if inc.arrival < planning_date:
            # Silently ignoring overdue supply would hide a data problem from the planner.
            raise ValueError(f"inbound arrival {inc.arrival} is before planning_date {planning_date}")
    for d in daily_demand:
        _require_quantity("daily demand", d)

    # Aggregate inbound quantities by arrival date
    inbound_by_date: dict[date, int] = {}
    for inc in inbound:
        inbound_by_date.setdefault(inc.arrival, 0)
        inbound_by_date[inc.arrival] += inc.qty

    projections: List[DayProjection] = []
    current_available = start_available
    demand_so_far, taken = Decimal(0), 0

    for day_index, demand in enumerate(daily_demand):
        current_date = planning_date + timedelta(days=day_index)

        arrivals = inbound_by_date.get(current_date, 0)

        opening = current_available
        available_for_demand = opening + arrivals

        # Whole units leave the stock when the running total of demand passes them. Rounding each day up on its own
        # would turn 0.3 units a day into 1.
        demand_so_far += demand
        units_so_far = whole_units(demand_so_far)
        demand_units, taken = units_so_far - taken, units_so_far

        shortage_units = max(0, demand_units - available_for_demand)
        closing = max(0, available_for_demand - demand_units)

        projections.append(
            DayProjection(
                date=current_date,
                opening=opening,
                arrivals=arrivals,
                demand=demand,
                closing=closing,
                shortage_units=shortage_units,
            )
        )
        current_available = closing

    return projections


def first_shortage_date(projection: List[DayProjection]) -> Optional[date]:
    """
    Return the first date with shortage_units > 0, or None if no shortage.
    """
    for day in projection:
        if day.shortage_units > 0:
            return day.date
    return None


def days_of_cover(available: int, daily_demand: Decimal) -> Decimal:
    """
    Compute days of cover given available inventory and expected daily demand.
    Returns Decimal('Infinity') if daily_demand is zero.
    """
    if available < 0:
        raise ValueError("available cannot be negative")
    _require_quantity("daily_demand", daily_demand)
    if daily_demand == 0:
        return Decimal("Infinity")
    return (Decimal(available) / daily_demand).quantize(Decimal("0.01"))
