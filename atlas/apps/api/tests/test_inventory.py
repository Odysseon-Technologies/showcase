import pytest
from datetime import date, timedelta
from decimal import Decimal

from app.domain.inventory import (
    Inbound,
    SupplierTerms,
    compute_inventory_position,
    protection_period_days,
    recommend_order,
    project_inventory,
    DayProjection,
    first_shortage_date,
)


class TestComputeInventoryPosition:
    def test_golden_fixture_position(self):
        planning_date = date(2024, 1, 1)
        protection_end = planning_date + timedelta(days=10)  # arbitrary, just need inbound within
        inbound = [Inbound(qty=12, arrival=planning_date + timedelta(days=5))]
        position = compute_inventory_position(
            on_hand=20,
            reserved=4,
            inbound=inbound,
            planning_date=planning_date,
            protection_end=protection_end,
            unusable=0,
        )
        assert position == 28  # 20 - 4 + 12

    def test_inbound_after_protection_end_excluded(self):
        planning_date = date(2024, 1, 1)
        protection_end = planning_date + timedelta(days=5)
        inbound = [Inbound(qty=12, arrival=protection_end + timedelta(days=1))]
        position = compute_inventory_position(
            on_hand=20,
            reserved=4,
            inbound=inbound,
            planning_date=planning_date,
            protection_end=protection_end,
            unusable=0,
        )
        assert position == 16  # 20 - 4, inbound excluded

    def test_unusable_deducted(self):
        planning_date = date(2024, 1, 1)
        protection_end = planning_date + timedelta(days=10)
        inbound = [Inbound(qty=12, arrival=planning_date + timedelta(days=5))]
        position = compute_inventory_position(
            on_hand=20,
            reserved=4,
            inbound=inbound,
            planning_date=planning_date,
            protection_end=protection_end,
            unusable=2,
        )
        assert position == 26  # 20 - 2 - 4 + 12

    def test_negative_on_hand_raises(self):
        with pytest.raises(ValueError):
            compute_inventory_position(
                on_hand=-1,
                reserved=0,
                inbound=[],
                planning_date=date(2024, 1, 1),
                protection_end=date(2024, 1, 10),
            )

    def test_negative_reserved_raises(self):
        with pytest.raises(ValueError):
            compute_inventory_position(
                on_hand=10,
                reserved=-1,
                inbound=[],
                planning_date=date(2024, 1, 1),
                protection_end=date(2024, 1, 10),
            )

    def test_negative_unusable_raises(self):
        with pytest.raises(ValueError):
            compute_inventory_position(
                on_hand=10,
                reserved=0,
                inbound=[],
                planning_date=date(2024, 1, 1),
                protection_end=date(2024, 1, 10),
                unusable=-1,
            )

    def test_negative_inbound_qty_raises(self):
        with pytest.raises(ValueError):
            compute_inventory_position(
                on_hand=10,
                reserved=0,
                inbound=[Inbound(qty=-5, arrival=date(2024, 1, 5))],
                planning_date=date(2024, 1, 1),
                protection_end=date(2024, 1, 10),
            )


class TestProtectionPeriodDays:
    def test_sum_of_lead_time_and_review_interval(self):
        terms = SupplierTerms(
            lead_time_days=7,
            review_interval_days=3,
            pack_qty=6,
            moq=12,
            unit_cost=Decimal("28"),
            currency="INR",
        )
        assert protection_period_days(terms) == 10


class TestRecommendOrder:
    def test_golden_fixture_recommendation(self):
        terms = SupplierTerms(
            lead_time_days=7,
            review_interval_days=3,
            pack_qty=6,
            moq=12,
            unit_cost=Decimal("28"),
            currency="INR",
        )
        position = 28
        expected_demand = Decimal("40")
        safety_buffer = Decimal("8")
        rec = recommend_order(position, expected_demand, safety_buffer, terms)
        assert rec.target_stock == Decimal("48")
        assert rec.raw_qty == Decimal("20")
        assert rec.order_qty == 24
        assert rec.cost == Decimal("672")
        assert rec.currency == "INR"
        assert isinstance(rec.reasons, list)

    def test_zero_raw_order_results_in_zero_order_moq_not_applied(self):
        terms = SupplierTerms(
            lead_time_days=7,
            review_interval_days=3,
            pack_qty=6,
            moq=12,
            unit_cost=Decimal("28"),
            currency="INR",
        )
        position = 50
        expected_demand = Decimal("40")
        safety_buffer = Decimal("8")
        rec = recommend_order(position, expected_demand, safety_buffer, terms)
        assert rec.raw_qty == Decimal("0")
        assert rec.order_qty == 0
        assert rec.cost == Decimal("0")

    def test_raw_below_moq_then_pack_rounding(self):
        # raw=5, moq=12, pack=5 -> order = max(5,12)=12 rounded up to multiple of 5 -> 15
        terms = SupplierTerms(
            lead_time_days=7,
            review_interval_days=3,
            pack_qty=5,
            moq=12,
            unit_cost=Decimal("10"),
            currency="USD",
        )
        position = 43
        expected_demand = Decimal("40")
        safety_buffer = Decimal("8")
        rec = recommend_order(position, expected_demand, safety_buffer, terms)
        # target = 48, position = 43 -> raw = 5
        assert rec.raw_qty == Decimal("5")
        assert rec.order_qty == 15
        assert rec.cost == Decimal("150")

    def test_raw_exact_multiple_of_pack_no_extra_rounding(self):
        terms = SupplierTerms(
            lead_time_days=7,
            review_interval_days=3,
            pack_qty=6,
            moq=12,
            unit_cost=Decimal("10"),
            currency="USD",
        )
        position = 36
        expected_demand = Decimal("40")
        safety_buffer = Decimal("8")
        rec = recommend_order(position, expected_demand, safety_buffer, terms)
        # target = 48, position = 36 -> raw = 12, moq=12, pack=6 -> order = 12
        assert rec.raw_qty == Decimal("12")
        assert rec.order_qty == 12
        assert rec.cost == Decimal("120")


