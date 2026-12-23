"""Faults found by recalculating every figure of ATLAS from the raw files (December 2026). Each test failed before its fix."""

from __future__ import annotations

import io
import math
import random
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import openpyxl
import pytest
from sqlalchemy import select

from app.domain.excel_import import xlsx_to_csv_text
from app.domain.forecasting import ForecastResult, Series, weekday_average, weekday_trend
from app.domain.imports import validate_csv
from app.domain.inventory import Inbound, SupplierTerms, project_inventory, settle_reservations, whole_units
from app.domain.planning import PlanItem, plan_item
from app.domain.selection import select_model
from app.models import DemandObservation, InventorySnapshot, Sku, SupplierItem
from test_import_api import upload
from test_reco_api import API, FIRST, add_sku, lines, make_plan, shop  # noqa: F401
from test_simulations import URL as LAB
from test_simulations import shop as lab  # noqa: F401

SALES = "date,sku_code,location_code,quantity_sold,stockout_flag\n"


# --- Orders ---------------------------------------------------------------------------------------------------------

def test_sales_between_the_count_and_the_planning_date_are_taken_off(client, shop):  # noqa: F811
    a = shop()
    today = lines(client, a, make_plan(client, a).json()["id"])["SKU-1"]
    run = make_plan(client, a, planning_date=str(FIRST + timedelta(days=1))).json()
    tomorrow = lines(client, a, run["id"])["SKU-1"]
    # The count is from 31 January and the forecast sells 10 on 1 February. The delivery due that day is overdue on the next.
    assert (today["position"], tomorrow["position"]) == (28, 28 - 12 - 10)
    assert any("About 10 units sold between then and 2026-02-02 are taken off" in r for r in tomorrow["reasons"])
    assert not any("taken off" in r for r in today["reasons"])
    # 6 units are left for 2 February, which needs 10. The plan of the day before still expects the delivery of 12.
    assert (tomorrow["expected_shortage_date"], today["expected_shortage_date"]) == ("2026-02-02", "2026-02-03")
    chart = client.get(f"{API}/recommendation-runs/{run['id']}/lines/{tomorrow['id']}/projection", headers=a.headers).json()
    assert (chart["start_available"], chart["first_shortage_date"]) == (6, "2026-02-02")


def test_recorded_sales_count_before_the_forecast(db, client, shop):  # noqa: F811
    a = shop()
    db.scalars(select(InventorySnapshot)).one().as_of = datetime(2026, 1, 30, 18, tzinfo=UTC)
    db.add(DemandObservation(tenant_id=a.tenant_id, sku_id=a.sku_id, location_id=a.location_id, date=date(2026, 1, 31), quantity=3,
                             stockout_flag=False, promotion=False))
    db.commit()
    assert lines(client, a, make_plan(client, a).json()["id"])["SKU-1"]["position"] == 28 - 3


def test_no_more_is_taken_off_than_was_free(db, client, shop):  # noqa: F811
    a = shop()
    db.scalars(select(InventorySnapshot)).one().on_hand = 9  # 4 of them reserved
    db.commit()
    line = lines(client, a, make_plan(client, a, planning_date=str(FIRST + timedelta(days=1))).json()["id"])["SKU-1"]
    assert line["position"] == 0


def test_noise_of_the_arithmetic_adds_no_unit():
    assert [whole_units(Decimal(x)) for x in ("469.00000000000001", "469", "469.001", "468.9999999")] == [469, 469, 470, 469]
    days = project_inventory(10, [Decimal("3.3333333333333335")] * 3, [], date(2026, 1, 1))
    assert (days[-1].closing, sum(d.shortage_units for d in days)) == (0, 0)


def test_units_owed_to_customers_leave_with_the_first_delivery():
    first, second = Inbound(6, date(2026, 1, 2)), Inbound(10, date(2026, 1, 5))
    assert settle_reservations(-10, [second, first]) == (0, [Inbound(0, first.arrival), Inbound(6, second.arrival)])
    assert settle_reservations(3, [first]) == (3, [first])
    flat = ForecastResult("naive", 14, date(2026, 1, 1), [2.0] * 14, "ok")
    line = plan_item(PlanItem("A", "L", 5, 15, [Inbound(12, date(2026, 1, 1))], SupplierTerms(5, 2, 1, 1, Decimal(1), "INR"), flat, 0.1,
                              date(2026, 1, 1), date(2026, 1, 1)))
    assert (line.position, line.expected_shortage_date) == (2, date(2026, 1, 2))  # 2 units are free, not 12


