from __future__ import annotations

from decimal import Decimal

from fastapi import status

from sqlalchemy import select

from app.models import (
    AuditEvent,
    CalendarEvent,
    InventoryPolicy,
    Location,
    Role,
    Sku,
    Supplier,
    SupplierItem,
)


class TestSettingsGet:
    """GET /api/v1/settings"""

    def test_get_settings_returns_tenant_data(self, db, client, workspace):
        a = workspace("tenant-a")
        db.commit()

        resp = client.get("/api/v1/settings", headers=a.headers)
        assert resp.status_code == status.HTTP_200_OK
        data = resp.json()

        assert data["tenant"]["id"] == a.tenant_id
        assert data["tenant"]["slug"] == "tenant-a"
        assert data["tenant"]["name"] == "tenant-a"
        assert data["tenant"]["currency"] == "INR"
        assert data["tenant"]["timezone"] == "UTC"
        assert data["tenant"]["industry_pack"]["key"] == "wholesale_distributor"
        assert "label" in data["tenant"]["industry_pack"]
        assert "allowed_units" in data["tenant"]["industry_pack"]
        assert "notes" in data["tenant"]["industry_pack"]

        assert data["default_policy"] is None
        assert data["policy_overrides"] == []
        assert data["policy_overrides"] == []
        assert data["supplier_items"] == []
        assert data["calendar_events"] == []
        assert len(data["members"]) == 1
        assert data["members"][0]["role"] == "planner"

    def test_get_settings_shows_only_this_tenant(self, db, client, workspace):
        a = workspace("tenant-a")
        b = workspace("tenant-b")

        # Add data to tenant-b
        sku_b = Sku(tenant_id=b.tenant_id, code="SKU-B", name="B", unit="EA")
        loc_b = Location(tenant_id=b.tenant_id, code="WH-B", name="B")
        db.add_all([sku_b, loc_b])
        db.add(InventoryPolicy(tenant_id=b.tenant_id, review_interval_days=5, service_buffer_days=Decimal("2.0")))
        db.commit()

        resp = client.get("/api/v1/settings", headers=a.headers)
        assert resp.status_code == status.HTTP_200_OK
        data = resp.json()

        assert data["tenant"]["id"] == a.tenant_id
        assert data["default_policy"] is None
        assert data["policy_overrides"] == []
        assert data["policy_overrides"] == []

    def test_get_settings_includes_supplier_items(self, db, client, workspace):
        a = workspace("tenant-a")
        supplier = Supplier(tenant_id=a.tenant_id, code="SUP-1", name="Supplier One")
        db.add(supplier)
        db.flush()
        db.add(
            SupplierItem(
                tenant_id=a.tenant_id,
                supplier_id=supplier.id,
                sku_id=a.sku_id,
                lead_time_days=7,
                moq=10,
                pack_qty=5,
                unit_cost=Decimal("12.50"),
                currency="INR",
                capacity_qty=1000,
            )
        )
        db.commit()

        resp = client.get("/api/v1/settings", headers=a.headers)
        assert resp.status_code == status.HTTP_200_OK
        data = resp.json()

        assert len(data["supplier_items"]) == 1
        item = data["supplier_items"][0]
        assert item["supplier_code"] == "SUP-1"
        assert item["sku_code"] == "SKU-1"
        assert item["lead_time_days"] == 7
        assert item["moq"] == 10
        assert item["pack_qty"] == 5
        assert item["unit_cost"] == "12.5000"
        assert item["currency"] == "INR"
        assert item["capacity_qty"] == 1000

    def test_get_settings_includes_calendar_events(self, db, client, workspace):
        a = workspace("tenant-a")
        db.add(
            CalendarEvent(
                tenant_id=a.tenant_id,
                location_id=a.location_id,
                date="2025-01-01",
                kind="holiday",
                name="New Year",
                known_at="2024-01-01",
            )
        )
        db.commit()

        resp = client.get("/api/v1/settings", headers=a.headers)
        assert resp.status_code == status.HTTP_200_OK
        data = resp.json()

        assert len(data["calendar_events"]) == 1
        evt = data["calendar_events"][0]
        assert evt["date"] == "2025-01-01"
        assert evt["kind"] == "holiday"
        assert evt["name"] == "New Year"
        assert evt["location_code"] == "WH-1"

    def test_get_settings_includes_members_with_roles(self, db, client, workspace):
        a = workspace("tenant-a")
        # Add another member
        a.sign_in(Role.viewer)
        db.commit()

        resp = client.get("/api/v1/settings", headers=a.headers)
        assert resp.status_code == status.HTTP_200_OK
        data = resp.json()

        assert len(data["members"]) == 2
        roles = {m["role"] for m in data["members"]}
        assert roles == {"planner", "viewer"}

    def test_get_settings_requires_view_permission(self, db, client, workspace):
        a = workspace("tenant-a", role=Role.viewer)
        db.commit()

        resp = client.get("/api/v1/settings", headers=a.headers)
        assert resp.status_code == status.HTTP_200_OK


