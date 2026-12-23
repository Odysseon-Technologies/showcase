from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.domain.inventory import Inbound, SupplierTerms
from app.domain.forecasting import ForecastResult
from app.domain.planning import (
    PlanItem,
    PlanLine,
    plan_item,
    plan,
)


def make_terms(
    lead_time_days: int = 3,
    review_interval_days: int = 1,
    pack_qty: int = 6,
    moq: int = 12,
    unit_cost: str = "28",
    currency: str = "INR",
) -> SupplierTerms:
    return SupplierTerms(
        lead_time_days=lead_time_days,
        review_interval_days=review_interval_days,
        pack_qty=pack_qty,
        moq=moq,
        unit_cost=Decimal(unit_cost),
        currency=currency,
    )


def make_forecast(
    points: list[float],
    status: str = "ok",
    start: date | None = None,
) -> ForecastResult:
    if start is None:
        start = date(2023, 1, 1)
    return ForecastResult(
        model="test",
        horizon=len(points),
        start=start,
        point=points,
        status=status,
        reason="",
    )


def test_golden_path_order_recommendation():
    """Golden scenario matching the arithmetic fixture in the spec."""
    planning_date = date(2023, 1, 1)
    # Forecast: 10 units per day for 4 days => demand 40 over protection period.
    forecast = make_forecast([10.0, 10.0, 10.0, 10.0])
    # Service buffer = 0.8 * mean daily forecast (10) = 8
    service_buffer_days = 0.8

    terms = make_terms()
    inbound = [
        Inbound(qty=12, arrival=planning_date + timedelta(days=2))  # inside horizon
    ]

    item = PlanItem(
        sku_code="SKU1",
        location_code="LOC1",
        on_hand=20,
        reserved=4,
        inbound=inbound,
        terms=terms,
        forecast=forecast,
        forecast_error=0.2,
        snapshot_date=planning_date,
        planning_date=planning_date,
    )

    line: PlanLine = plan_item(item, service_buffer_days=service_buffer_days)

    # Verify status and quantitative fields
    assert line.status == "order"
    assert line.order_qty == 24  # rounded up to pack 6, MOQ satisfied
    assert line.cost == Decimal("672")  # 24 * 28
    assert line.currency == "INR"
    assert line.position == 28  # usable on‑hand 16 + inbound 12
    assert line.target_stock == Decimal("48")  # demand 40 + buffer 8

    # Days of cover = usable stock / mean daily forecast = 16 / 10; inbound is not cover until it arrives.
    assert pytest.approx(line.days_of_cover, rel=1e-3) == 1.6

    # Confidence should be normal because wape < 0.5
    assert line.confidence == "normal"

    # Reasons must mention the order quantity and pack size
    reason_text = " ".join(line.reasons).lower()
    assert "24" in reason_text
    assert "pack 6" in reason_text

    # 16 usable units at 10 a day run short on day 2; the inbound lands on day 3.
    assert line.expected_shortage_date == planning_date + timedelta(days=1)
    assert line.flags == ["late_inbound"]


def test_withheld_no_supplier_terms():
    planning_date = date(2023, 1, 1)
    forecast = make_forecast([5.0, 5.0, 5.0])
    item = PlanItem(
        sku_code="SKU2",
        location_code="LOC2",
        on_hand=10,
        reserved=0,
        inbound=[],
        terms=None,  # missing supplier terms
        forecast=forecast,
        forecast_error=0.1,
        snapshot_date=planning_date,
        planning_date=planning_date,
    )
    line = plan_item(item)
    assert line.status == "withheld"
    assert any("no supplier terms" in r.lower() for r in line.reasons)
    assert line.flags == []


def test_withheld_insufficient_history():
    planning_date = date(2023, 1, 1)
    forecast = make_forecast([1.0, 2.0], status="insufficient_history")
    terms = make_terms()
    item = PlanItem(
        sku_code="SKU3",
        location_code="LOC3",
        on_hand=5,
        reserved=0,
        inbound=[],
        terms=terms,
        forecast=forecast,
        forecast_error=0.3,
        snapshot_date=planning_date,
        planning_date=planning_date,
    )
    line = plan_item(item)
    assert line.status == "withheld"
    assert any("insufficient history" in r.lower() for r in line.reasons)
    assert line.flags == []


