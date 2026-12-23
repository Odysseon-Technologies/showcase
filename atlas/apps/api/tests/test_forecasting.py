"""Tests for forecasting domain functions."""

from datetime import date, timedelta
from app.domain.forecasting import (
    Series,
    naive,
    seasonal_naive,
    moving_average,
    croston_sba,
    classify_intermittency,
    rolling_origin_backtest,
)


def _make_series(values: list[float | None], start: date = date(2024, 1, 1)) -> Series:
    """Create a Series with consecutive daily dates."""
    dates = [start + timedelta(days=i) for i in range(len(values))]
    return Series(dates=dates, values=values)


class TestNaive:
    def test_naive_skips_missing(self) -> None:
        series = _make_series([1.0, 2.0, None])
        result = naive(series, horizon=3)
        assert result.status == "ok"
        assert result.point == [2.0, 2.0, 2.0]
        assert result.model == "naive"
        assert result.horizon == 3
        assert result.start == series.dates[-1] + timedelta(days=1)

    def test_naive_all_missing_insufficient(self) -> None:
        series = _make_series([None, None, None])
        result = naive(series, horizon=2)
        assert result.status == "insufficient_history"
        assert result.point == [0.0, 0.0]

    def test_naive_nonnegative_clip(self) -> None:
        series = _make_series([-5.0, -1.0])
        result = naive(series, horizon=2)
        assert result.point == [0.0, 0.0]


class TestSeasonalNaive:
    def test_seasonal_naive_reproduces_weekly_pattern(self) -> None:
        # 14 days = 2 full weeks, pattern repeats every 7 days
        values = [float(i % 7) for i in range(14)]  # 0,1,2,3,4,5,6,0,1,2,3,4,5,6
        series = _make_series(values)
        result = seasonal_naive(series, horizon=7, season=7)
        assert result.status == "ok"
        # Forecast should be the last week's values: 0,1,2,3,4,5,6
        assert result.point == [0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0]

    def test_seasonal_naive_insufficient_history(self) -> None:
        # 10 days < 2*season (14)
        values = [float(i % 7) for i in range(10)]
        series = _make_series(values)
        result = seasonal_naive(series, horizon=7, season=7)
        assert result.status == "insufficient_history"
        assert result.point == [0.0] * 7

    def test_seasonal_naive_with_missing_values(self) -> None:
        # 14 days with some missing, but enough non-missing for 2 seasons
        values = [1.0, None, 3.0, 4.0, 5.0, 6.0, 7.0,
                  8.0, 9.0, 10.0, 11.0, 12.0, 13.0, 14.0]
        series = _make_series(values)
        result = seasonal_naive(series, horizon=7, season=7)
        assert result.status == "ok"
        # Should use values from 7 days back: positions 7-13 -> 8,9,10,11,12,13,14
        assert result.point == [8.0, 9.0, 10.0, 11.0, 12.0, 13.0, 14.0]

    def test_seasonal_naive_nonnegative_clip(self) -> None:
        values = [-1.0] * 14
        series = _make_series(values)
        result = seasonal_naive(series, horizon=3, season=7)
        assert result.point == [0.0, 0.0, 0.0]


class TestMovingAverage:
    def test_moving_average_window(self) -> None:
        # 10 non-missing values, window=5
        values = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0]
        series = _make_series(values)
        result = moving_average(series, horizon=3, window=5)
        assert result.status == "ok"
        # Last 5 non-missing: 6,7,8,9,10 -> mean = 8.0
        assert result.point == [8.0, 8.0, 8.0]

    def test_moving_average_skips_missing(self) -> None:
        # 10 values with 3 missing, window=7 -> need 7 non-missing
        values = [1.0, None, 3.0, None, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0]
        series = _make_series(values)
        result = moving_average(series, horizon=2, window=7)
        assert result.status == "ok"
        # Non-missing: 1,3,5,6,7,8,9,10 (8 values), last 7: 3,5,6,7,8,9,10 -> mean = 48/7 ≈ 6.857
        expected = sum([3.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0]) / 7
        assert result.point == [expected, expected]

    def test_moving_average_insufficient_nonmissing(self) -> None:
        values = [1.0, None, 3.0, None, 5.0]  # Only 3 non-missing, need 7
        series = _make_series(values)
        result = moving_average(series, horizon=2, window=7)
        assert result.status == "insufficient_history"
        assert result.point == [0.0, 0.0]

    def test_moving_average_nonnegative_clip(self) -> None:
        values = [-10.0] * 10
        series = _make_series(values)
        result = moving_average(series, horizon=2, window=5)
        assert result.point == [0.0, 0.0]