def test_an_order_cut_to_nothing_gets_no_advice_about_its_arrival(client, shop):  # noqa: F811
    a = shop()
    text = " ".join(lines(client, a, make_plan(client, a).json()["id"])["SKU-1"]["reasons"])
    assert "cannot have arrived yet" in text
    cut = lines(client, a, make_plan(client, a, budget="1").json()["id"])["SKU-1"]
    assert cut["order_qty"] == 0 and "cannot have arrived yet" not in " ".join(cut["reasons"])


@pytest.mark.parametrize(("change", "total"), [(50, 14), (-50, 5), (0, 9)])
def test_a_change_of_demand_keeps_its_size_for_slow_sellers(db, client, lab, change, total):  # noqa: F811
    for row in db.scalars(select(DemandObservation)):
        row.quantity = int(row.date.toordinal() % 3 == 0)
    db.commit()
    body = client.post(LAB, headers=lab.headers, json={**lab.body, "demand_uplift_pct": change}).json()
    assert body["policies"][0]["requested_units"] in (total, total + 1)  # 9 or 10 sales fall into 28 days


# --- Forecast -------------------------------------------------------------------------------------------------------

def _series(level, days=140):
    start = date(2026, 1, 1)
    return Series([start + timedelta(days=i) for i in range(days)], [None if (v := level(i)) is None else float(v) for i in range(days)])


def test_the_trend_model_follows_half_of_a_slope():
    flat = _series(lambda i: 14 if i % 7 > 4 else 10)
    assert weekday_trend(flat, 28).point == pytest.approx(weekday_average(flat, 28).point)
    rising = _series(lambda i: 10 + i / 10)
    average, trend, right = (sum(x) / 28 for x in (weekday_average(rising, 28).point, weekday_trend(rising, 28).point, [10 + i / 10 for i in range(140, 168)]))
    assert average < trend < right
    falling = _series(lambda i: 140 - i)
    assert min(weekday_trend(falling, 60).point) >= 0


def test_the_trend_model_needs_enough_days_and_weekdays():
    assert weekday_trend(_series(lambda i: 5, days=13), 7).status == "insufficient_history"
    assert weekday_trend(_series(lambda i: 0 if i % 7 == 0 else 5), 7).status == "insufficient_history"
    assert weekday_trend(_series(lambda i: (i % 28 == 0) if i % 7 == 0 else 50), 7).status == "insufficient_history"  # one sale in four Mondays
    assert weekday_trend(_series(lambda i: 5 if i % 5 < 2 else None), 7).status == "insufficient_history"


def test_steady_growth_is_no_longer_missed():
    rnd = random.Random(6)
    missed = []
    for _ in range(12):
        values = [max(0, round(rnd.gauss(m := 20 * (1.4 if i % 7 > 4 else 1) * (1 + 0.3 * math.sin(i / 58 + 1)), m ** 0.5))) for i in range(300)]
        known, hidden = _series(lambda i: values[i], 272), sum(values[272:])
        assert select_model(known, 28).chosen != "weekday_average" or abs(sum(weekday_average(known, 28).point) - hidden) / hidden < 0.25
        missed.append(select_model(known, 28).chosen)
    assert "weekday_trend" in missed


# --- Files ----------------------------------------------------------------------------------------------------------

def test_a_second_file_for_the_same_day_says_that_it_replaces(db, client, workspace):
    h = workspace("a").headers
    first = upload(client, h, SALES + "2026-09-01,SKU-1,WH-1,10,false\n2026-09-02,SKU-1,WH-1,4,false\n").json()
    assert not any("already stored" in w for w in first["warnings"])
    client.post(f"{API}/imports/{first['id']}/commit", headers=h)
    second = upload(client, h, SALES + "2026-09-01,SKU-1,WH-1,7,false\n2026-09-02,SKU-1,WH-1,4,false\n").json()
    assert any("Days already stored with another quantity: 1. This file replaces them" in w for w in second["warnings"])


def test_open_orders_missing_from_a_newer_file_are_named(client, workspace):
    h = workspace("a").headers
    head = "po_number,line_number,sku_code,location_code,qty_open,expected_arrival,status\n"
    first = upload(client, h, head + "PO-1,1,SKU-1,WH-1,5,2026-12-30,open\n", "open_purchase_orders").json()
    client.post(f"{API}/imports/{first['id']}/commit", headers=h)
    second = upload(client, h, head + "PO-2,1,SKU-1,WH-1,5,2026-12-30,open\n", "open_purchase_orders").json()
    assert any("not in this one: 1. They stay open" in w for w in second["warnings"])


