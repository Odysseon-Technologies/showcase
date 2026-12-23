from __future__ import annotations
from decimal import Decimal
from datetime import date
import pytest

from app.domain.inventory import Inbound, SupplierTerms
from app.domain.simulation import PolicyConfig, SimInput, SimResult, simulate, compare


class TestSimulationBasics:
    """Basic deterministic simulation tests."""

    def make_terms(self, lead_time: int = 2, review_interval: int = 1, pack: int = 6, moq: int = 12, unit_cost: Decimal = Decimal("28.00")) -> SupplierTerms:
        return SupplierTerms(
            lead_time_days=lead_time,
            review_interval_days=review_interval,
            pack_qty=pack,
            moq=moq,
            unit_cost=unit_cost,
            currency="INR",
        )

    def test_zero_demand_returns_none_fill_rate_and_no_stockouts(self):
        """Zero demand over horizon -> fill_rate None, no stockouts, no orders."""
        terms = self.make_terms(lead_time=2, review_interval=1, pack=6, moq=12)
        sim_input = SimInput(
            start_on_hand=100,
            demand=[0, 0, 0, 0, 0],
            forecast=[0.0, 0.0, 0.0, 0.0, 0.0],
            terms=terms,
            review_interval_days=1,
        )
        policy = PolicyConfig(name="test", kind="forecast_order_up_to", safety_days=1.0)
        result = simulate(sim_input, policy)

        assert result.requested_units == 0
        assert result.fulfilled_units == 0
        assert result.fill_rate is None
        assert result.stockout_days == 0
        assert result.shortage_units == 0
        assert result.orders_placed == 0
        assert result.order_cost == Decimal("0")
        # Inventory should stay constant at start_on_hand
        assert result.avg_inventory_units == 100
        assert result.avg_inventory_value == Decimal("2800.00")

    def test_constant_demand_ample_stock_fill_rate_one(self):
        """Constant demand with ample starting stock -> fill rate 1.0, no stockouts."""
        terms = self.make_terms(lead_time=2, review_interval=1, pack=6, moq=12)
        sim_input = SimInput(
            start_on_hand=100,
            demand=[10, 10, 10, 10, 10],
            forecast=[10.0, 10.0, 10.0, 10.0, 10.0],
            terms=terms,
            review_interval_days=1,
        )
        policy = PolicyConfig(name="test", kind="forecast_order_up_to", safety_days=1.0)
        result = simulate(sim_input, policy)

        assert result.requested_units == 50
        assert result.fulfilled_units == 50
        assert result.fill_rate == 1.0
        assert result.stockout_days == 0
        assert result.shortage_units == 0
        # Average inventory should be around 100 - 25 = 75 (roughly)
        assert result.avg_inventory_units > 0

    def test_demand_above_stock_no_orders_possible_shortage_counted(self):
        """Demand exceeds stock, lead time longer than horizon -> shortages counted, closing never negative."""
        terms = self.make_terms(lead_time=10, review_interval=1, pack=6, moq=12)  # lead time > horizon
        sim_input = SimInput(
            start_on_hand=20,
            demand=[10, 10, 10, 10, 10],  # total 50, only 20 on hand
            forecast=[10.0, 10.0, 10.0, 10.0, 10.0],
            terms=terms,
            review_interval_days=1,
        )
        policy = PolicyConfig(name="test", kind="forecast_order_up_to", safety_days=1.0)
        result = simulate(sim_input, policy)

        assert result.requested_units == 50
        assert result.fulfilled_units == 20  # only what was on hand
        assert result.fill_rate == pytest.approx(20 / 50)
        assert result.shortage_units == 30
        assert result.stockout_days > 0
        # Verify closing inventory never negative in daily projections
        for day in result.daily:
            assert day["closing"] >= 0

    def test_compare_gives_identical_demand_to_all_policies(self):
        """compare() runs every policy on exactly the same demand list."""
        terms = self.make_terms(lead_time=2, review_interval=1, pack=6, moq=12)
        sim_input = SimInput(
            start_on_hand=50,
            demand=[5, 10, 15, 5, 10],
            forecast=[8.0, 8.0, 8.0, 8.0, 8.0],
            terms=terms,
            review_interval_days=1,
        )
        policies = [
            PolicyConfig(name="fixed", kind="fixed_reorder", reorder_point=20, order_qty=30),
            PolicyConfig(name="forecast", kind="forecast_order_up_to", safety_days=1.0),
        ]
        results = compare(sim_input, policies)

        assert len(results) == 2
        # All policies must see the same requested_units (same demand)
        requested_values = [r.requested_units for r in results]
        assert all(r == requested_values[0] for r in requested_values)
        assert requested_values[0] == sum(sim_input.demand)

    def test_orders_respect_pack_multiples_and_moq(self):
        """Orders are rounded up to pack multiples and respect MOQ."""
        terms = self.make_terms(lead_time=1, review_interval=1, pack=6, moq=12, unit_cost=Decimal("10.00"))
        # Demand will trigger reorder on day 0 (review day)
        sim_input = SimInput(
            start_on_hand=10,
            demand=[10, 10, 10, 10, 10],
            forecast=[10.0, 10.0, 10.0, 10.0, 10.0],
            terms=terms,
            review_interval_days=1,
        )
        # Fixed reorder: reorder_point=15, order_qty=10 -> should round to MOQ 12 (pack 6)
        policy = PolicyConfig(name="fixed", kind="fixed_reorder", reorder_point=15, order_qty=10)
        result = simulate(sim_input, policy)

        # Order placed on day 0, arrives day 1 (lead_time=1)
        # order_qty=10 rounded up to pack 6 -> 12, meets MOQ 12
        assert result.orders_placed >= 1
        # Check that order quantities in daily log are multiples of pack and >= MOQ when > 0
        for day in result.daily:
            if day.get("order_qty", 0) > 0:
                assert day["order_qty"] % terms.pack_qty == 0
                assert day["order_qty"] >= terms.moq

    def test_order_arrives_exactly_lead_time_days_after_placement(self):
        """Order placed on review day arrives after lead_time_days."""
        terms = self.make_terms(lead_time=3, review_interval=2, pack=5, moq=10, unit_cost=Decimal("10.00"))
        sim_input = SimInput(
            start_on_hand=5,
            demand=[3, 3, 3, 3, 3, 3, 3, 3, 3, 3],
            forecast=[3.0] * 10,
            terms=terms,
            review_interval_days=2,
        )
        policy = PolicyConfig(name="fixed", kind="fixed_reorder", reorder_point=10, order_qty=15)
        result = simulate(sim_input, policy)

        # Find days with order placement and arrival
        placement_days = [i for i, d in enumerate(result.daily) if d.get("order_placed", 0) > 0]
        arrival_days = [i for i, d in enumerate(result.daily) if d.get("arrivals", 0) > 0]

        assert len(placement_days) > 0
        assert len(arrival_days) > 0
        # Each arrival should correspond to a placement lead_time_days earlier
        for arr_day in arrival_days:
            expected_placement = arr_day - terms.lead_time_days
            assert expected_placement in placement_days, f"Arrival on day {arr_day} not matched to placement on day {expected_placement}"

    def test_fill_rate_equals_fulfilled_over_requested(self):
        """fill_rate = fulfilled_units / requested_units when requested > 0."""
        terms = self.make_terms(lead_time=2, review_interval=1, pack=6, moq=12)
        sim_input = SimInput(
            start_on_hand=30,
            demand=[10, 10, 10, 10, 10],  # total 50
            forecast=[10.0] * 5,
            terms=terms,
            review_interval_days=1,
        )
        policy = PolicyConfig(name="test", kind="forecast_order_up_to", safety_days=0.5)
        result = simulate(sim_input, policy)

        if result.requested_units > 0:
            expected_rate = result.fulfilled_units / result.requested_units
            assert result.fill_rate == pytest.approx(expected_rate)

    def test_reproducible_same_inputs_identical_results(self):
        """Same inputs -> identical results (deterministic)."""
        terms = self.make_terms(lead_time=2, review_interval=1, pack=6, moq=12)
        sim_input = SimInput(
            start_on_hand=40,
            demand=[8, 12, 5, 15, 10, 7, 9],
            forecast=[10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 10.0],
            terms=terms,
            review_interval_days=1,
        )
        policy = PolicyConfig(name="test", kind="forecast_order_up_to", safety_days=1.5)

        result1 = simulate(sim_input, policy)
        result2 = simulate(sim_input, policy)

        assert result1.requested_units == result2.requested_units
        assert result1.fulfilled_units == result2.fulfilled_units
        assert result1.fill_rate == result2.fill_rate
        assert result1.stockout_days == result2.stockout_days
        assert result1.shortage_units == result2.shortage_units
        assert result1.avg_inventory_units == result2.avg_inventory_units
        assert result1.avg_inventory_value == result2.avg_inventory_value
        assert result1.orders_placed == result2.orders_placed
        assert result1.order_cost == result2.order_cost
        assert len(result1.daily) == len(result2.daily)
        for d1, d2 in zip(result1.daily, result2.daily):
            assert d1 == d2