class TestSettingsPolicyUpsert:
    """PUT /api/v1/settings/policy"""

    def test_admin_upserts_default_policy_twice_one_row_remains(self, db, client, workspace):
        a = workspace("tenant-a", role=Role.admin)
        db.commit()

        # First upsert
        resp1 = client.put(
            "/api/v1/settings/policy",
            headers=a.headers,
            json={"review_interval_days": 7, "service_buffer_days": 3.0},
        )
        assert resp1.status_code == status.HTTP_200_OK
        data1 = resp1.json()
        assert data1["review_interval_days"] == 7
        assert data1["service_buffer_days"] == "3.00"
        assert data1["sku_id"] is None
        assert data1["location_id"] is None
        policy_id = data1["id"]

        # Second upsert (same tenant, no sku/location -> default)
        resp2 = client.put(
            "/api/v1/settings/policy",
            headers=a.headers,
            json={"review_interval_days": 14, "service_buffer_days": 5.5},
        )
        assert resp2.status_code == status.HTTP_200_OK
        data2 = resp2.json()
        assert data2["id"] == policy_id
        assert data2["review_interval_days"] == 14
        assert data2["service_buffer_days"] == "5.50"

        # Verify only one row in DB
        policies = db.query(InventoryPolicy).filter(InventoryPolicy.tenant_id == a.tenant_id).all()
        assert len(policies) == 1
        assert policies[0].review_interval_days == 14
        assert policies[0].service_buffer_days == Decimal("5.50")

    def test_admin_upserts_sku_override(self, db, client, workspace):
        a = workspace("tenant-a", role=Role.admin)
        db.commit()

        resp = client.put(
            "/api/v1/settings/policy",
            headers=a.headers,
            json={"sku_id": a.sku_id, "review_interval_days": 5, "service_buffer_days": 2.0},
        )
        assert resp.status_code == status.HTTP_200_OK
        data = resp.json()
        assert data["sku_id"] == a.sku_id
        assert data["location_id"] is None
        assert data["review_interval_days"] == 5
        assert data["service_buffer_days"] == "2.00"

        # Verify in DB
        policy = db.query(InventoryPolicy).filter(
            InventoryPolicy.tenant_id == a.tenant_id,
            InventoryPolicy.sku_id == a.sku_id,
        ).one()
        assert policy.review_interval_days == 5
        assert policy.service_buffer_days == Decimal("2.00")

    def test_admin_upserts_location_override(self, db, client, workspace):
        a = workspace("tenant-a", role=Role.admin)
        db.commit()

        resp = client.put(
            "/api/v1/settings/policy",
            headers=a.headers,
            json={"location_id": a.location_id, "review_interval_days": 10, "service_buffer_days": 1.5},
        )
        assert resp.status_code == status.HTTP_200_OK
        data = resp.json()
        assert data["location_id"] == a.location_id
        assert data["sku_id"] is None

    def test_admin_upserts_sku_location_override(self, db, client, workspace):
        a = workspace("tenant-a", role=Role.admin)
        db.commit()

        resp = client.put(
            "/api/v1/settings/policy",
            headers=a.headers,
            json={
                "sku_id": a.sku_id,
                "location_id": a.location_id,
                "review_interval_days": 3,
                "service_buffer_days": 0.5,
            },
        )
        assert resp.status_code == status.HTTP_200_OK
        data = resp.json()
        assert data["sku_id"] == a.sku_id
        assert data["location_id"] == a.location_id

    def test_planner_gets_403_on_put(self, db, client, workspace):
        a = workspace("tenant-a", role=Role.planner)
        db.commit()

        resp = client.put(
            "/api/v1/settings/policy",
            headers=a.headers,
            json={"review_interval_days": 7, "service_buffer_days": 3.0},
        )
        assert resp.status_code == status.HTTP_403_FORBIDDEN

    def test_viewer_gets_403_on_put(self, db, client, workspace):
        a = workspace("tenant-a", role=Role.viewer)
        db.commit()

        resp = client.put(
            "/api/v1/settings/policy",
            headers=a.headers,
            json={"review_interval_days": 7, "service_buffer_days": 3.0},
        )
        assert resp.status_code == status.HTTP_403_FORBIDDEN

    def test_analyst_gets_403_on_put(self, db, client, workspace):
        a = workspace("tenant-a", role=Role.analyst)
        db.commit()

        resp = client.put(
            "/api/v1/settings/policy",
            headers=a.headers,
            json={"review_interval_days": 7, "service_buffer_days": 3.0},
        )
        assert resp.status_code == status.HTTP_403_FORBIDDEN

    def test_sku_of_another_tenant_gives_404(self, db, client, workspace):
        a = workspace("tenant-a", role=Role.admin)
        b = workspace("tenant-b")
        db.commit()

        resp = client.put(
            "/api/v1/settings/policy",
            headers=a.headers,
            json={"sku_id": b.sku_id, "review_interval_days": 7, "service_buffer_days": 3.0},
        )
        assert resp.status_code == status.HTTP_404_NOT_FOUND

    def test_location_of_another_tenant_gives_404(self, db, client, workspace):
        a = workspace("tenant-a", role=Role.admin)
        b = workspace("tenant-b")
        db.commit()

        resp = client.put(
            "/api/v1/settings/policy",
            headers=a.headers,
            json={"location_id": b.location_id, "review_interval_days": 7, "service_buffer_days": 3.0},
        )
        assert resp.status_code == status.HTTP_404_NOT_FOUND

    def test_review_interval_days_out_of_range_gives_422(self, db, client, workspace):
        a = workspace("tenant-a", role=Role.admin)
        db.commit()

        # Too low
        resp = client.put(
            "/api/v1/settings/policy",
            headers=a.headers,
            json={"review_interval_days": 0, "service_buffer_days": 3.0},
        )
        assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

        # Too high
        resp = client.put(
            "/api/v1/settings/policy",
            headers=a.headers,
            json={"review_interval_days": 91, "service_buffer_days": 3.0},
        )
        assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    def test_service_buffer_days_out_of_range_gives_422(self, db, client, workspace):
        a = workspace("tenant-a", role=Role.admin)
        db.commit()

        # Negative
        resp = client.put(
            "/api/v1/settings/policy",
            headers=a.headers,
            json={"review_interval_days": 7, "service_buffer_days": -1},
        )
        assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

        # Too high
        resp = client.put(
            "/api/v1/settings/policy",
            headers=a.headers,
            json={"review_interval_days": 7, "service_buffer_days": 61},
        )
        assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    def test_audit_event_created_with_old_and_new_values(self, db, client, workspace):
        a = workspace("tenant-a", role=Role.admin)
        db.commit()

        # First upsert (create)
        resp1 = client.put(
            "/api/v1/settings/policy",
            headers=a.headers,
            json={"review_interval_days": 7, "service_buffer_days": 3.0},
        )
        assert resp1.status_code == status.HTTP_200_OK
        policy_id = resp1.json()["id"]

        # Second upsert (update)
        resp2 = client.put(
            "/api/v1/settings/policy",
            headers=a.headers,
            json={"review_interval_days": 14, "service_buffer_days": 5.5},
        )
        assert resp2.status_code == status.HTTP_200_OK

        db.expire_all()
        from app.models import AuditEvent
        audits = db.query(AuditEvent).filter(
            AuditEvent.tenant_id == a.tenant_id,
            AuditEvent.entity == "inventory_policy",
            AuditEvent.entity_id == str(policy_id),
        ).order_by(AuditEvent.created_at).all()

        assert len(audits) == 2
        # First audit: create
        assert audits[0].action == "policy.created"
        assert audits[0].detail["new"]["review_interval_days"] == 7
        assert audits[0].detail["new"]["service_buffer_days"] == "3.00"
        assert "old" not in audits[0].detail or audits[0].detail["old"] is None

        # Second audit: update
        assert audits[1].action == "policy.updated"
        assert audits[1].detail["old"]["review_interval_days"] == 7
        assert audits[1].detail["old"]["service_buffer_days"] == "3.00"
        assert audits[1].detail["new"]["review_interval_days"] == 14
        assert audits[1].detail["new"]["service_buffer_days"] == "5.50"


