"""
Daily inventory policy simulation for scenario comparison.

This module provides a reproducible simulation framework for comparing
inventory replenishment policies under identical demand conditions.

Assumptions:
- Lost sales model: unmet demand is lost, not backordered. Closing inventory never negative.
- Orders are placed only on review days (day index % review_interval_days == 0).
- Orders arrive after supplier lead_time_days (placement day + lead_time_days).
- Fixed reorder policy: when inventory position <= reorder_point on a review day,
  order order_qty rounded up to pack multiples and subject to MOQ.
- Forecast order-up-to policy: uses periodic review order-up-to logic with
  protection period = lead_time + review_interval, safety buffer = safety_days * mean daily forecast.
- All monetary values use Decimal for precision.
- Simulation uses realised demand for fulfillment but forecast for planning decisions.
- This is a simulation for comparison purposes only, not a prediction of realised business savings.
- Actual future demand is unknown; results depend on input assumptions.
- No perishable/expiry logic, no multi-supplier optimization, no storage capacity constraints.
- Multiple suppliers and capped stock are explicitly out of scope for this simulation.
"""

from __future__ import annotations
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import List, Optional, Dict, Any, Literal

from app.domain.inventory import (
    Inbound,
    SupplierTerms,
    compute_inventory_position,
    recommend_order,
)


@dataclass(frozen=True)
class PolicyConfig:
    """Configuration for a replenishment policy."""
    name: str
    kind: Literal["fixed_reorder", "forecast_order_up_to"]
    reorder_point: int = 0
    order_qty: int = 0
    safety_days: float = 0.0


@dataclass(frozen=True)
class SimInput:
    """Input parameters for a simulation run."""
    start_on_hand: int
    demand: List[int]  # Realised daily demand (identical for all policies compared)
    forecast: List[float]  # Daily expected demand; days beyond the demand let late orders see their full protection period
    terms: SupplierTerms
    review_interval_days: int
    inbound: List[Inbound] = field(default_factory=list)  # Initial inbound supply
    start_date: date = date(2024, 1, 1)  # First simulated day; set it when inbound has real dates


@dataclass(frozen=True)
class SimResult:
    """Results of a simulation run."""
    policy: PolicyConfig
    requested_units: int
    fulfilled_units: int
    fill_rate: Optional[float]
    stockout_days: int
    shortage_units: int
    avg_inventory_units: float
    avg_inventory_value: Decimal
    orders_placed: int
    order_cost: Decimal
    daily: List[Dict[str, Any]]


