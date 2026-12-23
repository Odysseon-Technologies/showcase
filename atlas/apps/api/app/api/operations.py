"""The workspace at a glance. Every figure names the record it came from; nothing is estimated here."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from app.api.deps import AsOf, get_db, get_principal
from app.api.master import STALE_AFTER_DAYS
from app.models import (
    DatasetVersion, ForecastRun, ImportBatch, ImportBatchStatus, Job, JobStatus, Location, RecommendationLine, RecommendationRun, RecommendationRunStatus, Tenant,
)
from app.security import Permission, Principal, require
from app.services import stock_health_service
from app.services.ingest import holds_newest_sales, local_today, sales_imports
from app.services.planning_service import data_revision, latest_snapshots, preferred_suppliers

router = APIRouter(prefix="/api/v1/operations", tags=["operations"])

FORECAST_STALE_AFTER_DAYS = 7
LocationId = Annotated[int | None, Query(ge=1, le=2**31 - 1)]


class InventorySummary(BaseModel):
    """Usable units times the unit cost of the preferred supplier, in the workspace currency."""

    value: Decimal | None
    currency: str
    counted_on: date
    age_days: int
    is_stale: bool
    pairs: int
    stale_pairs: int  # counted too long ago; an order for them would be withheld
    pairs_without_price: int  # not part of `value`: no supplier price in the workspace currency


class PlanSummary(BaseModel):
    run_id: int
    status: str
    revision: int
    planning_date: date
    is_current: bool
    at_risk_skus: int
    withheld_lines: int  # not judged, so they are in neither figure
    order_lines: int
    total_cost: Decimal
    currency: str
    other_currency_lines: int  # orders that are not part of `total_cost`
    withheld: dict[str, int]  # reason code: lines


class ForecastSummary(BaseModel):
    run_id: int
    cutoff: date
    horizon: int
    age_days: int
    is_stale: bool
    is_current: bool  # false once sales were imported after this run was started


class ImportSummary(BaseModel):
    batch_id: int
    kind: str
    filename: str | None
    status: str
    rows_total: int
    rows_valid: int
    rows_rejected: int
    created_at: datetime


class SummaryOut(BaseModel):
    has_data: bool
    as_of: date
    location_code: str | None
    inventory: InventorySummary | None
    plan: PlanSummary | None
    forecast: ForecastSummary | None
    imports: list[ImportSummary]
    waiting_files: int  # checked and still stored, but not imported
    stale_after_days: int
    forecast_stale_after_days: int


def _inventory(db: Session, tenant: Tenant, as_of: date, location_id: int | None) -> dict[str, Any] | None:
    stock = [s for s in latest_snapshots(db, tenant.id, as_of).values() if location_id in (None, s.location_id)]
    if not stock:
        return None
    suppliers = preferred_suppliers(db, tenant.id)
    value, priced = Decimal(0), 0
    for s in stock:
        supplier = suppliers.get(s.sku_id)
        if supplier and supplier[0].currency == tenant.currency:
            value += max(0, s.on_hand - s.reserved - s.unusable) * supplier[0].unit_cost
            priced += 1
    ages = [(as_of - s.as_of.astimezone(UTC).date()).days for s in stock]
    age = min(ages)
    return {"value": value if priced else None, "currency": tenant.currency, "counted_on": as_of - timedelta(days=age), "age_days": age,
            "is_stale": age > STALE_AFTER_DAYS, "pairs": len(stock), "stale_pairs": sum(a > STALE_AFTER_DAYS for a in ages),
            "pairs_without_price": len(stock) - priced}


def _plan(db: Session, tenant: Tenant, location_id: int | None) -> dict[str, Any] | None:
    run = db.scalar(select(RecommendationRun).where(
        RecommendationRun.tenant_id == tenant.id, RecommendationRun.status != RecommendationRunStatus.superseded,
    ).order_by(RecommendationRun.id.desc()).limit(1))
    if run is None:
        return None
    query = select(RecommendationLine).where(RecommendationLine.run_id == run.id)
    if location_id is not None:
        query = query.where(RecommendationLine.location_id == location_id)
    lines = db.scalars(query).all()
    return {
        "run_id": run.id, "status": run.status.value, "revision": run.revision, "planning_date": run.planning_date,
        "is_current": run.scenario.get("data_revision") == data_revision(db, tenant.id),
        "at_risk_skus": len({x.sku_id for x in lines if x.expected_shortage_date}),
        "withheld_lines": sum(x.status == "withheld" for x in lines),
        "order_lines": sum(x.order_qty > 0 for x in lines),
        "total_cost": sum((x.cost for x in lines if x.cost and x.currency == run.scenario["currency"]), Decimal(0)), "currency": run.scenario["currency"],
        "other_currency_lines": sum(x.order_qty > 0 and x.currency != run.scenario["currency"] for x in lines),
        "withheld": Counter(flag for x in lines if x.status == "withheld" for flag in x.flags),
    }


def _location_code(db: Session, tenant_id: int, location_id: int | None) -> str | None:
    if location_id is None:
        return None
    code = db.scalar(select(Location.code).where(Location.id == location_id, Location.tenant_id == tenant_id))
    if code is None:
        raise HTTPException(404, "Location not found")
    return code


def _forecast(run: ForecastRun, version: DatasetVersion, imported: int, as_of: date) -> dict[str, Any]:
    age = (as_of - run.cutoff).days
    return {"run_id": run.id, "cutoff": run.cutoff, "horizon": run.horizon, "age_days": age, "is_stale": age > FORECAST_STALE_AFTER_DAYS,
            "is_current": holds_newest_sales(version, imported)}


@router.get("/summary", response_model=SummaryOut)
def get_summary(
    as_of: AsOf = None, location_id: LocationId = None,
    principal: Principal = Depends(get_principal), db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Ages are counted from `as_of` (default: today). The plan and the forecast are always the latest ones."""
    require(principal, Permission.view)
    tenant = db.get_one(Tenant, principal.tenant_id)
    location_code = _location_code(db, tenant.id, location_id)
    as_of = as_of or local_today(db, tenant.id)
    latest = db.execute(select(ForecastRun, DatasetVersion, sales_imports(tenant.id).label("imported"))
                        .join(Job, Job.id == ForecastRun.job_id).join(DatasetVersion, DatasetVersion.id == ForecastRun.dataset_version_id)
                        .where(ForecastRun.tenant_id == tenant.id, Job.status == JobStatus.succeeded)
                        .order_by(ForecastRun.id.desc()).limit(1)).one_or_none()
    imports = db.scalars(select(ImportBatch).ext(distinct_on(ImportBatch.kind)).where(ImportBatch.tenant_id == tenant.id)
                         .order_by(ImportBatch.kind, ImportBatch.created_at.desc(), ImportBatch.id.desc())).all()
    waiting = db.scalar(select(func.count()).select_from(ImportBatch).where(
        ImportBatch.tenant_id == tenant.id, ImportBatch.status == ImportBatchStatus.validated, ImportBatch.payload.is_not(None)))
    return {
        "has_data": bool(imports), "as_of": as_of, "location_code": location_code,
        "inventory": _inventory(db, tenant, as_of, location_id),
        "plan": _plan(db, tenant, location_id),
        "forecast": _forecast(*latest, as_of) if latest else None,
        "imports": [{"batch_id": b.id, "kind": b.kind, "filename": b.filename, "status": b.status.value, "rows_total": b.rows_total,
                     "rows_valid": b.rows_valid, "rows_rejected": b.rows_total - b.rows_valid, "created_at": b.created_at} for b in imports],
        "waiting_files": waiting,
        "stale_after_days": STALE_AFTER_DAYS, "forecast_stale_after_days": FORECAST_STALE_AFTER_DAYS,
    }