class TestCrostonSBA:
    def test_croston_sba_intermittent_pattern(self) -> None:
        # Pattern: 0,0,3,0,0,3,0,0,3 (3 non-zero demands, spaced by 2 zeros)
        values = [0.0, 0.0, 3.0, 0.0, 0.0, 3.0, 0.0, 0.0, 3.0]
        series = _make_series(values)
        result = croston_sba(series, horizon=4, alpha=0.1)
        assert result.status == "ok"
        # Should give positive flat forecast near 1 (3 demand every 3 periods = 1 per period)
        assert all(p > 0 for p in result.point)
        assert all(abs(p - 1.0) < 0.5 for p in result.point)  # Near 1.0

    def test_croston_sba_insufficient_nonzero(self) -> None:
        # Only 1 non-zero demand
        values = [0.0, 0.0, 3.0, 0.0, 0.0]
        series = _make_series(values)
        result = croston_sba(series, horizon=3, alpha=0.1)
        assert result.status == "insufficient_history"
        assert result.point == [0.0, 0.0, 0.0]

    def test_croston_sba_nonnegative_clip(self) -> None:
        # Should not produce negative forecasts
        values = [0.0, 0.0, 3.0, 0.0, 0.0, 3.0]
        series = _make_series(values)
        result = croston_sba(series, horizon=3, alpha=0.1)
        assert all(p >= 0 for p in result.point)


class TestClassifyIntermittency:
    def test_classify_smooth(self) -> None:
        # Steady demand: all non-zero, low variation
        values = [10.0] * 20
        series = _make_series(values)
        assert classify_intermittency(series) == "smooth"

    def test_classify_intermittent(self) -> None:
        # Mostly zeros, but regular non-zero intervals (low CV^2)
        # ADI > 1.32, CV^2 <= 0.49
        values = [0.0, 0.0, 5.0, 0.0, 0.0, 5.0, 0.0, 0.0, 5.0, 0.0, 0.0, 5.0]
        series = _make_series(values)
        result = classify_intermittency(series)
        assert result in ("intermittent", "lumpy")

    def test_classify_lumpy(self) -> None:
        # High ADI and high CV^2
        values = [0.0, 0.0, 10.0, 0.0, 0.0, 1.0, 0.0, 0.0, 20.0, 0.0, 0.0, 0.5]
        series = _make_series(values)
        result = classify_intermittency(series)
        assert result in ("intermittent", "lumpy", "erratic")

    def test_classify_erratic(self) -> None:
        # Low ADI (frequent demand) but high CV^2
        values = [1.0, 10.0, 0.5, 8.0, 2.0, 12.0, 0.8, 9.0, 1.5, 11.0]
        series = _make_series(values)
        result = classify_intermittency(series)
        assert result in ("erratic", "lumpy")


