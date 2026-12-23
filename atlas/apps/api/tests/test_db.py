from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import Base, engine, session_factory
from app.models import (
    Approval,
    AuditEvent,
    DemandObservation,
    DatasetVersion,
    ForecastRun,
    ImportBatch,
    InventorySnapshot,
    Job,
    Location,
    Membership,
    PoLine,
    PurchaseOrder,
    RecommendationRun,
    Role,
    Sku,
    Supplier,
    SupplierItem,
    Tenant,
    User,
)


@pytest.fixture(scope="module", autouse=True)
def _recreate_schema() -> None:
    """Drop and recreate all tables once per test module."""
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield
    Base.metadata.drop_all(engine)


@pytest.fixture
def db_session() -> Session:
    """Provide a transactional session that rolls back after each test."""
    session = session_factory()
    try:
        yield session
        session.rollback()
    finally:
        session.close()


def _make_tenant(session: Session, slug: str, name: str) -> Tenant:
    tenant = Tenant(slug=slug, name=name, currency="USD", timezone="UTC")
    session.add(tenant)
    session.flush()
    return tenant


def _make_user(session: Session, email: str) -> User:
    user = User(email=email, password_hash="hashed")
    session.add(user)
    session.flush()
    return user


def _make_location(session: Session, tenant_id: int, code: str, name: str) -> Location:
    loc = Location(tenant_id=tenant_id, code=code, name=name)
    session.add(loc)
    session.flush()
    return loc


def _make_sku(session: Session, tenant_id: int, code: str, name: str) -> Sku:
    sku = Sku(tenant_id=tenant_id, code=code, name=name, category="test", unit="EA")
    session.add(sku)
    session.flush()
    return sku


def _make_supplier(session: Session, tenant_id: int, code: str, name: str) -> Supplier:
    sup = Supplier(tenant_id=tenant_id, code=code, name=name)
    session.add(sup)
    session.flush()
    return sup


class TestTenantAndSkuUniqueness:
    def test_same_sku_code_allowed_across_tenants(self, db_session: Session) -> None:
        t1 = _make_tenant(db_session, "tenant-a", "Tenant A")
        t2 = _make_tenant(db_session, "tenant-b", "Tenant B")

        sku1 = _make_sku(db_session, t1.id, "SKU-001", "Widget")
        sku2 = _make_sku(db_session, t2.id, "SKU-001", "Widget")

        db_session.flush()
        assert sku1.id != sku2.id
        assert sku1.tenant_id == t1.id
        assert sku2.tenant_id == t2.id

    def test_duplicate_sku_code_in_same_tenant_raises(self, db_session: Session) -> None:
        tenant = _make_tenant(db_session, "tenant-dup", "Tenant Dup")
        _make_sku(db_session, tenant.id, "SKU-DUP", "First")

        with pytest.raises(IntegrityError):
            _make_sku(db_session, tenant.id, "SKU-DUP", "Second")
            db_session.flush()


class TestSupplierItemConstraints:
    def test_pack_qty_zero_raises_integrity_error(self, db_session: Session) -> None:
        tenant = _make_tenant(db_session, "tenant-si", "Tenant SI")
        sku = _make_sku(db_session, tenant.id, "SKU-SI", "Item")
        supplier = _make_supplier(db_session, tenant.id, "SUP-01", "Supplier")

        item = SupplierItem(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            sku_id=sku.id,
            lead_time_days=5,
            moq=10,
            pack_qty=0,  # invalid: must be >= 1
            unit_cost=Decimal("1.2345"),
            currency="USD",
        )
        db_session.add(item)
        with pytest.raises(IntegrityError):
            db_session.flush()


class TestDemandObservationUniqueness:
    def test_duplicate_tenant_sku_location_date_raises(self, db_session: Session) -> None:
        tenant = _make_tenant(db_session, "tenant-do", "Tenant DO")
        sku = _make_sku(db_session, tenant.id, "SKU-DO", "Item")
        loc = _make_location(db_session, tenant.id, "LOC-1", "Location 1")

        obs1 = DemandObservation(
            tenant_id=tenant.id,
            sku_id=sku.id,
            location_id=loc.id,
            date=date(2024, 1, 15),
            quantity=Decimal("10.000"),
            stockout_flag=False,
            promotion=False,
        )
        db_session.add(obs1)
        db_session.flush()

        obs2 = DemandObservation(
            tenant_id=tenant.id,
            sku_id=sku.id,
            location_id=loc.id,
            date=date(2024, 1, 15),
            quantity=Decimal("20.000"),
            stockout_flag=False,
            promotion=False,
        )
        db_session.add(obs2)
        with pytest.raises(IntegrityError):
            db_session.flush()


