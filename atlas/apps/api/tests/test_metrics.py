import pytest
"""Tests for metrics domain functions."""

from app.domain.metrics import mae, wape, bias, mase, period_error, pinball_loss


class TestMAE:
    def test_mae_simple(self) -> None:
        actual = [1.0, 2.0, 3.0, 4.0]
        forecast = [1.5, 2.5, 2.5, 4.5]
        # |1-1.5| + |2-2.5| + |3-2.5| + |4-4.5| = 0.5+0.5+0.5+0.5 = 2.0 / 4 = 0.5
        assert mae(actual, forecast) == 0.5

    def test_mae_skips_none_actual(self) -> None:
        actual = [1.0, None, 3.0, 4.0]
        forecast = [1.5, 2.5, 2.5, 4.5]
        # Only 3 valid pairs: (1,1.5), (3,2.5), (4,4.5) -> 0.5+0.5+0.5 = 1.5 / 3 = 0.5
        assert mae(actual, forecast) == 0.5

    def test_mae_all_none_actual(self) -> None:
        actual = [None, None]
        forecast = [1.0, 2.0]
        # No valid pairs, should return 0 or handle gracefully
        result = mae(actual, forecast)
        assert result == 0.0


class TestWAPE:
    def test_wape_zero_denominator_returns_none(self) -> None:
        actual = [0.0, 0.0]
        forecast = [1.0, 1.0]
        assert wape(actual, forecast) is None

    def test_wape_known_value(self) -> None:
        actual = [10.0, 20.0, 30.0]
        forecast = [12.0, 18.0, 33.0]
        # Sum|A-F| = 2+2+3 = 7, Sum|A| = 60, WAPE = 7/60 ≈ 0.1167
        expected = 7.0 / 60.0
        assert abs(wape(actual, forecast) - expected) < 1e-9

    def test_wape_skips_none_actual(self) -> None:
        actual = [10.0, None, 30.0]
        forecast = [12.0, 100.0, 33.0]
        # Valid pairs: (10,12), (30,33) -> |10-12|+|30-33| = 5, sum actual = 40
        expected = 5.0 / 40.0
        assert abs(wape(actual, forecast) - expected) < 1e-9

    def test_wape_all_none_actual(self) -> None:
        actual = [None, None]
        forecast = [1.0, 2.0]
        assert wape(actual, forecast) is None


class TestBias:
    def test_bias_positive_when_overforecast(self) -> None:
        actual = [10.0, 20.0, 30.0]
        forecast = [15.0, 25.0, 35.0]  # All over by 5
        # Sum(F-A) = 15, Sum(A) = 60, Bias = 15/60 = 0.25
        assert bias(actual, forecast) == 0.25

    def test_bias_negative_when_underforecast(self) -> None:
        actual = [10.0, 20.0, 30.0]
        forecast = [5.0, 15.0, 25.0]  # All under by 5
        # Sum(F-A) = -15, Sum(A) = 60, Bias = -15/60 = -0.25
        assert bias(actual, forecast) == -0.25

    def test_bias_zero_denominator_returns_none(self) -> None:
        actual = [0.0, 0.0]
        forecast = [1.0, 2.0]
        assert bias(actual, forecast) is None

    def test_bias_skips_none_actual(self) -> None:
        actual = [10.0, None, 30.0]
        forecast = [15.0, 100.0, 25.0]
        # Valid: (10,15), (30,25) -> Sum(F-A) = 5 + (-5) = 0, Sum(A) = 40, Bias = 0
        assert bias(actual, forecast) == 0.0


