from __future__ import annotations

import csv
import io
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.api import recommendations
from app.models import (
    BacktestFold, DatasetVersion, ExportRecord, ForecastPoint, ForecastRun, ImportBatch, ImportBatchStatus, InventoryPolicy,
    InventorySnapshot, Job, JobStatus, ModelSelection, PoLine, PurchaseOrder, RecommendationLine, Role, Sku, Supplier,
    SupplierItem,
)

CUTOFF = date(2026, 1, 31)
FIRST = CUTOFF + timedelta(days=1)
API = "/api/v1"


@pytest.fixture
def shop(db, workspace):
    """The golden case: 10 a day, on hand 20, reserved 4, 12 inbound in time, lead 3 + review 1, buffer 0.8 days, pack 6, MOQ 12, cost 28."""

    def make(slug="a", **kwargs):
        s = workspace(slug, **kwargs)
        t = s.tenant_id
        version = DatasetVersion(tenant_id=t, checksum="c" * 64, as_of=CUTOFF)
        job = Job(tenant_id=t, kind="forecast", status=JobStatus.succeeded, progress=1)
        s.supplier = Supplier(tenant_id=t, code="SUP-1", name="Supplier")
        order = PurchaseOrder(tenant_id=t, po_number="PO-1")
        db.add_all([version, job, s.supplier, order])
        db.flush()
        run = ForecastRun(tenant_id=t, dataset_version_id=version.id, cutoff=CUTOFF, horizon=28, config={"model": None}, seed=0,
                          code_version="test", status="recorded", job_id=job.id)
        db.add(run)
        db.flush()
        s.forecast_run_id = run.id
        db.add(InventoryPolicy(tenant_id=t, review_interval_days=1, service_buffer_days=Decimal("0.8")))
        add_item(db, s, s.sku_id)
        db.add(PoLine(po_id=order.id, line_number=1, sku_id=s.sku_id, location_id=s.location_id, qty_open=12, expected_arrival=FIRST, status="open"))
        db.commit()
        return s

    return make


def add_item(db, s, sku_id, daily=10, on_hand=20, reserved=4, terms=True, model="naive", **supplier):
    key = {"sku_id": sku_id, "location_id": s.location_id}
    db.add(ModelSelection(run_id=s.forecast_run_id, **key, model=model, status="ok" if model else "insufficient_history", reason="test"))
    if model:
        db.add_all([ForecastPoint(run_id=s.forecast_run_id, **key, date=FIRST + timedelta(days=i), model=model, p50=daily) for i in range(28)])
        db.add(BacktestFold(run_id=s.forecast_run_id, **key, model=model, cutoff=CUTOFF - timedelta(days=28), mae=1, wape=Decimal("0.2"), bias=0, days=28, actual=140))
    db.add(InventorySnapshot(tenant_id=s.tenant_id, **key, as_of=datetime(2026, 1, 31, 18, tzinfo=UTC), on_hand=on_hand, reserved=reserved))
    if terms:
        db.add(SupplierItem(**{"tenant_id": s.tenant_id, "supplier_id": s.supplier.id, "sku_id": sku_id, "lead_time_days": 3, "moq": 12,
                               "pack_qty": 6, "unit_cost": 28, "currency": "INR", **supplier}))


def add_sku(db, s, code, **item):
    sku = Sku(tenant_id=s.tenant_id, code=code, name=code, unit="unit")
    db.add(sku)
    db.flush()
    add_item(db, s, sku.id, **item)
    db.commit()
    return sku


def approve(client, headers, url, version=1):
    return client.post(f"{url}/approve", headers=headers, json={"version": version})


def make_plan(client, s, **params):
    scenario = client.post(f"{API}/scenarios", headers=s.headers, json={"name": "Plan", "forecast_run_id": s.forecast_run_id, "params": params})
    assert scenario.status_code == 201, scenario.text
    return client.post(f"{API}/scenarios/{scenario.json()['id']}/recommendation-runs", headers=s.headers)