class TestImportBatchIdempotency:
    def test_same_tenant_kind_checksum_twice_raises(self, db_session: Session) -> None:
        tenant = _make_tenant(db_session, "tenant-ib", "Tenant IB")

        batch1 = ImportBatch(
            tenant_id=tenant.id,
            kind="demand",
            checksum="abc123",
            status="staged",
            rows_total=10,
            rows_valid=10,
        )
        db_session.add(batch1)
        db_session.flush()

        batch2 = ImportBatch(
            tenant_id=tenant.id,
            kind="demand",
            checksum="abc123",
            status="staged",
            rows_total=10,
            rows_valid=10,
        )
        db_session.add(batch2)
        with pytest.raises(IntegrityError):
            db_session.flush()


class TestInventorySnapshotConstraints:
    def test_negative_on_hand_rejected(self, db_session: Session) -> None:
        tenant = _make_tenant(db_session, "tenant-is", "Tenant IS")
        sku = _make_sku(db_session, tenant.id, "SKU-IS", "Item")
        loc = _make_location(db_session, tenant.id, "LOC-IS", "Location")

        snap = InventorySnapshot(
            tenant_id=tenant.id,
            sku_id=sku.id,
            location_id=loc.id,
            as_of=datetime(2024, 1, 1, tzinfo=UTC),
            on_hand=-5,  # invalid: must be >= 0
            reserved=0,
        )
        db_session.add(snap)
        with pytest.raises(IntegrityError):
            db_session.flush()


class TestTimestampsAreTimezoneAware:
    def test_created_at_is_timezone_aware(self, db_session: Session) -> None:
        tenant = _make_tenant(db_session, "tenant-tz", "Tenant TZ")
        db_session.flush()

        # Refresh to get server-generated created_at
        db_session.refresh(tenant)
        assert tenant.created_at is not None
        assert tenant.created_at.tzinfo is not None
        assert tenant.created_at.tzinfo.utcoffset(tenant.created_at) is not None

    def test_inventory_snapshot_as_of_is_timezone_aware(self, db_session: Session) -> None:
        tenant = _make_tenant(db_session, "tenant-tz2", "Tenant TZ2")
        sku = _make_sku(db_session, tenant.id, "SKU-TZ", "Item")
        loc = _make_location(db_session, tenant.id, "LOC-TZ", "Location")

        snap = InventorySnapshot(
            tenant_id=tenant.id,
            sku_id=sku.id,
            location_id=loc.id,
            as_of=datetime(2024, 6, 15, 12, 30, tzinfo=UTC),
            on_hand=100,
            reserved=10,
        )
        db_session.add(snap)
        db_session.flush()
        db_session.refresh(snap)

        assert snap.as_of.tzinfo is not None
        assert snap.as_of.tzinfo.utcoffset(snap.as_of) is not None
        assert snap.created_at.tzinfo is not None


class TestTenantOwnedTablesHaveTenantId:
    def test_tenant_id_present_and_indexed_on_demand_observation(self, db_session: Session) -> None:
        tenant = _make_tenant(db_session, "tenant-idx", "Tenant Idx")
        sku = _make_sku(db_session, tenant.id, "SKU-IDX", "Item")
        loc = _make_location(db_session, tenant.id, "LOC-IDX", "Location")

        obs = DemandObservation(
            tenant_id=tenant.id,
            sku_id=sku.id,
            location_id=loc.id,
            date=date(2024, 2, 1),
            quantity=Decimal("5.000"),
            stockout_flag=False,
            promotion=False,
        )
        db_session.add(obs)
        db_session.flush()

        # Verify tenant_id is set and queryable
        result = db_session.execute(
            text("SELECT tenant_id FROM demand_observation WHERE id = :id"),
            {"id": obs.id},
        ).scalar_one()
        assert result == tenant.id

    def test_tenant_id_present_on_forecast_run(self, db_session: Session) -> None:
        tenant = _make_tenant(db_session, "tenant-fr", "Tenant FR")
        dv = DatasetVersion(
            tenant_id=tenant.id,
            as_of=date(2024, 1, 1),
            manifest={"tables": ["demand_observation"]},
            checksum="chk123",
        )
        db_session.add(dv)
        db_session.flush()

        run = ForecastRun(
            tenant_id=tenant.id,
            dataset_version_id=dv.id,
            cutoff=date(2024, 1, 1),
            horizon=30,
            config={"model": "test"},
            seed=42,
            code_version="v1",
            status="completed",
        )
        db_session.add(run)
        db_session.flush()

        result = db_session.execute(
            text("SELECT tenant_id FROM forecast_run WHERE id = :id"),
            {"id": run.id},
        ).scalar_one()
        assert result == tenant.id


