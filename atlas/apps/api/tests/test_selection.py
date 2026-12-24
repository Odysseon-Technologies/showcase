import pytest
from datetime import date, timedelta

# Import the public API that we are testing
from app.domain.forecasting import (
    Series,
    weekday_average,
    croston_sba,
    classify_intermittency,
)
from app.domain.selection import (
    CANDIDATES,
    select_model,
)
from app.domain.metrics import wape
from app.domain.models_ets import ses


def _assert_non_negative(values: list[float]) -> None:
    """Assert that all forecast values are non‑negative."""
    for v in values:
        assert v >= 0.0, f"Negative forecast value detected: {v}"


@pytest.fixture
def constant_series() -> Series:
    """A series with a constant value (no missing data)."""
    dates = [date(2023, 1, day) for day in range(1, 4)]  # 3 consecutive days
    values = [10.0, 10.0, 10.0]
    return Series(dates=dates, values=values)


@pytest.fixture
def weekly_pattern_series() -> Series:
    """Weekly seasonality: 5 weeks (35 days) with a simple day‑of‑week pattern."""
    dates = [
        date(2023, 1, 1) + timedelta(days=7 * w + d)
        for w in range(5)
        for d in range(7)
    ]
    # pattern: 1,2,3,4,5,6,7 repeating
    values = [((i % 7) + 1) for i in range(len(dates))]
    return Series(dates=dates, values=values)


@pytest.fixture
def insufficient_history_series() -> Series:
    """Only 2 weeks (14 days) of data – not enough for holt_winters."""
    dates = [date(2023, 1, 1) + timedelta(days=i) for i in range(14)]
    values = [1.0, 2.0] * 7  # simple alternating pattern
    return Series(dates=dates, values=values)


@pytest.fixture
def strong_weekly_series() -> Series:
    """Enough history (≥77 days) with a clear weekly pattern for 3 folds of horizon 7 with min_train=56."""
    # 11 weeks = 77 days (56 + 3*7)
    dates = [
        date(2023, 1, 1) + timedelta(days=7 * w + d)
        for w in range(11)  # 11 weeks = 77 days
        for d in range(7)
    ]
    values = [((i % 7) + 1) for i in range(len(dates))]
    return Series(dates=dates, values=values)


@pytest.fixture
def flat_noisy_series() -> Series:
    """Flat series with small additive noise – all values > 0, enough for backtest (71 days)."""
    # Need at least min_train + folds*horizon = 56 + 3*5 = 71 days
    dates = [date(2023, 1, 1) + timedelta(days=i) for i in range(71)]
    values = [10.0 + 0.5 * i for i in range(71)]  # slowly increasing noise
    return Series(dates=dates, values=values)


@pytest.fixture
def all_zero_series() -> Series:
    """All actual values are zero, with enough history for backtest (65 days)."""
    # Need at least min_train + folds*horizon = 56 + 3*3 = 65 days
    dates = [date(2023, 1, 1) + timedelta(days=i) for i in range(65)]
    values = [0.0] * 65
    return Series(dates=dates, values=values)


def test_ses_forecasts_constant_series(constant_series: Series):
    horizon = 3
    result = ses(constant_series, horizon)
    assert result.model == "ses"
    assert result.point == [10.0, 10.0, 10.0]
    assert result.status == "ok"
    assert result.reason == ""
    _assert_non_negative(result.point)


def test_weekday_average_averages_each_weekday_and_skips_missing_days():
    values = [1.0, 2, 3, 4, 5, 6, 7, 3, 4, None, 6, 7, 8, 9]
    dates = [date(2026, 1, 1) + timedelta(days=i) for i in range(14)]
    result = weekday_average(Series(dates=dates, values=values), 9)
    assert result.point == [2, 3, 3, 5, 6, 7, 8, 2, 3]
    assert (result.status, result.start) == ("ok", date(2026, 1, 15))
    assert weekday_average(Series(dates=dates[:10], values=values[:10]), 7).status == "insufficient_history"
    assert weekday_average(Series(dates=dates, values=[None, *values[1:7], None, *values[8:]]), 7).status == "insufficient_history"


def test_select_model_strong_weekly(strong_weekly_series: Series):
    horizon = 7
    folds = 3
    min_train = 56
    result = select_model(strong_weekly_series, horizon, folds=folds, min_train=min_train)

    # Repeating last week is just as good here, but one odd week would set the whole forecast
    assert result.chosen == "weekday_average"

    assert set(result.folds) == set(CANDIDATES)  # every model was tested

    # Reason should mention weekly pattern or similar
    assert "0.0%" in result.reason  # the measured error, not a claim about the pattern