def test_withheld_stale_snapshot():
    planning_date = date(2023, 1, 5)
    snapshot_date = planning_date - timedelta(days=3)  # older than default stale_after_days=2
    forecast = make_forecast([3.0, 3.0, 3.0])
    terms = make_terms()
    item = PlanItem(
        sku_code="SKU4",
        location_code="LOC4",
        on_hand=15,
        reserved=0,
        inbound=[],
        terms=terms,
        forecast=forecast,
        forecast_error=0.2,
        snapshot_date=snapshot_date,
        planning_date=planning_date,
    )
    line = plan_item(item)
    assert line.status == "withheld"
    assert "stale_snapshot" in line.flags
    assert any("stale snapshot" in r.lower() for r in line.reasons)


def test_late_inbound_flagged():
    planning_date = date(2023, 1, 1)
    # Forecast 10 per day for 4 days => demand 40
    forecast = make_forecast([10.0, 10.0, 10.0, 10.0])
    terms = make_terms()
    # Inbound arrives after the protection period (day 5) – too late to prevent shortage
    inbound = [
        Inbound(qty=30, arrival=planning_date + timedelta(days=5))
    ]
    item = PlanItem(
        sku_code="SKU5",
        location_code="LOC5",
        on_hand=5,   # insufficient to meet first day's demand
        reserved=0,
        inbound=inbound,
        terms=terms,
        forecast=forecast,
        forecast_error=0.1,
        snapshot_date=planning_date,
        planning_date=planning_date,
    )
    line = plan_item(item)
    # Order should still be recommended, but a late inbound flag must appear
    assert line.status == "order"
    assert "late_inbound" in line.flags
    # Expected shortage date should be the first day (planning_date) because on‑hand < demand
    assert line.expected_shortage_date == planning_date


def test_zero_forecast_results_in_no_order():
    planning_date = date(2023, 1, 1)
    forecast = make_forecast([0.0, 0.0, 0.0])
    terms = make_terms()
    item = PlanItem(
        sku_code="SKU6",
        location_code="LOC6",
        on_hand=100,
        reserved=0,
        inbound=[],
        terms=terms,
        forecast=forecast,
        forecast_error=0.0,
        snapshot_date=planning_date,
        planning_date=planning_date,
    )
    line = plan_item(item)
    assert line.status == "no_order"
    assert line.order_qty == 0
    assert line.cost is None
    assert line.days_of_cover is None  # mean daily forecast is zero


def test_plan_sorting_by_shortage_date_then_cost():
    planning_date = date(2023, 1, 1)

    # Item A: shortage on day 1, cost 500
    forecast_a = make_forecast([10.0, 10.0, 10.0, 10.0])
    terms_a = make_terms(unit_cost="20")  # higher unit cost
    inbound_a = []  # no inbound
    item_a = PlanItem(
        sku_code="A",
        location_code="L1",
        on_hand=5,
        reserved=0,
        inbound=inbound_a,
        terms=terms_a,
        forecast=forecast_a,
        forecast_error=0.1,
        snapshot_date=planning_date,
        planning_date=planning_date,
    )

    # Item B: shortage on day 2, lower cost
    forecast_b = make_forecast([5.0, 5.0, 5.0, 5.0])
    terms_b = make_terms(unit_cost="10")
    inbound_b = []  # no inbound
    item_b = PlanItem(
        sku_code="B",
        location_code="L2",
        on_hand=20,
        reserved=0,
        inbound=inbound_b,
        terms=terms_b,
        forecast=forecast_b,
        forecast_error=0.1,
        snapshot_date=planning_date,
        planning_date=planning_date,
    )

    # Item C: no shortage, should appear after the others
    forecast_c = make_forecast([1.0, 1.0, 1.0, 1.0])
    terms_c = make_terms(unit_cost="5")
    inbound_c = []
    item_c = PlanItem(
        sku_code="C",
        location_code="L3",
        on_hand=100,
        reserved=0,
        inbound=inbound_c,
        terms=terms_c,
        forecast=forecast_c,
        forecast_error=0.1,
        snapshot_date=planning_date,
        planning_date=planning_date,
    )

    lines = plan([item_a, item_b, item_c])

    # Verify ordering: A (earliest shortage), B (next shortage), C (no shortage)
    assert [ln.sku_code for ln in lines] == ["A", "B", "C"]

    # Within same shortage date, cheaper cost should come first – not exercised here
    # but we assert that cost ordering works by swapping costs and re‑checking.
    # Create two items with same shortage date but different costs.
    forecast_same = make_forecast([10.0, 10.0, 10.0, 10.0])
    cheap_terms = make_terms(unit_cost="5")
    expensive_terms = make_terms(unit_cost="15")
    cheap_item = PlanItem(
        sku_code="D",
        location_code="L4",
        on_hand=0,
        reserved=0,
        inbound=[],
        terms=cheap_terms,
        forecast=forecast_same,
        forecast_error=0.1,
        snapshot_date=planning_date,
        planning_date=planning_date,
    )
    expensive_item = PlanItem(
        sku_code="E",
        location_code="L5",
        on_hand=0,
        reserved=0,
        inbound=[],
        terms=expensive_terms,
        forecast=forecast_same,
        forecast_error=0.1,
        snapshot_date=planning_date,
        planning_date=planning_date,
    )
    sorted_lines = plan([expensive_item, cheap_item])
    assert [ln.sku_code for ln in sorted_lines] == ["D", "E"]


