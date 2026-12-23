from __future__ import annotations

from datetime import date, timedelta
from threading import BoundedSemaphore

import pytest
from sqlalchemy import delete

from app.api import simulations
from app.models import DemandObservation, Role, Supplier, SupplierItem

URL = "/api/v1/simulations"
START = date(2026, 1, 1)


@pytest.fixture
def shop(db, workspace):
    a = workspace("a")
    supplier = Supplier(tenant_id=a.tenant_id, code="SUP", name="S")
    db.add(supplier)
    db.flush()
    db.add(SupplierItem(tenant_id=a.tenant_id, supplier_id=supplier.id, sku_id=a.sku_id, lead_time_days=5, moq=10, pack_qty=5, unit_cost=2, currency="INR"))
    db.add_all([DemandObservation(tenant_id=a.tenant_id, sku_id=a.sku_id, location_id=a.location_id, date=START + timedelta(days=i),
                                  quantity=20 if i % 7 in (5, 6) else 8, stockout_flag=i == 115, promotion=False) for i in range(120)])
    db.commit()
    a.body = {"sku_id": a.sku_id, "location_id": a.location_id}
    return a


def test_both_policies_face_the_same_demand_and_results_repeat(client, shop):
    first = client.post(URL, headers=shop.headers, json=shop.body)
    assert first.status_code == 200, first.text
    body = first.json()
    fixed, forecast = body["policies"]
    expected = sum(20 if i % 7 in (5, 6) else 8 for i in range(92, 120))
    assert fixed["requested_units"] == forecast["requested_units"] == expected
    assert [d["demand"] for d in fixed["daily"]] == [d["demand"] for d in forecast["daily"]]
    assert (body["first_day"], body["last_day"], len(fixed["daily"])) == (str(START + timedelta(days=92)), str(START + timedelta(days=119)), 28)
    for p in (fixed, forecast):
        assert p["fill_rate"] == pytest.approx(1 - p["shortage_units"] / expected)
        assert all(d["ordered"] % 5 == 0 and (d["ordered"] == 0 or d["ordered"] >= 10) for d in p["daily"])
        stock = body["start_on_hand"]
        for d in p["daily"]:
            stock += d["arrivals"] - d["demand"] + d["shortage_units"]
            assert d["closing"] == stock >= 0
    assert body["stockout_days_in_data"] == 1 and any("true demand" in x for x in body["assumptions"])
    assert client.post(URL, headers=shop.headers, json=shop.body).json() == body


def test_longer_delay_never_helps_when_stock_starts_empty(client, shop):
    rates = []
    for delay in (0, 5, 15):
        body = client.post(URL, headers=shop.headers, json={**shop.body, "start_on_hand": 0, "supplier_delay_days": delay}).json()
        rates.append([p["fill_rate"] for p in body["policies"]])
    for policy in (0, 1):
        assert rates[0][policy] >= rates[1][policy] >= rates[2][policy]
    assert rates[0][1] > rates[2][1]


def test_the_holdout_never_reaches_the_forecast(db, client, shop):
    before = client.post(URL, headers=shop.headers, json=shop.body).json()
    for row in db.query(DemandObservation).filter(DemandObservation.date >= START + timedelta(days=92)):
        row.quantity = 500
    db.commit()
    after = client.post(URL, headers=shop.headers, json=shop.body).json()
    first_orders = [[p["daily"][0]["ordered"] for p in body["policies"]] for body in (before, after)]
    assert first_orders[0] == first_orders[1]
    assert (before["model"], before["reorder_point"]) == (after["model"], after["reorder_point"])


def test_replays_at_the_same_time_have_a_limit(client, shop, monkeypatch):
    slots = BoundedSemaphore(1)
    monkeypatch.setattr(simulations, "_slots", slots)
    with slots:
        busy = client.post(URL, headers=shop.headers, json=shop.body)
        assert busy.status_code == 503 and busy.headers["retry-after"] == "5"
    assert [client.post(URL, headers=shop.headers, json=shop.body).status_code for _ in range(2)] == [200, 200]


def test_refusals(db, client, shop, workspace):
    b = workspace("b")
    assert client.post(URL, headers=b.headers, json=shop.body).status_code == 404
    assert client.post(URL, headers=shop.sign_in(Role.viewer), json=shop.body).status_code == 403
    assert "56 are needed" in client.post(URL, headers=shop.headers, json={**shop.body, "holdout_days": 90}).json()["detail"]
    db.execute(delete(DemandObservation).where(DemandObservation.date == START + timedelta(days=100)))
    db.commit()
    missing = client.post(URL, headers=shop.headers, json=shop.body)
    assert missing.status_code == 422 and "not zero demand" in missing.json()["detail"]
    db.execute(delete(SupplierItem))
    db.commit()
    assert "supplier terms" in client.post(URL, headers=shop.headers, json=shop.body).json()["detail"]
