from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Optional

from app.domain.forecasting import Series, ForecastResult, _clip_nonnegative


@dataclass(frozen=True)
class _SESState:
    level: float


def _ses_one_step_sse(series: Series, alpha: float) -> float:
    """Compute one-step-ahead SSE for SES on the training series."""
    values = [v for v in series.values if v is not None]
    if len(values) < 2:
        return float('inf')
    
    level = values[0]
    sse = 0.0
    
    for i in range(1, len(values)):
        forecast = level
        error = values[i] - forecast
        sse += error * error
        level = alpha * values[i] + (1 - alpha) * level
    
    return sse


def ses(series: Series, horizon: int, alpha: Optional[float] = None) -> ForecastResult:
    """
    Simple Exponential Smoothing forecast.
    
    If alpha is None, select from grid 0.05..0.95 step 0.05 by one-step-ahead SSE.
    Missing values (None) are skipped by carrying the level forward.
    Forecasts are non-negative.
    """
    if horizon <= 0:
        return ForecastResult(
            model='ses',
            horizon=horizon,
            start=series.dates[-1] + timedelta(days=1) if series.dates else date.min,
            point=[],
            status='insufficient_history',
            reason='Horizon must be positive'
        )
    
    # Extract non-missing values
    clean_values = [v for v in series.values if v is not None]
    
    if len(clean_values) == 0:
        return ForecastResult(
            model='ses',
            horizon=horizon,
            start=series.dates[-1] + timedelta(days=1) if series.dates else date.min,
            point=[],
            status='insufficient_history',
            reason='No non-missing values in series'
        )
    
    if len(clean_values) == 1:
        last_val = clean_values[0]
        start_date = series.dates[-1] + timedelta(days=1)
        return ForecastResult(
            model='ses',
            horizon=horizon,
            start=start_date,
            point=[_clip_nonnegative(last_val)] * horizon,
            status='ok',
            reason=''
        )
    
    # Select alpha if not provided
    if alpha is None:
        best_alpha = 0.1
        best_sse = float('inf')
        for a in [round(0.05 + i * 0.05, 2) for i in range(19)]:  # 0.05 to 0.95
            sse = _ses_one_step_sse(series, a)
            if sse < best_sse:
                best_sse = sse
                best_alpha = a
        alpha = best_alpha
    
    # Fit SES on full series (carrying level forward through missing values)
    level = clean_values[0]
    
    # Process all values in order, updating level only on non-missing
    for v in series.values:
        if v is not None:
            level = alpha * v + (1 - alpha) * level
        # If v is None, level stays the same (carry forward)
    
    # Generate forecasts
    point_forecast = [_clip_nonnegative(level)] * horizon
    
    start_date = series.dates[-1] + timedelta(days=1)
    
    return ForecastResult(
        model='ses',
        horizon=horizon,
        start=start_date,
        point=point_forecast,
        status='ok',
        reason=''
    )
