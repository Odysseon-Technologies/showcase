"""Stock health of a workspace: money in stock that does not sell, days without stock, late orders and supplier dependence."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from fractions import Fraction
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.domain.stock_health import SalesRecord, judge
from app.models import DemandObservation, InventorySnapshot, Location, PoLine, PurchaseOrder, Sku, Supplier, SupplierItem, Tenant
from app.services.planning_service import Key, latest_snapshots, preferred_suppliers

MAX_LINES = 50  # lines per list; the totals always cover everything


def newest_count(db: Session, tenant_id: int, as_of: date) -> date | None:
    before = datetime.combine(as_of, time.min, UTC) + timedelta(days=1)
    newest = db.scalar(select(func.max(InventorySnapshot.as_of)).where(InventorySnapshot.tenant_id == tenant_id, InventorySnapshot.as_of < before))
    return newest.astimezone(UTC).date() if newest else None


def _sales(db: Session, tenant_id: int, as_of: date, days: int, location_id: int | None) -> tuple[
        dict[int, date], dict[Key, tuple[SalesRecord, date | None]]]:
    """The last day with sales data of each location. Then per SKU and location: the record of the `days` up to that
    day, and the day of the last sale.

    Locations can send their sales at different times. Days that are not imported yet must not look like days without a sale.
    """
    d = DemandObservation
    here = [d.tenant_id == tenant_id, d.date <= as_of, *([] if location_id is None else [d.location_id == location_id])]
    newest = select(d.location_id, func.max(d.date).label("day")).where(*here).group_by(d.location_id).subquery()
    in_window = d.date > newest.c.day - days
    rows = db.execute(
        select(
            d.sku_id, d.location_id, func.min(d.date).label("first_day"),
            func.max(case((d.quantity > 0, d.date))).label("last_sale"),
            func.coalesce(func.sum(d.quantity).filter(in_window), 0).label("sold"),
            func.count().filter(in_window, d.stockout_flag.is_(False)).label("stocked"),
            func.count().filter(in_window, d.stockout_flag.is_(True)).label("stockouts"),
            func.coalesce(func.sum(d.quantity).filter(in_window, d.stockout_flag.is_(True)), 0).label("sold_out"),
        ).join(newest, newest.c.location_id == d.location_id).where(*here).group_by(d.sku_id, d.location_id))
    ends: dict[int, date] = dict(db.execute(select(newest.c.location_id, newest.c.day)).all())
    return ends, {(r.sku_id, r.location_id): (SalesRecord(r.first_day, Fraction(r.sold), r.stocked, r.stockouts, Fraction(r.sold_out)), r.last_sale) for r in rows}


def _top(lines: list[dict[str, Any]], *keys: str) -> list[dict[str, Any]]:
    """Largest first. A line without a price goes last instead of looking like zero."""
    lines.sort(key=lambda x: (*((x[k] is None, -(x[k] or 0)) for k in keys), x["sku_code"], x["location_code"]))
    return lines[:MAX_LINES]


def _group(lines: list[dict[str, Any]], *keys: str) -> dict[str, Any]:
    values = [x["value"] for x in lines if x["value"] is not None]
    return {"value": sum(values, Decimal(0)) if values or not lines else None, "total": len(lines),
            "without_price": len(lines) - len(values), "items": _top(lines, *keys)}


def report(db: Session, tenant: Tenant, as_of: date, days: int, max_cover_days: int, location_id: int | None) -> dict[str, Any]:
    ends, sales = _sales(db, tenant.id, as_of, days, location_id)
    newest_sale = max(ends.values(), default=None)
    skus = {s.id: s for s in db.scalars(select(Sku).where(Sku.tenant_id == tenant.id))}
    places = {x.id: x.code for x in db.scalars(select(Location).where(Location.tenant_id == tenant.id))}
    suppliers = preferred_suppliers(db, tenant.id)

    def cost(sku_id: int) -> Decimal | None:
        chosen = suppliers.get(sku_id)
        return chosen[0].unit_cost if chosen and chosen[0].currency == tenant.currency else None

    def line(key: Key, units: int) -> dict[str, Any]:
        price = cost(key[0])
        return {"sku_code": skus[key[0]].code, "sku_name": skus[key[0]].name, "unit": skus[key[0]].unit,
                "location_code": places[key[1]], "units": units, "value": None if price is None else price * units}

    kinds: Counter[str] = Counter()
    found: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for key, count in latest_snapshots(db, tenant.id, as_of).items():
        if location_id not in (None, key[1]):
            continue
        record, last_sale = sales.get(key, (SalesRecord(None, Fraction(0), 0, 0), None))
        start = ends.get(key[1], as_of) - timedelta(days=days - 1)
        verdict = judge(count.on_hand - count.reserved - count.unusable, record, start, max_cover_days)
        kinds[verdict.kind] += 1
        if verdict.kind in ("unsold", "excess"):
            found[verdict.kind].append(line(key, verdict.units) | {"last_sale": last_sale, "days_of_cover": verdict.days_of_cover})

    empty = [line(key, 0) | {"stockout_days": r.stockout_days, "recorded_days": r.stockout_days + r.days_with_stock}
             for key, (r, _) in sales.items() if r.stockout_days]
    late = [line((p.sku_id, p.location_id), p.qty_open) | {
        "po_number": number, "line_number": p.line_number, "expected_arrival": p.expected_arrival, "days_late": (as_of - p.expected_arrival).days}
        for p, number in db.execute(
            select(PoLine, PurchaseOrder.po_number).join(PurchaseOrder, PurchaseOrder.id == PoLine.po_id)
            .where(PurchaseOrder.tenant_id == tenant.id, PoLine.status == "open", PoLine.qty_open > 0, PoLine.expected_arrival < as_of))
        if location_id in (None, p.location_id)]

    return {
        "as_of": as_of, "counted_on": newest_count(db, tenant.id, as_of) or as_of, "sales_from": newest_sale - timedelta(days=days - 1) if newest_sale else None, "sales_to": newest_sale,
        "older_sales": [{"location_code": places[k], "sales_to": day} for k, day in sorted(ends.items(), key=lambda x: places[x[0]])
                        if newest_sale and day < newest_sale],
        "days": days, "max_cover_days": max_cover_days,
        "currency": tenant.currency, "positions": sum(kinds.values()), "not_judged": kinds["not_judged"],
        "unsold": _group(found["unsold"], "value", "units"),
        "excess": _group(found["excess"], "value", "units"),
        "late_orders": _group(late, "days_late", "value"),
        "stockouts": {
            "days": sum(r.stockout_days for r, _ in sales.values()),
            "recorded_days": sum(r.stockout_days + r.days_with_stock for r, _ in sales.values()),
            "total": len(empty), "items": _top(empty, "stockout_days"),
        },
        "suppliers": _suppliers(db, tenant.id, sales, suppliers, cost),
    }


def _suppliers(db: Session, tenant_id: int, sales: dict[Key, tuple[SalesRecord, date | None]],
               preferred: dict[int, tuple[SupplierItem, str]], cost: Any) -> dict[str, Any]:
    """How much of what was sold can come from one supplier only. Sold units are valued at purchase cost."""
    sold: dict[int, Fraction] = defaultdict(Fraction)
    for (sku_id, _), (record, _) in sales.items():
        sold[sku_id] += record.sold
    options = {sku_id: n for sku_id, n in db.execute(
        select(SupplierItem.sku_id, func.count(SupplierItem.supplier_id.distinct()))
        .where(SupplierItem.tenant_id == tenant_id).group_by(SupplierItem.sku_id))}
    names = {s.code: s.name for s in db.scalars(select(Supplier).where(Supplier.tenant_id == tenant_id))}
    per: dict[str, dict[str, Any]] = {}
    total, unpriced = Fraction(0), 0
    for sku_id, units in sold.items():
        if units <= 0:
            continue
        price = cost(sku_id)
        if not price:  # an item that costs nothing has no share of the cost
            unpriced += price is None
            continue
        code = preferred[sku_id][1]
        entry = per.setdefault(code, {"supplier_code": code, "supplier_name": names[code], "skus": 0, "only_source_skus": 0,
                                      "value": Fraction(0), "only": Fraction(0)})
        value = units * Fraction(price)
        total += value
        entry["skus"] += 1
        entry["value"] += value
        if options[sku_id] == 1:
            entry["only_source_skus"] += 1
            entry["only"] += value
    items = [{"supplier_code": e["supplier_code"], "supplier_name": e["supplier_name"], "skus": e["skus"],
              "only_source_skus": e["only_source_skus"], "share": round(float(e["value"] / total), 4),
              "only_source_share": round(float(e["only"] / total), 4)}
             for e in sorted(per.values(), key=lambda e: (-e["value"], e["supplier_code"]))]
    return {"total": len(items), "skus_without_price": unpriced,
            "only_source_share": round(float(sum((e["only"] for e in per.values()), Fraction(0)) / total), 4) if total else None,
            "items": items[:MAX_LINES]}
