from __future__ import annotations

import csv
import hashlib
import io
import random
from datetime import date, timedelta

import pytest

from app.domain.forecasting import Series, level_change, recent_level, usual_sales, weekday_average, without_campaigns
from app.domain.selection import CANDIDATES, select_model
from app.models import DemandObservation, ForecastPoint, Location, ModelSelection, Role, Sku
from test_dates_and_spare_stock import by_place, other_place
from test_forecast_api import wait
from test_reco_api import CUTOFF, approve, make_plan, shop  # noqa: F401

API = "/api/v1"


# --- A sudden change of the usual sales -------------------------------------------------------------------------------

def series(level, days=200, seed=1):
    rnd = random.Random(seed)
    values = [None if (m := level(i)) is None else float(max(0, round(rnd.gauss(m * (1.4 if i % 7 > 4 else 1), m ** 0.5)))) for i in range(days)]
    return Series([date(2026, 1, 1) + timedelta(days=i) for i in range(days)], values)


@pytest.mark.parametrize("level", [
    lambda i: 60 if i >= 179 else 40,  # a jump three weeks ago
    lambda i: 20 if i >= 179 else 40,  # a drop
    lambda i: 90 if 158 <= i < 179 else 40,  # a peak that is over
])
def test_the_forecast_follows_a_sudden_change(level):
    known = series(level)
    found = select_model(known, 28)
    assert found.chosen == "recent_level" and "Sales changed suddenly" in found.reason and "only temporary" in found.reason
    right = sum(level(199) * (1.4 if i % 7 > 4 else 1) for i in range(200, 228))
    new, old = (abs(sum(model(known, 28).point) - right) / right for model in (recent_level, weekday_average))
    assert new < 0.08 < old


@pytest.mark.parametrize("level", [
    lambda i: 40,
    lambda i: 40 * (1 + i / 364),  # slow growth is the work of the trend model
    lambda i: 60 if i >= 192 else 40,  # eight days say too little
    lambda i: 44 if i >= 170 else 40,  # too small a change
    lambda i: 0 if i >= 184 else 40,  # perhaps an empty shelf that nobody recorded
])
def test_other_series_are_left_alone(level):
    known = series(level)
    assert level_change(known) is None and select_model(known, 28).chosen != "recent_level"
    assert recent_level(known, 28).point == weekday_average(known, 28).point


def test_the_change_is_found_with_gaps_and_without_noise():
    assert level_change(series(lambda i: None if i % 11 == 0 else 60 if i >= 170 else 30))
    flat = Series([date(2026, 1, 1) + timedelta(days=i) for i in range(100)], [5.0 if i < 70 else 10.0 for i in range(100)])
    assert (level_change(flat).before, level_change(flat).after) == (pytest.approx(5, rel=0.01), pytest.approx(10, rel=0.01))
    short = Series(flat.dates[:10], flat.values[:10])
    assert level_change(short) is None and recent_level(short, 7).status == "insufficient_history"


def test_a_plan_warns_about_a_sudden_change(db, client, shop):  # noqa: F811
    a = shop()
    db.query(ModelSelection).update({"model": "recent_level", "reason": "Sales changed suddenly 20 recorded days ago."})
    db.commit()
    line = next(iter(by_place(client, a, make_plan(client, a).json()["id"]).values()))
    assert "sudden_change" in line["flags"] and any("changed suddenly" in r for r in line["reasons"])


# --- Stock moves ------------------------------------------------------------------------------------------------------

def short_and_other(client, s, **params):
    run = make_plan(client, s, **params).json()
    found = by_place(client, s, run["id"])
    return run, next(x for code, x in found.items() if not code.startswith("WH-X")), found["WH-X"]


def test_a_move_lowers_the_order_and_both_ends_know_it(db, client, shop):  # noqa: F811
    a = shop()
    other_place(db, a, "WH-X", on_hand=25, daily=2)  # needs 9.6 itself, so 15 are spare
    _, before, _ = short_and_other(client, a)
    run, line, source = short_and_other(client, a, move_days=1)
    assert (before["order_qty"], line["order_qty"], line["need_units"]) == (24, 12, 5)
    assert line["moves_in"] == [{"location_code": "WH-X", "units": 15}] and source["moves_out"] == [{"location_code": line["location_code"], "units": 15}]
    assert source["order_qty"] == 0 and source["position"] == 10 and source["position"] >= float(source["target_stock"])
    assert "stock_move_in" in line["flags"] and "stock_move_out" in source["flags"] and "falls from 24 to 12" in line["reasons"][0]
    assert not any("stock_elsewhere" in x["flags"] for x in (line, source))
    assert float(run["total_cost"]) == 12 * 28

    days = client.get(f"{API}/recommendation-runs/{run['id']}/lines/{line['id']}/projection", headers=a.headers).json()["days"]
    assert days[1]["inbound"] == 15
    start = client.get(f"{API}/recommendation-runs/{run['id']}/lines/{source['id']}/projection", headers=a.headers).json()["start_available"]
    assert start == 10