def test_other_sheets_of_a_workbook_are_named():
    book = openpyxl.Workbook()
    book.active.title = "January"
    for sheet in (book.active, book.create_sheet("February")):
        sheet.append(["location_code", "name"])
        sheet.append(["A", "Shop"])
    book.create_sheet("Empty")
    data = io.BytesIO()
    book.save(data)
    assert xlsx_to_csv_text(data.getvalue()).warnings == [
        'Only the sheet "January" was read. Not read: February. Import each other sheet as a file of its own.']


def test_rows_have_the_numbers_a_spreadsheet_shows():
    text = "location_code,name\nA,Shop\n\nB,\n"
    report = validate_csv("locations", text, set(), set(), date(2026, 1, 1))
    assert (report.rows_total, [(e.row, e.column) for e in report.errors]) == (2, [(4, "name")])
    book = openpyxl.Workbook()
    for cells in (["location_code", "name"], ["A", "Shop"], [], ["B", None]):
        book.active.append(cells)
    data = io.BytesIO()
    book.save(data)
    converted = validate_csv("locations", xlsx_to_csv_text(data.getvalue()).csv_text, set(), set(), date(2026, 1, 1))
    assert [e.row for e in converted.errors] == [4]


def test_names_in_indian_scripts_and_hard_spaces_are_accepted():
    text = "location_code,name\nA,क्\u200dषेत्र\nB,Main\u00a0Street\nC,Bad\u0007Bell\n"
    report = validate_csv("locations", text, set(), set(), date(2026, 1, 1))
    assert [r["name"] for r in report.valid_rows] == ["क्\u200dषेत्र", "Main Street"]
    assert [e.code for e in report.errors] == ["invalid_text"]


@pytest.mark.parametrize(("text", "message"), [("", "The file is empty."), ("\n\nA,B\n", "The first line of the file is empty.")])
def test_a_file_without_column_names_says_so(client, workspace, text, message):
    answer = client.post(f"{API}/imports/columns", headers=workspace("a").headers, data={"kind": "locations"}, files={"file": ("a.csv", text.encode())})
    assert answer.status_code == 400 and message in answer.json()["detail"]


def test_a_cut_list_of_problems_says_so(monkeypatch):
    monkeypatch.setattr("app.domain.imports.MAX_ERRORS", 3)
    report = validate_csv("locations", "location_code,name\n" + "A,\n" * 5, set(), set(), date(2026, 1, 1))
    assert len(report.errors) == 3 and any("Not listed:" in note for note in report.notes)


def test_a_file_sent_again_is_the_newest_and_every_waiting_file_counts(client, workspace):
    h = workspace("a").headers
    names = "location_code,name\n"
    first = upload(client, h, names + "A,One\n", "locations", "one.csv").json()
    upload(client, h, names + "B,Two\n", "locations", "two.csv")
    assert upload(client, h, names + "A,One\n", "locations", "one.csv").json()["id"] == first["id"]
    assert [b["filename"] for b in client.get(f"{API}/imports", headers=h).json()] == ["one.csv", "two.csv"]
    summary = client.get(f"{API}/operations/summary", headers=h).json()
    assert (summary["imports"][0]["filename"], summary["waiting_files"]) == ("one.csv", 2)


# --- Ages and evaluation ----------------------------------------------------------------------------------------------

def test_an_old_count_looks_old_on_every_page(client, shop):  # noqa: F811
    a = shop()  # counted on 31 January 2026, long ago
    stock = client.get(f"{API}/inventory", headers=a.headers).json()
    assert (stock["total"], stock["stale_total"], stock["items"][0]["overdue_inbound_qty"]) == (1, 1, 12)
    health = client.get(f"{API}/operations/stock-health", headers=a.headers).json()
    assert (health["counted_on"], health["late_orders"]["total"]) == ("2026-01-31", 1)


def test_the_overview_says_how_many_lines_were_not_judged(db, client, shop):  # noqa: F811
    a = shop()
    add_sku(db, a, "NO-TERMS", terms=False)
    make_plan(client, a)
    assert client.get(f"{API}/operations/summary", headers=a.headers).json()["plan"]["withheld_lines"] == 1
    assert db.scalar(select(SupplierItem).join(Sku, Sku.id == SupplierItem.sku_id).where(Sku.code == "NO-TERMS")) is None
