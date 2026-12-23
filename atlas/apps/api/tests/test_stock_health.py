from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from fractions import Fraction

import pytest
from sqlalchemy import delete, update

from app.domain.stock_health import SalesRecord, judge
from app.models import DemandObservation, InventorySnapshot, Location, PoLine, PurchaseOrder, Sku, Supplier, SupplierItem

URL = "/api/v1/operations/stock-health"
END = date(2026, 6, 30)
START = END - timedelta(days=89)
OLD = START - timedelta(days=100)


def record(sold=0, stocked=90, stockouts=0, first=OLD):
    return SalesRecord(first, Fraction(sold), stocked, stockouts)


@pytest.mark.parametrize(("usable", "sales", "kind", "units", "cover"), [
    (0, record(), "no_stock", 0, None),
    (-3, record(), "no_stock", 0, None),
    (40, record(), "unsold", 40, None),
    (40, record(first=START), "unsold", 40, None),
    (40, record(first=START + timedelta(days=1)), "not_judged", 0, None),  # too new
    (40, record(stocked=10, stockouts=80), "not_judged", 0, None),  # had no chance to sell
    (40, SalesRecord(None, Fraction(0), 0, 0), "not_judged", 0, None),
    (180, record(sold=90), "healthy", 0, 180),
    (181, record(sold=90), "excess", 1, 181),
    (100, record(sold=30), "excess", 40, 300),
    (61, record(sold=30, stocked=89), "healthy", 0, 180),  # 60.67 units are allowed, so not one whole unit is extra
    (500, record(sold=5, stocked=27), "not_judged", 0, None),
    (181, SalesRecord(OLD, Fraction(140), 90, 10, Fraction(50)), "excess", 1, 181),  # 50 sold on stockout days say nothing about a normal day
    (40, SalesRecord(OLD, Fraction(3), 87, 3, Fraction(3)), "not_judged", 0, None),  # sold only on days when it ran out
    (40, record(stocked=0), "not_judged", 0, None),  # no recorded day is not the same as no sale
    (40, record(stocked=28), "unsold", 40, None),
])
def test_judge(usable, sales, kind, units, cover):
    verdict = judge(usable, sales, START, 180)
    assert (verdict.kind, verdict.units, verdict.days_of_cover) == (kind, units, cover)


def fill(db, s):
    """SKU-1 sells one a day, SKU-2 never sells, SKU-3 has no price. SKU-1 has two suppliers, SKU-2 and SKU-3 one."""
    second, third = (Sku(tenant_id=s.tenant_id, code=f"SKU-{n}", name=f"Item {n}", unit="unit") for n in (2, 3))
    far = Location(tenant_id=s.tenant_id, code="WH-2", name="Second")
    a, b = (Supplier(tenant_id=s.tenant_id, code=c, name=f"Supplier {c}") for c in "AB")
    order = PurchaseOrder(tenant_id=s.tenant_id, po_number="PO-1")
    db.add_all([second, third, far, a, b, order])
    db.flush()
    terms = {"tenant_id": s.tenant_id, "lead_time_days": 5, "moq": 0, "pack_qty": 1}
    db.add_all([
        SupplierItem(**terms, supplier_id=a.id, sku_id=s.sku_id, unit_cost=Decimal("2"), currency="INR"),
        SupplierItem(**terms, supplier_id=b.id, sku_id=s.sku_id, unit_cost=Decimal("3"), currency="INR"),
        SupplierItem(**terms, supplier_id=b.id, sku_id=second.id, unit_cost=Decimal("10"), currency="INR"),
        SupplierItem(**terms, supplier_id=b.id, sku_id=third.id, unit_cost=Decimal("1"), currency="USD"),
    ])
    for n in range(120):
        day, out = END - timedelta(days=n), n < 9
        for sku_id, quantity in ((s.sku_id, 0 if out else 1), (second.id, 0), (third.id, 0)):
            db.add(DemandObservation(tenant_id=s.tenant_id, sku_id=sku_id, location_id=s.location_id, date=day, quantity=quantity,
                                     stockout_flag=out and sku_id == s.sku_id))
    db.add(DemandObservation(tenant_id=s.tenant_id, sku_id=second.id, location_id=far.id, date=END, quantity=9))
    for sku_id, location_id, on_hand in ((s.sku_id, s.location_id, 202), (second.id, s.location_id, 12), (third.id, s.location_id, 7),
                                         (second.id, far.id, 5)):
        db.add(InventorySnapshot(tenant_id=s.tenant_id, sku_id=sku_id, location_id=location_id, on_hand=on_hand, reserved=2,
                                 as_of=datetime(2026, 7, 1, tzinfo=UTC)))
    for n, (day, status, open_qty) in enumerate(((date(2026, 6, 21), "open", 4), (date(2026, 7, 1), "open", 4),
                                                 (date(2026, 6, 1), "closed", 4), (date(2026, 6, 1), "open", 0))):
        db.add(PoLine(po_id=order.id, line_number=n + 1, sku_id=second.id, location_id=s.location_id, qty_open=open_qty,
                      expected_arrival=day, status=status))
    db.commit()
    return far


