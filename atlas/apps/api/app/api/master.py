"""Products, locations and the stock position on a date."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from app.api.deps import AsOf, get_db, get_principal
from app.domain.planning import STALE_AFTER_DAYS
from app.models import InventorySnapshot, Location, PoLine, PurchaseOrder, Sku
from app.security import Permission, Principal, require
from app.services.ingest import local_today

router = APIRouter(prefix="/api/v1", tags=["master data"])


Limit = Annotated[int, Query(ge=1, le=500)]
Offset = Annotated[int, Query(ge=0)]


class SkuOut(BaseModel):
    id: int
    code: str
    name: str
    category: str | None
    unit: str


class SkuPage(BaseModel):
    total: int
    categories: list[str]
    items: list[SkuOut]


class LocationOut(BaseModel):
    id: int
    code: str
    name: str


class LocationPage(BaseModel):
    total: int
    items: list[LocationOut]


class InventoryOut(BaseModel):
    sku_id: int
    sku_code: str
    sku_name: str
    unit: str
    location_id: int
    location_code: str
    on_hand: int
    reserved: int
    unusable: int
    usable: int
    open_inbound_qty: int
    overdue_inbound_qty: int
    next_arrival: date | None
    snapshot_date: date
    snapshot_age_days: int
    is_stale: bool


class InventoryPage(BaseModel):
    as_of: date | None
    total: int
    stale_total: int
    stale_after_days: int
    items: list[InventoryOut]


def _matches(q: str) -> Any:
    return or_(Sku.code.icontains(q, autoescape=True), Sku.name.icontains(q, autoescape=True))


@router.get("/skus", response_model=SkuPage)
def list_skus(
    q: Annotated[str | None, Query(max_length=100)] = None, category: str | None = None, limit: Limit = 50, offset: Offset = 0,
    principal: Principal = Depends(get_principal), db: Session = Depends(get_db),
) -> dict[str, Any]:
    require(principal, Permission.view)
    query = select(Sku).where(Sku.tenant_id == principal.tenant_id)
    if q:
        query = query.where(_matches(q))
    if category:
        query = query.where(Sku.category == category)
    return {
        "total": db.scalar(select(func.count()).select_from(query.subquery())),
        "categories": [c for c in db.scalars(
            select(Sku.category).where(Sku.tenant_id == principal.tenant_id).distinct().order_by(Sku.category)) if c],
        "items": [{"id": s.id, "code": s.code, "name": s.name, "category": s.category, "unit": s.unit}
                  for s in db.scalars(query.order_by(Sku.code).limit(limit).offset(offset))],
    }


@router.get("/locations", response_model=LocationPage)
def list_locations(principal: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> dict[str, Any]:
    require(principal, Permission.view)
    items = [{"id": x.id, "code": x.code, "name": x.name} for x in db.scalars(
        select(Location).where(Location.tenant_id == principal.tenant_id).order_by(Location.code))]
    return {"total": len(items), "items": items}


@router.get("/inventory", response_model=InventoryPage)
def list_inventory(
    as_of: AsOf = None, location_id: int | None = None, q: Annotated[str | None, Query(max_length=100)] = None,
    limit: Limit = 100, offset: Offset = 0,
    principal: Principal = Depends(get_principal), db: Session = Depends(get_db),
) -> dict[str, Any]:
    """The latest snapshot of each SKU and location on or before `as_of` (default: today, so that an old count looks old)."""
    require(principal, Permission.view)
    if as_of is None:
        as_of = local_today(db, principal.tenant_id)
    before = datetime.combine(as_of, time.min, UTC) + timedelta(days=1)
    latest = (
        select(InventorySnapshot)
        .ext(distinct_on(InventorySnapshot.sku_id, InventorySnapshot.location_id))
        .where(InventorySnapshot.tenant_id == principal.tenant_id, InventorySnapshot.as_of < before)
        .order_by(InventorySnapshot.sku_id, InventorySnapshot.location_id, InventorySnapshot.as_of.desc())
        .subquery()
    )
    due = PoLine.expected_arrival >= as_of
    inbound = (
        select(
            PoLine.sku_id, PoLine.location_id,
            func.sum(case((due, PoLine.qty_open), else_=0)).label("open_qty"),
            func.sum(case((due, 0), else_=PoLine.qty_open)).label("overdue_qty"),
            func.min(case((due, PoLine.expected_arrival))).label("next_arrival"),
        )
        .join(PurchaseOrder, PurchaseOrder.id == PoLine.po_id)
        .where(PurchaseOrder.tenant_id == principal.tenant_id, PoLine.status == "open", PoLine.qty_open > 0)
        .group_by(PoLine.sku_id, PoLine.location_id)
        .subquery()
    )
    rows = (
        select(latest, Sku.code.label("sku_code"), Sku.name.label("sku_name"), Sku.unit, Location.code.label("location_code"),
               inbound.c.open_qty, inbound.c.overdue_qty, inbound.c.next_arrival)
        .join(Sku, Sku.id == latest.c.sku_id)
        .join(Location, Location.id == latest.c.location_id)
        .outerjoin(inbound, and_(inbound.c.sku_id == latest.c.sku_id, inbound.c.location_id == latest.c.location_id))
    )
    if location_id is not None:
        rows = rows.where(latest.c.location_id == location_id)
    if q:
        rows = rows.where(_matches(q))
    stale_before = datetime.combine(as_of - timedelta(days=STALE_AFTER_DAYS), time.min, UTC)
    counted = rows.subquery()
    total, stale = db.execute(
        select(func.count(), func.count().filter(counted.c.as_of < stale_before)).select_from(counted)).one()
    items = []
    for r in db.execute(rows.order_by(Sku.code, Location.code).limit(limit).offset(offset)):
        day = r.as_of.astimezone(UTC).date()
        age = (as_of - day).days
        items.append({
            "sku_id": r.sku_id, "sku_code": r.sku_code, "sku_name": r.sku_name, "unit": r.unit,
            "location_id": r.location_id, "location_code": r.location_code,
            "on_hand": r.on_hand, "reserved": r.reserved, "unusable": r.unusable,
            "usable": max(0, r.on_hand - r.reserved - r.unusable),
            "open_inbound_qty": r.open_qty or 0, "overdue_inbound_qty": r.overdue_qty or 0, "next_arrival": r.next_arrival,
            "snapshot_date": day, "snapshot_age_days": age, "is_stale": age > STALE_AFTER_DAYS,
        })
    return {"as_of": as_of, "total": total, "stale_total": stale, "stale_after_days": STALE_AFTER_DAYS, "items": items}
