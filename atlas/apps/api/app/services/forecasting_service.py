"""Run a stored forecast request over one tenant's observed sales."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from sqlalchemy import delete, insert, select
from sqlalchemy.orm import Session

from app.domain.forecasting import Fold, Series, classify_intermittency, rolling_origin_backtest, usual_sales
from app.domain.intervals import forecast_ranges
from app.domain.metrics import bias, mae, wape
from app.domain.selection import CANDIDATES, select_model
from app.models import BacktestFold, DemandObservation, ForecastPoint, ForecastRun, ModelMetric, ModelSelection
from app.services.ingest import current_dataset_version
from app.worker import JobContext, JobRefused

BASELINE = "seasonal_naive"
SELECTED = "selected"
FOLDS = 3
MIN_TRAIN = 56
COMMIT_EVERY = 10

MAX_HISTORY_DAYS = 3 * 365
MAX_STORED = 99_999_999_999.0  # the largest quantity the database column holds; a sudden jump in sales can give a wider range
SeriesKey = tuple[int, int]  # sku_id, location_id


def load_series(db: Session, tenant_id: int, cutoff: date) -> dict[SeriesKey, Series]:
    """Daily series up to and including the cutoff.

    A day without a row is missing, not zero. A stockout day is also missing: its sales understate demand.
    """
    rows = db.execute(
        select(
            DemandObservation.sku_id, DemandObservation.location_id, DemandObservation.date,
            DemandObservation.quantity, DemandObservation.stockout_flag, DemandObservation.promotion,
        )
        .where(DemandObservation.tenant_id == tenant_id, DemandObservation.date <= cutoff)
        .order_by(DemandObservation.sku_id, DemandObservation.location_id, DemandObservation.date)
    )
    observed: dict[SeriesKey, dict[date, float | None]] = defaultdict(dict)
    promoted: dict[SeriesKey, set[date]] = defaultdict(set)
    for sku_id, location_id, day, quantity, stockout, promotion in rows:
        if promotion:
            promoted[sku_id, location_id].add(day)
        observed[sku_id, location_id][day] = None if stockout else float(quantity)
    result = {}
    for key, by_day in observed.items():
        first = max(min(by_day), cutoff - timedelta(days=MAX_HISTORY_DAYS - 1))  # one odd old date must not fill the memory
        dates = [first + timedelta(days=i) for i in range((cutoff - first).days + 1)]
        result[key] = Series(dates=dates, values=[by_day.get(d) for d in dates], promoted=frozenset(promoted[key]))
    return result


def backtest(series: Series, model: str, horizon: int) -> list[Fold]:
    return rolling_origin_backtest(series, CANDIDATES[model], horizon, FOLDS, MIN_TRAIN)


def _errors(folds: list[Fold]) -> tuple[float, float, float, int, float]:
    """Over recorded days: absolute error, signed error, sales, number of days, and the error in the total of each fold."""
    periods = [[(a, f) for a, f in zip(fold.actual, fold.forecast) if a is not None] for fold in folds]
    pairs = [pair for period in periods for pair in period]
    return (
        sum(abs(f - a) for a, f in pairs),
        sum(f - a for a, f in pairs),
        sum(a for a, _ in pairs),
        len(pairs),
        sum(abs(sum(f - a for a, f in period)) for period in periods),
    )


def _aggregate(run_id: int, model: str, totals: list[float]) -> list[dict[str, Any]]:
    absolute, signed, actual, days, period = totals

    def row(metric: str, top: float, bottom: float) -> dict[str, Any]:
        return {"run_id": run_id, "sku_id": None, "location_id": None, "model": model, "metric": metric,
                "value": top / bottom if bottom else None, "numerator": top, "denominator": bottom}

    return [row("period_error", period, actual), row("wape", absolute, actual), row("bias", signed, actual), row("mae", absolute, days)]


def run_forecast(db: Session, context: JobContext) -> None:
    """Handler for forecast jobs. Safe to run again: results of an earlier attempt are removed first."""
    run = db.scalars(select(ForecastRun).where(ForecastRun.job_id == context.job_id)).one()
    for model in (ForecastPoint, BacktestFold, ModelMetric, ModelSelection):
        db.execute(delete(model).where(model.run_id == run.id))

    version = current_dataset_version(db, run.tenant_id)
    if version is None:
        raise JobRefused("There is no sales history to forecast from.")
    run.dataset_version_id = version.id  # the data this run reads, which may be newer than when it was queued
    run_id, horizon, fixed = run.id, run.horizon, run.config.get("model")
    series_by_key = load_series(db, run.tenant_id, run.cutoff)
    if not series_by_key:
        raise JobRefused("There are no sales on or before the cutoff date.")
    now = current_dataset_version(db, run.tenant_id)
    if now is None or now.id != version.id:
        raise JobRefused("New data was imported while the sales were read. Start the forecast again.")

    totals = {SELECTED: [0.0] * 5, BASELINE: [0.0] * 5}
    for done, ((sku_id, location_id), recorded) in enumerate(sorted(series_by_key.items()), start=1):
        series = usual_sales(recorded)
        gone = [day for day, was, now_ in list(zip(recorded.dates, recorded.values, series.values))[-56:] if was is not None and now_ is None]
        marked = sum(day in recorded.promoted for day in gone)
        key = {"run_id": run_id, "sku_id": sku_id, "location_id": location_id}
        demand_class = classify_intermittency(series)
        known: dict[str, list[Fold]] = {}
        if fixed:
            chosen, reason = fixed, "Model fixed in the run settings"
        else:
            selection = select_model(series, horizon, folds=FOLDS, min_train=MIN_TRAIN)
            chosen, reason, known = selection.chosen, selection.reason, selection.folds
        result = CANDIDATES[chosen](series, horizon)
        if result.status != "ok":
            db.add(ModelSelection(**key, model=None, status=result.status, demand_class=demand_class,
                                  reason=result.reason or "Not enough history"))
        else:
            folds = {name: known.get(name) or backtest(series, name, horizon) for name in {chosen, BASELINE}}
            if marked:
                reason += (f" {marked} of the last 56 days are marked as a promotion and were left out, so this is the forecast without a campaign. "
                           "For a planned campaign, enter a demand change in the plan.")
            if len(gone) > marked:
                reason += (f" {len(gone) - marked} of the last 56 days were left out, because sales were far from usual and then came back. Large orders that will return are not in this forecast.")
            db.add(ModelSelection(**key, model=chosen, status="ok", demand_class=demand_class, reason=reason))
            bands = forecast_ranges(result.point, folds[chosen])
            db.execute(insert(ForecastPoint), [
                {**key, "date": run.cutoff + timedelta(days=i + 1), "model": chosen, "p50": min(round(point, 3), MAX_STORED),
                 "p10": min(round(band[0], 3), MAX_STORED) if band else None,
                 "p90": min(round(band[1], 3), MAX_STORED) if band else None}
                for i, (point, band) in enumerate(zip(result.point, bands))
            ])
            stored = [
                {**key, "model": name, "cutoff": fold.cutoff - timedelta(days=1),  # last day the fold could see
                 "mae": round(mae(fold.actual, fold.forecast), 4),
                 "wape": _rounded(wape(fold.actual, fold.forecast)), "bias": _rounded(bias(fold.actual, fold.forecast)),
                 "days": sum(a is not None for a in fold.actual), "actual": sum(a for a in fold.actual if a is not None)}
                for name, name_folds in folds.items() for fold in name_folds
                if any(a is not None for a in fold.actual)
            ]
            if stored:
                db.execute(insert(BacktestFold), stored)
            # Both sides of the comparison must cover the same series and the same days.
            if folds[chosen] and len(folds[chosen]) == len(folds[BASELINE]):
                for name, source in ((SELECTED, chosen), (BASELINE, BASELINE)):
                    totals[name] = [t + e for t, e in zip(totals[name], _errors(folds[source]))]
        if done % COMMIT_EVERY == 0:
            context.progress(done / len(series_by_key))
    db.execute(insert(ModelMetric), [row for name, sums in totals.items() for row in _aggregate(run_id, name, sums)])


def _rounded(value: float | None) -> float | None:
    return None if value is None else round(value, 4)
