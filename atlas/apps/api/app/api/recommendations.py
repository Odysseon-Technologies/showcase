"""Scenarios, purchase recommendations, overrides, approval and export. Nothing here contacts a supplier."""

from __future__ import annotations

import csv
import hashlib
import io
from collections import OrderedDict
from datetime import date, datetime, timedelta
from decimal import Decimal
from threading import Lock
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import Latest, get_db, get_principal
from app.domain.imports import neutralise_for_export
from app.models import (
    Approval, AuditEvent, ExportRecord, ForecastRun, Job, JobStatus, Location, RecommendationLine, RecommendationRun,
    RecommendationRunStatus, Scenario, Sku, Supplier, Tenant, User,
)
from app.security import Permission, Principal, can_approve, require
from app.services.planning_service import MAX_LINE_COST, PlanRefused, budget_curve, create_run, data_revision, line_projection

router = APIRouter(prefix="/api/v1", tags=["recommendations"])

# Comparing budgets takes seconds on a large plan. One at a time per workspace, so that nobody can use up all the slots.
MAX_CURVES = 4
_curve_lock = Lock()
_curves_running: set[int] = set()  # tenant ids
_curves: OrderedDict[tuple[int, datetime], dict[str, Any]] = OrderedDict()  # results; what they are made of never changes

EXPORT_COLUMNS = ("sku_code", "location_code", "supplier_code", "order_qty", "unit_cost", "cost", "currency", "reason")


class ScenarioParams(BaseModel):
    demand_uplift_pct: Annotated[float, Field(ge=-90, le=300)] = 0
    supplier_delay_days: Annotated[int, Field(ge=0, le=90)] = 0
    budget: Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2)] | None = None
    service_buffer_days: Annotated[float, Field(ge=0, le=60)] | None = None
    planning_date: date | None = None
    move_days: Annotated[int, Field(ge=0, le=30)] | None = None  # None: spare stock elsewhere is only pointed out


class ScenarioIn(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
    forecast_run_id: int
    params: ScenarioParams = ScenarioParams()


class ScenarioOut(BaseModel):
    id: int
    name: str
    forecast_run_id: int
    params: ScenarioParams
    created_at: datetime


class PlanResult(BaseModel):
    status: str
    cost: Decimal
    unmet_units: int
    objective: int


class AllocationOut(BaseModel):
    budget: Decimal
    needed_units: int
    chosen: PlanResult
    greedy: PlanResult


class RunOut(BaseModel):
    id: int
    status: str
    revision: int
    version: int  # rises with every change to a draft; an approval must name the one that was reviewed
    parent_run_id: int | None
    scenario_id: int | None
    scenario_name: str | None
    params: ScenarioParams
    forecast_run_id: int
    forecast_cutoff: date
    planning_date: date
    created_at: datetime
    created_by_user_id: int | None
    created_by: str | None
    scenario_created_by_user_id: int | None  # may not approve either
    currency: str
    total_cost: Decimal
    cost_before_budget: Decimal
    other_currency_lines: int  # not part of total_cost, because no exchange rate is assumed
    over_budget: bool
    order_lines: int
    withheld_lines: int
    shortage_lines: int
    total_lines: int
    allocation: AllocationOut | None
    is_current: bool  # false once data was imported after this plan was made


class MoveOut(BaseModel):
    location_code: str  # the other end
    units: int


class LineOut(BaseModel):
    id: int
    run_id: int
    sku_id: int
    sku_code: str
    sku_name: str
    unit: str
    location_id: int
    location_code: str
    supplier_code: str | None
    status: str
    suggested_qty: int
    order_qty: int
    unit_cost: Decimal | None
    cost: Decimal | None
    currency: str | None
    position: int | None
    target_stock: Decimal | None
    need_units: int
    qty_before_budget: int
    pack_qty: int | None
    moq: int | None
    lead_time_days: int | None
    days_of_cover: Decimal | None
    expected_shortage_date: date | None
    confidence: str
    flags: list[str]
    reasons: list[str]
    override_reason: str | None
    moves_in: list[MoveOut]
    moves_out: list[MoveOut]


class CurvePoint(BaseModel):
    budget: Decimal
    cost: Decimal
    covered_units: int
    covered_urgent_units: int
    exact: bool  # false: the plan was too large for a full search, so a better split may exist


class BudgetCurveOut(BaseModel):
    currency: str
    needed_units: int
    urgent_units: int  # units of the lines with a projected shortage; they count double when money is short
    full_cost: Decimal
    points: list[CurvePoint]


class OverrideIn(BaseModel):
    order_qty: Annotated[int, Field(ge=0, le=10_000_000)]
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=500)]


