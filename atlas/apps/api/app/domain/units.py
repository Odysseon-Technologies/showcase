from __future__ import annotations

from decimal import Decimal
from enum import Enum


class CurrencyMismatch(ValueError):
    """Raised when adding money amounts denominated in different currencies."""


class IncompatibleUnits(ValueError):
    """Raised when combining quantities of incompatible physical dimensions."""


class Unit(str, Enum):
    unit = "unit"
    kg = "kg"
    g = "g"
    l = "l"
    ml = "ml"


_DIMENSION_BY_UNIT: dict[Unit, str] = {
    Unit.unit: "count",
    Unit.kg: "mass",
    Unit.g: "mass",
    Unit.l: "volume",
    Unit.ml: "volume",
}


def dimension(unit: Unit) -> str:
    """Return the physical dimension of *unit* ('count', 'mass' or 'volume')."""
    return _DIMENSION_BY_UNIT[unit]


# Factor converting one unit of each unit into the base unit of its dimension.
# Base units: unit (count), g (mass), ml (volume).
_BASE_FACTOR_BY_UNIT: dict[Unit, Decimal] = {
    Unit.unit: Decimal("1"),
    Unit.kg: Decimal("1000"),
    Unit.g: Decimal("1"),
    Unit.l: Decimal("1000"),
    Unit.ml: Decimal("1"),
}


def convert(qty: Decimal, frm: Unit, to: Unit) -> Decimal:
    """Convert *qty* from *frm* to *to*.

    Conversions are exact within a dimension; converting across dimensions
    raises :class:`IncompatibleUnits`.
    """
    if dimension(frm) != dimension(to):
        raise IncompatibleUnits(
            f"cannot convert {frm.value} ({dimension(frm)}) "
            f"to {to.value} ({dimension(to)})"
        )
    if frm == to:
        return qty
    base = qty * _BASE_FACTOR_BY_UNIT[frm]
    return base / _BASE_FACTOR_BY_UNIT[to]


def add_quantities(
    a: tuple[Decimal, Unit],
    b: tuple[Decimal, Unit],
    result_unit: Unit,
) -> Decimal:
    """Add two quantities and express the sum in *result_unit*.

    Both operands must share the dimension of *result_unit*.
    """
    qty_a, unit_a = a
    qty_b, unit_b = b
    if dimension(unit_a) != dimension(unit_b):
        raise IncompatibleUnits(
            f"{unit_a.value} ({dimension(unit_a)}) and "
            f"{unit_b.value} ({dimension(unit_b)}) have incompatible dimensions"
        )
    if dimension(unit_a) != dimension(result_unit):
        raise IncompatibleUnits(
            f"{unit_a.value} ({dimension(unit_a)}) is incompatible with "
            f"{result_unit.value} ({dimension(result_unit)})"
        )
    if dimension(unit_b) != dimension(result_unit):
        raise IncompatibleUnits(
            f"{unit_b.value} ({dimension(unit_b)}) is incompatible with "
            f"{result_unit.value} ({dimension(result_unit)})"
        )
    return convert(qty_a, unit_a, result_unit) + convert(qty_b, unit_b, result_unit)


def add_money(
    a: tuple[Decimal, str],
    b: tuple[Decimal, str],
) -> tuple[Decimal, str]:
    """Add two money amounts.

    Both amounts must carry the same currency code.
    """
    amount_a, currency_a = a
    amount_b, currency_b = b
    if currency_a != currency_b:
        raise CurrencyMismatch(
            f"cannot add {currency_a} and {currency_b}"
        )
    return amount_a + amount_b, currency_a
