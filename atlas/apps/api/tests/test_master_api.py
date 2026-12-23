from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from app.models import InventorySnapshot, Location, PoLine, PurchaseOrder, Role, Sku


def snapshot(space, day, on_hand, reserved=0, unusable=0, sku_id=None, location_id=None):
    return InventorySnapshot(tenant_id=space.tenant_id, sku_id=sku_id or space.sku_id, location_id=location_id or space.location_id,
                             as_of=datetime(2026, 1, day, 12, tzinfo=UTC), on_hand=on_hand, reserved=reserved, unusable=unusable)


@pytest.mark.parametrize("path", ["skus", "locations", "inventory"])
def test_sign_in_is_required_and_viewers_may_read(client, workspace, path):
    assert client.get(f"/api/v1/{path}").status_code == 401
    assert client.get(f"/api/v1/{path}", headers=workspace("a").sign_in(Role.viewer)).status_code == 200


def test_skus_search_filter_and_pages_stay_inside_the_tenant(db, client, workspace):
    a, b = workspace("a"), workspace("b")
    db.add_all([
        Sku(tenant_id=a.tenant_id, code="OIL-1", name="Olive oil 100%", category="Oils", unit="l"),
        Sku(tenant_id=a.tenant_id, code="OIL-2", name="Sunflower oil", category="Oils", unit="l"),
        Sku(tenant_id=b.tenant_id, code="OIL-9", name="Other tenant oil", category="Secret", unit="l"),
    ])
    db.commit()

    def codes(**params):
        body = client.get("/api/v1/skus", headers=a.headers, params=params).json()
        return body["total"], [s["code"] for s in body["items"]]

    assert codes() == (3, ["OIL-1", "OIL-2", "SKU-1"])
    assert codes(q="oil") == (2, ["OIL-1", "OIL-2"])
    assert codes(q="%") == (1, ["OIL-1"])  # a literal character, not a wildcard
    assert codes(category="General") == (1, ["SKU-1"])
    assert codes(limit=1, offset=1) == (3, ["OIL-2"])
    assert client.get("/api/v1/skus", headers=a.headers).json()["categories"] == ["General", "Oils"]
    assert client.get("/api/v1/skus?limit=0", headers=a.headers).status_code == 422


def test_inventory_uses_the_latest_snapshot_and_separates_overdue_inbound(db, client, workspace):
    a, b = workspace("a"), workspace("b")
    second = Location(tenant_id=a.tenant_id, code="WH-2", name="Second")
    db.add(second)
    db.flush()
    db.add_all([snapshot(a, 5, 99), snapshot(a, 10, 20, reserved=4, unusable=1), snapshot(a, 15, 7),
                snapshot(a, 6, 3, reserved=5, location_id=second.id), snapshot(b, 10, 1000)])
    order = PurchaseOrder(tenant_id=a.tenant_id, po_number="PO-1")
    db.add(order)
    db.flush()
    for n, (qty, day, status) in enumerate([(12, 14, "open"), (5, 10, "open"), (7, 2, "open"), (50, 12, "closed")], start=1):
        db.add(PoLine(po_id=order.id, line_number=n, sku_id=a.sku_id, location_id=a.location_id, qty_open=qty,
                      expected_arrival=date(2026, 1, day), status=status))
    db.commit()

    body = client.get("/api/v1/inventory?as_of=2026-01-10", headers=a.headers).json()
    assert (body["as_of"], body["total"], body["stale_total"]) == ("2026-01-10", 2, 1)
    first, other = body["items"]
    assert (first["on_hand"], first["usable"], first["snapshot_date"], first["is_stale"]) == (20, 15, "2026-01-10", False)
    assert (first["open_inbound_qty"], first["overdue_inbound_qty"], first["next_arrival"]) == (17, 7, "2026-01-10")
    assert (other["location_code"], other["usable"], other["snapshot_age_days"], other["is_stale"]) == ("WH-2", 0, 4, True)
    assert (other["open_inbound_qty"], other["next_arrival"]) == (0, None)

    assert client.get("/api/v1/inventory", headers=a.headers).json()["as_of"] == str(datetime.now(UTC).date())  # an old count has to look old
    assert client.get("/api/v1/inventory?as_of=2026-01-01", headers=a.headers).json()["total"] == 0
    assert client.get(f"/api/v1/inventory?location_id={second.id}", headers=a.headers).json()["total"] == 1
    assert client.get(f"/api/v1/inventory?location_id={second.id}", headers=b.headers).json()["total"] == 0


def test_inventory_without_snapshots_is_empty(client, workspace):
    body = client.get("/api/v1/inventory", headers=workspace("a").headers).json()
    assert (body["total"], body["items"]) == (0, [])