def lines(client, s, run_id):
    return {x["sku_code"]: x for x in client.get(f"{API}/recommendation-runs/{run_id}/lines", headers=s.headers).json()}


def override(client, headers, line_id, qty, reason="Local event next week"):
    return client.post(f"{API}/recommendation-lines/{line_id}/override", headers=headers, json={"order_qty": qty, "reason": reason})


def test_golden_order_is_24_units(client, shop):
    a = shop()
    run = make_plan(client, a).json()
    assert (run["status"], run["revision"], run["planning_date"], run["is_current"]) == ("draft", 1, str(FIRST), True)
    assert (Decimal(run["total_cost"]), run["currency"], run["order_lines"], run["allocation"]) == (672, "INR", 1, None)
    line = lines(client, a, run["id"])["SKU-1"]
    assert (line["position"], Decimal(line["target_stock"]), line["need_units"], line["order_qty"]) == (28, 48, 20, 24)
    assert (Decimal(line["cost"]), line["confidence"], line["supplier_code"]) == (672, "normal", "SUP-1")
    assert any("Order quantity 24" in r for r in line["reasons"])


def test_scenarios_change_the_plan_and_never_the_forecast(db, client, shop):
    a = shop()
    before = db.execute(select(ForecastPoint.date, ForecastPoint.p50).order_by(ForecastPoint.date)).all()
    more = lines(client, a, make_plan(client, a, demand_uplift_pct=50).json()["id"])["SKU-1"]
    assert Decimal(more["target_stock"]) == 72
    # Two days late: 6 days of demand are covered, and the inbound arrives after stock runs out but still in the period.
    late = lines(client, a, make_plan(client, a, supplier_delay_days=2).json()["id"])["SKU-1"]
    assert (Decimal(late["target_stock"]), late["lead_time_days"], late["position"]) == (68, 5, 28)
    assert "late_inbound" in late["flags"]
    assert db.execute(select(ForecastPoint.date, ForecastPoint.p50).order_by(ForecastPoint.date)).all() == before


def test_lines_without_enough_information_are_withheld(db, client, shop):
    a = shop()
    add_sku(db, a, "NEW", model=None)
    add_sku(db, a, "NO-TERMS", terms=False)
    late_snapshot = add_sku(db, a, "OLD-STOCK")
    unseen = Sku(tenant_id=a.tenant_id, code="UNSEEN", name="No forecast", unit="unit")
    db.add(unseen)
    db.flush()
    db.add(InventorySnapshot(tenant_id=a.tenant_id, sku_id=unseen.id, location_id=a.location_id, as_of=datetime(2026, 1, 31, tzinfo=UTC), on_hand=5))
    for row in db.scalars(select(InventorySnapshot).where(InventorySnapshot.sku_id == late_snapshot.id)):
        row.as_of = datetime(2026, 1, 20, tzinfo=UTC)
    db.commit()
    run = make_plan(client, a).json()
    found = lines(client, a, run["id"])
    assert {c: x["flags"] for c, x in found.items() if x["status"] == "withheld"} == {
        "NEW": ["insufficient_history"], "NO-TERMS": ["no_supplier"], "OLD-STOCK": ["stale_snapshot"], "UNSEEN": ["no_forecast"]}
    assert all(found[c]["cost"] is None and found[c]["order_qty"] == 0 for c in ("NEW", "NO-TERMS", "OLD-STOCK", "UNSEEN"))
    assert run["withheld_lines"] == 4
    assert override(client, a.headers, found["NO-TERMS"]["id"], 12).status_code == 409


