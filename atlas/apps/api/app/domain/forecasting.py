"""Forecasting domain functions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Callable

@dataclass(frozen=True)
class Series:
    """Time series with consecutive daily dates and values (None = missing)."""
    dates: list[date]
    values: list[float | None]

@dataclass(frozen=True)
class ForecastResult:
    """Result of a forecasting model."""
    model: str
    horizon: int
    start: date
    point: list[float]
    status: str  # 'ok' | 'insufficient_history'
    reason: str = ""

@dataclass(frozen=True)
class Fold:
    """Result of a rolling origin backtest fold."""
    cutoff: date
    actual: list[float | None]
    forecast: list[float]

def _clip_nonnegative(value: float) -> float:
    """Clip value to be non-negative."""
    return max(0.0, value)

def _get_last_non_missing(series: Series) -> float | None:
    """Get the last non-missing value in the series."""
    for i in range(len(series.values) - 1, -1, -1):
        if series.values[i] is not None:
            return series.values[i]
    return None

def naive(series: Series, horizon: int) -> ForecastResult:
    """Naive forecast: repeat last non-missing value."""
    if not series.dates:
        return ForecastResult(
            model="naive",
            horizon=horizon,
            start=date.min,
            point=[0.0] * horizon,
            status="insufficient_history",
            reason="Empty series"
        )
    
    last_value = _get_last_non_missing(series)

    if last_value is None:
        return ForecastResult(
            model="naive",
            horizon=horizon,
            start=series.dates[-1] + timedelta(days=1),
            point=[0.0] * horizon,
            status="insufficient_history",
            reason="No non-missing values in series"
        )

    clipped_value = _clip_nonnegative(last_value)
    start_date = series.dates[-1] + timedelta(days=1)

    return ForecastResult(
        model="naive",
        horizon=horizon,
        start=start_date,
        point=[clipped_value] * horizon,
        status="ok"
    )

def seasonal_naive(series: Series, horizon: int, season: int = 7) -> ForecastResult:
    """Seasonal naive forecast: use value from same position in previous season."""
    if not series.dates:
        return ForecastResult(
            model="seasonal_naive",
            horizon=horizon,
            start=date.min,
            point=[0.0] * horizon,
            status="insufficient_history",
            reason="Empty series"
        )
    
    if len(series.values) < 2 * season:
        return ForecastResult(
            model="seasonal_naive",
            horizon=horizon,
            start=series.dates[-1] + timedelta(days=1),
            point=[0.0] * horizon,
            status="insufficient_history",
            reason=f"Need at least {2 * season} observations for season={season}"
        )

    forecast_points: list[float] = []
    start_date = series.dates[-1] + timedelta(days=1)
    n = len(series.values)

    for i in range(horizon):
        idx = n - season + (i % season)
        # Search backwards for a non-missing seasonal value
        search_idx = idx
        while search_idx >= 0 and series.values[search_idx] is None:
            search_idx -= season
            if search_idx < 0:
                break
        
        if search_idx < 0:
            return ForecastResult(
                model="seasonal_naive",
                horizon=horizon,
                start=series.dates[-1] + timedelta(days=1),
                point=[0.0] * horizon,
                status="insufficient_history",
                reason=f"No non-missing seasonal observation found for position {i % season}"
            )
        
        val = series.values[search_idx]
        if val is None:
            return ForecastResult(
                model="seasonal_naive",
                horizon=horizon,
                start=series.dates[-1] + timedelta(days=1),
                point=[0.0] * horizon,
                status="insufficient_history",
                reason=f"Seasonal observation is missing for position {i % season}"
            )
        
        forecast_points.append(_clip_nonnegative(val))

    return ForecastResult(
        model="seasonal_naive",
        horizon=horizon,
        start=start_date,
        point=forecast_points,
        status="ok"
    )

def weekday_average(series: Series, horizon: int, weeks: int = 8, season: int = 7) -> ForecastResult:
    """Mean of the observed values on the same weekday over the last `weeks` weeks.

    Keeps the weekly pattern like seasonal_naive, but averages out the chance in any single week.
    """
    start = series.dates[-1] + timedelta(days=1) if series.dates else date.min
    recent = series.values[-weeks * season:]
    by_position: list[list[float]] = [[] for _ in range(season)]
    for back, value in enumerate(reversed(recent)):
        if value is not None:
            by_position[(-1 - back) % season].append(value)
    if len(recent) < 2 * season or not all(by_position):
        return ForecastResult(
            model="weekday_average", horizon=horizon, start=start, point=[0.0] * horizon, status="insufficient_history",
            reason=f"Needs two weeks of history and a sale record for every weekday in the last {weeks} weeks",
        )
    means = [_clip_nonnegative(sum(values) / len(values)) for values in by_position]
    return ForecastResult(model="weekday_average", horizon=horizon, start=start, point=[means[i % season] for i in range(horizon)], status="ok")


def weekday_trend(series: Series, horizon: int, window: int = 56, damping: float = 0.5, season: int = 7) -> ForecastResult:
    """The weekday average, moved along half the slope of the last `window` days.

    An average of eight weeks lies about four weeks behind demand that rises or falls slowly. The full slope overshoots,
    so only half of it is used. ADR-017 has the measurements. On a weekday with less than a tenth of the usual sales, one sale
    would look like a large jump, so such demand is left to the other models.
    """
    base = weekday_average(series, season)
    level = sum(base.point) / season
    recent = series.values[-window:]
    if base.status != "ok" or min(base.point) <= 0.1 * level or sum(v is not None for v in recent) < window // 2:
        return ForecastResult(model="weekday_trend", horizon=horizon, start=base.start, point=[0.0] * horizon, status="insufficient_history",
                              reason="Needs regular sales on every weekday and records for half of the last eight weeks")
    shape = [p / level for p in base.point]
    # Each day without its weekday effect, counted back from the last day (0).
    points = [(i - len(recent) + 1, v / shape[(i - len(recent)) % season]) for i, v in enumerate(recent) if v is not None]
    mean_x, mean_y = sum(x for x, _ in points) / len(points), sum(y for _, y in points) / len(points)
    slope = damping * sum((x - mean_x) * (y - mean_y) for x, y in points) / sum((x - mean_x) ** 2 for x, _ in points)
    return ForecastResult(model="weekday_trend", horizon=horizon, start=base.start, status="ok",
                          point=[_clip_nonnegative((mean_y + slope * (i + 1 - mean_x)) * shape[i % season]) for i in range(horizon)])


def moving_average(series: Series, horizon: int, window: int = 28) -> ForecastResult:
    """Moving average forecast: mean of last 'window' non-missing values."""
    if not series.dates:
        return ForecastResult(
            model="moving_average",
            horizon=horizon,
            start=date.min,
            point=[0.0] * horizon,
            status="insufficient_history",
            reason="Empty series"
        )
    
    non_missing = [v for v in series.values if v is not None]

    if len(non_missing) < 7:
        return ForecastResult(
            model="moving_average",
            horizon=horizon,
            start=series.dates[-1] + timedelta(days=1),
            point=[0.0] * horizon,
            status="insufficient_history",
            reason=f"Need at least 7 non-missing values, have {len(non_missing)}"
        )

    values_to_average = non_missing[-window:]
    mean_value = sum(values_to_average) / len(values_to_average)
    clipped_mean = _clip_nonnegative(mean_value)

    return ForecastResult(
        model="moving_average",
        horizon=horizon,
        start=series.dates[-1] + timedelta(days=1),
        point=[clipped_mean] * horizon,
        status="ok"
    )

def demand_pace(series: Series, alpha: float = 0.1) -> tuple[float, float] | None:
    """Croston's two averages: the size of a sale and the recorded days from one sale to the next. None below two sales.

    Both follow the recent past. Only recorded days count: a missing or stockout day is not a day without demand.
    """
    recorded = [v for v in series.values if v is not None]
    sales = [i for i, v in enumerate(recorded) if v > 0]
    if len(sales) < 2:
        return None
    # The first interval starts the average, so sizes update from the second sale and intervals from the third.
    size, interval = float(recorded[sales[0]]), float(sales[1] - sales[0])
    for i in range(1, len(sales)):
        size = alpha * recorded[sales[i]] + (1 - alpha) * size
        if i >= 2:
            interval = alpha * (sales[i] - sales[i - 1]) + (1 - alpha) * interval
    return size, interval


def croston_sba(series: Series, horizon: int, alpha: float = 0.1) -> ForecastResult:
    """Croston's method with the Syntetos-Boylan correction, for demand with many days without a sale."""
    start = series.dates[-1] + timedelta(days=1) if series.dates else date.min
    pace = demand_pace(series, alpha)
    if pace is None:
        return ForecastResult(model="croston_sba", horizon=horizon, start=start, point=[0.0] * horizon,
                              status="insufficient_history", reason="Need at least 2 non-zero demands")
    size, interval = pace
    return ForecastResult(model="croston_sba", horizon=horizon, start=start, point=[(1 - alpha / 2) * size / interval] * horizon, status="ok")