class TestSettingsCalendarEvents:
    """POST and DELETE /api/v1/settings/calendar-events"""

    def test_admin_can_create_calendar_event(self, db, client, workspace):
        a = workspace("tenant-a", role=Role.admin)
        db.commit()

        resp = client.post(
            "/api/v1/settings/calendar-events",
            headers=a.headers,
            json={
                "date": "2025-12-25",
                "kind": "holiday",
                "name": "Christmas",
                "known_at": "2024-01-01",
                "location_id": a.location_id,
            },
        )
        assert resp.status_code == status.HTTP_201_CREATED
        data = resp.json()
        assert data["date"] == "2025-12-25"
        assert data["kind"] == "holiday"
        assert data["name"] == "Christmas"
        assert data["location_id"] == a.location_id

        # Verify in DB
        db.expire_all()
        evt = db.query(CalendarEvent).filter(CalendarEvent.tenant_id == a.tenant_id).one()
        assert evt.date.isoformat() == "2025-12-25"
        assert evt.kind == "holiday"
        assert evt.name == "Christmas"

    def test_admin_can_create_calendar_event_without_location(self, db, client, workspace):
        a = workspace("tenant-a", role=Role.admin)
        db.commit()

        resp = client.post(
            "/api/v1/settings/calendar-events",
            headers=a.headers,
            json={
                "date": "2025-01-01",
                "kind": "holiday",
                "name": "New Year",
                "known_at": "2024-01-01",
            },
        )
        assert resp.status_code == status.HTTP_201_CREATED
        data = resp.json()
        assert data["location_id"] is None

    def test_planner_gets_403_on_post_calendar_event(self, db, client, workspace):
        a = workspace("tenant-a", role=Role.planner)
        db.commit()

        resp = client.post(
            "/api/v1/settings/calendar-events",
            headers=a.headers,
            json={
                "date": "2025-12-25",
                "kind": "holiday",
                "name": "Christmas",
                "known_at": "2024-01-01",
            },
        )
        assert resp.status_code == status.HTTP_403_FORBIDDEN

    def test_admin_can_delete_calendar_event(self, db, client, workspace):
        a = workspace("tenant-a", role=Role.admin)
        evt = CalendarEvent(
            tenant_id=a.tenant_id,
            location_id=a.location_id,
            date="2025-12-25",
            kind="holiday",
            name="Christmas",
            known_at="2024-01-01",
        )
        db.add(evt)
        db.commit()
        evt_id = evt.id

        resp = client.delete(f"/api/v1/settings/calendar-events/{evt_id}", headers=a.headers)
        assert resp.status_code == status.HTTP_204_NO_CONTENT

        db.expire_all()
        assert db.query(CalendarEvent).filter(CalendarEvent.id == evt_id).first() is None

    def test_planner_gets_403_on_delete_calendar_event(self, db, client, workspace):
        a = workspace("tenant-a", role=Role.planner)
        evt = CalendarEvent(
            tenant_id=a.tenant_id,
            location_id=a.location_id,
            date="2025-12-25",
            kind="holiday",
            name="Christmas",
            known_at="2024-01-01",
        )
        db.add(evt)
        db.commit()
        evt_id = evt.id

        resp = client.delete(f"/api/v1/settings/calendar-events/{evt_id}", headers=a.headers)
        assert resp.status_code == status.HTTP_403_FORBIDDEN

    def test_delete_calendar_event_of_another_tenant_gives_404(self, db, client, workspace):
        a = workspace("tenant-a", role=Role.admin)
        b = workspace("tenant-b")
        evt = CalendarEvent(
            tenant_id=b.tenant_id,
            location_id=b.location_id,
            date="2025-12-25",
            kind="holiday",
            name="Christmas",
            known_at="2024-01-01",
        )
        db.add(evt)
        db.commit()
        evt_id = evt.id

        resp = client.delete(f"/api/v1/settings/calendar-events/{evt_id}", headers=a.headers)
        assert resp.status_code == status.HTTP_404_NOT_FOUND

    def test_audit_event_created_for_calendar_event_create(self, db, client, workspace):
        a = workspace("tenant-a", role=Role.admin)
        db.commit()

        resp = client.post(
            "/api/v1/settings/calendar-events",
            headers=a.headers,
            json={
                "date": "2025-12-25",
                "kind": "holiday",
                "name": "Christmas",
                "known_at": "2024-01-01",
            },
        )
        assert resp.status_code == status.HTTP_201_CREATED
        evt_id = resp.json()["id"]

        db.expire_all()
        from app.models import AuditEvent
        audit = db.query(AuditEvent).filter(
            AuditEvent.tenant_id == a.tenant_id,
            AuditEvent.entity == "calendar_event",
            AuditEvent.entity_id == str(evt_id),
            AuditEvent.action == "calendar_event.created",
        ).one()

        assert audit.detail["new"]["date"] == "2025-12-25"
        assert audit.detail["new"]["kind"] == "holiday"
        assert audit.detail["new"]["name"] == "Christmas"

    def test_audit_event_created_for_calendar_event_delete(self, db, client, workspace):
        a = workspace("tenant-a", role=Role.admin)
        evt = CalendarEvent(
            tenant_id=a.tenant_id,
            location_id=a.location_id,
            date="2025-12-25",
            kind="holiday",
            name="Christmas",
            known_at="2024-01-01",
        )
        db.add(evt)
        db.commit()
        evt_id = evt.id

        resp = client.delete(f"/api/v1/settings/calendar-events/{evt_id}", headers=a.headers)
        assert resp.status_code == status.HTTP_204_NO_CONTENT

        db.expire_all()
        from app.models import AuditEvent
        audit = db.query(AuditEvent).filter(
            AuditEvent.tenant_id == a.tenant_id,
            AuditEvent.entity == "calendar_event",
            AuditEvent.entity_id == str(evt_id),
            AuditEvent.action == "calendar_event.deleted",
        ).one()

        assert audit.detail["old"]["date"] == "2025-12-25"
        assert audit.detail["old"]["kind"] == "holiday"
        assert audit.detail["old"]["name"] == "Christmas"