class TestMASE:
    def test_mase_none_on_constant_training(self) -> None:
        actual = [10.0, 10.0, 10.0]
        forecast = [12.0, 8.0, 11.0]
        train = [5.0, 5.0, 5.0, 5.0]  # Constant -> scale = 0
        assert mase(actual, forecast, train, season=1) is None

    def test_mase_known_value(self) -> None:
        # Simple case: actual=[2,4,6], forecast=[3,3,7], train=[1,2,3,4] (season=1)
        # MAE = (1+1+1)/3 = 1
        # Scale = mean(|train[t] - train[t-1]|) = (1+1+1)/3 = 1
        # MASE = 1/1 = 1
        actual = [2.0, 4.0, 6.0]
        forecast = [3.0, 3.0, 7.0]
        train = [1.0, 2.0, 3.0, 4.0]
        assert mase(actual, forecast, train, season=1) == 1.0

    def test_mase_seasonal_scale(self) -> None:
        # Seasonal naive scale with season=2
        actual = [10.0, 20.0, 10.0]
        forecast = [12.0, 18.0, 11.0]
        train = [5.0, 15.0, 5.0, 15.0, 5.0]  # Seasonal pattern
        # MAE = (2+2+1)/3 = 5/3
        # Scale = mean(|train[t] - train[t-2]|) for t=2..4: |5-5|+|15-15|+|5-5| = 0 -> None
        result = mase(actual, forecast, train, season=2)
        assert result is None

    def test_mase_skips_none_actual(self) -> None:
        actual = [10.0, None, 30.0]
        forecast = [12.0, 100.0, 28.0]
        train = [5.0, 6.0, 7.0, 8.0]
        # Valid pairs: (10,12), (30,28) -> MAE = (2+2)/2 = 2
        # Scale = (1+1+1)/3 = 1
        # MASE = 2/1 = 2
        assert mase(actual, forecast, train, season=1) == 2.0


class TestPinballLoss:
    def test_pinball_loss_q90_known_value(self) -> None:
        # Pinball loss for q=0.9: L = (q-1)*(y-yhat) if y<yhat else q*(y-yhat)
        # actual=[10], forecast=[8] (under-forecast): y>yhat -> 0.9*(10-8) = 1.8
        actual = [10.0]
        forecast = [8.0]
        assert pinball_loss(actual, forecast, 0.9) == pytest.approx(1.8)

    def test_pinball_loss_q90_overforecast(self) -> None:
        # actual=[10], forecast=[12] (over-forecast): y<yhat -> (0.9-1)*(10-12) = -0.1*(-2) = 0.2
        actual = [10.0]
        forecast = [12.0]
        assert pinball_loss(actual, forecast, 0.9) == pytest.approx(0.2)

    def test_pinball_loss_q50_is_half_mae(self) -> None:
        # For q=0.5, pinball loss = 0.5 * |y - yhat|
        actual = [10.0, 20.0, 30.0]
        forecast = [12.0, 18.0, 33.0]
        # |10-12|=2, |20-18|=2, |30-33|=3 -> sum=7, mean=7/3, pinball=0.5*7/3=7/6
        expected = 0.5 * (2 + 2 + 3) / 3
        assert abs(pinball_loss(actual, forecast, 0.5) - expected) < 1e-9

    def test_pinball_loss_skips_none_actual(self) -> None:
        actual = [10.0, None, 30.0]
        forecast = [8.0, 100.0, 28.0]
        # Valid: (10,8) under -> 0.9*2=1.8; (30,28) under -> 0.9*2=1.8; mean=1.8
        assert pinball_loss(actual, forecast, 0.9) == pytest.approx(1.8)

    def test_pinball_loss_all_none_actual(self) -> None:
        actual = [None, None]
        forecast = [1.0, 2.0]
        # No valid pairs, return 0
        assert pinball_loss(actual, forecast, 0.5) == 0.0


def test_period_error_compares_totals_not_days() -> None:
    first = ([0.0, 6.0, None], [3.0, 3.0, 50.0])  # right in total, wrong on each day; the missing day counts nowhere
    second = ([2.0, 2.0], [3.0, 3.0])
    assert period_error([first, second]) == 2 / 10
    assert period_error([([0.0], [1.0])]) is None
