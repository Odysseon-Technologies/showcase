from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional, List

from app.domain.inventory import (
    Inbound,
    SupplierTerms,
    compute_inventory_position,
    protection_period_days,
    recommend_order,
    project_inventory,
    settle_reservations,
    first_shortage_date,
    days_of_cover as calc_days_of_cover,
)
from app.domain.forecasting import ForecastResult


@dataclass(frozen=True)
class PlanItem:
    sku_code: str
    location_code: str
    on_hand: int
    reserved: int
    inbound: List[Inbound]
    terms: Optional[SupplierTerms]
    forecast: ForecastResult
    forecast_error: Optional[float]  # error in the totals of past test periods, as a share of sales
    snapshot_date: date
    planning_date: date
    sold_since_count: int = 0  # units that left after the count and before the planning date; already taken off `on_hand`


@dataclass(frozen=True)
class PlanLine:
    sku_code: str
    location_code: str
    status: str  # 'order' | 'no_order' | 'withheld'
    order_qty: int
    cost: Optional[Decimal]
    currency: Optional[str]
    position: Optional[int]
    target_stock: Optional[Decimal]
    expected_shortage_date: Optional[date]
    days_of_cover: Optional[float]
    confidence: str  # 'normal' | 'low'
    reasons: List[str]
    flags: List[str] = field(default_factory=list)


STALE_AFTER_DAYS = 2  # an older stock count is not used for an order
TOO_LATE = "fall on days when the stock has run out and this order cannot have arrived yet"


def _show(value: Decimal | float) -> str:
    """A quantity for people: at most two decimals, no trailing zeros."""
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _mean_daily_forecast(forecast: ForecastResult) -> float:
    """Compute mean of non-None forecast points."""
    values = [v for v in forecast.point if v is not None]
    if not values:
        return 0.0
    return sum(values) / len(values)


def _extend_forecast_to_horizon(
    forecast: ForecastResult, required_days: int
) -> List[float]:
    """Extend forecast by repeating the mean value if horizon is shorter than required."""
    if len(forecast.point) >= required_days:
        return forecast.point[:required_days]
    mean_val = _mean_daily_forecast(forecast)
    extended = list(forecast.point)
    while len(extended) < required_days:
        extended.append(mean_val)
    return extended


def _compute_expected_demand(
    forecast: ForecastResult, protection_days: int
) -> tuple[Decimal, List[float], bool]:
    """
    Compute expected demand over protection period.
    Returns (total_demand, daily_values, horizon_extended_flag).
    """
    daily_values = _extend_forecast_to_horizon(forecast, protection_days)
    horizon_extended = len(forecast.point) < protection_days
    total = sum((Decimal(str(v)) for v in daily_values), Decimal(0))
    return total, daily_values, horizon_extended


def _compute_usable_on_hand(on_hand: int, reserved: int, unusable: int = 0) -> int:
    """Compute usable on-hand inventory."""
    return max(0, on_hand - reserved - unusable)


