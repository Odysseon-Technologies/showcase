from __future__ import annotations

from dataclasses import dataclass

from app.domain.units import Unit


@dataclass(frozen=True)
class IndustryPack:
    key: str
    label: str
    demand_grain: str
    default_horizon_days: int
    review_interval_days: int
    service_buffer_days: float
    allowed_units: tuple[Unit, ...]
    perishable: bool
    notes: str


PACKS: dict[str, IndustryPack] = {
    "wholesale_distributor": IndustryPack(
        key="wholesale_distributor",
        label="Wholesale Distributor",
        demand_grain="SKU/location daily units",
        default_horizon_days=28,
        review_interval_days=7,
        service_buffer_days=3,
        allowed_units=(Unit.unit,),
        perishable=False,
        notes=(
            "Discrete unit planning with MOQ, case packs, budget and "
            "supplier lead time constraints."
        ),
    ),
    "restaurant_group": IndustryPack(
        key="restaurant_group",
        label="Restaurant Group",
        demand_grain="Ingredient or menu demand",
        default_horizon_days=14,
        review_interval_days=2,
        service_buffer_days=1.5,
        allowed_units=(Unit.kg, Unit.g, Unit.l, Unit.ml, Unit.unit),
        perishable=True,
        notes=(
            "Shelf-life and FEFO simulation is deferred to a later release."
        ),
    ),
}


def get_pack(key: str) -> IndustryPack:
    """Return the registered industry pack for *key*."""
    try:
        return PACKS[key]
    except KeyError:
        valid_keys = ", ".join(sorted(PACKS))
        raise KeyError(
            f"Unknown industry pack {key!r}. Valid keys: {valid_keys}"
        ) from None
