from __future__ import annotations

from datetime import date

import pytest

from app.domain.forecasting import Fold
from app.domain.intervals import MIN_RESIDUALS, forecast_ranges


def fold(actual, forecast):
    return Fold(cutoff=date(2026, 1, 1), actual=actual, forecast=forecast)


def test_the_range_leaves_out_the_outer_errors_of_all_folds_together():
    # 24 errors from -12 to 11 at a forecast of 1, where the scale is 1. floor(25 * 0.08) = 2, so the second from each end.
    folds = [fold([1.0 + e for e in range(-12, 0)], [1.0] * 12), fold([1.0 + e for e in range(12)], [1.0] * 12)]
    assert forecast_ranges([1.0], folds) == [(0.0, 11.0)]  # 1 - 11 is clipped to zero, 1 + 10


def test_the_lower_end_and_the_scaling_of_each_error():
    # Two levels: 12 errors of n times 10 at 100 and 13 of n times 20 at 400 are the same whole numbers once scaled.
    folds = [fold([100.0 + 10 * e for e in range(-12, 0)], [100.0] * 12), fold([400.0 + 20 * e for e in range(13)], [400.0] * 13)]
    assert forecast_ranges([0.25], folds) == [(0.0, pytest.approx(11.25))]  # below 1 the scale stays 1
    assert forecast_ranges([400.0], folds) == [(pytest.approx(400 - 11 * 20), pytest.approx(400 + 11 * 20))]


def test_the_width_grows_with_the_square_root_of_the_forecast():
    folds = [fold([100.0 + e for e in range(-15, 16)], [100.0] * 31)]
    (low, high), (low4, high4) = forecast_ranges([100.0, 400.0], folds)
    assert (high4 - 400) == pytest.approx(2 * (high - 100))
    assert (400 - low4) == pytest.approx(2 * (100 - low))


def test_the_range_contains_the_forecast_even_when_every_error_has_one_sign():
    folds = [fold([20.0] * 30, [10.0] * 30)]
    low, high = forecast_ranges([10.0], folds)[0]
    assert low == 10 and high == pytest.approx(20)
    folds = [fold([5.0] * 30, [10.0] * 30)]
    low, high = forecast_ranges([10.0], folds)[0]
    assert low == pytest.approx(5) and high == 10


def test_days_that_were_not_observed_do_not_count():
    enough = [fold([1.0] * MIN_RESIDUALS + [None], [1.0] * (MIN_RESIDUALS + 1))]
    short = [fold([1.0] * (MIN_RESIDUALS - 1) + [None], [1.0] * MIN_RESIDUALS)]
    assert forecast_ranges([1.0, 0.0], enough) == [(1.0, 1.0), (0.0, 0.0)]
    assert forecast_ranges([1.0, 0.0], short) == [None, None]
    assert forecast_ranges([1.0], []) == [None]