def test_budget_is_respected_and_compared_with_greedy(db, client, shop):
    a = shop()
    add_sku(db, a, "SKU-2", on_hand=0, reserved=0, unit_cost=10)
    run = make_plan(client, a, budget="500").json()
    plan = run["allocation"]
    assert plan["chosen"]["status"] == "optimal"
    assert Decimal(run["total_cost"]) == Decimal(plan["chosen"]["cost"]) <= 500 < Decimal(run["cost_before_budget"])
    assert plan["chosen"]["unmet_units"] > 0
    assert plan["chosen"]["objective"] <= plan["greedy"]["objective"]
    found = lines(client, a, run["id"])
    assert all(x["order_qty"] % 6 == 0 and (x["order_qty"] == 0 or x["order_qty"] >= 12) for x in found.values())
    assert (found["SKU-1"]["qty_before_budget"], "budget_limited" in found["SKU-1"]["flags"]) == (24, True)
    enough = make_plan(client, a, budget="100000").json()
    assert (enough["total_cost"], enough["allocation"]["chosen"]["unmet_units"]) == (enough["cost_before_budget"], 0)


def test_supplier_capacity_and_currency_limits(db, client, shop):
    a = shop()
    item = db.scalars(select(SupplierItem)).one()
    item.capacity_qty = 20
    db.commit()
    line = lines(client, a, make_plan(client, a).json()["id"])["SKU-1"]
    assert (line["order_qty"], "capacity_limited" in line["flags"]) == (18, True)
    assert override(client, a.headers, line["id"], 24).status_code == 422
    item.currency = "USD"
    db.commit()
    add_sku(db, a, "SKU-2", on_hand=0, reserved=0, unit_cost=10)
    run = make_plan(client, a, budget="100").json()  # a price in dollars must not block the budget for everything else
    found = lines(client, a, run["id"])
    assert (found["SKU-1"]["order_qty"], "outside_budget" in found["SKU-1"]["flags"]) == (18, True)
    assert (run["other_currency_lines"], Decimal(run["total_cost"]) <= 100) == (1, True)
    assert run["allocation"]["needed_units"] == found["SKU-2"]["need_units"]


def test_a_large_supplier_minimum_is_pointed_out(db, client, shop):
    a = shop()
    normal = lines(client, a, make_plan(client, a).json()["id"])["SKU-1"]
    assert "large_minimum" not in normal["flags"]
    db.scalars(select(SupplierItem)).one().moq = 6000
    db.commit()
    line = lines(client, a, make_plan(client, a).json()["id"])["SKU-1"]
    assert (line["order_qty"], "large_minimum" in line["flags"]) == (6000, True)
    assert f"Only {line['need_units']} units are needed" in line["reasons"][-1]
    cut = lines(client, a, make_plan(client, a, budget="1").json()["id"])["SKU-1"]
    assert (cut["order_qty"], "large_minimum" in cut["flags"]) == (0, False)


def test_planning_date_must_be_covered_by_the_forecast(client, shop):
    a = shop()
    assert make_plan(client, a, planning_date=str(CUTOFF)).status_code == 422
    assert make_plan(client, a, planning_date=str(CUTOFF + timedelta(days=29))).status_code == 422
    assert make_plan(client, a, planning_date=str(FIRST + timedelta(days=1))).status_code == 201