def plan_item(
    item: PlanItem,
    service_buffer_days: float = 3.0,
    stale_after_days: int = STALE_AFTER_DAYS,
) -> PlanLine:
    """Generate a plan line for a single item."""
    reasons: List[str] = []
    flags: List[str] = []

    # Check for missing supplier terms
    if item.terms is None:
        reasons.append("No supplier terms provided for ordering.")
        return PlanLine(
            sku_code=item.sku_code,
            location_code=item.location_code,
            status="withheld",
            order_qty=0,
            cost=None,
            currency=None,
            position=None,
            target_stock=None,
            expected_shortage_date=None,
            days_of_cover=None,
            confidence="low",
            reasons=reasons,
            flags=flags,
        )

    # Check for insufficient history
    if item.forecast.status == "insufficient_history":
        reasons.append("Insufficient history for reliable forecasting.")
        return PlanLine(
            sku_code=item.sku_code,
            location_code=item.location_code,
            status="withheld",
            order_qty=0,
            cost=None,
            currency=None,
            position=None,
            target_stock=None,
            expected_shortage_date=None,
            days_of_cover=None,
            confidence="low",
            reasons=reasons,
            flags=flags,
        )

    # Check for stale snapshot
    days_since_snapshot = (item.planning_date - item.snapshot_date).days
    if days_since_snapshot > stale_after_days:
        flags.append("stale_snapshot")
        reasons.append(f"Stale snapshot: data is {days_since_snapshot} days old (threshold {stale_after_days} days).")
        return PlanLine(
            sku_code=item.sku_code,
            location_code=item.location_code,
            status="withheld",
            order_qty=0,
            cost=None,
            currency=None,
            position=None,
            target_stock=None,
            expected_shortage_date=None,
            days_of_cover=None,
            confidence="low",
            reasons=reasons,
            flags=flags,
        )

    # Compute protection period
    protection_days = protection_period_days(item.terms)
    reasons.append(f"Protection period is {protection_days} days (lead time {item.terms.lead_time_days} + review interval {item.terms.review_interval_days}).")

    # Compute expected demand over protection period
    expected_demand, daily_values, horizon_extended = _compute_expected_demand(
        item.forecast, protection_days
    )
    if horizon_extended:
        flags.append("horizon_extended")
        mean_daily = _mean_daily_forecast(item.forecast)
        reasons.append(f"Forecast horizon extended using mean daily demand of {_show(mean_daily)}.")

    # Compute safety buffer
    mean_daily_forecast = _mean_daily_forecast(item.forecast)
    buffer = Decimal(str(service_buffer_days * mean_daily_forecast))
    reasons.append(f"Safety buffer is {_show(buffer)} units ({_show(service_buffer_days)} days x {_show(mean_daily_forecast)} mean daily forecast).")

    # Compute target stock
    target_stock = expected_demand + buffer
    reasons.append(f"Target stock is {_show(target_stock)} units (expected demand {_show(expected_demand)} + buffer {_show(buffer)}).")

    # An open order past its promised date has no known arrival, so it is reported but never counted as supply.
    inbound_due = [i for i in item.inbound if i.arrival >= item.planning_date]
    overdue_units = sum(i.qty for i in item.inbound if i.arrival < item.planning_date)
    if overdue_units:
        flags.append("overdue_inbound")
        reasons.append(f"{overdue_units} inbound units are past their promised arrival date and are not counted; confirm a new date with the supplier.")

    # Compute inventory position
    position = compute_inventory_position(
        on_hand=item.on_hand,
        reserved=item.reserved,
        inbound=inbound_due,
        planning_date=item.planning_date,
        protection_end=item.planning_date + timedelta(days=protection_days - 1),  # the last day whose demand is in the target
    )
    if item.sold_since_count:
        reasons.append(f"The stock was counted on {item.snapshot_date}. About {item.sold_since_count} units sold between then and {item.planning_date} are taken off.")
    reasons.append(f"Inventory position is {position} units (usable on-hand + inbound within protection window).")

    if item.reserved > item.on_hand:
        reasons.append(f"{item.reserved} units are reserved but only {item.on_hand} are usable. The missing {item.reserved - item.on_hand} count as need.")

    # Recommend order
    recommendation = recommend_order(
        position=position,
        expected_demand=expected_demand,
        safety_buffer=buffer,
        terms=item.terms,
    )

    # Determine status and build result
    if recommendation.order_qty == 0:
        status = "no_order"
        order_qty = 0
        cost = None
        currency = None
        reasons.append(f"No order recommended: inventory position {position} meets or exceeds target {_show(target_stock)}.")
    else:
        status = "order"
        order_qty = recommendation.order_qty
        cost = recommendation.cost
        currency = recommendation.currency
        reasons.append(f"Order quantity {order_qty} units (rounded up to pack {item.terms.pack_qty}, MOQ {item.terms.moq} satisfied).")

    # Project inventory to find expected shortage date
    usable_on_hand = _compute_usable_on_hand(item.on_hand, item.reserved)
    start_available, inbound_free = settle_reservations(item.on_hand - item.reserved, inbound_due)
    projections = project_inventory(
        start_available=start_available,
        daily_demand=[Decimal(str(v)) for v in daily_values],
        inbound=inbound_free,
        planning_date=item.planning_date,
    )

    first_shortage = first_shortage_date(projections)
    if first_shortage is not None:
        # Find the shortage units for that date
        shortage_units = next((p.shortage_units for p in projections if p.date == first_shortage), 0)
        reasons.append(f"Projected shortage of {shortage_units} units on {first_shortage}.")

    unserved = sum(p.shortage_units for p in projections[:item.terms.lead_time_days])
    if unserved and status == "order":
        reasons.append(f"About {unserved} units of the need {TOO_LATE}. Order less if those customers will not wait.")

    # Inbound that lands only after the projected shortage has started
    if first_shortage is not None:
        late = [i for i in inbound_due if i.arrival > first_shortage]
        if late:
            flags.append("late_inbound")
            for i in late:
                reasons.append(f"Inbound shipment of {i.qty} units arrives on {i.arrival}, after the projected shortage on {first_shortage}.")

    # Days of cover uses stock that is usable today; inbound is not cover until it arrives
    if mean_daily_forecast > 0:
        cover = calc_days_of_cover(usable_on_hand, Decimal(str(mean_daily_forecast)))
        days_of_cover_val = float(cover)
    else:
        days_of_cover_val = None

    if mean_daily_forecast == 0:
        flags.append("no_recent_sales")
        reasons.append(f"No demand is expected. {item.forecast.reason}".rstrip())
        if usable_on_hand == 0:
            reasons.append("The shelf is empty too. If it was already empty on the days without a sale, mark them as stockouts and run the forecast "
                           "again, or enter a quantity by hand.")

    # An order covers the total of a period, so its confidence follows the error in totals, not in single days.
    if item.forecast_error is None or item.forecast_error > 0.5:
        confidence = "low"
        reasons.append("Forecast confidence is low: " + ("its error could not be measured." if item.forecast_error is None
                                                         else f"it missed the totals of past test periods by {item.forecast_error:.0%}."))
    else:
        confidence = "normal"

    return PlanLine(
        sku_code=item.sku_code,
        location_code=item.location_code,
        status=status,
        order_qty=order_qty,
        cost=cost,
        currency=currency,
        position=position,
        target_stock=target_stock,
        expected_shortage_date=first_shortage,
        days_of_cover=days_of_cover_val,
        confidence=confidence,
        reasons=reasons,
        flags=flags,
    )


def plan(items: List[PlanItem]) -> List[PlanLine]:
    """Generate plan lines for multiple items, sorted by expected_shortage_date then cost."""
    lines = [plan_item(item) for item in items]

    def sort_key(line: PlanLine) -> tuple:
        # Primary: expected shortage date (None sorts last via date.max)
        shortage_date = line.expected_shortage_date if line.expected_shortage_date is not None else date.max
        # Secondary: items with orders before items without orders (when shortage date is same/None)
        has_order = line.status == "order"
        # Tertiary: cost (None treated as 0 for no-order items)
        cost_val = line.cost if line.cost is not None else Decimal("0")
        return (shortage_date, not has_order, cost_val)

    return sorted(lines, key=sort_key)