class ApproveIn(BaseModel):
    version: int


class OverrideOut(BaseModel):
    run: RunOut
    line: LineOut


class HistoryEvent(BaseModel):
    at: datetime
    action: str
    actor: str | None
    actor_id: int | None
    detail: dict[str, Any]


class ProjectionDay(BaseModel):
    date: date
    demand: Decimal
    inbound: int
    stock_without_order: int
    stock_with_order: int


class LineProjectionOut(BaseModel):
    run_id: int
    line_id: int
    planning_date: date
    forecast_end: date
    protection_end: date  # the last day the plan looks at
    start_available: int
    order_qty: int
    lead_time_days: int
    order_arrival_date: date
    first_shortage_date: date | None
    days: list[ProjectionDay]


def _own_run(db: Session, principal: Principal, run_id: int, *, lock: bool = False) -> RecommendationRun:
    query = select(RecommendationRun).where(RecommendationRun.id == run_id, RecommendationRun.tenant_id == principal.tenant_id)
    run = db.scalar(query.with_for_update().execution_options(populate_existing=True) if lock else query)
    if run is None:
        raise HTTPException(404, "Recommendation run not found")
    return run


def _audit(db: Session, principal: Principal, action: str, run_id: int, **detail: Any) -> None:
    db.add(AuditEvent(tenant_id=principal.tenant_id, actor_user_id=principal.user_id, action=action,
                      entity="recommendation_run", entity_id=str(run_id), detail=detail))


def _runs_out(db: Session, tenant_id: int, runs: list[RecommendationRun]) -> list[dict[str, Any]]:
    if not runs:
        return []
    ids = [r.id for r in runs]
    line = RecommendationLine
    home = db.scalar(select(Tenant.currency).where(Tenant.id == tenant_id))
    totals = {t.run_id: t for t in db.execute(
        select(line.run_id, func.count().label("lines"), func.coalesce(func.sum(line.cost).filter(line.currency == home), 0).label("cost"),
               func.count().filter(line.order_qty > 0, line.currency != home).label("foreign"),
               func.count().filter(line.order_qty > 0).label("orders"),
               func.count().filter(line.status == "withheld").label("withheld"),
               func.count().filter(line.expected_shortage_date.is_not(None)).label("shortages"))
        .where(line.run_id.in_(ids)).group_by(line.run_id))}
    cutoffs: dict[int, date] = dict(db.execute(select(ForecastRun.id, ForecastRun.cutoff).where(ForecastRun.id.in_({r.forecast_run_id for r in runs}))).all())
    scenarios = {s.id: s for s in db.execute(
        select(Scenario.id, Scenario.name, Scenario.created_by_user_id).where(Scenario.id.in_({r.scenario_id for r in runs if r.scenario_id})))}
    users: dict[int, str] = dict(db.execute(select(User.id, User.email).where(User.id.in_({r.created_by_user_id for r in runs if r.created_by_user_id}))).all())
    newest = data_revision(db, tenant_id)
    result = []
    for run in runs:
        t, info, scenario = totals.get(run.id), run.scenario, scenarios.get(run.scenario_id or 0)
        cost = t.cost if t else Decimal(0)
        budget = info["params"]["budget"]
        result.append({
            "id": run.id, "status": run.status.value, "revision": run.revision, "version": run.version, "parent_run_id": run.parent_run_id,
            "scenario_id": run.scenario_id, "scenario_name": scenario.name if scenario else None, "params": info["params"],
            "forecast_run_id": run.forecast_run_id, "forecast_cutoff": cutoffs[run.forecast_run_id], "planning_date": run.planning_date,
            "created_at": run.created_at, "created_by_user_id": run.created_by_user_id, "created_by": users.get(run.created_by_user_id or 0),
            "scenario_created_by_user_id": scenario.created_by_user_id if scenario else None,
            "currency": info["currency"], "total_cost": cost, "cost_before_budget": info["cost_before_budget"],
            "other_currency_lines": t.foreign if t else 0,
            "over_budget": budget is not None and cost > Decimal(budget),
            "order_lines": t.orders if t else 0, "withheld_lines": t.withheld if t else 0,
            "shortage_lines": t.shortages if t else 0, "total_lines": t.lines if t else 0,
            "allocation": info["allocation"], "is_current": info.get("data_revision") == newest,
        })
    return result


