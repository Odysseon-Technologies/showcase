"""Metrics domain functions for forecast evaluation."""

from __future__ import annotations

def mae(actual: list[float | None], forecast: list[float]) -> float:
    """Mean Absolute Error."""
    errors = [abs(a - f) for a, f in zip(actual, forecast) if a is not None]
    return sum(errors) / len(errors) if errors else 0.0

def wape(actual: list[float | None], forecast: list[float]) -> float | None:
    """Weighted Absolute Percentage Error."""
    sum_abs_error = sum(abs(a - f) for a, f in zip(actual, forecast) if a is not None)
    sum_actual = sum(abs(a) for a in actual if a is not None)
    return sum_abs_error / sum_actual if sum_actual != 0 else None

def bias(actual: list[float | None], forecast: list[float]) -> float | None:
    """Forecast Bias."""
    sum_diff = sum(f - a for a, f in zip(actual, forecast) if a is not None)
    sum_actual = sum(a for a in actual if a is not None)
    return sum_diff / sum_actual if sum_actual != 0 else None

def period_error(periods: list[tuple[list[float | None], list[float]]]) -> float | None:
    """Error in the total of each period, as a share of all sales. An order has to cover the total, not the single day.

    A day without a record counts on neither side.
    """
    pairs = [[(a, f) for a, f in zip(actual, forecast) if a is not None] for actual, forecast in periods]
    missed = sum(abs(sum(f - a for a, f in period)) for period in pairs)
    sold = sum(a for period in pairs for a, _ in period)
    return missed / sold if sold else None

def mase(
    actual: list[float | None],
    forecast: list[float],
    train: list[float | None],
    season: int = 1
) -> float | None:
    """Mean Absolute Scaled Error."""
    mae_val = mae(actual, forecast)
    if len(train) <= season:
        return None
    
    # Compute seasonal naive scale using original indices, skipping pairs where either is None
    scale_sum = 0.0
    count = 0
    for i in range(season, len(train)):
        now, before = train[i], train[i - season]
        if now is not None and before is not None:
            scale_sum += abs(now - before)
            count += 1
    
    if count == 0:
        return None
    
    scale = scale_sum / count
    return mae_val / scale if scale != 0 else None

def pinball_loss(actual: list[float | None], forecast: list[float], q: float) -> float:
    """Pinball Loss for quantile forecasting."""
    losses = []
    for a, f in zip(actual, forecast):
        if a is not None:
            losses.append((q - 1) * (a - f) if a < f else q * (a - f))
    return sum(losses) / len(losses) if losses else 0.0
