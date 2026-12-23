"""Replay past demand under two ordering policies. Nothing is stored and no forecast changes."""

from __future__ import annotations

import math
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from itertools import accumulate
from threading import BoundedSemaphore
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_principal
from app.domain.forecasting import Series, usual_sales
from app.domain.inventory import SupplierTerms
from app.domain.selection import CANDIDATES, select_model
from app.domain.simulation import PolicyConfig, SimInput, compare
from app.models import DemandObservation, Location, Sku, Tenant
from app.security import Permission, Principal, require
from app.services.planning_service import Policies, preferred_suppliers

router = APIRouter(prefix="/api/v1/simulations", tags=["simulations"])

MIN_HISTORY = 56
_slots = BoundedSemaphore(4)  # each replay tests every model, which takes a processor for a moment


class SimulationIn(BaseModel):
    sku_id: int
    location_id: int
    holdout_days: Annotated[int, Field(ge=14, le=90)] = 28
    demand_uplift_pct: Annotated[float, Field(ge=-90, le=300)] = 0
    supplier_delay_days: Annotated[int, Field(ge=0, le=60)] = 0
    safety_days: Annotated[float, Field(ge=0, le=60)] = 3
    start_on_hand: Annotated[int, Field(ge=0, le=10_000_000)] | None = None


class DayOut(BaseModel):
    date: date
    demand: int
    arrivals: int
    ordered: int
    closing: int
    shortage_units: int


class PolicyResult(BaseModel):
    key: str
    label: str
    requested_units: int
    fill_rate: float | None
    stockout_days: int
    shortage_units: int
    avg_inventory_units: float
    avg_inventory_value: Decimal
    orders_placed: int
    order_cost: Decimal
    daily: list[DayOut]


class SimulationOut(BaseModel):
    sku_code: str
    sku_name: str
    unit: str
    location_code: str
    currency: str
    first_day: date
    last_day: date
    model: str
    start_on_hand: int
    lead_time_days: int
    review_interval_days: int
    pack_qty: int
    moq: int
    reorder_point: int
    reorder_qty: int
    stockout_days_in_data: int
    assumptions: list[str]
    policies: list[PolicyResult]