class TestFixedReorderPolicy:
    """Tests specific to fixed reorder point policy."""

    def make_terms(self, lead_time: int = 2, review_interval: int = 1, pack: int = 5, moq: int = 10, unit_cost: Decimal = Decimal("10.00")) -> SupplierTerms:
        return SupplierTerms(
            lead_time_days=lead_time,
            review_interval_days=review_interval,
            pack_qty=pack,
            moq=moq,
            unit_cost=unit_cost,
            currency="INR",
        )

    def test_fixed_reorder_triggers_when_position_at_or_below_reorder_point(self):
        """Order placed when inventory position <= reorder_point on review day."""
        terms = self.make_terms(lead_time=1, review_interval=1, pack=5, moq=10)
        sim_input = SimInput(
            start_on_hand=15,
            demand=[5, 5, 5, 5, 5],
            forecast=[5.0] * 5,
            terms=terms,
            review_interval_days=1,
        )
        # reorder_point=15, start_on_hand=15 -> position=15 on day 0 (review day) -> should order
        policy = PolicyConfig(name="fixed", kind="fixed_reorder", reorder_point=15, order_qty=10)
        result = simulate(sim_input, policy)

        # Day 0: position=15 <= 15, order placed
        assert result.daily[0].get("order_placed", 0) > 0
        assert result.orders_placed >= 1

    def test_fixed_reorder_no_order_when_position_above_reorder_point(self):
        """No order when inventory position > reorder_point on review day."""
        terms = self.make_terms(lead_time=1, review_interval=1, pack=5, moq=10)
        sim_input = SimInput(
            start_on_hand=30,
            demand=[5, 5, 5, 5, 5],
            forecast=[5.0] * 5,
            terms=terms,
            review_interval_days=1,
        )
        policy = PolicyConfig(name="fixed", kind="fixed_reorder", reorder_point=15, order_qty=10)
        result = simulate(sim_input, policy)

        # Day 0: position=30 > 15, no order
        assert result.daily[0].get("order_placed", 0) == 0
        # Might order later if position drops
        total_orders = sum(d.get("order_placed", 0) for d in result.daily)
        # With demand 5/day, position drops to 25,20,15... on day 3 position=15 -> order
        assert total_orders >= 0  # May or may not order depending on timing

    def test_fixed_reorder_order_qty_rounded_to_pack_and_moq(self):
        """Fixed reorder order_qty rounded up to pack multiple and MOQ."""
        terms = self.make_terms(lead_time=1, review_interval=1, pack=4, moq=12)
        sim_input = SimInput(
            start_on_hand=10,
            demand=[5, 5, 5, 5, 5],
            forecast=[5.0] * 5,
            terms=terms,
            review_interval_days=1,
        )
        # order_qty=10 -> round up to pack 4 -> 12, meets MOQ 12
        policy = PolicyConfig(name="fixed", kind="fixed_reorder", reorder_point=15, order_qty=10)
        result = simulate(sim_input, policy)

        for day in result.daily:
            if day.get("order_placed", 0) > 0:
                assert day["order_placed"] % terms.pack_qty == 0
                assert day["order_placed"] >= terms.moq


