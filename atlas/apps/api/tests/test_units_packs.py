from dataclasses import FrozenInstanceError
from decimal import Decimal

import pytest

from app.domain.units import (
    CurrencyMismatch,
    IncompatibleUnits,
    Unit,
    add_money,
    add_quantities,
    convert,
    dimension,
)
from app.packs import IndustryPack, PACKS, get_pack


class TestUnitDimension:
    def test_unit_is_count(self) -> None:
        assert dimension(Unit.unit) == "count"

    def test_kg_is_mass(self) -> None:
        assert dimension(Unit.kg) == "mass"

    def test_g_is_mass(self) -> None:
        assert dimension(Unit.g) == "mass"

    def test_l_is_volume(self) -> None:
        assert dimension(Unit.l) == "volume"

    def test_ml_is_volume(self) -> None:
        assert dimension(Unit.ml) == "volume"


class TestConvert:
    def test_kg_to_g_is_exact(self) -> None:
        assert convert(Decimal("1"), Unit.kg, Unit.g) == Decimal("1000")

    def test_l_to_ml_is_exact(self) -> None:
        assert convert(Decimal("1"), Unit.l, Unit.ml) == Decimal("1000")

    def test_g_to_kg_is_exact(self) -> None:
        assert convert(Decimal("1000"), Unit.g, Unit.kg) == Decimal("1")

    def test_ml_to_l_is_exact(self) -> None:
        assert convert(Decimal("1000"), Unit.ml, Unit.l) == Decimal("1")

    def test_same_unit_returns_identity(self) -> None:
        assert convert(Decimal("7.25"), Unit.kg, Unit.kg) == Decimal("7.25")

    def test_kg_to_l_raises_incompatible_units(self) -> None:
        with pytest.raises(IncompatibleUnits):
            convert(Decimal("1"), Unit.kg, Unit.l)

    def test_g_to_ml_raises_incompatible_units(self) -> None:
        with pytest.raises(IncompatibleUnits):
            convert(Decimal("1"), Unit.g, Unit.ml)


class TestAddQuantities:
    def test_one_kg_plus_500g_equals_1_5_kg(self) -> None:
        result = add_quantities(
            (Decimal("1"), Unit.kg),
            (Decimal("500"), Unit.g),
            Unit.kg,
        )
        assert result == Decimal("1.5")

    def test_500g_plus_one_kg_equals_1500g(self) -> None:
        result = add_quantities(
            (Decimal("500"), Unit.g),
            (Decimal("1"), Unit.kg),
            Unit.g,
        )
        assert result == Decimal("1500")

    def test_add_across_dimensions_raises_incompatible_units(self) -> None:
        with pytest.raises(IncompatibleUnits):
            add_quantities(
                (Decimal("1"), Unit.kg),
                (Decimal("1"), Unit.l),
                Unit.kg,
            )


class TestAddMoney:
    def test_inr_plus_inr_returns_sum_and_currency(self) -> None:
        amount, currency = add_money(
            (Decimal("100.00"), "INR"),
            (Decimal("50.00"), "INR"),
        )
        assert amount == Decimal("150.00")
        assert currency == "INR"

    def test_inr_plus_usd_raises_currency_mismatch(self) -> None:
        with pytest.raises(CurrencyMismatch):
            add_money(
                (Decimal("100.00"), "INR"),
                (Decimal("50.00"), "USD"),
            )


class TestIndustryPacks:
    def test_both_packs_registered(self) -> None:
        assert "wholesale_distributor" in PACKS
        assert "restaurant_group" in PACKS

    def test_wholesale_distributor_fields(self) -> None:
        pack = PACKS["wholesale_distributor"]
        assert isinstance(pack, IndustryPack)
        assert pack.key == "wholesale_distributor"
        assert isinstance(pack.label, str) and pack.label
        assert isinstance(pack.demand_grain, str) and pack.demand_grain
        assert pack.default_horizon_days == 28
        assert pack.review_interval_days == 7
        assert pack.service_buffer_days == 3
        assert pack.allowed_units == (Unit.unit,)
        assert pack.perishable is False
        assert isinstance(pack.notes, str)

    def test_restaurant_group_fields(self) -> None:
        pack = PACKS["restaurant_group"]
        assert isinstance(pack, IndustryPack)
        assert pack.key == "restaurant_group"
        assert isinstance(pack.label, str) and pack.label
        assert isinstance(pack.demand_grain, str) and pack.demand_grain
        assert pack.default_horizon_days == 14
        assert pack.review_interval_days == 2
        assert pack.service_buffer_days == 1.5
        assert pack.allowed_units == (Unit.kg, Unit.g, Unit.l, Unit.ml, Unit.unit)
        assert pack.perishable is True
        assert isinstance(pack.notes, str)
        assert "deferred" in pack.notes.lower()

    def test_restaurant_allows_kg_and_l(self) -> None:
        pack = PACKS["restaurant_group"]
        assert Unit.kg in pack.allowed_units
        assert Unit.l in pack.allowed_units

    def test_wholesale_allows_only_unit(self) -> None:
        pack = PACKS["wholesale_distributor"]
        assert pack.allowed_units == (Unit.unit,)
        assert Unit.kg not in pack.allowed_units
        assert Unit.l not in pack.allowed_units

    def test_pack_is_frozen(self) -> None:
        pack = PACKS["wholesale_distributor"]
        with pytest.raises(FrozenInstanceError):
            pack.label = "changed"  # type: ignore[misc]

    def test_get_pack_unknown_raises_keyerror_listing_valid_keys(self) -> None:
        with pytest.raises(KeyError) as exc_info:
            get_pack("does_not_exist")
        message = str(exc_info.value)
        assert "does_not_exist" in message
        assert "wholesale_distributor" in message
        assert "restaurant_group" in message

    def test_get_pack_returns_registered_pack(self) -> None:
        assert get_pack("wholesale_distributor") is PACKS["wholesale_distributor"]
        assert get_pack("restaurant_group") is PACKS["restaurant_group"]