def test_override_approve_export_and_revise(db, client, shop):
    a = shop()
    add_sku(db, a, "=BAD()", on_hand=0, reserved=0)
    approver, admin = a.sign_in(Role.approver), a.sign_in(Role.admin)
    run = make_plan(client, a).json()
    url = f"{API}/recommendation-runs/{run['id']}"
    line = lines(client, a, run["id"])["SKU-1"]

    assert override(client, a.headers, line["id"], 25).status_code == 422  # not a multiple of the pack
    assert override(client, a.headers, line["id"], 6).status_code == 422  # below MOQ
    assert override(client, a.headers, line["id"], 36, "   x   ").status_code == 422  # no real reason
    assert override(client, approver, line["id"], 36).status_code == 403
    changed = override(client, admin, line["id"], 36).json()
    assert (changed["line"]["suggested_qty"], changed["line"]["order_qty"], Decimal(changed["line"]["cost"])) == (24, 36, 1008)
    assert changed["run"]["id"] == run["id"]

    assert client.get(f"{url}/export.csv", headers=a.headers).status_code == 409
    assert approve(client, a.headers, url, 2).status_code == 403  # planners cannot approve
    assert approve(client, admin, url, 2).status_code == 403  # this admin changed a line
    assert approve(client, approver, url, 2).json()["status"] == "approved"
    assert approve(client, approver, url, 2).status_code == 409

    export = client.get(f"{url}/export.csv", headers=a.headers)
    assert "draft-purchase-recommendation" in export.headers["content-disposition"]
    rows = {r["sku_code"]: r for r in csv.DictReader(io.StringIO(export.text))}
    assert set(rows) == {"SKU-1", "'=BAD()"}
    assert (rows["SKU-1"]["order_qty"], rows["SKU-1"]["reason"]) == ("36", "Override: Local event next week")
    assert db.scalars(select(ExportRecord.row_count)).all() == [2]

    revised = override(client, a.headers, line["id"], 48, "Second thoughts").json()["run"]
    assert (revised["revision"], revised["parent_run_id"], revised["status"]) == (2, run["id"], "draft")
    assert override(client, a.headers, line["id"], 60).status_code == 409  # revision 2 is open
    db.expire_all()
    assert db.get(RecommendationLine, line["id"]).order_qty == 36  # the approved revision did not move
    assert lines(client, a, revised["id"])["SKU-1"]["order_qty"] == 48
    assert approve(client, approver, f"{API}/recommendation-runs/{revised['id']}", 2).status_code == 200
    assert client.get(url, headers=a.headers).json()["status"] == "superseded"
    assert client.get(f"{url}/export.csv", headers=a.headers).status_code == 409
    assert override(client, a.headers, line["id"], 60).status_code == 409

    history = client.get(f"{url}/history", headers=a.headers).json()
    assert [e["action"] for e in history] == ["plan.created", "line.overridden", "plan.approved", "plan.exported", "plan.superseded"]
    assert (history[1]["detail"]["from_qty"], history[1]["detail"]["to_qty"], history[1]["actor"]) == (24, 36, "admin@a.example.com")


def test_nobody_approves_their_own_plan_or_an_outdated_one(db, client, shop):
    a = shop(role=Role.admin)
    approver = a.sign_in(Role.approver)
    run = make_plan(client, a).json()
    url = f"{API}/recommendation-runs/{run['id']}"
    assert approve(client, a.headers, url).status_code == 403
    db.add(ImportBatch(tenant_id=a.tenant_id, kind="inventory", checksum="y" * 64, status=ImportBatchStatus.committed, rows_total=1, rows_valid=1))
    db.commit()
    assert client.get(url, headers=a.headers).json()["is_current"] is False
    refused = approve(client, approver, url)
    assert refused.status_code == 409 and "New data" in refused.json()["detail"]


def test_other_tenants_see_nothing(client, shop):
    a, b = shop("a"), shop("b")
    run = make_plan(client, a).json()
    line = lines(client, a, run["id"])["SKU-1"]
    url = f"{API}/recommendation-runs/{run['id']}"
    approver = b.sign_in(Role.approver)
    for path in ("", "/lines", "/history", "/export.csv"):
        assert client.get(url + path, headers=b.headers).status_code == 404
    assert approve(client, approver, url).status_code == 404
    assert override(client, b.headers, line["id"], 36).status_code == 404
    assert client.post(f"{API}/scenarios/{run['scenario_id']}/recommendation-runs", headers=b.headers).status_code == 404
    body = {"name": "x", "forecast_run_id": a.forecast_run_id}
    assert client.post(f"{API}/scenarios", headers=b.headers, json=body).status_code == 404
    assert client.get(f"{API}/recommendation-runs", headers=b.headers).json() == []
    assert client.post(f"{API}/scenarios", headers=a.sign_in(Role.viewer), json=body).status_code == 403