def classify_intermittency(series: Series) -> str:
    """Demand class from the average gap between sales (ADI) and the variation of their size (CV^2), over recorded days."""
    recorded = [v for v in series.values if v is not None]
    sales = [i for i, v in enumerate(recorded) if v > 0]
    if not sales:
        return "no_demand"
    if len(sales) == 1:
        return "intermittent"
    adi = (sales[-1] - sales[0]) / (len(sales) - 1)
    sizes = [recorded[i] for i in sales]
    mean = sum(sizes) / len(sizes)
    cv2 = sum((x - mean) ** 2 for x in sizes) / len(sizes) / mean ** 2
    if adi < 1.32:
        return "smooth" if cv2 < 0.49 else "erratic"
    return "intermittent" if cv2 < 0.49 else "lumpy"


def rolling_origin_backtest(
    series: Series,
    model_fn: Callable[[Series, int], ForecastResult],
    horizon: int,
    folds: int = 3,
    min_train: int = 56,
) -> list[Fold]:
    """Forecast up to `folds` past periods, each from the days before it, oldest first.

    Fewer folds when the history is short. None when not even one fits or the model declines on one of them: its zeros
    are placeholders then, not a forecast to score.
    """
    n = len(series.values)
    result: list[Fold] = []
    for start in range(n - folds * horizon, n, horizon):
        if start < min_train:
            continue
        forecast = model_fn(Series(dates=series.dates[:start], values=series.values[:start]), horizon)
        if forecast.status != "ok":
            return []
        result.append(Fold(cutoff=series.dates[start], actual=series.values[start:start + horizon], forecast=forecast.point))
    return result
