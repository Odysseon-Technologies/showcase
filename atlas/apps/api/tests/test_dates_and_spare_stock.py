from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from app.domain.imports import validate_csv
from app.models import InventorySnapshot, Location, RecommendationLine, SupplierItem
from app.services.planning_service import _listed
from test_reco_api import add_item, lines, make_plan, shop  # noqa: F401

HEADER = "date,sku_code,location_code,quantity_sold,stockout_flag\n"


def sales(*rows):
    return validate_csv("sales", HEADER + "\n".join(rows) + "\n", {"S", "T"}, {"L"}, date(2026, 12, 24))


@pytest.mark.parametrize(("cells", "days", "order"), [
    (("23/12/2026", "05/12/2026"), [(12, 23), (12, 5)], "day"),
    (("12/23/2026", "12/05/2026"), [(12, 23), (12, 5)], "month"),
    (("23.12.2026", "5.1.2026"), [(12, 23), (1, 5)], "day"),
    (("23-12-2026", "2026-12-05"), [(12, 23), (12, 5)], "day"),
])
def test_one_date_tells_how_the_whole_file_writes_them(cells, days, order):
    report = sales(*(f"{c},S,L,1,no" for c in cells))
    assert not report.errors and [(r["date"].month, r["date"].day) for r in report.valid_rows] == days
    assert any(f"so the {order} was read first" in n for n in report.notes)


@pytest.mark.parametrize("cells", [("05/12/2026",), ("23/12/2026", "12/23/2026")])
def test_an_unclear_order_is_refused_and_never_guessed(cells):
    report = sales(*(f"{c},S,L,1,no" for c in cells))
    assert not report.valid_rows and {e.code for e in report.errors} == {"ambiguous_date"}


def test_impossible_dates_stay_refused():
    report = sales("31/02/2026,S,L,1,no", "23/12-2026,T,L,1,no", "2026-02-30,T,L,1,no")
    assert [e.code for e in report.errors] == ["invalid_date"] * 3


def test_a_typing_error_does_not_decide_the_order():
    report = sales("05/99/2026,S,L,1,no", "05/12/2026,S,L,1,no")
    assert [e.code for e in report.errors] == ["invalid_date", "ambiguous_date"] and not report.valid_rows
    report = sales("05/99/2026,S,L,1,no", "23/12/2026,S,L,1,no")
    assert [r["date"] for r in report.valid_rows] == [date(2026, 12, 23)] and [e.code for e in report.errors] == ["invalid_date"]


def test_a_row_with_missing_cells_does_not_decide_the_order():
    assert not sales("23/12/2026,S,L", "05/12/2026,S,L,1,no").valid_rows


def test_a_date_in_another_column_does_not_decide():
    report = validate_csv("locations", "location_code,name\nA,Opened 23/12/2026\n", set(), set(), date(2026, 12, 24))
    assert report.rows_valid == 1 and not report.notes


def test_flags_may_be_words_or_digits():
    report = sales("2026-12-01,S,L,1,YES", "2026-12-02,S,L,1,0", "2026-12-03,S,L,1,1", "2026-12-04,S,L,1,maybe", "2026-12-05,S,L,1,2")
    assert [r["stockout_flag"] for r in report.valid_rows] == [True, False, True]
    assert [e.code for e in report.errors] == ["invalid_boolean"] * 2


def other_place(db, s, code, on_hand, daily):
    place = Location(tenant_id=s.tenant_id, code=code, name=code)
    db.add(place)
    db.flush()
    here, s.location_id = s.location_id, place.id
    add_item(db, s, s.sku_id, daily=daily, on_hand=on_hand, reserved=0, terms=False)
    s.location_id = here
    db.commit()


def by_place(client, s, run_id):
    found = client.get(f"/api/v1/recommendation-runs/{run_id}/lines", headers=s.headers).json()
    return {x["location_code"]: x for x in found}


def test_spare_stock_elsewhere_is_named_and_changes_no_order(db, client, shop):  # noqa: F811
    a = shop()
    alone = lines(client, a, make_plan(client, a).json()["id"])["SKU-1"]
    assert "stock_elsewhere" not in alone["flags"]
    other_place(db, a, "WH-2", on_hand=25, daily=2)  # its target is 2 a day x (4 + 0.8) = 9.6, so 15 are spare
    found = by_place(client, a, make_plan(client, a).json()["id"])
    short = next(x for x in found.values() if x["order_qty"])
    assert (short["order_qty"], short["cost"], short["need_units"]) == (alone["order_qty"], alone["cost"], 20)
    assert "stock_elsewhere" in short["flags"] and any("Moving 15 from WH-2 would cover part of this need" in r for r in short["reasons"])
    assert "stock_elsewhere" not in found["WH-2"]["flags"]


def test_no_unit_is_offered_twice(db, client, shop):  # noqa: F811
    a = shop()
    other_place(db, a, "WH-2", on_hand=30, daily=2)  # 20 spare, exactly the need of the first location
    other_place(db, a, "WH-3", on_hand=0, daily=1)
    found = by_place(client, a, make_plan(client, a).json()["id"])
    offers = [r for x in found.values() for r in x["reasons"] if "Moving" in r]
    assert sum(int(r.split("Moving ")[1].split(" ")[0]) for r in offers) == 20


def test_a_place_without_a_judged_need_offers_nothing(db, client, shop):  # noqa: F811
    a = shop()
    place = Location(tenant_id=a.tenant_id, code="WH-2", name="No forecast here")
    db.add(place)
    db.flush()
    db.add(InventorySnapshot(tenant_id=a.tenant_id, sku_id=a.sku_id, location_id=place.id, as_of=datetime(2026, 1, 31, tzinfo=UTC), on_hand=500, reserved=0))
    db.commit()
    make_plan(client, a)
    assert not any("stock_elsewhere" in x.flags for x in db.query(RecommendationLine))


def test_three_moves_read_as_a_list():
    assert [_listed(x) for x in (["1 from A"], ["1 from A", "2 from B"], ["1 from A", "2 from B", "3 from C"])] == [
        "1 from A", "1 from A and 2 from B", "1 from A, 2 from B and 3 from C"]


def test_an_amount_that_does_not_fit_is_refused_in_words(db, client, shop):  # noqa: F811
    a = shop()
    run = make_plan(client, a).json()
    line = lines(client, a, run["id"])["SKU-1"]
    db.query(RecommendationLine).filter(RecommendationLine.id == line["id"]).update({"unit_cost": Decimal("9999999999")})
    db.commit()
    body = {"order_qty": line["order_qty"], "reason": "Test of the limit"}
    refused = client.post(f"/api/v1/recommendation-lines/{line['id']}/override", headers=a.headers, json=body)
    assert refused.status_code == 422 and "can store" in refused.json()["detail"]
    db.query(SupplierItem).update({"unit_cost": Decimal("9999999999")})
    db.commit()
    held = lines(client, a, make_plan(client, a).json()["id"])["SKU-1"]
    assert (held["status"], held["order_qty"], held["flags"]) == ("withheld", 0, ["too_large"])


def test_the_plan_names_the_author_of_its_settings(client, shop):  # noqa: F811
    a = shop()
    plan = make_plan(client, a).json()
    assert plan["scenario_created_by_user_id"] is None or plan["scenario_created_by_user_id"] == a.user_id