def test_cheapest_supplier_is_used(db, client, shop):
    a = shop()
    other = Supplier(tenant_id=a.tenant_id, code="SUP-2", name="Cheaper")
    db.add(other)
    db.flush()
    db.add(SupplierItem(tenant_id=a.tenant_id, supplier_id=other.id, sku_id=a.sku_id, lead_time_days=3, moq=0, pack_qty=1, unit_cost=20, currency="INR"))
    db.commit()
    line = lines(client, a, make_plan(client, a).json()["id"])["SKU-1"]
    assert (line["supplier_code"], line["order_qty"]) == ("SUP-2", 20)


def test_only_the_reviewed_version_can_be_approved(client, shop):
    a = shop()
    approver = a.sign_in(Role.approver)
    run = make_plan(client, a).json()
    url = f"{API}/recommendation-runs/{run['id']}"
    changed = override(client, a.headers, lines(client, a, run["id"])["SKU-1"]["id"], 48).json()["run"]
    assert (run["version"], changed["version"]) == (1, 2)
    refused = approve(client, approver, url, run["version"])
    assert refused.status_code == 409 and "Review it again" in refused.json()["detail"]
    assert client.post(f"{url}/approve", headers=approver).status_code == 422
    assert approve(client, approver, url, 2).status_code == 200


def test_the_author_of_the_scenario_cannot_approve_its_plan(client, shop):
    a = shop()
    first, second = a.sign_in(Role.admin), a.sign_in(Role.approver)
    body = {"name": "Mine", "forecast_run_id": a.forecast_run_id, "params": {"demand_uplift_pct": 300}}
    scenario = client.post(f"{API}/scenarios", headers=first, json=body).json()["id"]
    run = client.post(f"{API}/scenarios/{scenario}/recommendation-runs", headers=a.headers).json()
    url = f"{API}/recommendation-runs/{run['id']}"
    assert approve(client, first, url).status_code == 403
    assert approve(client, second, url).status_code == 200


def test_amounts_in_other_currencies_are_never_mixed(db, client, shop):
    a = shop()
    other = Supplier(tenant_id=a.tenant_id, code="SUP-2", name="Abroad")
    db.add(other)
    db.flush()
    db.add(SupplierItem(tenant_id=a.tenant_id, supplier_id=other.id, sku_id=a.sku_id, lead_time_days=3, moq=0, pack_qty=1, unit_cost=1, currency="USD"))
    add_sku(db, a, "SKU-2", unit_cost=5, currency="USD")
    run = make_plan(client, a).json()
    found = lines(client, a, run["id"])
    assert found["SKU-1"]["currency"] == "INR"  # 1 USD is not cheaper than 28 INR
    assert found["SKU-2"]["currency"] == "USD"
    assert Decimal(run["total_cost"]) == Decimal(found["SKU-1"]["cost"])
    assert run["other_currency_lines"] == 1
    summary = client.get(f"{API}/operations/summary", headers=a.headers)
    assert summary.status_code == 404 or Decimal(summary.json()["plan"]["total_cost"]) == Decimal(run["total_cost"])


def test_budget_curve_matches_the_plans_made_with_those_budgets(db, client, shop):
    a, b = shop("a"), shop("b")
    add_sku(db, a, "SKU-2", on_hand=0, reserved=0, unit_cost=Decimal("3.35"))
    add_sku(db, a, "SKU-3", on_hand=44, reserved=0, unit_cost=11)
    run = make_plan(client, a).json()
    url = f"{API}/recommendation-runs/{run['id']}/budget-curve"
    curve = client.get(url, headers=a.headers).json()
    assert curve["currency"] == "INR" and Decimal(curve["full_cost"]) == Decimal(run["total_cost"])
    assert len(curve["points"]) == 10 and all(p["exact"] for p in curve["points"])
    assert 0 < curve["urgent_units"] < curve["needed_units"]
    last = curve["points"][-1]
    assert (last["covered_units"], last["covered_urgent_units"]) == (curve["needed_units"], curve["urgent_units"])
    for point in curve["points"]:
        plan = make_plan(client, a, budget=point["budget"]).json()
        chosen = plan["allocation"]["chosen"]
        assert (Decimal(plan["total_cost"]), chosen["unmet_units"]) == (Decimal(point["cost"]), curve["needed_units"] - point["covered_units"])
        assert Decimal(point["cost"]) <= Decimal(point["budget"])
    # A plan that already has a budget shows the same curve, because it starts from the quantities before the limit.
    assert client.get(f"{API}/recommendation-runs/{plan['id']}/budget-curve", headers=a.headers).json() == curve
    assert client.get(url, headers=b.headers).status_code == 404