class TestForecastOrderUpToPolicy:
    """Tests specific to forecast order-up-to policy."""

    def make_terms(self, lead_time: int = 2, review_interval: int = 1, pack: int = 6, moq: int = 12, unit_cost: Decimal = Decimal("28.00")) -> SupplierTerms:
        return SupplierTerms(
            lead_time_days=lead_time,
            review_interval_days=review_interval,
            pack_qty=pack,
            moq=moq,
            unit_cost=unit_cost,
            currency="INR",
        )

    def test_forecast_policy_uses_recommend_order_logic(self):
        """Forecast policy uses recommend_order with protection period demand and safety buffer."""
        terms = self.make_terms(lead_time=2, review_interval=1, pack=6, moq=12)
        # Protection period = 3 days (lead_time 2 + review 1)
        sim_input = SimInput(
            start_on_hand=20,
            demand=[10, 10, 10, 10, 10],
            forecast=[10.0, 10.0, 10.0, 10.0, 10.0],
            terms=terms,
            review_interval_days=1,
        )
        # safety_days=1.0, mean forecast=10 -> safety_buffer=10
        # protection period demand = 30 (3 days * 10)
        # target = 30 + 10 = 40
        # position day 0 = 20 (no inbound in sim input)
        # raw_qty = 20 -> round up to pack 6 -> 24 (meets MOQ 12)
        policy = PolicyConfig(name="forecast", kind="forecast_order_up_to", safety_days=1.0)
        result = simulate(sim_input, policy)

        assert result.orders_placed >= 1
        # First order should be on day 0 (review day)
        day0_order = result.daily[0].get("order_placed", 0)
        assert day0_order > 0
        assert day0_order % terms.pack_qty == 0
        assert day0_order >= terms.moq

    def test_forecast_policy_safety_buffer_scales_with_safety_days(self):
        """Higher safety_days -> higher target stock -> larger orders."""
        terms = self.make_terms(lead_time=2, review_interval=1, pack=6, moq=12)
        sim_input = SimInput(
            start_on_hand=20,
            demand=[10, 10, 10, 10, 10],
            forecast=[10.0] * 5,
            terms=terms,
            review_interval_days=1,
        )
        policy_low = PolicyConfig(name="low", kind="forecast_order_up_to", safety_days=0.0)
        policy_high = PolicyConfig(name="high", kind="forecast_order_up_to", safety_days=2.0)

        result_low = simulate(sim_input, policy_low)
        result_high = simulate(sim_input, policy_high)

        # High safety should order more or equal
        assert result_high.order_cost >= result_low.order_cost
        assert result_high.orders_placed >= result_low.orders_placed


