"""The whole product path on generated files: import, forecast, plan, override, approve, export. Nothing is inserted by hand."""

from __future__ import annotations

import csv
import io
import time

import pytest

from app.models import Role
from app.synth import generate, write_to_files

API = "/api/v1"
KINDS = ("skus", "locations", "supplier_items", "sales", "inventory", "open_purchase_orders")


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    folder = tmp_path_factory.mktemp("synthetic")
    size = {"seed": 7, "days": 150, "skus": 6}
    write_to_files(generate(**size), folder, **size)
    return folder


@pytest.mark.parametrize("tenant", ["northwind-distribution", "saffron-kitchens"])
def test_files_become_an_approved_export(db, client, workspace, files, tenant):
    a = workspace("a")
    approver = a.sign_in(Role.approver)
    for kind in KINDS:
        name = f"{kind}.csv"
        content = (files / tenant / name).read_bytes()
        batch = client.post(f"{API}/imports", headers=a.headers, data={"kind": kind}, files={"file": (name, content, "text/csv")})
        assert batch.status_code in (200, 201), batch.text
        committed = client.post(f"{API}/imports/{batch.json()['id']}/commit", headers=a.headers)
        assert committed.status_code == 200, committed.text

    with client:
        run = client.post(f"{API}/forecast-runs", headers=a.headers, json={"horizon": 14}).json()
        end = time.monotonic() + 60
        while (state := client.get(f"{API}/forecast-runs/{run['id']}", headers=a.headers).json())["status"] in ("queued", "running"):
            assert time.monotonic() < end
            time.sleep(0.05)
    assert state["status"] == "succeeded", state["error"]

    body = {"name": "Base plan", "forecast_run_id": run["id"]}
    scenario = client.post(f"{API}/scenarios", headers=a.headers, json=body).json()
    plan = client.post(f"{API}/scenarios/{scenario['id']}/recommendation-runs", headers=a.headers).json()
    url = f"{API}/recommendation-runs/{plan['id']}"
    lines = client.get(f"{url}/lines", headers=a.headers).json()
    assert len(lines) == plan["total_lines"] >= 12
    orders = [x for x in lines if x["order_qty"]]
    assert orders
    for x in orders:
        assert x["order_qty"] % x["pack_qty"] == 0 and x["order_qty"] >= max(x["moq"], x["need_units"])

    changed = orders[0]["order_qty"] + orders[0]["pack_qty"]
    assert client.post(f"{API}/recommendation-lines/{orders[0]['id']}/override", headers=a.headers,
                       json={"order_qty": changed, "reason": "Extra pack for the festival"}).status_code == 200
    assert client.post(f"{url}/approve", headers=approver, json={"version": 2}).status_code == 200
    rows = list(csv.DictReader(io.StringIO(client.get(f"{url}/export.csv", headers=a.headers).text)))
    expected = {(x["sku_code"], x["location_code"]): x["order_qty"] for x in orders}
    expected[orders[0]["sku_code"], orders[0]["location_code"]] = changed
    assert {(r["sku_code"], r["location_code"]): int(r["order_qty"]) for r in rows} == expected
