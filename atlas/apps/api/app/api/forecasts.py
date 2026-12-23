"""Start forecast runs and read their results."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel
from sqlalchemy import func, select, tuple_, update
from sqlalchemy.orm import Session

from app import __version__
from app.api.deps import Latest, get_db, get_principal
from app.db import refuse_superuser
from app.domain.selection import CANDIDATES
from app.models import (
    AuditEvent, BacktestFold, DatasetVersion, DemandObservation, ForecastPoint, ForecastRun, Job, JobStatus, Location,
    ModelMetric, ModelSelection, Sku, Tenant,
)
from app.security import Permission, Principal, require
from app.services.forecasting_service import BASELINE, SELECTED, run_forecast
from app.services.ingest import current_dataset_version, holds_newest_sales, sales_imports
from app.worker import Worker

MAX_ACTIVE = 3  # per workspace; the queue is shared by all of them
worker = Worker({"forecast": run_forecast})


@asynccontextmanager
async def _lifespan(_: Any) -> AsyncIterator[None]:
    refuse_superuser()
    worker.start()
    yield
    worker.stop()


router = APIRouter(prefix="/api/v1/forecast-runs", tags=["forecasts"], lifespan=_lifespan)

INTERVAL_NOTE = (
    "P10 to P90 comes from this series' own past errors and aims to contain 80% of days. In our tests on synthetic data it contained about "
    "80% to 82% for steady items. For items that sell on few days it starts at zero and contains more."
)
EVALUATION_NOTE = (
    "Errors are measured on held-out weeks, never on the weeks a model was fitted to. The same weeks were used to choose "
    "the model, so the selected figure is somewhat optimistic."
)


class RunRequest(BaseModel):
    cutoff: date | None = None
    horizon: Literal[14, 28] = 28
    model: str | None = None


class RunOut(BaseModel):
    id: int
    job_id: UUID | None
    status: JobStatus
    progress: float
    error: str | None
    cutoff: date
    horizon: int
    model: str | None
    code_version: str
    dataset_checksum: str
    dataset_as_of: date
    is_current: bool  # false once sales were imported after this run was started
    created_at: datetime
    created_by_user_id: int | None


class HistoryPoint(BaseModel):
    date: date
    quantity: Decimal
    stockout: bool
    promotion: bool


class PointOut(BaseModel):
    date: date
    point: Decimal
    p10: Decimal | None
    p90: Decimal | None


class SeriesOut(BaseModel):
    sku_code: str
    sku_name: str
    unit: str
    location_code: str
    model: str | None
    status: str
    demand_class: str | None
    reason: str
    history: list[HistoryPoint]
    forecast: list[PointOut]
    interval_note: str


class TotalOut(BaseModel):
    name: str | None  # None: products without a category
    unit: str  # quantities in different units are never added up
    items: int  # SKU and location pairs with a forecast
    forecast: Decimal  # the coming days of the run
    sold: Decimal  # recorded sales of as many days before
    stockout_days: int  # among those days; sales then understate demand


class TotalsOut(BaseModel):
    horizon: int
    by_location: list[TotalOut]
    by_category: list[TotalOut]


class AggregateOut(BaseModel):
    model: str
    metric: str
    value: Decimal | None
    numerator: Decimal | None
    denominator: Decimal | None


class FoldOut(BaseModel):
    model: str
    cutoff: date
    mae: Decimal
    wape: Decimal | None
    bias: Decimal | None


class SeriesEvaluation(BaseModel):
    sku_id: int
    sku_code: str
    location_id: int
    location_code: str
    model: str | None
    status: str
    demand_class: str | None
    reason: str
    mae: Decimal | None
    baseline_mae: Decimal | None
    period_error: Decimal | None
    baseline_period_error: Decimal | None
    folds: list[FoldOut]


class ClassEvaluation(BaseModel):
    """Series of one demand class, compared on the same test periods."""

    demand_class: str
    series: int
    period_error: Decimal | None
    baseline_period_error: Decimal | None
    wape: Decimal | None
    baseline_wape: Decimal | None


class EvaluationOut(BaseModel):
    run: RunOut
    selected_label: str
    baseline_label: str
    note: str
    aggregates: list[AggregateOut]
    series_total: int
    series_compared: int
    baseline_chosen: int
    insufficient_history: int
    classes: list[ClassEvaluation]
    series: list[SeriesEvaluation]


def _run_rows(tenant_id: int) -> Any:
    return (
        select(ForecastRun, Job, DatasetVersion, sales_imports(tenant_id).label("sales_imports"))
        .outerjoin(Job, Job.id == ForecastRun.job_id)
        .join(DatasetVersion, DatasetVersion.id == ForecastRun.dataset_version_id)
        .where(ForecastRun.tenant_id == tenant_id)
    )


def _out(run: ForecastRun, job: Job | None, version: DatasetVersion, imported: int) -> dict[str, Any]:
    return {
        "id": run.id, "job_id": run.job_id, "status": job.status if job else JobStatus.failed,
        "progress": job.progress if job else 0.0, "error": job.error if job else "The job record is missing",
        "cutoff": run.cutoff, "horizon": run.horizon, "model": run.config.get("model"), "code_version": run.code_version,
        "dataset_checksum": version.checksum, "dataset_as_of": version.as_of, "created_at": run.created_at,
        "is_current": holds_newest_sales(version, imported),
        "created_by_user_id": run.created_by_user_id,
    }


def _own_run(db: Session, principal: Principal, run_id: int, *, finished: bool = False) -> Any:
    row = db.execute(_run_rows(principal.tenant_id).where(ForecastRun.id == run_id)).one_or_none()
    if row is None:
        raise HTTPException(404, "Forecast run not found")
    if finished and (row.Job is None or row.Job.status is not JobStatus.succeeded):
        raise HTTPException(409, "This forecast run has not finished successfully")
    return row


@router.post("", response_model=RunOut, status_code=202)
def start_run(
    body: RunRequest, response: Response, principal: Principal = Depends(get_principal), db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Queue a run. The same request on the same data and code returns the run that already exists (HTTP 200)."""
    require(principal, Permission.run_forecast)
    if body.model is not None and body.model not in CANDIDATES:
        raise HTTPException(422, f"Unknown model. Use one of: {', '.join(CANDIDATES)}")
    db.scalar(select(Tenant.id).where(Tenant.id == principal.tenant_id).with_for_update())  # equal requests must wait and share one run
    version = current_dataset_version(db, principal.tenant_id)
    if version is None:
        raise HTTPException(409, "Import sales history before forecasting")
    cutoff = body.cutoff or version.as_of
    if cutoff > version.as_of:
        raise HTTPException(422, f"The cutoff cannot be after the last sales date, {version.as_of}")

    config = {"model": body.model}
    alive = (JobStatus.queued, JobStatus.running, JobStatus.succeeded)
    same = _run_rows(principal.tenant_id).where(
        ForecastRun.dataset_version_id == version.id, ForecastRun.cutoff == cutoff, ForecastRun.horizon == body.horizon,
        ForecastRun.code_version == __version__, Job.status.in_(alive), Job.cancel_requested.is_(False),
    )
    for row in db.execute(same.order_by(ForecastRun.id.desc())):
        if row.ForecastRun.config == config:
            response.status_code = 200
            db.commit()
            return _out(*row)

    active = db.scalar(select(func.count()).select_from(Job).where(
        Job.tenant_id == principal.tenant_id, Job.status.in_((JobStatus.queued, JobStatus.running)))) or 0  # also cancelled ones, until they stop
    if active >= MAX_ACTIVE:
        raise HTTPException(429, "This workspace already has forecasts waiting. Try again when they have finished.")
    job = Job(tenant_id=principal.tenant_id, kind="forecast", created_by_user_id=principal.user_id)
    db.add(job)
    db.flush()
    run = ForecastRun(
        tenant_id=principal.tenant_id, dataset_version_id=version.id, cutoff=cutoff, horizon=body.horizon, config=config,
        seed=0, code_version=__version__, status="recorded", job_id=job.id, created_by_user_id=principal.user_id,
    )
    db.add(run)
    db.flush()
    db.add(AuditEvent(
        tenant_id=principal.tenant_id, actor_user_id=principal.user_id, action="forecast.started", entity="forecast_run",
        entity_id=str(run.id), detail={"cutoff": cutoff.isoformat(), "horizon": body.horizon, **config},
    ))
    db.commit()
    if not worker.submit(job.id):
        job.status, job.error = JobStatus.failed, "The queue was full"
        db.commit()
        raise HTTPException(503, "Too many runs are waiting. Try again in a minute.")
    return _out(*_own_run(db, principal, run.id))