def test_enough_spare_stock_replaces_the_order(db, client, shop):  # noqa: F811
    a = shop()
    other_place(db, a, "WH-X", on_hand=500, daily=2)
    _, line, source = short_and_other(client, a, move_days=0)
    assert (line["order_qty"], line["status"], line["moves_in"][0]["units"], source["moves_out"][0]["units"]) == (0, "no_order", 20, 20)


def test_a_move_that_does_not_help_is_not_planned(db, client, shop):  # noqa: F811
    a = shop()
    other_place(db, a, "WH-X", on_hand=25, daily=2)
    _, line, source = short_and_other(client, a, move_days=20)  # long after the days this order covers
    assert (line["order_qty"], line["moves_in"], source["moves_out"]) == (24, [], [])
    a = shop("b")
    other_place(db, a, "WH-X", on_hand=11, daily=2)  # one spare unit still needs four packs
    _, line, _ = short_and_other(client, a, move_days=1)
    assert (line["order_qty"], line["moves_in"]) == (24, [])


def test_spare_stock_goes_to_the_next_location_when_the_first_has_no_use_for_it(db, client, shop):  # noqa: F811
    a = shop()
    other_place(db, a, "WH-X", on_hand=11, daily=2)  # 1 spare: too little to make the order of the first location smaller
    other_place(db, a, "WH-Y", on_hand=31, daily=9)  # runs out later, needs 13, so one unit saves a pack
    found = by_place(client, a, make_plan(client, a, move_days=1).json()["id"])
    before = by_place(client, a, make_plan(client, a).json()["id"])
    assert found["WH-Y"]["moves_in"] == [{"location_code": "WH-X", "units": 1}]
    assert (before["WH-Y"]["order_qty"], found["WH-Y"]["order_qty"]) == (18, 12)
    assert [x["units"] for x in found["WH-X"]["moves_out"]] == [1]


def test_moves_are_exported_after_approval_only(db, client, shop):  # noqa: F811
    a = shop()
    other_place(db, a, "WH-X", on_hand=25, daily=2)
    run, line, _ = short_and_other(client, a, move_days=1)
    url, approver = f"{API}/recommendation-runs/{run['id']}", a.sign_in(Role.approver)
    assert client.get(f"{url}/moves.csv", headers=approver).status_code == 409
    assert approve(client, approver, url).status_code == 200
    file = client.get(f"{url}/moves.csv", headers=approver)
    rows = list(csv.DictReader(io.StringIO(file.text)))
    assert rows == [{"sku_code": "SKU-1", "from_location": "WH-X", "to_location": line["location_code"], "units": "15",
                     "arrive_by": str(CUTOFF + timedelta(days=2))}]
    assert client.get(f"{url}/moves.csv", headers=a.sign_in(Role.viewer)).status_code == 403
    assert client.get(f"{url}/moves.csv", headers=shop("b").headers).status_code == 404
    event = client.get(f"{url}/history", headers=a.headers).json()[-1]
    assert (event["action"], event["detail"]["sha256"]) == ("plan.moves_exported", hashlib.sha256(file.content).hexdigest())
    plain = f"{API}/recommendation-runs/{make_plan(client, a).json()['id']}"
    assert approve(client, approver, plain).status_code == 200
    assert client.get(f"{plain}/moves.csv", headers=approver).status_code == 409  # made without moves


def test_the_days_of_a_move_have_limits(client, shop):  # noqa: F811
    a = shop()
    for days in (-1, 31, 1.5):
        body = {"name": "x", "forecast_run_id": a.forecast_run_id, "params": {"move_days": days}}
        assert client.post(f"{API}/scenarios", headers=a.headers, json=body).status_code == 422


# --- Totals -----------------------------------------------------------------------------------------------------------

def test_totals_add_up_by_location_and_category_and_keep_units_apart(db, client, shop, workspace):  # noqa: F811
    a = shop()
    other_place(db, a, "WH-X", on_hand=5, daily=2)
    db.get(Sku, a.sku_id).category = "Tools"
    oil = Sku(tenant_id=a.tenant_id, code="OIL", name="Oil", unit="litre")
    db.add(oil)
    db.flush()
    place = db.query(Location).filter_by(tenant_id=a.tenant_id, code="WH-X").one()
    db.add_all(ForecastPoint(run_id=a.forecast_run_id, sku_id=oil.id, location_id=place.id, date=CUTOFF + timedelta(days=i + 1), model="naive", p50=1) for i in range(28))
    for back in range(30):  # the two oldest days lie outside the 28 days compared
        db.add(DemandObservation(tenant_id=a.tenant_id, sku_id=a.sku_id, location_id=a.location_id, date=CUTOFF - timedelta(days=back), quantity=9,
                                 stockout_flag=back in (3, 29), promotion=False))
    db.commit()
    url = f"{API}/forecast-runs/{a.forecast_run_id}/totals"
    body = client.get(url, headers=a.headers).json()
    unit = db.get(Sku, a.sku_id).unit

    def rows(group):
        return {(r["name"], r["unit"]): (r["items"], float(r["forecast"]), float(r["sold"]), r["stockout_days"]) for r in body[group]}

    here = db.get(Location, a.location_id).code
    assert body["horizon"] == 28
    assert rows("by_location") == {(here, unit): (1, 280, 252, 1), ("WH-X", unit): (1, 56, 0, 0), ("WH-X", "litre"): (1, 28, 0, 0)}
    assert rows("by_category") == {("Tools", unit): (2, 336, 252, 1), (None, "litre"): (1, 28, 0, 0)}
    assert client.get(url, headers=workspace("c").headers).status_code == 404