def _item(inbound: list[Inbound], on_hand: int = 15) -> PlanItem:
    day = date(2023, 1, 1)
    return PlanItem(
        sku_code="SKU1", location_code="LOC1", on_hand=on_hand, reserved=0, inbound=inbound, terms=make_terms(),
        forecast=make_forecast([10.0] * 4), forecast_error=0.2, snapshot_date=day, planning_date=day,
    )


def test_inbound_inside_window_but_after_shortage_is_flagged_late():
    line = plan_item(_item([Inbound(qty=40, arrival=date(2023, 1, 4))]))
    assert line.expected_shortage_date is not None
    assert line.expected_shortage_date < date(2023, 1, 4)
    assert "late_inbound" in line.flags


def test_overdue_inbound_is_reported_and_not_counted_as_supply():
    line = plan_item(_item([Inbound(qty=40, arrival=date(2022, 12, 20))]))
    assert line.position == 15
    assert "overdue_inbound" in line.flags
    assert any("40 inbound units" in r for r in line.reasons)


def test_an_item_without_recent_sales_warns_about_an_empty_shelf():
    day = date(2026, 1, 1)
    forecast = ForecastResult("naive", 4, day, [0.0] * 4, "ok", "Nothing sold on the last 60 recorded days.")

    def line(on_hand: int) -> PlanLine:
        return plan_item(PlanItem(sku_code="A", location_code="W", on_hand=on_hand, reserved=0, inbound=[], terms=make_terms(), forecast=forecast,
                                  forecast_error=0.2, snapshot_date=day, planning_date=day))

    empty, stocked = line(0), line(5)
    assert empty.status == stocked.status == "no_order" and empty.flags == stocked.flags == ["no_recent_sales"]
    assert any("last 60 recorded days" in r for r in stocked.reasons)
    assert any("shelf is empty" in r for r in empty.reasons) and not any("shelf is empty" in r for r in stocked.reasons)


def test_more_reserved_than_in_stock_is_explained():
    item = replace(_item([], on_hand=5), reserved=8)
    line = plan_item(item)
    assert line.position == -3
    assert "8 units are reserved but only 5 are usable. The missing 3 count as need." in line.reasons


def test_demand_that_this_order_comes_too_late_for_is_named():
    """Nothing in stock, 10 a day, 3 days of lead time: 30 units of the need pass before the order can arrive."""
    late = "fall on days when the stock has run out and this order cannot have arrived yet"
    line = plan_item(_item([], on_hand=0))
    assert any(late in reason and reason.startswith("About ") for reason in line.reasons)
    assert not any(late in reason for reason in plan_item(_item([], on_hand=10_000)).reasons)