@router.post("", response_model=SimulationOut)
def simulate(body: SimulationIn, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> dict[str, Any]:
    require(principal, Permission.run_forecast)
    tenant = db.get_one(Tenant, principal.tenant_id)
    sku = db.scalar(select(Sku).where(Sku.id == body.sku_id, Sku.tenant_id == tenant.id))
    location = db.scalar(select(Location).where(Location.id == body.location_id, Location.tenant_id == tenant.id))
    if sku is None or location is None:
        raise HTTPException(404, "SKU or location not found")
    supplier = preferred_suppliers(db, tenant.id).get(sku.id)
    if supplier is None:
        raise HTTPException(422, "This SKU has no supplier terms, so orders cannot be simulated")

    # The window ends on the last day of sales in the workspace, so a series that stopped early is seen as incomplete.
    last_day = db.scalar(select(func.max(DemandObservation.date)).where(DemandObservation.tenant_id == tenant.id))
    rows = {d: (float(q), out, promo) for d, q, out, promo in db.execute(
        select(DemandObservation.date, DemandObservation.quantity, DemandObservation.stockout_flag, DemandObservation.promotion)
        .where(DemandObservation.tenant_id == tenant.id, DemandObservation.sku_id == sku.id, DemandObservation.location_id == location.id))}
    if not rows or last_day is None:
        raise HTTPException(422, "There are no sales for this SKU and location")
    first_day = last_day - timedelta(days=body.holdout_days - 1)
    window = [first_day + timedelta(days=i) for i in range(body.holdout_days)]
    missing = sum(d not in rows for d in window)
    if missing:
        raise HTTPException(422, f"{missing} of the last {body.holdout_days} days have no sales record. A missing day is not zero demand.")
    history_days = (first_day - min(rows)).days
    if history_days < MIN_HISTORY:
        raise HTTPException(422, f"Only {max(0, history_days)} days of history come before the test window; {MIN_HISTORY} are needed")

    past = [min(rows) + timedelta(days=i) for i in range(history_days)]
    series = usual_sales(Series(dates=past, values=[None if d not in rows or rows[d][1] else rows[d][0] for d in past],
                                      promoted=frozenset(d for d in past if d in rows and rows[d][2])))
    known = [v for v in series.values if v is not None]
    if not known:
        raise HTTPException(422, "Every day before the test window is missing or out of stock")
    item = supplier[0]
    review, _ = Policies(db, tenant).get(sku.id, location.id)
    lead = item.lead_time_days + body.supplier_delay_days
    protection = lead + review
    if not _slots.acquire(blocking=False):
        raise HTTPException(503, "Other replays are still running. Try again in a few seconds.", headers={"Retry-After": "5"})
    try:
        model = select_model(series, 14).chosen
        forecast = CANDIDATES[model](series, body.holdout_days + protection)
    finally:
        _slots.release()
    if forecast.status != "ok":
        raise HTTPException(422, forecast.reason or "There is not enough history to forecast")

    mean = sum(known) / len(known)
    reorder_point = math.ceil(mean * (protection + body.safety_days))
    needed = max(math.ceil(mean * review), item.moq, 1)
    reorder_qty = -(-needed // item.pack_qty) * item.pack_qty
    start = reorder_point if body.start_on_hand is None else body.start_on_hand
    # The running total is rounded, not each day: half a unit more a day must not become a whole one, or none.
    factor = 1 + Decimal(str(body.demand_uplift_pct)) / 100
    totals = [int((so_far * factor).to_integral_value(rounding=ROUND_HALF_UP)) for so_far in accumulate(Decimal(str(rows[d][0])) for d in window)]
    demand = [total - before for total, before in zip(totals, [0, *totals])]
    results = compare(
        SimInput(start_on_hand=start, demand=demand, forecast=forecast.point, review_interval_days=review, start_date=first_day,
                 terms=SupplierTerms(lead, review, item.pack_qty, item.moq, item.unit_cost, item.currency)),
        [PolicyConfig("fixed", "fixed_reorder", reorder_point=reorder_point, order_qty=reorder_qty),
         PolicyConfig("forecast", "forecast_order_up_to", safety_days=body.safety_days)],
    )
    stockouts = sum(rows[d][1] for d in window)
    assumptions = [
        f"Both policies face the same recorded sales from {first_day} to {last_day} and the same starting stock of {start}.",
        "The forecast uses only sales from before the first day and is not refreshed during the test.",
        "Demand that cannot be met is lost, not delivered later.",
        f"Orders are placed every {review} days and arrive {lead} days later, always complete.",
        "Open purchase orders, shelf life and storage limits are left out.",
        "This replays the past. It is not a prediction of savings.",
    ]
    if body.start_on_hand is None:
        assumptions.insert(1, "The starting stock is the reorder point, because the stock on that past day is not known.")
    if stockouts:
        assumptions.append(f"The SKU was out of stock on {stockouts} of these days, so true demand was probably higher than recorded.")
    if body.demand_uplift_pct:
        assumptions.append(f"Recorded demand is changed by {body.demand_uplift_pct:+g}%. Neither policy is told in advance.")
    if body.supplier_delay_days:
        assumptions.append(f"The supplier takes {body.supplier_delay_days} days longer than agreed. Both policies plan with the longer time.")
    labels = {"fixed": "Fixed reorder point", "forecast": "Forecast order-up-to"}
    return {
        "sku_code": sku.code, "sku_name": sku.name, "unit": sku.unit, "location_code": location.code, "currency": item.currency,
        "first_day": first_day, "last_day": last_day, "model": model, "start_on_hand": start, "lead_time_days": lead,
        "review_interval_days": review, "pack_qty": item.pack_qty, "moq": item.moq, "reorder_point": reorder_point,
        "reorder_qty": reorder_qty, "stockout_days_in_data": stockouts, "assumptions": assumptions,
        "policies": [{
            "key": r.policy.name, "label": labels[r.policy.name], "requested_units": r.requested_units, "fill_rate": r.fill_rate,
            "stockout_days": r.stockout_days, "shortage_units": r.shortage_units, "avg_inventory_units": round(r.avg_inventory_units, 2),
            "avg_inventory_value": round(r.avg_inventory_value, 2), "orders_placed": r.orders_placed, "order_cost": r.order_cost,
            "daily": [{"date": d["date"], "demand": int(d["demand"]), "arrivals": d["arrivals"], "ordered": d.get("order_qty", 0),
                       "closing": d["closing"], "shortage_units": d["shortage_units"]} for d in r.daily],
        } for r in results],
    }