# --- Campaigns that are marked in the sales file ------------------------------------------------------------------------

def marked(level, days, **kwargs):
    known = series(level, **kwargs)
    return Series(known.dates, known.values, frozenset(known.dates[i] for i in days))


@pytest.mark.parametrize("start", [182, 165, 158])  # still running for 18 or 35 days, or over
def test_a_marked_campaign_is_not_taken_as_usual_sales(start):
    length = 21 if start == 158 else 200 - start
    known = marked(lambda i: 72 if start <= i < start + length else 40, range(start, start + length))
    usual = without_campaigns(known)
    right = sum(40 * (1.4 if i % 7 > 4 else 1) for i in range(200, 228))
    chosen = select_model(usual, 28).chosen
    assert chosen != "recent_level" and abs(sum(CANDIDATES[chosen](usual, 28).point) - right) / right < 0.12


def test_marks_are_ignored_when_promotions_are_the_usual_sales():
    nearly_always = marked(lambda i: 40, range(150, 200))
    every_saturday = marked(lambda i: 40, [i for i in range(200) if (date(2026, 1, 1) + timedelta(days=i)).weekday() == 5])
    unmarked = series(lambda i: 40)
    assert all(without_campaigns(x) is x for x in (nearly_always, every_saturday, unmarked))


def test_an_unmarked_peak_is_left_out_only_once_it_is_over():
    def left_out(known):
        return [i for i, (a, b) in enumerate(zip(known.values, usual_sales(known).values)) if a is not None and b is None]

    peak = left_out(series(lambda i: 72 if 170 <= i < 190 else 40))
    assert 18 <= len(peak) <= 22 and 168 <= peak[0] and peak[-1] <= 191
    assert 9 <= len(left_out(series(lambda i: 0 if 160 <= i < 170 else 40))) <= 11  # an empty shelf nobody recorded
    for level in (lambda i: 40, lambda i: 72 if i >= 180 else 40, lambda i: 40 * (1 + i / 200), lambda i: 20 if i >= 179 else 40, lambda i: 0.2):
        assert left_out(series(level)) == []


def test_a_peak_stays_when_it_holds_the_only_record_of_a_weekday():
    known = series(lambda i: None if i > 140 and i % 7 == 5 and not 170 <= i < 197 else 80 if 170 <= i < 197 else 40)
    assert usual_sales(known) is known


def test_a_model_that_cannot_forecast_now_is_not_chosen():
    """It can win on past weeks and lack the days it needs today, for example after five weeks without stock."""
    for seed in range(12):
        known = series(lambda i: None if i >= 165 else 40 * (1 + i / 200), seed=seed)
        assert CANDIDATES[select_model(known, 28).chosen](known, 28).status == "ok"


def test_a_run_says_that_campaign_days_were_left_out(db, client, workspace):
    a = workspace("a")
    for i in range(150):
        db.add(DemandObservation(tenant_id=a.tenant_id, sku_id=a.sku_id, location_id=a.location_id, date=date(2026, 1, 1) + timedelta(days=i),
                                 quantity=(60 if i >= 135 else 20) + i % 7, stockout_flag=False, promotion=i >= 135))
    db.commit()
    with client:
        run = wait(client, a.headers, client.post(f"{API}/forecast-runs", headers=a.headers, json={"horizon": 28}).json()["id"])
    chosen = db.query(ModelSelection).filter_by(run_id=run["id"]).one()
    points = [float(p.p50) for p in db.query(ForecastPoint).filter_by(run_id=run["id"])]
    assert "15 of the last 56 days are marked as a promotion" in chosen.reason and max(points) < 30


@pytest.mark.parametrize("huge", [{180}, {150, 180}, {150, 171, 199}])
@pytest.mark.parametrize("size", [60, 600])
def test_a_few_huge_orders_do_not_raise_the_forecast(huge, size):
    usual = series(lambda i: 4 + i % 3)
    known = usual_sales(Series(usual.dates, [float(size) if i in huge else v for i, v in enumerate(usual.values)]))
    assert {i for i, v in enumerate(known.values) if v is None} == huge
    with_them, without_them = (sum(CANDIDATES[select_model(s, 28).chosen](s, 28).point) for s in (known, usual))
    assert with_them == pytest.approx(without_them, rel=0.1)


def test_large_orders_that_keep_coming_stay():
    often = series(lambda i: 600 if i in (130, 145, 160, 175, 190) else 4 + i % 3)
    assert usual_sales(often).values == often.values
