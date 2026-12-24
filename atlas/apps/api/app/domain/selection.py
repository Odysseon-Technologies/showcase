"""Choose one forecasting model for each SKU and location."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from app.domain.forecasting import (
    Fold,
    ForecastResult,
    Series,
    classify_intermittency,
    croston_sba,
    demand_pace,
    level_change,
    moving_average,
    naive,
    recent_level,
    rolling_origin_backtest,
    seasonal_naive,
    weekday_average,
    weekday_trend,
)
from app.domain.metrics import period_error, wape
from app.domain.models_ets import ses

# Simpler models first: they win a tie.
CANDIDATES: dict[str, Callable[[Series, int], ForecastResult]] = {
    "naive": naive,
    "seasonal_naive": seasonal_naive,
    "weekday_average": weekday_average,
    "weekday_trend": weekday_trend,
    "recent_level": recent_level,
    "moving_average": moving_average,
    "croston_sba": croston_sba,
    "ses": ses,
}

# The models that may forecast a slow seller. One past day or week, mostly without a sale, says nothing about its pace.
AVERAGING = ("weekday_average", "moving_average", "croston_sba", "ses")

# These repeat one past day or week. One unusual day would set the whole forecast, so they are measured for comparison
# and chosen only when no other model can forecast. ADR-022 has the measurements.
REPEATING = ("naive", "seasonal_naive")

# An item has stopped selling when nothing sold for this many recorded days, and at its earlier pace so long a run
# would come up by chance less often than this. An empty shelf that nobody recorded looks the same, so four weeks at least.
STOPPED_DAYS = 28
STOPPED_CHANCE = 0.01


@dataclass(frozen=True)
class Selection:
    chosen: str
    reason: str
    folds: dict[str, list[Fold]] = field(default_factory=dict)  # the test periods of every model that could be tested


def _pairs(folds: list[Fold]) -> list[tuple[float, float]]:
    return [(actual, forecast) for fold in folds for actual, forecast in zip(fold.actual, fold.forecast) if actual is not None]


def _squared_error(folds: list[Fold]) -> float:
    return sum((forecast - actual) ** 2 for actual, forecast in _pairs(folds))


def _wape(folds: list[Fold]) -> float:
    pairs = _pairs(folds)
    value = wape([actual for actual, _ in pairs], [forecast for _, forecast in pairs])
    assert value is not None  # the caller has checked that something was sold in the test periods
    return value


def days_without_sale(series: Series) -> int:
    """Recorded days since the last sale."""
    recorded = [v for v in series.values if v is not None]
    return next((i for i, v in enumerate(reversed(recorded)) if v > 0), len(recorded))


def _stopped(series: Series) -> str | None:
    """Why the item is taken to have stopped selling, or None."""
    quiet, pace = days_without_sale(series), demand_pace(series)
    if pace is None or quiet < STOPPED_DAYS or (1 - 1 / pace[1]) ** quiet > STOPPED_CHANCE:
        return None
    return (f"Nothing sold on the last {quiet} recorded days. Before that it sold on about {1 / pace[1]:.0%} of days, "
            "so this is hardly chance and the forecast is zero.")


def select_model(series: Series, horizon: int, folds: int = 3, min_train: int = 56) -> Selection:
    """Test every model on the last `folds` periods of the series and choose one.

    Most items: the lowest WAPE. After a sudden change of the usual sales: the level since then (ADR-020).
    Slow sellers: the lowest squared error among the averaging models. On most of their days nothing sells, so a daily absolute error is lowest for a forecast of zero, and zero would never be reordered. The
    squared error is lowest for the average, which is what an order has to cover. ADR-012 has the measurements.
    """
    tested = {name: result for name, model in CANDIDATES.items()
              if (result := rolling_origin_backtest(series, model, horizon, folds, min_train))}
    if reason := _stopped(series):
        return Selection("naive", reason, tested)  # repeats the last recorded day, which is zero
    if not tested:
        usable = (name for name in ("weekday_average", "moving_average") if CANDIDATES[name](series, horizon).status == "ok")
        # With no usable one the item stays without a forecast. A single recorded day says nothing about the next weeks.
        return Selection(next(usable, "moving_average"), "The history is too short to test a model on past weeks, so a plain recent average is used.")

    periods = len(next(iter(tested.values())))
    slow = classify_intermittency(series) in ("intermittent", "lumpy")
    observed = _pairs(next(iter(tested.values())))
    if not any(actual > 0 for actual, _ in observed):
        if "croston_sba" not in tested:
            return Selection("naive", "Too few sales are recorded to measure a pace. The last recorded day is repeated.", tested)
        why = "Nothing sold in the test periods, which can be chance for this item." if observed else "No day of the test periods is recorded."
        return Selection("croston_sba", f"{why} The earlier pace is kept.", tested)
    if slow:
        chosen = min((name for name in AVERAGING if name in tested), key=lambda name: _squared_error(tested[name]))
        missed = period_error([(fold.actual, fold.forecast) for fold in tested[chosen]])
        return Selection(chosen, "Sells on few days, so the model had to match the average, not the single day (lowest squared error). "
                                 f"It missed the totals of {periods} test periods by {missed:.0%}.", tested)
    if "recent_level" in tested and (change := level_change(series)):
        # The past test periods lie before the change, so their errors cannot choose the model here.
        return Selection("recent_level", f"Sales changed suddenly {change.days} recorded days ago, from about {change.before:.3g} to {change.after:.3g} a day. "
                                         "The forecast takes the new level as lasting. If it is only temporary, expect about "
                                         f"{change.before:.3g} a day again, or mark those days as a promotion in the sales file.", tested)
    # A model can pass the test on past weeks and still lack the days it needs now.
    now = {name: CANDIDATES[name](series, horizon) for name in tested if name != "recent_level"}
    able = [name for name, result in now.items() if result.status == "ok"]
    # A repeated last day or week can be zero although a stop is not proven. Such a model must not decide it alone.
    fair = [name for name in able if name not in REPEATING] or [name for name in able if any(now[name].point)]
    chosen = min(fair or tested, key=lambda name: _wape(tested[name]))
    reason = f"Selected by lowest WAPE on {periods} validation folds: {_wape(tested[chosen]):.1%}"
    if chosen != "seasonal_naive" and "seasonal_naive" in tested:
        reason += f" against {_wape(tested['seasonal_naive']):.1%} for the seasonal-naive baseline"  # what was measured, nothing more
    return Selection(chosen, reason, tested)