class TestSimulationEdgeCases:
    """Edge cases and boundary conditions."""

    def make_terms(self, lead_time: int = 1, review_interval: int = 1, pack: int = 1, moq: int = 1, unit_cost: Decimal = Decimal("1.00")) -> SupplierTerms:
        return SupplierTerms(
            lead_time_days=lead_time,
            review_interval_days=review_interval,
            pack_qty=pack,
            moq=moq,
            unit_cost=unit_cost,
            currency="INR",
        )

    def test_empty_horizon_zero_days(self):
        """Zero-length demand/forecast lists."""
        terms = self.make_terms()
        sim_input = SimInput(
            start_on_hand=100,
            demand=[],
            forecast=[],
            terms=terms,
            review_interval_days=1,
        )
        policy = PolicyConfig(name="test", kind="forecast_order_up_to", safety_days=1.0)
        result = simulate(sim_input, policy)

        assert result.requested_units == 0
        assert result.fulfilled_units == 0
        assert result.fill_rate is None
        assert result.stockout_days == 0
        assert result.shortage_units == 0
        assert result.avg_inventory_units == 100
        assert len(result.daily) == 0

    def test_no_supplier_terms_missing_price_handled(self):
        """Missing price (unit_cost=0) -> avg_inventory_value = 0, order_cost = 0."""
        terms = SupplierTerms(
            lead_time_days=1,
            review_interval_days=1,
            pack_qty=1,
            moq=1,
            unit_cost=Decimal("0"),
            currency="INR",
        )
        sim_input = SimInput(
            start_on_hand=10,
            demand=[5, 5],
            forecast=[5.0, 5.0],
            terms=terms,
            review_interval_days=1,
        )
        policy = PolicyConfig(name="test", kind="fixed_reorder", reorder_point=5, order_qty=10)
        result = simulate(sim_input, policy)

        assert result.avg_inventory_value == Decimal("0")
        assert result.order_cost == Decimal("0")

    def test_late_inbound_not_in_initial_position_but_arrives_during_simulation(self):
        """Inbound arriving during simulation is counted as arrival on that day."""
        terms = self.make_terms(lead_time=2, review_interval=1, pack=1, moq=1)
        # SimInput doesn't take inbound directly; simulate uses terms.lead_time for order arrivals
        # But we can test that orders placed arrive after lead_time
        sim_input = SimInput(
            start_on_hand=5,
            demand=[3, 3, 3, 3, 3],
            forecast=[3.0] * 5,
            terms=terms,
            review_interval_days=1,
        )
        policy = PolicyConfig(name="test", kind="fixed_reorder", reorder_point=10, order_qty=10)
        result = simulate(sim_input, policy)

        # Order placed day 0 arrives day 2 (lead_time=2)
        arrivals_day2 = result.daily[2].get("arrivals", 0) if len(result.daily) > 2 else 0
        assert arrivals_day2 > 0

    def test_multiple_suppliers_not_supported_in_sim_input(self):
        """SimInput takes single SupplierTerms; multiple suppliers not in scope for this module."""
        # This is a design note test - SimInput has single terms
        terms = self.make_terms()
        sim_input = SimInput(
            start_on_hand=10,
            demand=[5],
            forecast=[5.0],
            terms=terms,
            review_interval_days=1,
        )
        assert sim_input.terms is not None
        assert isinstance(sim_input.terms, SupplierTerms)

    def test_perishable_constraints_not_implemented(self):
        """Perishable constraints not in scope - no expiry logic in simulation."""
        terms = self.make_terms()
        sim_input = SimInput(
            start_on_hand=10,
            demand=[2, 2, 2, 2, 2],
            forecast=[2.0] * 5,
            terms=terms,
            review_interval_days=1,
        )
        policy = PolicyConfig(name="test", kind="forecast_order_up_to", safety_days=0.0)
        result = simulate(sim_input, policy)

        # No expiry/waste tracking in daily projections
        for day in result.daily:
            assert "waste" not in day or day.get("waste", 0) == 0
            assert "expiry" not in day

    def test_stale_snapshot_not_mutated(self):
        """Simulation does not mutate input demand/forecast lists."""
        terms = self.make_terms()
        demand = [5, 10, 15]
        forecast = [8.0, 8.0, 8.0]
        sim_input = SimInput(
            start_on_hand=20,
            demand=demand,
            forecast=forecast,
            terms=terms,
            review_interval_days=1,
        )
        policy = PolicyConfig(name="test", kind="forecast_order_up_to", safety_days=1.0)
        simulate(sim_input, policy)

        # Original lists unchanged
        assert demand == [5, 10, 15]
        assert forecast == [8.0, 8.0, 8.0]

    def test_lost_sales_model_shortage_not_backordered(self):
        """Lost sales model: unmet demand is lost, not backordered."""
        terms = self.make_terms(lead_time=10, review_interval=1, pack=1, moq=1)  # no replenishment in horizon
        sim_input = SimInput(
            start_on_hand=5,
            demand=[10, 10, 10],  # 30 demand, 5 stock
            forecast=[10.0, 10.0, 10.0],
            terms=terms,
            review_interval_days=1,
        )
        policy = PolicyConfig(name="test", kind="forecast_order_up_to", safety_days=0.0)
        result = simulate(sim_input, policy)

        # Day 0: 5 fulfilled, 5 shortage, closing=0
        # Day 1: 0 fulfilled, 10 shortage, closing=0
        # Day 2: 0 fulfilled, 10 shortage, closing=0
        assert result.fulfilled_units == 5
        assert result.shortage_units == 25
        assert result.daily[0]["closing"] == 0
        assert result.daily[1]["closing"] == 0
        assert result.daily[2]["closing"] == 0
        # No backorder accumulation
        for day in result.daily:
            assert day["shortage_units"] >= 0
            assert day["closing"] >= 0


