"""Judge the stock of one SKU at one location from recorded sales. No forecast is needed and nothing is estimated."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from fractions import Fraction

MIN_DAYS = 28  # fewer recorded days with stock say too little about the pace of sales


@dataclass(frozen=True)
class SalesRecord:
    """What the sales history says about the window."""

    first_day: date | None  # first recorded day ever, not only in the window
    sold: Fraction
    days_with_stock: int  # recorded days in the window that are not marked as a stockout
    stockout_days: int
    sold_on_stockout_days: Fraction = Fraction(0)  # part of `sold`


@dataclass(frozen=True)
class Verdict:
    kind: str  # "unsold", "excess", "healthy", "not_judged" or "no_stock"
    units: int = 0  # units the verdict is about: all usable units, or only those above the cover limit
    days_of_cover: int | None = None


def judge(usable: int, sales: SalesRecord, window_start: date, max_cover_days: int) -> Verdict:
    """Unsold: no sale in the whole window. Excess: more units than `max_cover_days` of sales at the recent pace.

    A day without a row is missing, not zero. The pace therefore counts recorded days only, which gives a faster pace
    and less excess stock than counting every day would. Stockout days count neither with their sales nor as a day.
    """
    if usable <= 0:
        return Verdict("no_stock")
    if sales.first_day is None or sales.days_with_stock < MIN_DAYS:
        return Verdict("not_judged")
    if sales.sold <= 0:
        # An item that is new, or was mostly out of stock, had no fair chance to sell.
        fair = sales.first_day <= window_start and sales.stockout_days <= sales.days_with_stock
        return Verdict("unsold", usable) if fair else Verdict("not_judged")
    pace = (sales.sold - sales.sold_on_stockout_days) / sales.days_with_stock
    if pace <= 0:
        return Verdict("not_judged")  # it sold only on days when it ran out
    cover = int(usable / pace)
    extra = usable - -(-pace * max_cover_days // 1)
    return Verdict("excess", int(extra), cover) if extra > 0 else Verdict("healthy", 0, cover)