class TestSettingsPolicyGetAfterUpsert:
    """Verify GET /api/v1/settings reflects policy upserts"""

    def test_get_shows_default_policy_after_upsert(self, db, client, workspace):
        a = workspace("tenant-a", role=Role.admin)
        db.commit()

        client.put(
            "/api/v1/settings/policy",
            headers=a.headers,
            json={"review_interval_days": 7, "service_buffer_days": 3.0},
        )
        db.commit()

        resp = client.get("/api/v1/settings", headers=a.headers)
        assert resp.status_code == status.HTTP_200_OK
        data = resp.json()

        assert data["default_policy"] is not None
        assert data["default_policy"]["review_interval_days"] == 7
        assert data["default_policy"]["service_buffer_days"] == "3.00"

    def test_get_shows_sku_override(self, db, client, workspace):
        a = workspace("tenant-a", role=Role.admin)
        db.commit()

        client.put(
            "/api/v1/settings/policy",
            headers=a.headers,
            json={"sku_id": a.sku_id, "review_interval_days": 5, "service_buffer_days": 2.0},
        )
        db.commit()

        resp = client.get("/api/v1/settings", headers=a.headers)
        assert resp.status_code == status.HTTP_200_OK
        data = resp.json()

        assert len(data["policy_overrides"]) == 1
        assert data["policy_overrides"][0]["sku_id"] == a.sku_id
        assert data["policy_overrides"][0]["review_interval_days"] == 5

    def test_get_shows_location_override(self, db, client, workspace):
        a = workspace("tenant-a", role=Role.admin)
        db.commit()

        client.put(
            "/api/v1/settings/policy",
            headers=a.headers,
            json={"location_id": a.location_id, "review_interval_days": 10, "service_buffer_days": 1.5},
        )
        db.commit()

        resp = client.get("/api/v1/settings", headers=a.headers)
        assert resp.status_code == status.HTTP_200_OK
        data = resp.json()

        assert len(data["policy_overrides"]) == 1
        assert data["policy_overrides"][0]["location_id"] == a.location_id

    def test_get_shows_sku_location_override(self, db, client, workspace):
        a = workspace("tenant-a", role=Role.admin)
        db.commit()

        client.put(
            "/api/v1/settings/policy",
            headers=a.headers,
            json={
                "sku_id": a.sku_id,
                "location_id": a.location_id,
                "review_interval_days": 3,
                "service_buffer_days": 0.5,
            },
        )
        db.commit()

        resp = client.get("/api/v1/settings", headers=a.headers)
        assert resp.status_code == status.HTTP_200_OK
        data = resp.json()

        all_overrides = data["policy_overrides"]
        found = any(
            o.get("sku_id") == a.sku_id and o.get("location_id") == a.location_id
            for o in all_overrides
        )
        assert found, "SKU+Location override not found in response"


def test_deleting_an_override_is_audited_and_tenant_scoped(db, client, workspace):
    a, b = workspace("a", role=Role.admin), workspace("b", role=Role.admin)
    url = "/api/v1/settings/policy"
    body = {"sku_id": a.sku_id, "review_interval_days": 3, "service_buffer_days": 1}
    saved = client.put(url, headers=a.headers, json=body).json()
    assert client.delete(f"{url}/{saved['id']}", headers=b.headers).status_code == 404
    assert client.delete(f"{url}/{saved['id']}", headers=a.sign_in(Role.planner)).status_code == 403
    listed = client.get("/api/v1/settings", headers=a.headers).json()["policy_overrides"]
    assert [(p["sku_code"], p["location_code"]) for p in listed] == [("SKU-1", None)]
    assert client.delete(f"{url}/{saved['id']}", headers=a.headers).status_code == 204
    assert client.get("/api/v1/settings", headers=a.headers).json()["policy_overrides"] == []
    actions = db.scalars(select(AuditEvent.action).order_by(AuditEvent.id)).all()
    assert actions == ["policy.created", "policy.deleted"]