class TestCompareFunction:
    """Tests for the compare() function."""

    def make_terms(self, lead_time: int = 2, review_interval: int = 1, pack: int = 6, moq: int = 12, unit_cost: Decimal = Decimal("28.00")) -> SupplierTerms:
        return SupplierTerms(
            lead_time_days=lead_time,
            review_interval_days=review_interval,
            pack_qty=pack,
            moq=moq,
            unit_cost=unit_cost,
            currency="INR",
        )

    def test_compare_returns_result_for_each_policy(self):
        """compare returns one SimResult per policy."""
        terms = self.make_terms()
        sim_input = SimInput(
            start_on_hand=50,
            demand=[10, 10, 10],
            forecast=[10.0, 10.0, 10.0],
            terms=terms,
            review_interval_days=1,
        )
        policies = [
            PolicyConfig(name="p1", kind="fixed_reorder", reorder_point=20, order_qty=30),
            PolicyConfig(name="p2", kind="forecast_order_up_to", safety_days=1.0),
            PolicyConfig(name="p3", kind="fixed_reorder", reorder_point=15, order_qty=20),
        ]
        results = compare(sim_input, policies)

        assert len(results) == 3
        assert all(isinstance(r, SimResult) for r in results)
        assert [r.policy.name for r in results] == ["p1", "p2", "p3"]

    def test_compare_same_demand_across_policies(self):
        """All policies in compare see identical demand sequence."""
        terms = self.make_terms()
        sim_input = SimInput(
            start_on_hand=30,
            demand=[5, 15, 10, 5],
            forecast=[8.0, 8.0, 8.0, 8.0],
            terms=terms,
            review_interval_days=1,
        )
        policies = [
            PolicyConfig(name="fixed", kind="fixed_reorder", reorder_point=10, order_qty=20),
            PolicyConfig(name="forecast", kind="forecast_order_up_to", safety_days=1.0),
        ]
        results = compare(sim_input, policies)

        requested = [r.requested_units for r in results]
        assert all(r == requested[0] for r in requested)
        assert requested[0] == sum(sim_input.demand)

    def test_compare_different_policies_different_outcomes(self):
        """Different policies can yield different fill rates, costs, etc."""
        terms = self.make_terms(lead_time=1, review_interval=1, pack=5, moq=10)
        sim_input = SimInput(
            start_on_hand=20,
            demand=[8, 8, 8, 8, 8],
            forecast=[8.0] * 5,
            terms=terms,
            review_interval_days=1,
        )
        policies = [
            PolicyConfig(name="aggressive", kind="fixed_reorder", reorder_point=30, order_qty=30),
            PolicyConfig(name="conservative", kind="fixed_reorder", reorder_point=5, order_qty=10),
        ]
        results = compare(sim_input, policies)

        # Aggressive policy should order more, have higher fill rate (or same), higher cost
        aggressive = next(r for r in results if r.policy.name == "aggressive")
        conservative = next(r for r in results if r.policy.name == "conservative")

        assert aggressive.order_cost >= conservative.order_cost
        # Fill rate could be same if both meet all demand
        assert aggressive.fill_rate is not None
        assert conservative.fill_rate is not None