def _lines_out(db: Session, *conditions: Any) -> list[dict[str, Any]]:
    line = RecommendationLine
    rows = db.execute(
        select(line, Sku, Location.id, Location.code, Supplier.code)
        .join(Sku, Sku.id == line.sku_id).join(Location, Location.id == line.location_id)
        .outerjoin(Supplier, Supplier.id == line.supplier_id)
        .where(*conditions)
        .order_by(line.expected_shortage_date.asc().nulls_last(), (line.order_qty > 0).desc(), Sku.code, Location.code)
    )
    return [{
        "id": x.id, "run_id": x.run_id, "sku_id": sku.id, "sku_code": sku.code, "sku_name": sku.name, "unit": sku.unit,
        "location_id": location_id, "location_code": location_code, "supplier_code": supplier_code, "status": x.status,
        "suggested_qty": x.suggested_qty, "order_qty": x.order_qty, "unit_cost": x.unit_cost, "cost": x.cost, "currency": x.currency,
        "position": x.position, "target_stock": x.target_stock, "need_units": x.reasons["need_units"],
        "qty_before_budget": x.reasons["qty_before_budget"], "pack_qty": x.reasons.get("pack_qty"), "moq": x.reasons.get("moq"),
        "lead_time_days": x.reasons.get("lead_time_days"), "days_of_cover": x.days_of_cover,
        "expected_shortage_date": x.expected_shortage_date, "confidence": x.confidence, "flags": x.flags,
        "reasons": x.reasons["text"], "override_reason": x.override_reason,
        "moves_in": x.reasons.get("moves_in", []), "moves_out": x.reasons.get("moves_out", []),
    } for x, sku, location_id, location_code, supplier_code in rows]


# Scenarios

def _scenario_out(s: Scenario) -> dict[str, Any]:
    return {"id": s.id, "name": s.name, "forecast_run_id": s.forecast_run_id, "params": s.params, "created_at": s.created_at}