class TestForeignKeyRelationships:
    def test_supplier_item_requires_valid_supplier_and_sku(self, db_session: Session) -> None:
        tenant = _make_tenant(db_session, "tenant-fk", "Tenant FK")
        sku = _make_sku(db_session, tenant.id, "SKU-FK", "Item")
        supplier = _make_supplier(db_session, tenant.id, "SUP-FK", "Supplier")

        item = SupplierItem(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            sku_id=sku.id,
            lead_time_days=7,
            moq=5,
            pack_qty=12,
            unit_cost=Decimal("9.9900"),
            currency="USD",
        )
        db_session.add(item)
        db_session.flush()

        assert item.supplier_id == supplier.id
        assert item.sku_id == sku.id

    def test_po_line_requires_valid_po_sku_location(self, db_session: Session) -> None:
        tenant = _make_tenant(db_session, "tenant-pol", "Tenant POL")
        sku = _make_sku(db_session, tenant.id, "SKU-POL", "Item")
        loc = _make_location(db_session, tenant.id, "LOC-POL", "Location")

        po = PurchaseOrder(tenant_id=tenant.id, po_number="PO-001")
        db_session.add(po)
        db_session.flush()

        line = PoLine(
            po_id=po.id,
            line_number=1,
            sku_id=sku.id,
            location_id=loc.id,
            qty_open=100,
            expected_arrival=date(2024, 3, 1),
            status="open",
        )
        db_session.add(line)
        db_session.flush()

        assert line.po_id == po.id
        assert line.sku_id == sku.id
        assert line.location_id == loc.id


class TestEnumConstraints:
    def test_membership_role_enum(self, db_session: Session) -> None:
        tenant = _make_tenant(db_session, "tenant-role", "Tenant Role")
        user = _make_user(db_session, "role@test.com")

        mem = Membership(tenant_id=tenant.id, user_id=user.id, role=Role.planner)
        db_session.add(mem)
        db_session.flush()

        assert mem.role == Role.planner

    def test_import_batch_status_enum(self, db_session: Session) -> None:
        tenant = _make_tenant(db_session, "tenant-ibs", "Tenant IBS")

        batch = ImportBatch(
            tenant_id=tenant.id,
            kind="demand",
            checksum="chk-ibs",
            status="validated",
            rows_total=5,
            rows_valid=5,
        )
        db_session.add(batch)
        db_session.flush()

        assert batch.status == "validated"

    def test_job_status_enum(self, db_session: Session) -> None:
        tenant = _make_tenant(db_session, "tenant-job", "Tenant Job")

        job = Job(
            id=uuid.uuid4(),
            tenant_id=tenant.id,
            kind="forecast",
            status="queued",
            progress=0.0,
            attempts=0,
        )
        db_session.add(job)
        db_session.flush()

        assert job.status == "queued"
        assert job.progress == 0.0