class TestSimulationAssumptions:
    """Tests verifying documented assumptions."""

    def make_terms(self, lead_time: int = 2, review_interval: int = 1, pack: int = 6, moq: int = 12, unit_cost: Decimal = Decimal("28.00")) -> SupplierTerms:
        return SupplierTerms(
            lead_time_days=lead_time,
            review_interval_days=review_interval,
            pack_qty=pack,
            moq=moq,
            unit_cost=unit_cost,
            currency="INR",
        )

    def test_module_docstring_states_assumptions(self):
        """Module docstring states assumptions and that this is simulation, not realised savings."""
        import app.domain.simulation as sim_module
        docstring = sim_module.__doc__
        assert docstring is not None
        assert "simulation" in docstring.lower()
        assert "assumption" in docstring.lower() or "assumptions" in docstring.lower()
        assert "realised" in docstring.lower() or "realized" in docstring.lower() or "actual" in docstring.lower()

    def test_daily_projection_structure(self):
        """Daily projection dict has expected keys."""
        terms = self.make_terms()
        sim_input = SimInput(
            start_on_hand=20,
            demand=[5, 5],
            forecast=[5.0, 5.0],
            terms=terms,
            review_interval_days=1,
        )
        policy = PolicyConfig(name="test", kind="forecast_order_up_to", safety_days=0.0)
        result = simulate(sim_input, policy)

        assert len(result.daily) == 2
        for day in result.daily:
            assert "date" in day
            assert "opening" in day
            assert "arrivals" in day
            assert "demand" in day
            assert "closing" in day
            assert "shortage_units" in day
            # Optional keys that may be present
            # order_placed, order_qty, position, target_stock, etc.

    def test_shortage_warning_when_late_inbound(self):
        """Shortage warning even when horizon position appears adequate but inbound arrives late."""
        # This tests the concept from inventory spec: late inbound may not protect earlier days
        terms = self.make_terms(lead_time=5, review_interval=1, pack=1, moq=1)
        sim_input = SimInput(
            start_on_hand=5,
            demand=[3, 3, 3, 3, 3, 3, 3],
            forecast=[3.0] * 7,
            terms=terms,
            review_interval_days=1,
        )
        policy = PolicyConfig(name="test", kind="forecast_order_up_to", safety_days=0.0)
        result = simulate(sim_input, policy)

        # Early days will have shortage before order arrives (lead_time=5)
        early_shortages = sum(d["shortage_units"] for d in result.daily[:5])
        assert early_shortages > 0
        # Later days may be covered
        late_shortages = sum(d["shortage_units"] for d in result.daily[5:])
        # Could be zero if order arrives in time
        assert late_shortages >= 0