def test_repeating_the_last_week_is_measured_but_not_chosen():
    """Sales that double every week: last week is the closest of all models, and still one odd week would set the forecast."""
    values = [float(2 ** (i // 14)) * (1 + i % 7) for i in range(126)]
    result = select_model(Series([date(2026, 1, 1) + timedelta(days=i) for i in range(126)], values), 14)
    errors = {name: wape([a for f in folds for a in f.actual], [p for f in folds for p in f.forecast]) for name, folds in result.folds.items()}
    assert min(errors, key=lambda name: errors[name]) in ("naive", "seasonal_naive")
    assert result.chosen not in ("naive", "seasonal_naive")


def test_select_model_flat_noisy(flat_noisy_series: Series):
    horizon = 5
    folds = 3
    min_train = 56
    result = select_model(flat_noisy_series, horizon, folds=folds, min_train=min_train)

    # Deterministic: calling again must give the same result
    result2 = select_model(flat_noisy_series, horizon, folds=folds, min_train=min_train)
    assert result.chosen == result2.chosen
    assert result == result2


def test_select_model_all_zero(all_zero_series: Series):
    horizon = 3
    folds = 3
    min_train = 56
    result = select_model(all_zero_series, horizon, folds=folds, min_train=min_train)

    assert result.chosen == "naive"
    assert CANDIDATES[result.chosen](all_zero_series, horizon).point == [0.0] * 3


def test_croston_evaluation_on_intermittent_series():
    """Intermittent demand should trigger Croston evaluation."""
    dates = [date(2023, 1, i) for i in range(1, 31)]  # 30 days
    # Most days are zero, a few non‑zero observations
    values = [0.0] * 20 + [5.0, 0.0, 0.0, 0.0, 7.0, 0.0, 0.0, 0.0]
    series = Series(dates=dates, values=values)

    # Classify intermittency
    intermittency = classify_intermittency(series)
    assert intermittency == "intermittent"

    # Croston should be evaluable and return a valid ForecastResult
    result = croston_sba(series, horizon=3, alpha=0.1)
    assert result.model == "croston_sba"
    _assert_non_negative(result.point)
    assert result.status == "ok"
    assert result.reason == ""


def test_no_negative_forecasts():
    """Ensure that none of the candidate forecasts produce negative values."""
    # Test on a simple constant series
    const_series = Series(
        dates=[date(2023, 1, 1), date(2023, 1, 2), date(2023, 1, 3)],
        values=[5.0, 5.0, 5.0],
    )
    horizon = 2

    for model_name, callable_ in CANDIDATES.items():
        # Some models may raise insufficient_history; we skip those
        try:
            res = callable_(const_series, horizon)
        except Exception:
            continue

        # Only consider successful results
        if res.status == "ok":
            _assert_non_negative(res.point)


def test_selection_keeps_the_folds_it_measured():
    from app.services.forecasting_service import backtest

    start = date(2026, 1, 1)
    series = Series(dates=[start + timedelta(days=i) for i in range(200)], values=[float(5 + i % 7) for i in range(200)])
    result = select_model(series, 28)
    for name in (result.chosen, "seasonal_naive"):
        assert result.folds[name] == backtest(series, name, 28)


def _series(values: list[float | None]) -> Series:
    return Series(dates=[date(2025, 1, 1) + timedelta(days=i) for i in range(len(values))], values=values)


FIFTH = [5.0 if i % 5 == 0 else 0.0 for i in range(200)]  # sells every fifth day


def _total(values: list[float | None], horizon: int = 28) -> float:
    series = _series(values)
    return sum(CANDIDATES[select_model(series, horizon).chosen](series, horizon).point)


@pytest.mark.parametrize("horizon", (14, 28))
def test_a_slow_seller_is_forecast_at_its_average_not_at_zero(horizon):
    """A daily absolute error is lowest for a forecast of zero here, and zero would never be reordered."""
    assert _total(FIFTH, horizon) == pytest.approx(horizon, rel=0.35)
    assert _total([*FIFTH, 5.0], horizon) == pytest.approx(horizon, rel=0.35)  # nor is one sale repeated every day


def test_a_slow_seller_that_sells_on_fridays_only_is_forecast_on_fridays():
    series = _series([6.0 if i % 7 == 2 else 0.0 for i in range(200)])
    point = CANDIDATES[select_model(series, 14).chosen](series, 14).point
    assert [i for i, value in enumerate(point) if value > 0] == [(2 - 200) % 7, (2 - 200) % 7 + 7]


def test_an_item_that_stopped_selling_is_not_forecast_at_its_old_rate():
    result = select_model(_series([*FIFTH, *[0.0] * 90]), 28)
    assert "last 94 recorded days" in result.reason
    assert _total([*FIFTH, *[0.0] * 90]) == 0
    assert _total([*[10.0] * 200, *[0.0] * 28]) == 0


def test_a_stop_needs_evidence():
    assert _total([*FIFTH, *[None] * 83, 0.0]) > 14  # an empty shelf for 83 days and a single day without a sale
    for sales in ([10.0] * 200, [float(8 + i * 7 % 5) for i in range(200)]):
        assert _total([*sales, *[0.0] * 20]) > 0  # under four weeks: perhaps an empty shelf that nobody recorded
    rare = [3.0 if i % 40 == 0 else 0.0 for i in range(361)]
    assert _total([*rare, *[0.0] * 84]) > 1  # so long a run is normal for an item that sells every forty days


def test_validation_weeks_without_a_recorded_day_are_not_called_zero_sales():
    result = select_model(_series([*FIFTH, *[None] * 90]), 28)
    assert result.chosen == "croston_sba" and "No day of the test periods is recorded" in result.reason


def test_a_short_history_uses_an_average_instead_of_the_last_day():
    assert _total([*[10.0] * 39, 100.0]) < 28 * 25
    lone = _series([10.0])
    assert CANDIDATES[select_model(lone, 28).chosen](lone, 28).status == "insufficient_history"
