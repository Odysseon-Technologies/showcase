"""Workspace settings: planning policies, supplier terms, calendar and members."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_principal
from app.models import AuditEvent, CalendarEvent, InventoryPolicy, Location, Membership, Sku, Supplier, SupplierItem, Tenant, User
from app.packs import get_pack
from app.security import Permission, Principal, Role, require

router = APIRouter(prefix="/api/v1/settings", tags=["settings"])


class PackOut(BaseModel):
    key: str
    label: str
    demand_grain: str
    default_horizon_days: int
    review_interval_days: int
    service_buffer_days: float
    allowed_units: list[str]
    perishable: bool
    notes: str


class TenantOut(BaseModel):
    second_factor_required: bool
    id: int
    slug: str
    name: str
    currency: str
    timezone: str
    industry_pack: PackOut


class PolicyOut(BaseModel):
    id: int
    sku_id: int | None
    sku_code: str | None
    location_id: int | None
    location_code: str | None
    review_interval_days: int
    service_buffer_days: Decimal


class SupplierItemOut(BaseModel):
    id: int
    supplier_code: str
    sku_code: str
    lead_time_days: int
    moq: int
    pack_qty: int
    unit_cost: Decimal
    currency: str
    capacity_qty: int | None


class CalendarEventOut(BaseModel):
    id: int
    date: dt.date
    kind: str
    name: str
    known_at: dt.date
    location_id: int | None
    location_code: str | None


class MemberOut(BaseModel):
    user_id: int
    email: str
    role: Role


class SettingsOut(BaseModel):
    tenant: TenantOut
    default_policy: PolicyOut | None  # null: the industry pack's own defaults apply
    policy_overrides: list[PolicyOut]
    supplier_items: list[SupplierItemOut]
    calendar_events: list[CalendarEventOut]
    members: list[MemberOut]


class PolicyIn(BaseModel):
    sku_id: int | None = None
    location_id: int | None = None
    review_interval_days: Annotated[int, Field(ge=1, le=90)]
    service_buffer_days: Annotated[Decimal, Field(ge=0, le=60, decimal_places=2)]


class CalendarEventIn(BaseModel):
    date: dt.date
    kind: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)]
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
    known_at: dt.date
    location_id: int | None = None


def _audit(db: Session, principal: Principal, action: str, entity: str, entity_id: int, old: dict[str, Any] | None, new: dict[str, Any] | None) -> None:
    db.add(AuditEvent(tenant_id=principal.tenant_id, actor_user_id=principal.user_id, action=action, entity=entity,
                      entity_id=str(entity_id), detail={"old": old, "new": new}))


def _own_code(db: Session, principal: Principal, model: type[Sku] | type[Location], item_id: int | None) -> str | None:
    if item_id is None:
        return None
    code = db.scalar(select(model.code).where(model.id == item_id, model.tenant_id == principal.tenant_id))
    if code is None:
        raise HTTPException(404, f"{'SKU' if model is Sku else 'Location'} not found")
    return code


def _policy_out(p: InventoryPolicy, sku_code: str | None, location_code: str | None) -> dict[str, Any]:
    return {"id": p.id, "sku_id": p.sku_id, "sku_code": sku_code, "location_id": p.location_id, "location_code": location_code,
            "review_interval_days": p.review_interval_days, "service_buffer_days": round(p.service_buffer_days, 2)}


def _policy_audit(p: InventoryPolicy) -> dict[str, Any]:
    return {"sku_id": p.sku_id, "location_id": p.location_id, "review_interval_days": p.review_interval_days,
            "service_buffer_days": str(round(p.service_buffer_days, 2))}


def _event_out(e: CalendarEvent, location_code: str | None) -> dict[str, Any]:
    return {"id": e.id, "date": e.date, "kind": e.kind, "name": e.name, "known_at": e.known_at,
            "location_id": e.location_id, "location_code": location_code}


def _event_audit(e: CalendarEvent) -> dict[str, Any]:
    return {"date": e.date.isoformat(), "kind": e.kind, "name": e.name, "known_at": e.known_at.isoformat(), "location_id": e.location_id}


@router.get("", response_model=SettingsOut)
def get_settings(principal: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> dict[str, Any]:
    require(principal, Permission.view)
    tenant = db.get_one(Tenant, principal.tenant_id)
    pack = get_pack(tenant.industry_pack)
    policies = [_policy_out(p, sku, location) for p, sku, location in db.execute(
        select(InventoryPolicy, Sku.code, Location.code)
        .outerjoin(Sku, Sku.id == InventoryPolicy.sku_id).outerjoin(Location, Location.id == InventoryPolicy.location_id)
        .where(InventoryPolicy.tenant_id == tenant.id).order_by(Sku.code.nulls_first(), Location.code.nulls_first()))]
    return {
        "tenant": {
            "second_factor_required": tenant.second_factor_required, "id": tenant.id, "slug": tenant.slug, "name": tenant.name, "currency": tenant.currency, "timezone": tenant.timezone,
            "industry_pack": {
                "key": pack.key, "label": pack.label, "demand_grain": pack.demand_grain, "perishable": pack.perishable,
                "default_horizon_days": pack.default_horizon_days, "review_interval_days": pack.review_interval_days,
                "service_buffer_days": pack.service_buffer_days, "allowed_units": [u.value for u in pack.allowed_units], "notes": pack.notes,
            },
        },
        "default_policy": next((p for p in policies if p["sku_id"] is None and p["location_id"] is None), None),
        "policy_overrides": [p for p in policies if p["sku_id"] is not None or p["location_id"] is not None],
        "supplier_items": [
            {"id": i.id, "supplier_code": supplier, "sku_code": sku, "lead_time_days": i.lead_time_days, "moq": i.moq,
             "pack_qty": i.pack_qty, "unit_cost": i.unit_cost, "currency": i.currency, "capacity_qty": i.capacity_qty}
            for i, supplier, sku in db.execute(
                select(SupplierItem, Supplier.code, Sku.code)
                .join(Supplier, Supplier.id == SupplierItem.supplier_id).join(Sku, Sku.id == SupplierItem.sku_id)
                .where(SupplierItem.tenant_id == tenant.id).order_by(Sku.code, SupplierItem.unit_cost))],
        "calendar_events": [_event_out(e, code) for e, code in db.execute(
            select(CalendarEvent, Location.code).outerjoin(Location, Location.id == CalendarEvent.location_id)
            .where(CalendarEvent.tenant_id == tenant.id).order_by(CalendarEvent.date, CalendarEvent.id))],
        "members": [{"user_id": user_id, "email": email, "role": role} for user_id, email, role in db.execute(
            select(User.id, User.email, Membership.role).join(Membership, Membership.user_id == User.id)
            .where(Membership.tenant_id == tenant.id).order_by(User.email))],
    }


@router.put("/policy", response_model=PolicyOut)
def save_policy(body: PolicyIn, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Set the policy for the workspace, a SKU, a location, or one SKU at one location."""
    require(principal, Permission.manage_settings)
    sku_code = _own_code(db, principal, Sku, body.sku_id)
    location_code = _own_code(db, principal, Location, body.location_id)
    db.scalar(select(Tenant.id).where(Tenant.id == principal.tenant_id).with_for_update())  # one policy change at a time
    policy = db.scalar(select(InventoryPolicy).where(
        InventoryPolicy.tenant_id == principal.tenant_id, InventoryPolicy.sku_id.is_not_distinct_from(body.sku_id),
        InventoryPolicy.location_id.is_not_distinct_from(body.location_id)))
    old = _policy_audit(policy) if policy else None
    if policy is None:
        policy = InventoryPolicy(tenant_id=principal.tenant_id, sku_id=body.sku_id, location_id=body.location_id)
        db.add(policy)
    policy.review_interval_days, policy.service_buffer_days = body.review_interval_days, body.service_buffer_days
    db.flush()
    _audit(db, principal, "policy.updated" if old else "policy.created", "inventory_policy", policy.id, old, _policy_audit(policy))
    db.commit()
    return _policy_out(policy, sku_code, location_code)