def test_budget_curve_without_orders_or_with_two_currencies(db, client, shop):
    a = shop()
    empty = make_plan(client, a, demand_uplift_pct=-90).json()
    assert client.get(f"{API}/recommendation-runs/{empty['id']}/budget-curve", headers=a.headers).json()["points"] == []
    add_sku(db, a, "SKU-2", on_hand=0, reserved=0, currency="USD")
    mixed = make_plan(client, a).json()
    curve = client.get(f"{API}/recommendation-runs/{mixed['id']}/budget-curve", headers=a.headers).json()
    assert Decimal(curve["full_cost"]) == Decimal(mixed["total_cost"])  # without the order in dollars


def test_one_workspace_cannot_use_up_the_budget_comparisons(client, shop, monkeypatch):
    a, b = shop("a"), shop("b")
    url = {s.slug: f"{API}/recommendation-runs/{make_plan(client, s).json()['id']}/budget-curve" for s in (a, b)}
    monkeypatch.setattr(recommendations, "_curves_running", {a.tenant_id})
    refused = client.get(url["a"], headers=a.headers)
    assert refused.status_code == 503 and refused.headers["Retry-After"] == "5"
    first = client.get(url["b"], headers=b.headers)  # another workspace is not held up
    assert first.status_code == 200 and recommendations._curves_running == {a.tenant_id}
    monkeypatch.setattr(recommendations, "budget_curve", None)  # the second answer needs no new search
    assert client.get(url["b"], headers=b.headers).json() == first.json()


def test_more_money_never_covers_less_on_the_budget_curve(monkeypatch):
    """The search is cut at some budgets and not at others, so a bigger budget could show a worse split."""
    from types import SimpleNamespace

    from app.services import planning_service

    def line(n: int, need: int, moq: int, cost: str):
        return SimpleNamespace(id=n, unit_cost=Decimal(cost), expected_shortage_date=None,
                               reasons={"qty_before_budget": need, "need_units": need, "pack_qty": max(moq, 1), "moq": moq})

    rows = [line(n, 202, 0, f"0.{9991 + n % 8}") for n in range(25)]
    rows += [line(100, 3750, 3750, "1.00"), line(101, 1950, 1950, "1.01"), line(102, 1950, 1950, "1.01"), line(103, 1131, 1131, "2.00")]
    covered = [p["covered_units"] for p in planning_service.budget_curve(rows)["points"]]
    assert covered == sorted(covered)


def test_an_upload_that_waited_makes_a_newer_plan_out_of_date(db, client, shop):
    a = shop()
    db.add_all([waiting := ImportBatch(tenant_id=a.tenant_id, kind="skus", checksum="1" * 64, status=ImportBatchStatus.validated),
                ImportBatch(tenant_id=a.tenant_id, kind="skus", checksum="2" * 64, status=ImportBatchStatus.committed)])
    db.commit()
    run = make_plan(client, a).json()
    url = f"{API}/recommendation-runs/{run['id']}"
    assert client.get(url, headers=a.headers).json()["is_current"]
    waiting.status = ImportBatchStatus.committed
    db.commit()
    assert not client.get(url, headers=a.headers).json()["is_current"]


def test_older_plans_can_be_listed(client, shop):
    s = shop()
    first, second = make_plan(client, s).json(), make_plan(client, s).json()

    def get(**query):
        return client.get(f"{API}/recommendation-runs", headers=s.headers, params=query)

    assert [r["id"] for r in get(limit=1).json()] == [second["id"]]
    assert [r["id"] for r in get().json()] == [second["id"], first["id"]]
    assert get(limit=201).status_code == 422