@router.post("/scenarios", response_model=ScenarioOut, status_code=201)
def create_scenario(body: ScenarioIn, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> dict[str, Any]:
    require(principal, Permission.edit_plan)
    row = db.execute(select(ForecastRun, Job.status).outerjoin(Job, Job.id == ForecastRun.job_id)
                     .where(ForecastRun.id == body.forecast_run_id, ForecastRun.tenant_id == principal.tenant_id)).one_or_none()
    if row is None:
        raise HTTPException(404, "Forecast run not found")
    if row.status is not JobStatus.succeeded:
        raise HTTPException(409, "This forecast run has not finished successfully")
    scenario = Scenario(tenant_id=principal.tenant_id, name=body.name, params=body.params.model_dump(mode="json"),
                        forecast_run_id=body.forecast_run_id, created_by_user_id=principal.user_id)
    db.add(scenario)
    db.commit()
    return _scenario_out(scenario)


@router.get("/scenarios", response_model=list[ScenarioOut])
def list_scenarios(principal: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    require(principal, Permission.view)
    return [_scenario_out(s) for s in db.scalars(
        select(Scenario).where(Scenario.tenant_id == principal.tenant_id).order_by(Scenario.id.desc()).limit(50))]


@router.post("/scenarios/{scenario_id}/recommendation-runs", response_model=RunOut, status_code=201)
def run_scenario(scenario_id: int, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> dict[str, Any]:
    require(principal, Permission.edit_plan)
    scenario = db.scalar(select(Scenario).where(Scenario.id == scenario_id, Scenario.tenant_id == principal.tenant_id))
    if scenario is None:
        raise HTTPException(404, "Scenario not found")
    tenant = db.get(Tenant, principal.tenant_id)
    assert tenant is not None
    try:
        run = create_run(db, tenant, scenario, principal.user_id)
    except PlanRefused as refusal:
        db.rollback()
        raise HTTPException(422, str(refusal)) from None
    _audit(db, principal, "plan.created", run.id, scenario_id=scenario.id, params=scenario.params)
    db.commit()
    return _runs_out(db, principal.tenant_id, [run])[0]


# Plans

@router.get("/recommendation-runs", response_model=list[RunOut])
def list_runs(limit: Latest = 20, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    require(principal, Permission.view)
    runs = db.scalars(select(RecommendationRun).where(RecommendationRun.tenant_id == principal.tenant_id)
                      .order_by(RecommendationRun.id.desc()).limit(limit)).all()
    return _runs_out(db, principal.tenant_id, list(runs))


@router.get("/recommendation-runs/{run_id}", response_model=RunOut)
def get_run(run_id: int, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> dict[str, Any]:
    require(principal, Permission.view)
    return _runs_out(db, principal.tenant_id, [_own_run(db, principal, run_id)])[0]


@router.get("/recommendation-runs/{run_id}/lines", response_model=list[LineOut])
def list_lines(run_id: int, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    """All lines, earliest projected shortage first."""
    require(principal, Permission.view)
    return _lines_out(db, RecommendationLine.run_id == _own_run(db, principal, run_id).id)


@router.get("/recommendation-runs/{run_id}/lines/{line_id}/projection", response_model=LineProjectionOut)
def get_line_projection(
    run_id: int, line_id: int, principal: Principal = Depends(get_principal), db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Daily projected stock for one line, with and without its order."""
    require(principal, Permission.view)
    run = _own_run(db, principal, run_id)
    line = db.scalar(select(RecommendationLine).where(RecommendationLine.id == line_id, RecommendationLine.run_id == run.id))
    if line is None:
        raise HTTPException(404, "Recommendation line not found")
    try:
        return line_projection(db, principal.tenant_id, run, line)
    except PlanRefused as refusal:
        raise HTTPException(409, str(refusal)) from None


@router.get("/recommendation-runs/{run_id}/budget-curve", response_model=BudgetCurveOut)
def get_budget_curve(run_id: int, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> dict[str, Any]:
    """What the plan would cover with less money. Nothing is stored or changed."""
    require(principal, Permission.view)
    run = _own_run(db, principal, run_id)
    rows = db.scalars(select(RecommendationLine).where(RecommendationLine.run_id == run.id).order_by(RecommendationLine.id)).all()
    currency = run.scenario["currency"]
    key = (run.id, run.created_at)
    with _curve_lock:
        if key in _curves:
            _curves.move_to_end(key)
            return _curves[key]
        if principal.tenant_id in _curves_running or len(_curves_running) >= MAX_CURVES:
            raise HTTPException(503, "Another comparison is still running. Try again in a few seconds.", headers={"Retry-After": "5"})
        _curves_running.add(principal.tenant_id)
    try:
        curve = {"currency": currency, **budget_curve(x for x in rows if x.currency == currency)}
    finally:
        with _curve_lock:
            _curves_running.discard(principal.tenant_id)
    with _curve_lock:
        _curves[key] = curve
        if len(_curves) > 200:
            _curves.popitem(last=False)
    return curve


@router.get("/recommendation-runs/{run_id}/history", response_model=list[HistoryEvent])
def get_history(run_id: int, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    require(principal, Permission.view)
    run = _own_run(db, principal, run_id)
    rows = db.execute(
        select(AuditEvent, User.email).outerjoin(User, User.id == AuditEvent.actor_user_id)
        .where(AuditEvent.tenant_id == principal.tenant_id, AuditEvent.entity == "recommendation_run", AuditEvent.entity_id == str(run.id))
        .order_by(AuditEvent.id))
    return [{"at": e.created_at, "action": e.action, "actor": email, "actor_id": e.actor_user_id, "detail": e.detail} for e, email in rows]


def _revise(db: Session, principal: Principal, run: RecommendationRun) -> RecommendationRun:
    """A new draft with the same lines. The approved revision is left untouched."""
    open_draft = db.scalar(select(RecommendationRun).where(
        RecommendationRun.parent_run_id == run.id, RecommendationRun.status == RecommendationRunStatus.draft))
    if open_draft is not None:
        raise HTTPException(409, f"Revision {open_draft.revision} is already open as plan {open_draft.id}. Change that one.")
    draft = RecommendationRun(
        tenant_id=run.tenant_id, forecast_run_id=run.forecast_run_id, scenario=run.scenario, revision=run.revision + 1,
        planning_date=run.planning_date, scenario_id=run.scenario_id, parent_run_id=run.id, created_by_user_id=principal.user_id)
    db.add(draft)
    db.flush()
    skipped = {"id", "run_id", "created_at", "updated_at"}
    columns = [c.key for c in RecommendationLine.__table__.columns if c.key not in skipped]
    for line in db.scalars(select(RecommendationLine).where(RecommendationLine.run_id == run.id)):
        db.add(RecommendationLine(run_id=draft.id, **{c: getattr(line, c) for c in columns}))
    db.flush()
    _audit(db, principal, "plan.revised", draft.id, from_run_id=run.id, revision=draft.revision)
    return draft


@router.post("/recommendation-lines/{line_id}/override", response_model=OverrideOut)
def override_line(line_id: int, body: OverrideIn, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Change one quantity with a reason. On an approved plan this opens the next revision as a new draft."""
    require(principal, Permission.override_line)
    run_id = db.scalar(select(RecommendationLine.run_id).join(RecommendationRun, RecommendationRun.id == RecommendationLine.run_id)
                       .where(RecommendationLine.id == line_id, RecommendationRun.tenant_id == principal.tenant_id))
    if run_id is None:
        raise HTTPException(404, "Recommendation line not found")
    run = _own_run(db, principal, run_id, lock=True)  # approval takes the same lock, so neither can miss the other
    if run.status is RecommendationRunStatus.superseded:
        raise HTTPException(409, "A newer revision has replaced this plan")
    line = db.get_one(RecommendationLine, line_id, populate_existing=True)
    unit_cost = line.unit_cost
    if unit_cost is None:
        raise HTTPException(409, "This line has no supplier terms, so no quantity can be ordered")
    pack, moq, capacity = (line.reasons[k] for k in ("pack_qty", "moq", "capacity_qty"))
    qty = body.order_qty
    if qty % pack:
        raise HTTPException(422, f"The quantity must be a multiple of the pack size, {pack}")
    if 0 < qty < moq:
        raise HTTPException(422, f"The supplier's minimum order is {moq}")
    if capacity is not None and qty > capacity:
        raise HTTPException(422, f"The supplier can deliver at most {capacity} per order")

    if unit_cost * qty > MAX_LINE_COST:
        raise HTTPException(422, "This quantity costs more than ATLAS can store for one line")

    if run.status is RecommendationRunStatus.approved:
        run = _revise(db, principal, run)
        line = db.scalars(select(RecommendationLine).where(
            RecommendationLine.run_id == run.id, RecommendationLine.sku_id == line.sku_id, RecommendationLine.location_id == line.location_id)).one()
    before = line.order_qty
    run.version += 1
    line.order_qty = qty
    line.cost = unit_cost * qty
    line.status = "order" if qty else "no_order"
    line.override_reason = body.reason
    line.flags = [*(f for f in line.flags if f != "overridden"), "overridden"]
    _audit(db, principal, "line.overridden", run.id, line_id=line.id, sku_id=line.sku_id, location_id=line.location_id,
           sku_code=db.get_one(Sku, line.sku_id).code, location_code=db.get_one(Location, line.location_id).code,
           suggested_qty=line.suggested_qty, from_qty=before, to_qty=qty, reason=body.reason)
    db.commit()
    return {"run": _runs_out(db, principal.tenant_id, [run])[0], "line": _lines_out(db, RecommendationLine.id == line.id)[0]}


@router.post("/recommendation-runs/{run_id}/approve", response_model=RunOut)
def approve_run(run_id: int, body: ApproveIn, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> dict[str, Any]:
    require(principal, Permission.approve_plan)
    run = _own_run(db, principal, run_id, lock=True)
    if run.status is not RecommendationRunStatus.draft:
        raise HTTPException(409, f"This plan is already {run.status.value}")
    changed_it = db.scalar(select(AuditEvent.id).where(
        AuditEvent.tenant_id == principal.tenant_id, AuditEvent.entity == "recommendation_run", AuditEvent.entity_id == str(run.id),
        AuditEvent.action == "line.overridden", AuditEvent.actor_user_id == principal.user_id).limit(1))
    # The settings of a scenario decide the quantities, so its author counts as an author of the plan.
    scenario_author = db.scalar(select(Scenario.created_by_user_id).where(Scenario.id == run.scenario_id)) if run.scenario_id else None
    authors = [u for u in (run.created_by_user_id, scenario_author) if u is not None]
    if changed_it or not all(can_approve(principal, author) for author in authors):
        raise HTTPException(403, "Someone who did not create or change this plan must approve it")
    if body.version != run.version:
        raise HTTPException(409, "This plan was changed after you opened it. Review it again.")
    if run.scenario.get("data_revision") != data_revision(db, principal.tenant_id):
        raise HTTPException(409, "New data was imported after this plan was made. Create a new plan from current data.")
    run.status = RecommendationRunStatus.approved
    if run.parent_run_id is not None:
        parent = _own_run(db, principal, run.parent_run_id, lock=True)
        parent.status = RecommendationRunStatus.superseded
        _audit(db, principal, "plan.superseded", parent.id, by_run_id=run.id)
    db.add(Approval(run_id=run.id, user_id=principal.user_id, revision=run.revision))
    _audit(db, principal, "plan.approved", run.id, revision=run.revision, version=run.version)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "This plan is already approved") from None
    return _runs_out(db, principal.tenant_id, [run])[0]


@router.get("/recommendation-runs/{run_id}/export.csv", response_class=Response, responses={200: {"content": {"text/csv": {}}}})
def export_run(run_id: int, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> Response:
    """The order lines of an approved plan. A draft for people to act on, not a purchase order."""
    require(principal, Permission.export_plan)
    run = _own_run(db, principal, run_id)
    if run.status is not RecommendationRunStatus.approved:
        raise HTTPException(409, "Only an approved plan can be exported")
    lines = _lines_out(db, RecommendationLine.run_id == run.id, RecommendationLine.order_qty > 0)
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(EXPORT_COLUMNS)
    for x in lines:
        reason = f"Override: {x['override_reason']}" if x["override_reason"] else " ".join(x["reasons"])
        writer.writerow([
            neutralise_for_export(x["sku_code"]), neutralise_for_export(x["location_code"]), neutralise_for_export(x["supplier_code"] or ""),
            x["order_qty"], x["unit_cost"], x["cost"], x["currency"], neutralise_for_export(reason)])
    content = out.getvalue().encode("utf-8")
    checksum = hashlib.sha256(content).hexdigest()
    db.add(ExportRecord(tenant_id=principal.tenant_id, run_id=run.id, revision=run.revision, checksum=checksum,
                        row_count=len(lines), user_id=principal.user_id))
    _audit(db, principal, "plan.exported", run.id, revision=run.revision, rows=len(lines), sha256=checksum)
    db.commit()
    name = f"draft-purchase-recommendation-{run.id}-rev{run.revision}.csv"
    return Response(content, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/recommendation-runs/{run_id}/moves.csv", response_class=Response, responses={200: {"content": {"text/csv": {}}}})
def export_moves(run_id: int, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> Response:
    """The stock moves of an approved plan, one row for each. Nothing is moved by ATLAS."""
    require(principal, Permission.export_plan)
    run = _own_run(db, principal, run_id)
    if run.status is not RecommendationRunStatus.approved:
        raise HTTPException(409, "Only an approved plan can be exported")
    if (days := run.scenario["params"].get("move_days")) is None or run.planning_date is None:
        raise HTTPException(409, "This plan was made without stock moves")
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(("sku_code", "from_location", "to_location", "units", "arrive_by"))
    arrival = str(run.planning_date + timedelta(days=days))
    rows = [(x["sku_code"], move["location_code"], x["location_code"], move["units"])
            for x in _lines_out(db, RecommendationLine.run_id == run.id) for move in x["moves_in"]]
    for sku, source, target, units in rows:
        writer.writerow([neutralise_for_export(sku), neutralise_for_export(source), neutralise_for_export(target), units, arrival])
    content = out.getvalue().encode("utf-8")
    _audit(db, principal, "plan.moves_exported", run.id, revision=run.revision, rows=len(rows), sha256=hashlib.sha256(content).hexdigest())
    db.commit()
    name = f"stock-moves-{run.id}-rev{run.revision}.csv"
    return Response(content, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{name}"'})