@router.delete("/policy/{policy_id}", status_code=204)
def delete_policy(policy_id: int, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> None:
    """Remove a policy, so the next more general one applies again."""
    require(principal, Permission.manage_settings)
    policy = db.scalar(select(InventoryPolicy).where(InventoryPolicy.id == policy_id, InventoryPolicy.tenant_id == principal.tenant_id)
                       .with_for_update())
    if policy is None:
        raise HTTPException(404, "Policy not found")
    _audit(db, principal, "policy.deleted", "inventory_policy", policy.id, _policy_audit(policy), None)
    db.delete(policy)
    db.commit()


@router.post("/calendar-events", response_model=CalendarEventOut, status_code=201)
def add_event(body: CalendarEventIn, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> dict[str, Any]:
    require(principal, Permission.manage_settings)
    location_code = _own_code(db, principal, Location, body.location_id)
    event = CalendarEvent(tenant_id=principal.tenant_id, **body.model_dump())
    db.add(event)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "This event is already in the calendar") from None
    _audit(db, principal, "calendar_event.created", "calendar_event", event.id, None, _event_audit(event))
    db.commit()
    return _event_out(event, location_code)


@router.delete("/calendar-events/{event_id}", status_code=204)
def delete_event(event_id: int, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> None:
    require(principal, Permission.manage_settings)
    event = db.scalar(select(CalendarEvent).where(CalendarEvent.id == event_id, CalendarEvent.tenant_id == principal.tenant_id)
                      .with_for_update())
    if event is None:
        raise HTTPException(404, "Calendar event not found")
    _audit(db, principal, "calendar_event.deleted", "calendar_event", event.id, _event_audit(event), None)
    db.delete(event)
    db.commit()