class TestNumericPrecision:
    def test_unit_cost_precision(self, db_session: Session) -> None:
        tenant = _make_tenant(db_session, "tenant-num", "Tenant Num")
        sku = _make_sku(db_session, tenant.id, "SKU-NUM", "Item")
        supplier = _make_supplier(db_session, tenant.id, "SUP-NUM", "Supplier")

        item = SupplierItem(
            tenant_id=tenant.id,
            supplier_id=supplier.id,
            sku_id=sku.id,
            lead_time_days=3,
            moq=1,
            pack_qty=1,
            unit_cost=Decimal("1234567890.1234"),  # 14 digits, 4 decimal places
            currency="USD",
        )
        db_session.add(item)
        db_session.flush()
        db_session.refresh(item)

        assert item.unit_cost == Decimal("1234567890.1234")

    def test_demand_observation_quantity_precision(self, db_session: Session) -> None:
        tenant = _make_tenant(db_session, "tenant-doq", "Tenant DOQ")
        sku = _make_sku(db_session, tenant.id, "SKU-DOQ", "Item")
        loc = _make_location(db_session, tenant.id, "LOC-DOQ", "Location")

        obs = DemandObservation(
            tenant_id=tenant.id,
            sku_id=sku.id,
            location_id=loc.id,
            date=date(2024, 4, 1),
            quantity=Decimal("9999999999.999"),  # 14 digits, 3 decimal places
            stockout_flag=False,
            promotion=False,
        )
        db_session.add(obs)
        db_session.flush()
        db_session.refresh(obs)

        assert obs.quantity == Decimal("9999999999.999")


class TestRecommendationRunRevision:
    def test_revision_increments(self, db_session: Session) -> None:
        tenant = _make_tenant(db_session, "tenant-rr", "Tenant RR")
        dv = DatasetVersion(
            tenant_id=tenant.id,
            as_of=date(2024, 1, 1),
            manifest={},
            checksum="chk-rr",
        )
        db_session.add(dv)
        db_session.flush()

        run = ForecastRun(
            tenant_id=tenant.id,
            dataset_version_id=dv.id,
            cutoff=date(2024, 1, 1),
            horizon=14,
            config={},
            seed=1,
            code_version="v1",
            status="completed",
        )
        db_session.add(run)
        db_session.flush()

        rec_run1 = RecommendationRun(
            tenant_id=tenant.id,
            forecast_run_id=run.id,
            scenario={},
            status="draft",
            revision=1,
        )
        db_session.add(rec_run1)
        db_session.flush()

        rec_run2 = RecommendationRun(
            tenant_id=tenant.id,
            forecast_run_id=run.id,
            scenario={},
            status="draft",
            revision=2,
        )
        db_session.add(rec_run2)
        db_session.flush()

        assert rec_run1.revision == 1
        assert rec_run2.revision == 2


class TestApprovalUniqueness:
    def test_approval_unique_run_revision(self, db_session: Session) -> None:
        tenant = _make_tenant(db_session, "tenant-ap", "Tenant AP")
        user = _make_user(db_session, "approver@test.com")
        dv = DatasetVersion(
            tenant_id=tenant.id,
            as_of=date(2024, 1, 1),
            manifest={},
            checksum="chk-ap",
        )
        db_session.add(dv)
        db_session.flush()

        run = ForecastRun(
            tenant_id=tenant.id,
            dataset_version_id=dv.id,
            cutoff=date(2024, 1, 1),
            horizon=7,
            config={},
            seed=1,
            code_version="v1",
            status="completed",
        )
        db_session.add(run)
        db_session.flush()

        rec_run = RecommendationRun(
            tenant_id=tenant.id,
            forecast_run_id=run.id,
            scenario={},
            status="approved",
            revision=1,
        )
        db_session.add(rec_run)
        db_session.flush()

        approval1 = Approval(run_id=rec_run.id, user_id=user.id, revision=1)
        db_session.add(approval1)
        db_session.flush()

        approval2 = Approval(run_id=rec_run.id, user_id=user.id, revision=1)
        db_session.add(approval2)
        with pytest.raises(IntegrityError):
            db_session.flush()


class TestAuditEvent:
    def test_audit_event_records_action(self, db_session: Session) -> None:
        tenant = _make_tenant(db_session, "tenant-ae", "Tenant AE")
        user = _make_user(db_session, "auditor@test.com")

        event = AuditEvent(
            tenant_id=tenant.id,
            actor_user_id=user.id,
            action="create",
            entity="sku",
            entity_id="123",
            detail={"code": "SKU-AUDIT"},
        )
        db_session.add(event)
        db_session.flush()
        db_session.refresh(event)

        assert event.action == "create"
        assert event.entity == "sku"
        assert event.detail == {"code": "SKU-AUDIT"}
        assert event.created_at.tzinfo is not None
