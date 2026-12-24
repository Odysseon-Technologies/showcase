"""Forecasting domain functions."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Callable

@dataclass(frozen=True)
class Series:
    """Time series with consecutive daily dates and values (None = missing)."""
    dates: list[date]
    values: list[float | None]
    promoted: frozenset[date] = frozenset()  # days marked as a promotion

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


def without_campaigns(series: Series, window: int = 56, min_days: int = 21) -> Series:
    """The series with the days marked as a promotion missing, like days without stock. ADR-020 has the measurements.

    A campaign says nothing about usual sales. The marks are ignored if too few other days would be left in the last
    eight weeks, or none for some weekday: then promotions are the usual sales.
    """
    if not series.promoted:
        return series
    values = [None if day in series.promoted else value for day, value in zip(series.dates, series.values)]
    return Series(series.dates, values) if _enough_left(series.dates, values, window, min_days) else series


def _enough_left(dates: list[date], values: list[float | None], window: int = 56, min_days: int = 21) -> bool:
    """Whether the last weeks still hold enough recorded days, and at least one of every weekday."""
    left = [day.weekday() for day, value in zip(dates[-window:], values[-window:]) if value is not None]
    return len(left) >= min_days and len(set(left)) == 7


def _passing_stretch(days: list[float], shortest: int = 5, longest: int = 35, before_days: int = 14, after_days: int = 3, around: int = 21,
                     min_change: float = 0.3, min_score: float = 7.0, max_apart: float = 0.15) -> tuple[int, int] | None:
    """Start and end of the clearest stretch that differs from the days on both sides, while those two agree with each other."""
    total, square = [0.0], [0.0]
    for v in days:
        total.append(total[-1] + v)
        square.append(square[-1] + v * v)
    best: tuple[float, int, int] | None = None
    for length in range(shortest, longest + 1):
        for start in range(before_days, len(days) - length - after_days + 1):
            end = start + length
            low, high = max(0, start - around), min(len(days), end + around)
            before, after = (total[start] - total[low]) / (start - low), (total[high] - total[end]) / (high - end)
            others = (start - low) + (high - end)
            usual = (total[start] - total[low] + total[high] - total[end]) / others
            inside = (total[end] - total[start]) / length
            change = abs(inside - usual)
            if usual <= 0 or change < min_change * min(inside, usual) or abs(before - after) > max(max_apart * usual, max_apart * change):
                continue
            if abs(before - after) > 0.5 * change:
                continue
            rest = square[high] - square[low] - length * inside ** 2 - others * usual ** 2
            score = change / math.sqrt(max(rest / (length + others - 2), 1e-9) * (1 / length + 1 / others))
            if score >= min_score and (best is None or score > best[0]):
                best = (score, start, end)
    return best and best[1:]


def _without_huge_days(series: Series, window: int = 77, min_days: int = 28, times: float = 3.0, at_most: int = 3) -> Series:
    """The series without a few rare days that each sold more than `times` as much as every other recent day (ADR-022).

    Those are single large orders. An average would spread them over all days as if they were usual sales.
    More than `at_most` such days are part of the business and stay.
    """
    recorded = [(v, i) for i, v in enumerate(series.values) if v is not None][-window:]
    if len(recorded) < min_days:
        return series
    ranked = sorted(recorded, reverse=True)
    for count in range(at_most, 0, -1):
        if ranked[count - 1][0] > times * ranked[count][0]:
            huge = {i for _, i in ranked[:count]}
            return Series(series.dates, [None if i in huge else v for i, v in enumerate(series.values)], series.promoted)
    return series


def usual_sales(series: Series, window: int = 77) -> Series:
    """The series a forecast learns from: without marked campaigns, a few huge days, and peaks or gaps that are over (ADR-020, ADR-022).

    A peak is only left out when sales have come back to where they were. One that still goes on can be a new level.
    """
    result = without_campaigns(series)
    if classify_intermittency(result) not in ("smooth", "erratic"):
        return result
    result = _without_huge_days(result)
    for _ in range(3):
        base = weekday_average(result, 7)
        level = sum(base.point) / 7
        if base.status != "ok" or min(base.point) <= 0.1 * level:
            break
        first = max(0, len(result.values) - window)
        size = len(result.values)
        found = [(i, v * level / base.point[(i - size) % 7]) for i, v in enumerate(result.values) if i >= first and v is not None]
        stretch = _passing_stretch([v for _, v in found])
        if stretch is None:
            break
        left_out = {i for i, _ in found[stretch[0]:stretch[1]]}
        values = [None if i in left_out else v for i, v in enumerate(result.values)]
        if not _enough_left(result.dates, values):
            break
        result = Series(result.dates, values)
    return result


@dataclass(frozen=True)
class LevelChange:
    """A sudden change of the usual sales that has lasted until the last day."""
    days: int  # recorded days since the change
    before: float  # units a day without the weekday effect, in the weeks right before the change
    after: float
    shape: list[float]  # each weekday against the average day, from the day after the last one


def level_change(series: Series, window: int = 56, before_days: int = 21, min_days: int = 14, min_change: float = 0.3,
                 min_score: float = 5.0) -> LevelChange | None:
    """The last sudden change within `window` days, or None. ADR-020 has the measurements behind the limits.

    Every day is compared without its weekday effect. The days since the change must differ from the three weeks before it by
    30% and by far more than chance. Two weeks must have passed, because a few busy days say little.
    """
    base = weekday_average(series, 7)
    level = sum(base.point) / 7
    if base.status != "ok" or min(base.point) <= 0.1 * level:
        return None
    shape = [p / level for p in base.point]
    recent = series.values[-window:]
    days = [v / shape[(i - len(recent)) % 7] for i, v in enumerate(recent) if v is not None]
    found: LevelChange | None = None
    while len(days) >= 2 * min_days:
        best = (0.0, 0, 0.0, 0.0)
        for start in range(min_days, len(days) - min_days + 1):
            old, new = days[max(0, start - before_days):start], days[start:]
            x, y = sum(old) / len(old), sum(new) / len(new)
            spread = (sum((v - x) ** 2 for v in old) + sum((v - y) ** 2 for v in new)) / (len(old) + len(new) - 2)
            score = abs(y - x) / math.sqrt(max(spread, 1e-9) * (1 / len(old) + 1 / len(new)))
            best = max(best, (score, start, x, y))
        score, start, x, y = best
        if score < min_score or abs(y - x) < min_change * min(x, y):
            break
        days = days[start:]
        found = LevelChange(len(days), x, y, shape)
    # Mostly days without a sale can be an empty shelf that nobody recorded. The rule for items that stopped judges those.
    return found if found and sum(v > 0 for v in days) * 2 > len(days) else None


def recent_level(series: Series, horizon: int) -> ForecastResult:
    """The weekday average, moved to the level since the last sudden change. Without one it is the weekday average."""
    base = weekday_average(series, horizon)
    change = level_change(series) if base.status == "ok" else None
    point = [_clip_nonnegative(change.after * change.shape[i % 7]) for i in range(horizon)] if change else base.point
    return ForecastResult(model="recent_level", horizon=horizon, start=base.start, point=point, status=base.status, reason=base.reason)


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