def _round_to_pack_moq(qty: int, pack_qty: int, moq: int) -> int:
    """Apply MOQ, then round up to a whole number of packs. No order when qty is 0."""
    if qty <= 0:
        return 0
    return -(-max(qty, moq) // pack_qty) * pack_qty


def _forecast_to_decimal(forecast: List[float]) -> List[Decimal]:
    """Convert forecast list to Decimal for precise arithmetic."""
    return [Decimal(str(f)) for f in forecast]


def simulate(sim_input: SimInput, policy: PolicyConfig) -> SimResult:
    """
    Run a daily inventory simulation for the given policy.

    Args:
        sim_input: Simulation inputs including demand, forecast, supplier terms.
        policy: Policy configuration to simulate.

    Returns:
        SimResult with daily projections and aggregate metrics.
    """
    # Defensive copies to ensure inputs are not mutated
    demand = list(sim_input.demand)
    forecast = list(sim_input.forecast)
    terms = sim_input.terms
    review_interval = sim_input.review_interval_days
    horizon_days = len(demand)

    if review_interval < 1:
        raise ValueError("review_interval_days must be at least 1")
    if any(d < 0 for d in demand):
        raise ValueError("demand cannot be negative")
    if len(forecast) < horizon_days:
        raise ValueError("forecast must cover every day of demand")

    if horizon_days == 0:
        return SimResult(
            policy=policy,
            requested_units=0,
            fulfilled_units=0,
            fill_rate=None,
            stockout_days=0,
            shortage_units=0,
            avg_inventory_units=float(sim_input.start_on_hand),
            avg_inventory_value=terms.unit_cost * Decimal(str(sim_input.start_on_hand)),
            orders_placed=0,
            order_cost=Decimal("0"),
            daily=[],
        )

    # Convert forecast to Decimal for precise arithmetic
    forecast_decimal = _forecast_to_decimal(forecast)

    # Protection period uses simulation review interval, not terms.review_interval_days
    protection_days = terms.lead_time_days + review_interval

    # Simulation state
    on_hand = sim_input.start_on_hand
    reserved = 0  # Not modeled in this simulation
    unusable = 0  # Not modeled in this simulation
    inbound_orders: List[Inbound] = list(sim_input.inbound)  # Initial inbound supply
    daily_projections: List[Dict[str, Any]] = []

    # Aggregate metrics
    total_requested = 0
    total_fulfilled = 0
    total_shortage = 0
    stockout_days = 0
    total_inventory_units = 0
    total_inventory_value = Decimal("0")
    total_orders_placed = 0
    total_order_cost = Decimal("0")

    for day_idx in range(horizon_days):
        current_date = sim_input.start_date + timedelta(days=day_idx)
        daily_demand = demand[day_idx]

        # Process arrivals for today
        arrivals_today = 0
        remaining_inbound = []
        for inbound in inbound_orders:
            if inbound.arrival <= current_date:  # overdue supply, and zero-lead-time orders, land next morning
                arrivals_today += inbound.qty
            else:
                remaining_inbound.append(inbound)
        inbound_orders = remaining_inbound
        on_hand += arrivals_today

        opening_inventory = on_hand

        # Compute inventory position at planning time (before demand fulfillment)
        position_today = 0
        target_stock_today = Decimal("0")
        raw_qty_today = Decimal("0")

        protection_end = current_date + timedelta(days=protection_days - 1)  # the last day whose demand is in the target
        position_today = compute_inventory_position(
            on_hand=on_hand,
            reserved=reserved,
            inbound=inbound_orders,
            planning_date=current_date,
            protection_end=protection_end,
            unusable=unusable,
        )

        # Fulfill demand (lost sales model)
        fulfilled = min(on_hand, daily_demand)
        shortage = daily_demand - fulfilled
        on_hand -= fulfilled
        closing_inventory = on_hand

        # Update aggregates
        total_requested += daily_demand
        total_fulfilled += fulfilled
        total_shortage += shortage
        if shortage > 0:
            stockout_days += 1
        total_inventory_units += closing_inventory
        total_inventory_value += terms.unit_cost * Decimal(str(closing_inventory))

        # Check if today is a review day
        is_review_day = (day_idx % review_interval == 0)
        order_placed_today = 0
        order_qty_today = 0

        if is_review_day:
            if policy.kind == "fixed_reorder":
                if position_today <= policy.reorder_point:
                    # Place order
                    raw_order_qty = policy.order_qty
                    order_qty_today = _round_to_pack_moq(raw_order_qty, terms.pack_qty, terms.moq)
                    if order_qty_today > 0:
                        arrival_date = current_date + timedelta(days=terms.lead_time_days)
                        inbound_orders.append(Inbound(qty=order_qty_today, arrival=arrival_date))
                        order_placed_today = order_qty_today
                        total_orders_placed += 1
                        total_order_cost += terms.unit_cost * Decimal(str(order_qty_today))

            elif policy.kind == "forecast_order_up_to":
                # Sum forecast over protection period using Decimal arithmetic
                forecast_horizon = forecast_decimal[day_idx:day_idx + protection_days]
                expected_demand = sum(forecast_horizon, Decimal("0"))
                # Safety buffer = safety_days * mean daily forecast over protection period
                if forecast_horizon:
                    mean_forecast = sum(forecast_horizon, Decimal("0")) / Decimal(str(len(forecast_horizon)))
                else:
                    mean_forecast = Decimal("0")
                safety_buffer = Decimal(str(policy.safety_days)) * mean_forecast

                recommendation = recommend_order(
                    position=position_today,
                    expected_demand=expected_demand,
                    safety_buffer=safety_buffer,
                    terms=terms,
                )
                target_stock_today = recommendation.target_stock
                raw_qty_today = recommendation.raw_qty
                order_qty_today = recommendation.order_qty

                if order_qty_today > 0:
                    arrival_date = current_date + timedelta(days=terms.lead_time_days)
                    inbound_orders.append(Inbound(qty=order_qty_today, arrival=arrival_date))
                    order_placed_today = order_qty_today
                    total_orders_placed += 1
                    total_order_cost += terms.unit_cost * Decimal(str(order_qty_today))

        # Build daily projection dict with consistent Decimal types for numeric fields
        daily_dict: Dict[str, Any] = {
            "date": current_date.isoformat(),
            "opening": opening_inventory,
            "arrivals": arrivals_today,
            "demand": Decimal(str(daily_demand)),
            "closing": closing_inventory,
            "shortage_units": shortage,
        }
        if is_review_day:
            daily_dict["order_placed"] = order_placed_today
            daily_dict["order_qty"] = order_qty_today
            daily_dict["position"] = position_today
            if policy.kind == "forecast_order_up_to":
                daily_dict["target_stock"] = target_stock_today
                daily_dict["raw_qty"] = raw_qty_today
        daily_projections.append(daily_dict)

    # Compute averages
    avg_inventory_units = total_inventory_units / horizon_days if horizon_days > 0 else 0.0
    avg_inventory_value = total_inventory_value / Decimal(str(horizon_days)) if horizon_days > 0 else Decimal("0")

    fill_rate = None
    if total_requested > 0:
        fill_rate = total_fulfilled / total_requested

    return SimResult(
        policy=policy,
        requested_units=total_requested,
        fulfilled_units=total_fulfilled,
        fill_rate=fill_rate,
        stockout_days=stockout_days,
        shortage_units=total_shortage,
        avg_inventory_units=avg_inventory_units,
        avg_inventory_value=avg_inventory_value,
        orders_placed=total_orders_placed,
        order_cost=total_order_cost,
        daily=daily_projections,
    )


def compare(sim_input: SimInput, policies: List[PolicyConfig]) -> List[SimResult]:
    """
    Run simulation for each policy on the same demand and initial conditions.

    Args:
        sim_input: Common simulation inputs.
        policies: List of policies to compare.

    Returns:
        List of SimResult, one per policy, in the same order.
    """
    results = []
    for policy in policies:
        # Each policy gets a fresh simulation with identical inputs
        result = simulate(sim_input, policy)
        results.append(result)
    return results