class TestProjectInventory:
    def test_late_inbound_shortage_before_arrival(self):
        planning_date = date(2024, 1, 1)
        start_available = 10
        daily_demand = [Decimal("5")] * 6  # 6 days
        inbound = [Inbound(qty=30, arrival=planning_date + timedelta(days=3))]  # arrives day 3 (0-based index 3)
        projection = project_inventory(start_available, daily_demand, inbound, planning_date)
        # Day 0: opening 10, demand 5 -> closing 5
        # Day 1: opening 5, demand 5 -> closing 0
        # Day 2: opening 0, demand 5 -> closing 0, shortage 5
        # Day 3: opening 0, arrivals 30, demand 5 -> closing 25
        # Day 4: opening 25, demand 5 -> closing 20
        # Day 5: opening 20, demand 5 -> closing 15
        assert len(projection) == 6
        # Check first shortage date
        assert first_shortage_date(projection) == planning_date + timedelta(days=2)
        # Check closing never negative
        for day in projection:
            assert day.closing >= 0
            assert day.shortage_units >= 0
        # Specific checks
        assert projection[0].closing == 5
        assert projection[1].closing == 0
        assert projection[2].closing == 0
        assert projection[2].shortage_units == 5
        assert projection[3].arrivals == 30
        assert projection[3].closing == 25

    def test_no_shortage_when_sufficient_stock(self):
        planning_date = date(2024, 1, 1)
        start_available = 100
        daily_demand = [Decimal("10")] * 5
        inbound = []
        projection = project_inventory(start_available, daily_demand, inbound, planning_date)
        assert first_shortage_date(projection) is None
        for day in projection:
            assert day.shortage_units == 0

    def test_multiple_inbound_same_day(self):
        planning_date = date(2024, 1, 1)
        start_available = 0
        daily_demand = [Decimal("10")] * 3
        inbound = [
            Inbound(qty=5, arrival=planning_date + timedelta(days=1)),
            Inbound(qty=10, arrival=planning_date + timedelta(days=1)),
        ]
        projection = project_inventory(start_available, daily_demand, inbound, planning_date)
        # Day 0: opening 0, demand 10 -> closing 0, shortage 10
        # Day 1: opening 0, arrivals 15, demand 10 -> closing 5
        # Day 2: opening 5, demand 10 -> closing 0, shortage 5
        assert projection[0].shortage_units == 10
        assert projection[1].arrivals == 15
        assert projection[1].closing == 5
        assert projection[2].shortage_units == 5

    def test_zero_demand(self):
        planning_date = date(2024, 1, 1)
        start_available = 10
        daily_demand = [Decimal("0")] * 3
        inbound = []
        projection = project_inventory(start_available, daily_demand, inbound, planning_date)
        for day in projection:
            assert day.closing == 10
            assert day.shortage_units == 0

    def test_fractions_add_up_instead_of_rounding_every_day(self):
        projection = project_inventory(10, [Decimal("0.3")] * 28, [], date(2024, 1, 1))  # 8.4 units in total
        assert first_shortage_date(projection) is None
        assert projection[-1].closing == 1

    def test_empty_demand_list(self):
        planning_date = date(2024, 1, 1)
        start_available = 10
        daily_demand = []
        inbound = []
        projection = project_inventory(start_available, daily_demand, inbound, planning_date)
        assert projection == []


class TestFirstShortageDate:
    def test_returns_none_when_no_shortage(self):
        planning_date = date(2024, 1, 1)
        projection = [
            DayProjection(date=planning_date, opening=10, arrivals=0, demand=Decimal("5"), closing=5, shortage_units=0),
            DayProjection(date=planning_date + timedelta(days=1), opening=5, arrivals=0, demand=Decimal("5"), closing=0, shortage_units=0),
        ]
        assert first_shortage_date(projection) is None

    def test_returns_first_date_with_shortage(self):
        planning_date = date(2024, 1, 1)
        projection = [
            DayProjection(date=planning_date, opening=10, arrivals=0, demand=Decimal("5"), closing=5, shortage_units=0),
            DayProjection(date=planning_date + timedelta(days=1), opening=5, arrivals=0, demand=Decimal("10"), closing=0, shortage_units=5),
            DayProjection(date=planning_date + timedelta(days=2), opening=0, arrivals=0, demand=Decimal("5"), closing=0, shortage_units=5),
        ]
        assert first_shortage_date(projection) == planning_date + timedelta(days=1)


def test_an_arrival_after_the_last_protected_day_is_not_supply():
    """Lead 3 + review 1 protects days 0 to 3. A delivery on day 4 cannot serve them."""
    from app.domain.forecasting import ForecastResult
    from app.domain.inventory import SupplierTerms
    from app.domain.planning import PlanItem, plan_item

    start = date(2026, 2, 1)

    def position(day: int) -> int | None:
        return plan_item(PlanItem(
            sku_code="S", location_code="L", on_hand=10, reserved=0, inbound=[Inbound(12, start + timedelta(days=day))],
            terms=SupplierTerms(3, 1, 1, 0, Decimal(1), "INR"), forecast=ForecastResult("naive", 28, start, [5.0] * 28, "ok", ""),
            forecast_error=0.2, snapshot_date=start, planning_date=start), service_buffer_days=0).position

    assert (position(3), position(4)) == (22, 10)