def test_report_matches_the_records(db, client, workspace):
    a, b = workspace("a"), workspace("b")
    far = fill(db, a)
    body = client.get(URL, headers=a.headers, params={"as_of": "2026-07-01"}).json()
    assert (body["counted_on"], body["sales_from"], body["sales_to"]) == ("2026-07-01", str(START), str(END))
    assert (body["positions"], body["not_judged"]) == (4, 1)  # SKU-2 at WH-2 has one recorded day

    unsold = body["unsold"]
    assert (Decimal(unsold["value"]), unsold["total"], unsold["without_price"]) == (100, 2, 1)
    assert [(x["sku_code"], x["units"], x["last_sale"]) for x in unsold["items"]] == [("SKU-2", 10, None), ("SKU-3", 5, None)]
    assert unsold["items"][1]["value"] is None  # a price in another currency is not converted and not zero

    excess = body["excess"]["items"]
    assert [(x["sku_code"], x["units"], Decimal(x["value"]), x["days_of_cover"]) for x in excess] == [("SKU-1", 20, 40, 200)]

    late = body["late_orders"]
    assert [(x["line_number"], x["days_late"], x["units"]) for x in late["items"]] == [(1, 10, 4)]
    assert Decimal(late["value"]) == 40

    out = body["stockouts"]
    assert (out["days"], out["recorded_days"], out["total"]) == (9, 271, 1)
    # SKU-1: 81 sold at 2 from A. SKU-2: 9 sold at 10, only from B.
    suppliers = body["suppliers"]
    assert suppliers["only_source_share"] == round(90 / 252, 4)
    assert [(x["supplier_code"], x["share"], x["only_source_skus"]) for x in suppliers["items"]] == [("A", round(162 / 252, 4), 0), ("B", round(90 / 252, 4), 1)]

    here = client.get(URL, headers=a.headers, params={"location_id": far.id}).json()
    assert (here["positions"], here["unsold"]["total"], here["late_orders"]["total"], here["stockouts"]["days"]) == (1, 0, 0, 0)
    assert client.get(URL, headers=b.headers, params={"location_id": far.id}).status_code == 404
    assert client.get(URL, headers=b.headers).json() is None


def test_sales_that_are_not_imported_yet_do_not_look_like_no_sales(db, client, workspace):
    a = workspace("a")
    fill(db, a)
    db.add(InventorySnapshot(tenant_id=a.tenant_id, sku_id=a.sku_id, location_id=a.location_id, on_hand=50, as_of=datetime(2026, 12, 1, tzinfo=UTC)))
    db.commit()
    body = client.get(URL, headers=a.headers).json()
    assert (body["counted_on"], body["sales_to"]) == ("2026-12-01", str(END))
    assert "SKU-1" not in [x["sku_code"] for x in body["unsold"]["items"]]


def test_a_location_that_sends_its_sales_late_is_judged_on_its_own_period(db, client, workspace):
    a = workspace("a")
    far = fill(db, a)
    for n in range(60):  # one a day, up to 61 days before the newest sale of the workspace
        db.add(DemandObservation(tenant_id=a.tenant_id, sku_id=a.sku_id, location_id=far.id, date=END - timedelta(days=61 + n), quantity=1))
    db.execute(delete(DemandObservation).where(DemandObservation.location_id == far.id, DemandObservation.date == END))
    db.add(InventorySnapshot(tenant_id=a.tenant_id, sku_id=a.sku_id, location_id=far.id, on_hand=500, as_of=datetime(2026, 7, 1, tzinfo=UTC)))
    db.commit()
    body, here = (client.get(URL, headers=a.headers, params=p).json() for p in ({}, {"location_id": far.id}))
    assert body["older_sales"] == [{"location_code": "WH-2", "sales_to": str(END - timedelta(days=61))}] and here["older_sales"] == []
    for answer in (body, here):
        assert [x["units"] for x in answer["excess"]["items"] if x["location_code"] == "WH-2"] == [320]


def test_stock_without_any_sales_file_is_not_called_unsold(db, client, workspace):
    a = workspace("a")
    db.add(InventorySnapshot(tenant_id=a.tenant_id, sku_id=a.sku_id, location_id=a.location_id, on_hand=50, as_of=datetime(2026, 7, 1, tzinfo=UTC)))
    db.commit()
    body = client.get(URL, headers=a.headers).json()
    assert (body["sales_to"], body["unsold"]["total"], body["not_judged"]) == (None, 0, 1)
    assert body["suppliers"]["only_source_share"] is None


def test_items_that_cost_nothing_do_not_break_the_supplier_shares(db, client, workspace):
    a = workspace("a")
    fill(db, a)
    db.execute(update(SupplierItem).values(unit_cost=0))
    db.commit()
    assert client.get(URL, headers=a.headers).json()["suppliers"] == {"total": 0, "skus_without_price": 0, "only_source_share": None, "items": []}


def test_limits_and_sign_in(client, workspace):
    a = workspace("a")
    assert client.get(URL).status_code == 401
    for params in ({"days": 59}, {"days": 9999}, {"max_cover_days": 0}, {"as_of": "0001-01-01"}, {"as_of": "9999-12-31"}, {"location_id": 2**31}):
        assert client.get(URL, headers=a.headers, params=params).status_code == 422