class TestRollingOriginBacktest:
    def test_backtest_folds_increasing_cutoffs(self) -> None:
        # 100 days of data, horizon=7, folds=3, min_train=56
        values = [float(i % 10) for i in range(100)]
        series = _make_series(values)
        folds = rolling_origin_backtest(series, naive, horizon=7, folds=3, min_train=56)
        assert len(folds) == 3
        # Cutoffs should be in increasing order (earliest to latest)
        cutoffs = [f.cutoff for f in folds]
        assert cutoffs == sorted(cutoffs)
        # Each fold's actual should be horizon length
        for fold in folds:
            assert len(fold.actual) == 7
            assert len(fold.forecast) == 7

    def test_backtest_no_leakage(self) -> None:
        # Create series where values after cutoff would change naive forecast if leaked
        # First 70 days: value=1, last 30 days: value=100
        # Changing every value on or after a fold's cutoff must not change that fold's forecast.
        values = [float(i % 5 + 1) for i in range(100)]
        folds = rolling_origin_backtest(_make_series(values), naive, horizon=10, folds=2, min_train=56)
        first_cutoff_pos = 100 - 2 * 10
        tampered = values[:first_cutoff_pos] + [999.0] * (100 - first_cutoff_pos)
        folds_t = rolling_origin_backtest(_make_series(tampered), naive, horizon=10, folds=2, min_train=56)
        assert folds_t[0].forecast == folds[0].forecast, "Leakage detected: forecast uses values after the cutoff"
        assert folds_t[0].cutoff == folds[0].cutoff

    def test_backtest_uses_fewer_folds_when_the_history_is_short(self) -> None:
        for days, folds in ((50, 0), (62, 0), (63, 1), (70, 2), (77, 3), (200, 3)):
            assert len(rolling_origin_backtest(_make_series([1.0] * days), naive, horizon=7, folds=3, min_train=56)) == folds

    def test_backtest_fold_structure(self) -> None:
        values = [float(i) for i in range(80)]
        series = _make_series(values)
        folds = rolling_origin_backtest(series, naive, horizon=5, folds=2, min_train=56)
        assert len(folds) == 2
        for fold in folds:
            assert isinstance(fold.cutoff, date)
            assert isinstance(fold.actual, list)
            assert isinstance(fold.forecast, list)
            assert len(fold.actual) == 5
            assert len(fold.forecast) == 5
            # Training data ends before cutoff
            train_end = fold.cutoff - timedelta(days=1)
            assert train_end < fold.cutoff


def test_croston_counts_each_demand_and_interval_once():
    from datetime import date, timedelta

    import pytest

    from app.domain.forecasting import Series, croston_sba

    values = [4.0, 0.0, 8.0, 0.0, 0.0, 6.0]
    start = date(2026, 1, 1)
    result = croston_sba(Series(dates=[start + timedelta(days=i) for i in range(len(values))], values=values), 2, alpha=0.5)
    # sizes: 4 -> 6 -> 6; intervals: 2 -> 2.5; SBA factor 1 - 0.5 / 2
    assert result.point == pytest.approx([0.75 * 6 / 2.5] * 2)


def test_empty_series_is_insufficient_history_not_a_crash():
    from app.domain.forecasting import Series, croston_sba, moving_average, naive, seasonal_naive

    for model in (naive, seasonal_naive, moving_average, croston_sba):
        assert model(Series(dates=[], values=[]), 7).status == "insufficient_history"


def test_a_model_that_declines_is_not_scored():
    """Every Monday is out of stock, so the weekly model has no value to repeat."""
    from app.services.forecasting_service import backtest

    start = date(2026, 1, 5)
    series = Series(dates=[start + timedelta(days=i) for i in range(200)], values=[None if i % 7 == 0 else 5.0 for i in range(200)])
    assert backtest(series, "seasonal_naive", 28) == []
    assert len(backtest(series, "naive", 28)) == 3


def test_stockout_days_do_not_slow_the_pace():
    """A sale every second recorded day. Ten missing days in between are no days without demand."""
    from app.domain.forecasting import classify_intermittency, croston_sba

    steady = [4.0, 0.0] * 10
    gap = _make_series(steady + [None] * 10 + steady)
    assert croston_sba(gap, 1).point == croston_sba(_make_series(steady * 2), 1).point
    daily = _make_series([4.0] * 10 + [None] * 90 + [4.0] * 10)
    assert classify_intermittency(daily) == "smooth"