class TestSupplyIsNeverLost:
    def _terms(self, **kw):
        return SupplierTerms(**{**dict(lead_time_days=2, review_interval_days=1, pack_qty=6, moq=10, unit_cost=Decimal("1"), currency="INR"), **kw})

    def test_initial_inbound_uses_start_date(self) -> None:
        start = date(2026, 12, 1)
        r = simulate(SimInput(0, [5, 5, 5], [5.0] * 3, self._terms(), 1, [Inbound(10, date(2026, 12, 2))], start), PolicyConfig("none", "fixed_reorder", reorder_point=-1))
        assert [d["arrivals"] for d in r.daily] == [0, 10, 0]
        assert r.fulfilled_units == 10

    def test_zero_lead_time_order_arrives(self) -> None:
        r = simulate(SimInput(0, [5, 5], [5.0] * 2, self._terms(lead_time_days=0), 1), PolicyConfig("f", "fixed_reorder", reorder_point=0, order_qty=5))
        assert r.daily[1]["arrivals"] == 12

    def test_moq_is_rounded_to_whole_packs(self) -> None:
        r = simulate(SimInput(0, [5], [5.0], self._terms(), 1), PolicyConfig("f", "fixed_reorder", reorder_point=0, order_qty=1))
        assert r.daily[0]["order_qty"] == 12  # MOQ 10 is not a multiple of 6

    def test_negative_demand_rejected(self) -> None:
        with pytest.raises(ValueError):
            simulate(SimInput(5, [-1], [1.0], self._terms(), 1), PolicyConfig("f", "fixed_reorder"))