@router.get("", response_model=list[RunOut])
def list_runs(limit: Latest = 20, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    require(principal, Permission.view)
    return [_out(*row) for row in db.execute(_run_rows(principal.tenant_id).order_by(ForecastRun.id.desc()).limit(limit))]


@router.get("/{run_id}", response_model=RunOut)
def get_run(run_id: int, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> dict[str, Any]:
    require(principal, Permission.view)
    return _out(*_own_run(db, principal, run_id))


@router.post("/{run_id}/cancel", response_model=RunOut)
def cancel_run(run_id: int, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Ask a queued or running job to stop. A finished run is left as it is."""
    require(principal, Permission.run_forecast)
    row = _own_run(db, principal, run_id)
    if row.Job is not None:  # one statement, because the worker may finish the job at this moment
        db.execute(update(Job).where(Job.id == row.Job.id, Job.status.in_((JobStatus.queued, JobStatus.running))).values(cancel_requested=True))
        db.commit()
        db.refresh(row.Job)
    return _out(*row)


@router.get("/{run_id}/series", response_model=SeriesOut)
def get_series(
    run_id: int, sku_id: int, location_id: int, history_days: Annotated[int, Query(ge=7, le=730)] = 120,
    principal: Principal = Depends(get_principal), db: Session = Depends(get_db),
) -> dict[str, Any]:
    require(principal, Permission.view)
    run = _own_run(db, principal, run_id, finished=True).ForecastRun
    row = db.execute(
        select(ModelSelection, Sku, Location)
        .join(Sku, Sku.id == ModelSelection.sku_id).join(Location, Location.id == ModelSelection.location_id)
        .where(ModelSelection.run_id == run.id, ModelSelection.sku_id == sku_id, ModelSelection.location_id == location_id)
    ).one_or_none()
    if row is None:
        raise HTTPException(404, "This run has no such SKU and location")
    history = db.scalars(
        select(DemandObservation).where(
            DemandObservation.tenant_id == principal.tenant_id, DemandObservation.sku_id == sku_id,
            DemandObservation.location_id == location_id, DemandObservation.date <= run.cutoff,
            DemandObservation.date > run.cutoff - timedelta(days=history_days),
        ).order_by(DemandObservation.date)
    )
    points = db.scalars(
        select(ForecastPoint)
        .where(ForecastPoint.run_id == run.id, ForecastPoint.sku_id == sku_id, ForecastPoint.location_id == location_id)
        .order_by(ForecastPoint.date)
    )
    selection, sku, location = row
    return {
        "sku_code": sku.code, "sku_name": sku.name, "unit": sku.unit, "location_code": location.code,
        "model": selection.model, "status": selection.status, "demand_class": selection.demand_class, "reason": selection.reason,
        "history": [{"date": o.date, "quantity": o.quantity, "stockout": o.stockout_flag, "promotion": o.promotion} for o in history],
        "forecast": [{"date": p.date, "point": p.p50, "p10": p.p10, "p90": p.p90} for p in points],
        "interval_note": INTERVAL_NOTE,
    }


@router.get("/{run_id}/totals", response_model=TotalsOut)
def get_totals(run_id: int, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> dict[str, Any]:
    """The forecast added up by location and by category, next to the sales of as many days before."""
    require(principal, Permission.view)
    run = _own_run(db, principal, run_id, finished=True).ForecastRun
    p, d = ForecastPoint, DemandObservation

    def grouped(name: Any) -> list[dict[str, Any]]:
        def rows(query: Any, table: Any) -> Any:
            return db.execute(query.join(Sku, Sku.id == table.sku_id).join(Location, Location.id == table.location_id).group_by(name, Sku.unit)).all()

        pairs = select(p.sku_id, p.location_id).where(p.run_id == run.id).distinct().subquery()
        sold = {(r[0], r.unit): r for r in rows(
            select(name, Sku.unit, func.sum(d.quantity).label("sold"), func.count().filter(d.stockout_flag).label("stockouts"))
            .join(pairs, (pairs.c.sku_id == d.sku_id) & (pairs.c.location_id == d.location_id))
            .where(d.tenant_id == principal.tenant_id, d.date <= run.cutoff, d.date > run.cutoff - timedelta(days=run.horizon)), d)}
        coming = rows(select(name, Sku.unit, func.sum(p.p50).label("total"), func.count(func.distinct(tuple_(p.sku_id, p.location_id))).label("items"))
                      .where(p.run_id == run.id), p)
        return [{"name": r[0], "unit": r.unit, "items": r.items, "forecast": r.total,
                 "sold": past.sold if (past := sold.get((r[0], r.unit))) else 0, "stockout_days": past.stockouts if past else 0}
                for r in sorted(coming, key=lambda r: (r.unit, -r.total))]

    return {"horizon": run.horizon, "by_location": grouped(Location.code), "by_category": grouped(func.nullif(Sku.category, ""))}


@router.get("/{run_id}/evaluation", response_model=EvaluationOut)
def get_evaluation(run_id: int, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> dict[str, Any]:
    require(principal, Permission.view)
    row = _own_run(db, principal, run_id, finished=True)
    folds: dict[tuple[int, int], list[BacktestFold]] = {}
    for fold in db.scalars(select(BacktestFold).where(BacktestFold.run_id == run_id).order_by(BacktestFold.cutoff, BacktestFold.model)):
        folds.setdefault((fold.sku_id, fold.location_id), []).append(fold)

    def mean_mae(items: list[BacktestFold], model: str | None) -> Decimal | None:
        own = [(f.mae, 1 if f.days is None else f.days) for f in items if f.model == model]  # runs before 0.3.0 have no days
        days = sum(n for _, n in own)
        return round(sum((mae * n for mae, n in own), Decimal(0)) / days, 4) if days else None

    def pooled(items: list[BacktestFold], model: str | None) -> tuple[Decimal, Decimal, Decimal] | None:
        """Error in the totals of the test periods, error of the single days, and sales. None for a run before 0.3.0."""
        own = [f for f in items if f.model == model]
        if not own or any(f.days is None or f.actual is None for f in own):
            return None
        daily = [f.mae * (f.days or 0) for f in own]
        totals = [day if f.bias is None else abs(f.bias * (f.actual or 0)) for f, day in zip(own, daily)]  # no sales, no bias
        return sum(totals, Decimal(0)), sum(daily, Decimal(0)), sum((f.actual or Decimal(0) for f in own), Decimal(0))

    def ratio(part: Decimal, whole: Decimal) -> Decimal | None:
        return round(part / whole, 4) if whole else None

    series = []
    classes: dict[str, list[Decimal]] = {}
    for selection, sku_code, location_code in db.execute(
        select(ModelSelection, Sku.code, Location.code)
        .join(Sku, Sku.id == ModelSelection.sku_id).join(Location, Location.id == ModelSelection.location_id)
        .where(ModelSelection.run_id == run_id).order_by(Sku.code, Location.code)
    ):
        own = folds.get((selection.sku_id, selection.location_id), [])
        chosen, baseline = pooled(own, selection.model), pooled(own, BASELINE)
        if chosen and baseline and selection.demand_class:
            so_far = classes.get(selection.demand_class, [Decimal(0)] * 7)
            classes[selection.demand_class] = [x + y for x, y in zip(so_far, (Decimal(1), *chosen, *baseline))]
        series.append({
            "sku_id": selection.sku_id, "sku_code": sku_code, "location_id": selection.location_id, "location_code": location_code,
            "model": selection.model, "status": selection.status, "demand_class": selection.demand_class,
            "reason": selection.reason, "mae": mean_mae(own, selection.model), "baseline_mae": mean_mae(own, BASELINE),
            "period_error": chosen and ratio(chosen[0], chosen[2]), "baseline_period_error": baseline and ratio(baseline[0], baseline[2]),
            "folds": [{"model": f.model, "cutoff": f.cutoff, "mae": f.mae, "wape": f.wape, "bias": f.bias} for f in own],
        })
    aggregates = db.scalars(select(ModelMetric).where(ModelMetric.run_id == run_id, ModelMetric.sku_id.is_(None)).order_by(ModelMetric.id))
    return {
        "run": _out(*row), "selected_label": SELECTED, "baseline_label": BASELINE, "note": EVALUATION_NOTE,
        "aggregates": [{"model": m.model, "metric": m.metric, "value": m.value, "numerator": m.numerator,
                        "denominator": m.denominator} for m in aggregates],
        "series_total": len(series),
        "series_compared": sum(s["mae"] is not None and s["baseline_mae"] is not None for s in series),
        "baseline_chosen": sum(s["model"] == BASELINE for s in series),
        "insufficient_history": sum(s["status"] != "ok" for s in series),
        "classes": [{"demand_class": name, "series": int(n), "period_error": ratio(period, sold), "wape": ratio(daily, sold),
                     "baseline_period_error": ratio(base_period, base_sold), "baseline_wape": ratio(base_daily, base_sold)}
                    for name, (n, period, daily, sold, base_period, base_daily, base_sold) in sorted(classes.items())],
        "series": series,
    }