class HealthLine(BaseModel):
    sku_code: str
    sku_name: str
    unit: str
    location_code: str
    units: int
    value: Decimal | None  # null: no supplier price in the workspace currency


class StockLine(HealthLine):
    last_sale: date | None
    days_of_cover: int | None


class LateLine(HealthLine):
    po_number: str
    line_number: int
    expected_arrival: date
    days_late: int


class StockoutLine(BaseModel):
    sku_code: str
    sku_name: str
    location_code: str
    stockout_days: int
    recorded_days: int


class HealthGroup(BaseModel):
    """`value` and `total` cover every line. `items` holds the largest ones only."""

    value: Decimal | None
    total: int
    without_price: int


class StockGroup(HealthGroup):
    items: list[StockLine]


class LateGroup(HealthGroup):
    items: list[LateLine]


class StockoutGroup(BaseModel):
    days: int
    recorded_days: int
    total: int
    items: list[StockoutLine]


class SupplierLine(BaseModel):
    supplier_code: str
    supplier_name: str
    skus: int
    only_source_skus: int
    share: float
    only_source_share: float


class SupplierGroup(BaseModel):
    """Shares of the purchase cost of what was sold in the window."""

    total: int
    skus_without_price: int
    only_source_share: float | None
    items: list[SupplierLine]


class OlderSales(BaseModel):
    """A location whose sales end before those of the others. Its stock is judged on the period before that day."""

    location_code: str
    sales_to: date


class StockHealthOut(BaseModel):
    as_of: date
    counted_on: date  # the newest stock count up to that day
    sales_from: date | None
    sales_to: date | None
    older_sales: list[OlderSales]
    days: int
    max_cover_days: int
    currency: str
    positions: int
    not_judged: int
    unsold: StockGroup
    excess: StockGroup
    late_orders: LateGroup
    stockouts: StockoutGroup
    suppliers: SupplierGroup


@router.get("/stock-health", response_model=StockHealthOut | None)
def get_stock_health(
    as_of: AsOf = None, location_id: LocationId = None,
    days: Annotated[int, Query(ge=60, le=365)] = 90, max_cover_days: Annotated[int, Query(ge=30, le=730)] = 180,
    principal: Principal = Depends(get_principal), db: Session = Depends(get_db),
) -> dict[str, Any] | None:
    """What the records say about the stock, as of a day (default: today). Null without a stock count."""
    require(principal, Permission.view)
    tenant = db.get_one(Tenant, principal.tenant_id)
    _location_code(db, tenant.id, location_id)
    as_of = as_of or local_today(db, tenant.id)
    if stock_health_service.newest_count(db, tenant.id, as_of) is None:
        return None
    return stock_health_service.report(db, tenant, as_of, days, max_cover_days, location_id)
