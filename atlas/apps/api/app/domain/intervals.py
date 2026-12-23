"""P10 to P90 ranges from the errors a model made in its own backtest.

The ranges are empirical. EVALUATION.md reports how many hidden days they really contained. Do not add the ends of
ranges across products or days: a quantile of a sum is not the sum of quantiles.
"""

from __future__ import annotations

import math

from app.domain.forecasting import Fold

MIN_RESIDUALS = 20

# Share of errors left out on each side. 10% would be right if every day were an independent sample, but the days of
# one fold share the same misjudged level, and the model was chosen on these folds. Measured on other data: ADR-011.
TAIL = 0.08


def _scale(forecast: float) -> float:
    """Errors in counts grow with about the square root of the level, so a busy day gets a wider range than a quiet one."""
    return math.sqrt(max(forecast, 1.0))


def forecast_ranges(point: list[float], folds: list[Fold]) -> list[tuple[float, float] | None]:
    """(P10, P90) for each forecast day, or None when fewer than MIN_RESIDUALS backtest days were observed.

    Errors of all days and folds are pooled: three folds give three errors per day, too few to place a percentile.
    The range always contains the forecast and never goes below zero. It starts at zero when more than one test day in
    ten had no sale: zero is the tenth percentile then, whatever the errors say.
    """
    observed = [(actual, forecast) for fold in folds for actual, forecast in zip(fold.actual, fold.forecast) if actual is not None]
    errors = sorted((actual - forecast) / _scale(forecast) for actual, forecast in observed)
    n = len(errors)
    if n < MIN_RESIDUALS:
        return [None] * len(point)
    skip = max(1, math.floor((n + 1) * TAIL))  # the order statistic of split conformal prediction
    low, high = min(errors[skip - 1], 0.0), max(errors[n - skip], 0.0)
    if sum(actual == 0 for actual, _ in observed) * 10 > n:
        low = -math.inf
    return [(max(0.0, p + low * _scale(p)), p + high * _scale(p)) for p in point]
