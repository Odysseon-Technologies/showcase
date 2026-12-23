from __future__ import annotations

import enum
import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    JSON,
    CHAR,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base
from app.security import Role

Day = date  # for classes whose own column is called date


class ImportBatchStatus(str, enum.Enum):
    staged = "staged"
    validated = "validated"
    committed = "committed"
    rejected = "rejected"


class JobStatus(str, enum.Enum):
    queued = "queued"
    running = "running"
    succeeded = "succeeded"
    failed = "failed"
    cancelled = "cancelled"


class RecommendationRunStatus(str, enum.Enum):
    draft = "draft"
    approved = "approved"
    superseded = "superseded"


class Tenant(Base):
    __tablename__ = "tenant"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    slug: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    industry_pack: Mapped[str] = mapped_column(
        String(64), nullable=False, default="wholesale_distributor", server_default="wholesale_distributor"
    )
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False, default="USD")
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="UTC")
    second_factor_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    # Relationships
    users: Mapped[list[Membership]] = relationship(back_populates="tenant")
    locations: Mapped[list[Location]] = relationship(back_populates="tenant")
    skus: Mapped[list[Sku]] = relationship(back_populates="tenant")
    suppliers: Mapped[list[Supplier]] = relationship(back_populates="tenant")
    supplier_items: Mapped[list[SupplierItem]] = relationship(back_populates="tenant")
    import_batches: Mapped[list[ImportBatch]] = relationship(back_populates="tenant")
    dataset_versions: Mapped[list[DatasetVersion]] = relationship(back_populates="tenant")
    demand_observations: Mapped[list[DemandObservation]] = relationship(back_populates="tenant")
    inventory_snapshots: Mapped[list[InventorySnapshot]] = relationship(back_populates="tenant")
    purchase_orders: Mapped[list[PurchaseOrder]] = relationship(back_populates="tenant")
    jobs: Mapped[list[Job]] = relationship(back_populates="tenant")
    forecast_runs: Mapped[list[ForecastRun]] = relationship(back_populates="tenant")
    recommendation_runs: Mapped[list[RecommendationRun]] = relationship(back_populates="tenant")
    audit_events: Mapped[list[AuditEvent]] = relationship(back_populates="tenant")


class User(Base):
    __tablename__ = "app_user"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(256), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    # Raised by signing out and by a new password; sessions that carry an older number are refused.
    session_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    link_hash: Mapped[str | None] = mapped_column(String(64))  # of the one-time link that sets a password
    link_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    second_factor_secret: Mapped[str | None] = mapped_column(String(256))  # encrypted; until second_factor_on it is not confirmed
    second_factor_on: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    second_factor_step: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default="0")  # of the last code used
    recovery_hashes: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    # Relationships
    memberships: Mapped[list[Membership]] = relationship(back_populates="user")
    approvals: Mapped[list[Approval]] = relationship(back_populates="user")
    audit_events: Mapped[list[AuditEvent]] = relationship(back_populates="actor_user")

    def clear_second_factor(self) -> None:
        self.second_factor_secret, self.second_factor_on, self.second_factor_step, self.recovery_hashes = None, False, 0, []


class Membership(Base):
    __tablename__ = "membership"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenant.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[int] = mapped_column(
        # One workspace per person: otherwise an admin of one could reset the password that opens another.
        Integer, ForeignKey("app_user.id", ondelete="CASCADE"), nullable=False, index=True, unique=True
    )
    role: Mapped[Role] = mapped_column(Enum(Role, native_enum=False), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    # Relationships
    tenant: Mapped[Tenant] = relationship(back_populates="users")
    user: Mapped[User] = relationship(back_populates="memberships")

    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", name="uq_membership_tenant_user"),
    )


class Location(Base):
    __tablename__ = "location"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenant.id", ondelete="CASCADE"), nullable=False, index=True
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    # Relationships
    tenant: Mapped[Tenant] = relationship(back_populates="locations")
    demand_observations: Mapped[list[DemandObservation]] = relationship(back_populates="location")
    inventory_snapshots: Mapped[list[InventorySnapshot]] = relationship(back_populates="location")
    po_lines: Mapped[list[PoLine]] = relationship(back_populates="location")
    forecast_points: Mapped[list[ForecastPoint]] = relationship(back_populates="location")
    backtest_folds: Mapped[list[BacktestFold]] = relationship(back_populates="location")
    recommendation_lines: Mapped[list[RecommendationLine]] = relationship(back_populates="location")

    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_location_tenant_code"),
    )


class Sku(Base):
    __tablename__ = "sku"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenant.id", ondelete="CASCADE"), nullable=False, index=True
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    category: Mapped[str | None] = mapped_column(String(128), nullable=True)
    unit: Mapped[str] = mapped_column(String(16), nullable=False, default="EA")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    # Relationships
    tenant: Mapped[Tenant] = relationship(back_populates="skus")
    supplier_items: Mapped[list[SupplierItem]] = relationship(back_populates="sku")
    demand_observations: Mapped[list[DemandObservation]] = relationship(back_populates="sku")
    inventory_snapshots: Mapped[list[InventorySnapshot]] = relationship(back_populates="sku")
    po_lines: Mapped[list[PoLine]] = relationship(back_populates="sku")
    forecast_points: Mapped[list[ForecastPoint]] = relationship(back_populates="sku")
    backtest_folds: Mapped[list[BacktestFold]] = relationship(back_populates="sku")
    recommendation_lines: Mapped[list[RecommendationLine]] = relationship(back_populates="sku")

    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_sku_tenant_code"),
    )


class Supplier(Base):
    __tablename__ = "supplier"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenant.id", ondelete="CASCADE"), nullable=False, index=True
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    # Relationships
    tenant: Mapped[Tenant] = relationship(back_populates="suppliers")
    supplier_items: Mapped[list[SupplierItem]] = relationship(back_populates="supplier")
    recommendation_lines: Mapped[list[RecommendationLine]] = relationship(back_populates="supplier")

    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_supplier_tenant_code"),
    )


class SupplierItem(Base):
    __tablename__ = "supplier_item"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenant.id", ondelete="CASCADE"), nullable=False, index=True
    )
    supplier_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("supplier.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sku_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sku.id", ondelete="CASCADE"), nullable=False, index=True
    )
    lead_time_days: Mapped[int] = mapped_column(Integer, nullable=False)
    moq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pack_qty: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False, default="USD")
    # Most units this supplier can deliver per order; null when unknown.
    capacity_qty: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    # Relationships
    tenant: Mapped[Tenant] = relationship(back_populates="supplier_items")
    supplier: Mapped[Supplier] = relationship(back_populates="supplier_items")
    sku: Mapped[Sku] = relationship(back_populates="supplier_items")

    __table_args__ = (
        UniqueConstraint("supplier_id", "sku_id", name="uq_supplier_item_supplier_sku"),
        CheckConstraint("lead_time_days >= 0 AND lead_time_days <= 365", name="ck_supplier_item_lead_time"),
        CheckConstraint("moq >= 0", name="ck_supplier_item_moq"),
        CheckConstraint("capacity_qty IS NULL OR capacity_qty >= 0", name="ck_supplier_item_capacity"),
        CheckConstraint("pack_qty >= 1", name="ck_supplier_item_pack_qty"),
        CheckConstraint("unit_cost >= 0", name="ck_supplier_item_unit_cost"),
    )


class ImportBatch(Base):
    __tablename__ = "import_batch"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenant.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[ImportBatchStatus] = mapped_column(
        Enum(ImportBatchStatus, native_enum=False), nullable=False, default=ImportBatchStatus.staged
    )
    rows_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rows_valid: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    filename: Mapped[str | None] = mapped_column(String(256), nullable=True)
    # Validated upload kept as CSV bytes until commit, then cleared.
    payload: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    # What the reader of the file had to say, such as a formula without a stored value.
    warnings: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    # Sales only: days without a row, about which nobody has said that nothing was sold.
    missing_days: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_by_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("app_user.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    # Relationships
    tenant: Mapped[Tenant] = relationship(back_populates="import_batches")
    validation_errors: Mapped[list[ValidationError]] = relationship(back_populates="batch")
    demand_observations: Mapped[list[DemandObservation]] = relationship(back_populates="batch")

    __table_args__ = (
        # One waiting upload per file. A file may be committed again after another one: the newest commit wins.
        Index("uq_import_batch_waiting", "tenant_id", "kind", "checksum", unique=True, postgresql_where=text("status <> 'committed'")),
    )


class ValidationError(Base):
    __tablename__ = "validation_error"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("import_batch.id", ondelete="CASCADE"), nullable=False, index=True
    )
    row: Mapped[int] = mapped_column(Integer, nullable=False)
    column: Mapped[str | None] = mapped_column(String(64), nullable=True)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    # Relationships
    batch: Mapped[ImportBatch] = relationship(back_populates="validation_errors")


class DatasetVersion(Base):
    __tablename__ = "dataset_version"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenant.id", ondelete="CASCADE"), nullable=False, index=True
    )
    as_of: Mapped[date] = mapped_column(Date, nullable=False)
    manifest: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    # Relationships
    tenant: Mapped[Tenant] = relationship(back_populates="dataset_versions")
    forecast_runs: Mapped[list[ForecastRun]] = relationship(back_populates="dataset_version")

    __table_args__ = (
        UniqueConstraint("tenant_id", "checksum", name="uq_dataset_version_tenant_checksum"),
    )


class DemandObservation(Base):
    __tablename__ = "demand_observation"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenant.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sku_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sku.id", ondelete="CASCADE"), nullable=False, index=True
    )
    location_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("location.id", ondelete="CASCADE"), nullable=False, index=True
    )
    date: Mapped[date] = mapped_column(Date, nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    stockout_flag: Mapped[bool] = mapped_column(nullable=False, default=False)
    promotion: Mapped[bool] = mapped_column(nullable=False, default=False)
    unit_price: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    batch_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("import_batch.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    # Relationships
    tenant: Mapped[Tenant] = relationship(back_populates="demand_observations")
    sku: Mapped[Sku] = relationship(back_populates="demand_observations")
    location: Mapped[Location] = relationship(back_populates="demand_observations")
    batch: Mapped[ImportBatch | None] = relationship(back_populates="demand_observations")

    __table_args__ = (
        UniqueConstraint("tenant_id", "sku_id", "location_id", "date", name="uq_demand_obs_tenant_sku_loc_date"),
        CheckConstraint("quantity >= 0", name="ck_demand_obs_quantity_nonneg"),
    )


class InventorySnapshot(Base):
    __tablename__ = "inventory_snapshot"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenant.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sku_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sku.id", ondelete="CASCADE"), nullable=False, index=True
    )
    location_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("location.id", ondelete="CASCADE"), nullable=False, index=True
    )
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    on_hand: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reserved: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unusable: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    # Relationships
    tenant: Mapped[Tenant] = relationship(back_populates="inventory_snapshots")
    sku: Mapped[Sku] = relationship(back_populates="inventory_snapshots")
    location: Mapped[Location] = relationship(back_populates="inventory_snapshots")

    __table_args__ = (
        UniqueConstraint("tenant_id", "sku_id", "location_id", "as_of", name="uq_inv_snap_tenant_sku_loc_asof"),
        CheckConstraint("on_hand >= 0", name="ck_inv_snap_on_hand_nonneg"),
        CheckConstraint("reserved >= 0", name="ck_inv_snap_reserved_nonneg"),
        CheckConstraint("unusable >= 0", name="ck_inv_snap_unusable_nonneg"),
    )


class PurchaseOrder(Base):
    __tablename__ = "purchase_order"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenant.id", ondelete="CASCADE"), nullable=False, index=True
    )
    po_number: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    # Relationships
    tenant: Mapped[Tenant] = relationship(back_populates="purchase_orders")
    lines: Mapped[list[PoLine]] = relationship(back_populates="po")

    __table_args__ = (
        UniqueConstraint("tenant_id", "po_number", name="uq_purchase_order_tenant_po_number"),
    )


class PoLine(Base):
    __tablename__ = "po_line"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    po_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("purchase_order.id", ondelete="CASCADE"), nullable=False, index=True
    )
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    sku_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sku.id", ondelete="CASCADE"), nullable=False, index=True
    )
    location_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("location.id", ondelete="CASCADE"), nullable=False, index=True
    )
    qty_open: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    expected_arrival: Mapped[date] = mapped_column(Date, nullable=False)
    # Supplier's original promise; expected_arrival is the current estimate.
    promised_arrival: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="open")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    # Relationships
    po: Mapped[PurchaseOrder] = relationship(back_populates="lines")
    sku: Mapped[Sku] = relationship(back_populates="po_lines")
    location: Mapped[Location] = relationship(back_populates="po_lines")

    __table_args__ = (
        UniqueConstraint("po_id", "line_number", name="uq_po_line_po_line_number"),
        CheckConstraint("qty_open >= 0", name="ck_po_line_qty_open_nonneg"),
        CheckConstraint("status IN ('open', 'closed', 'cancelled')", name="ck_po_line_status"),
    )


class Job(Base):
    __tablename__ = "job"

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenant.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[JobStatus] = mapped_column(
        Enum(JobStatus, native_enum=False), nullable=False, default=JobStatus.queued
    )
    progress: Mapped[float] = mapped_column(nullable=False, default=0.0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cancel_requested: Mapped[bool] = mapped_column(nullable=False, default=False, server_default="false")
    created_by_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("app_user.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    # Relationships
    tenant: Mapped[Tenant] = relationship(back_populates="jobs")


class ForecastRun(Base):
    __tablename__ = "forecast_run"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenant.id", ondelete="CASCADE"), nullable=False, index=True
    )
    dataset_version_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("dataset_version.id", ondelete="CASCADE"), nullable=False, index=True
    )
    cutoff: Mapped[date] = mapped_column(Date, nullable=False)
    horizon: Mapped[int] = mapped_column(Integer, nullable=False)
    config: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    seed: Mapped[int] = mapped_column(Integer, nullable=False)
    code_version: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="running")
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("job.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_by_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("app_user.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    # Relationships
    tenant: Mapped[Tenant] = relationship(back_populates="forecast_runs")
    dataset_version: Mapped[DatasetVersion] = relationship(back_populates="forecast_runs")
    forecast_points: Mapped[list[ForecastPoint]] = relationship(back_populates="run")
    backtest_folds: Mapped[list[BacktestFold]] = relationship(back_populates="run")
    recommendation_runs: Mapped[list[RecommendationRun]] = relationship(back_populates="forecast_run")


class ForecastPoint(Base):
    __tablename__ = "forecast_point"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("forecast_run.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sku_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sku.id", ondelete="CASCADE"), nullable=False, index=True
    )
    location_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("location.id", ondelete="CASCADE"), nullable=False, index=True
    )
    date: Mapped[date] = mapped_column(Date, nullable=False)
    model: Mapped[str] = mapped_column(String(64), nullable=False)
    p50: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    p10: Mapped[Decimal | None] = mapped_column(Numeric(14, 3), nullable=True)
    p90: Mapped[Decimal | None] = mapped_column(Numeric(14, 3), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    # Relationships
    run: Mapped[ForecastRun] = relationship(back_populates="forecast_points")
    sku: Mapped[Sku] = relationship(back_populates="forecast_points")
    location: Mapped[Location] = relationship(back_populates="forecast_points")

    __table_args__ = (
        UniqueConstraint("run_id", "sku_id", "location_id", "date", name="uq_forecast_point_run_sku_loc_date"),
        CheckConstraint("(p10 IS NULL AND p90 IS NULL) OR (p10 <= p50 AND p50 <= p90)", name="ck_forecast_point_range"),
    )


class BacktestFold(Base):
    __tablename__ = "backtest_fold"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("forecast_run.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sku_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sku.id", ondelete="CASCADE"), nullable=False, index=True
    )
    location_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("location.id", ondelete="CASCADE"), nullable=False, index=True
    )
    model: Mapped[str] = mapped_column(String(64), nullable=False)
    cutoff: Mapped[date] = mapped_column(Date, nullable=False)
    mae: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    wape: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    bias: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    # Recorded days and what sold on them, so that the errors of several folds can be pooled. Null in runs before 0.3.0.
    days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    actual: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    # Relationships
    run: Mapped[ForecastRun] = relationship(back_populates="backtest_folds")
    sku: Mapped[Sku] = relationship(back_populates="backtest_folds")
    location: Mapped[Location] = relationship(back_populates="backtest_folds")


class RecommendationRun(Base):
    __tablename__ = "recommendation_run"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenant.id", ondelete="CASCADE"), nullable=False, index=True
    )
    forecast_run_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("forecast_run.id", ondelete="CASCADE"), nullable=False, index=True
    )
    scenario: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[RecommendationRunStatus] = mapped_column(
        Enum(RecommendationRunStatus, native_enum=False), nullable=False, default=RecommendationRunStatus.draft
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")  # counts changes to a draft
    planning_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    scenario_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("scenario.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # The approved run this draft revises; null for a first revision.
    parent_run_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("recommendation_run.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_by_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("app_user.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    # Relationships
    tenant: Mapped[Tenant] = relationship(back_populates="recommendation_runs")
    forecast_run: Mapped[ForecastRun] = relationship(back_populates="recommendation_runs")
    lines: Mapped[list[RecommendationLine]] = relationship(back_populates="run")
    approvals: Mapped[list[Approval]] = relationship(back_populates="run")


class RecommendationLine(Base):
    __tablename__ = "recommendation_line"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("recommendation_run.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sku_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sku.id", ondelete="CASCADE"), nullable=False, index=True
    )
    location_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("location.id", ondelete="CASCADE"), nullable=False, index=True
    )
    supplier_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("supplier.id", ondelete="SET NULL"), nullable=True, index=True
    )
    suggested_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    order_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    # Null on withheld lines, where no price or order exists.
    unit_cost: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    cost: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    currency: Mapped[str | None] = mapped_column(CHAR(3), nullable=True)
    position: Mapped[int | None] = mapped_column(Integer, nullable=True)
    target_stock: Mapped[Decimal | None] = mapped_column(Numeric(14, 3), nullable=True)
    days_of_cover: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    expected_shortage_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    confidence: Mapped[str] = mapped_column(String(16), nullable=False, default="low", server_default="low")
    flags: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    override_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    reasons: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="proposed")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    # Relationships
    run: Mapped[RecommendationRun] = relationship(back_populates="lines")
    sku: Mapped[Sku] = relationship(back_populates="recommendation_lines")
    location: Mapped[Location] = relationship(back_populates="recommendation_lines")
    supplier: Mapped[Supplier | None] = relationship(back_populates="recommendation_lines")

    __table_args__ = (
        CheckConstraint("order_qty >= 0 AND suggested_qty >= 0", name="ck_recommendation_line_qty_nonneg"),
    )


class Approval(Base):
    __tablename__ = "approval"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("recommendation_run.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("app_user.id", ondelete="CASCADE"), nullable=False, index=True
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    approved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    # Relationships
    run: Mapped[RecommendationRun] = relationship(back_populates="approvals")
    user: Mapped[User] = relationship(back_populates="approvals")

    __table_args__ = (
        UniqueConstraint("run_id", "revision", name="uq_approval_run_revision"),
    )


class AuditEvent(Base):
    __tablename__ = "audit_event"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenant.id", ondelete="CASCADE"), nullable=False, index=True
    )
    actor_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("app_user.id", ondelete="SET NULL"), nullable=True, index=True
    )
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    entity: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False)
    detail: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    # Relationships
    tenant: Mapped[Tenant] = relationship(back_populates="audit_events")
    actor_user: Mapped[User | None] = relationship(back_populates="audit_events")

    __table_args__ = (
        Index("ix_audit_event_tenant_entity", "tenant_id", "entity", "entity_id"),
    )


class SkuCategory(Base):
    __tablename__ = "sku_category"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenant.id", ondelete="CASCADE"), nullable=False, index=True
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_sku_category_tenant_code"),
    )


class UnitConversion(Base):
    __tablename__ = "unit_conversion"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenant.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Null sku_id applies to every SKU of the tenant.
    sku_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("sku.id", ondelete="CASCADE"), nullable=True, index=True
    )
    from_unit: Mapped[str] = mapped_column(String(16), nullable=False)
    to_unit: Mapped[str] = mapped_column(String(16), nullable=False)
    factor: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "sku_id", "from_unit", "to_unit", name="uq_unit_conversion_scope", postgresql_nulls_not_distinct=True),
        CheckConstraint("factor > 0", name="ck_unit_conversion_factor"),
    )


class CalendarEvent(Base):
    __tablename__ = "calendar_event"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenant.id", ondelete="CASCADE"), nullable=False, index=True
    )
    location_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("location.id", ondelete="CASCADE"), nullable=True, index=True
    )
    date: Mapped[date] = mapped_column(Date, nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    # A forecast may use the event only when known_at is on or before its cutoff.
    known_at: Mapped[Day] = mapped_column(Date, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "location_id", "date", "kind", "name", name="uq_calendar_event_scope", postgresql_nulls_not_distinct=True),
    )


class ModelMetric(Base):
    __tablename__ = "model_metric"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("forecast_run.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Null sku_id and location_id hold the volume-weighted aggregate.
    sku_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("sku.id", ondelete="CASCADE"), nullable=True, index=True
    )
    location_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("location.id", ondelete="CASCADE"), nullable=True, index=True
    )
    model: Mapped[str] = mapped_column(String(64), nullable=False)
    metric: Mapped[str] = mapped_column(String(32), nullable=False)
    value: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    numerator: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    denominator: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("run_id", "sku_id", "location_id", "model", "metric", name="uq_model_metric_scope", postgresql_nulls_not_distinct=True),
    )


class ModelSelection(Base):
    __tablename__ = "model_selection"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("forecast_run.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sku_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sku.id", ondelete="CASCADE"), nullable=False, index=True
    )
    location_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("location.id", ondelete="CASCADE"), nullable=False, index=True
    )
    model: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    demand_class: Mapped[str | None] = mapped_column(String(32), nullable=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("run_id", "sku_id", "location_id", name="uq_model_selection_series"),
    )


class ForecastOverride(Base):
    __tablename__ = "forecast_override"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("forecast_run.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sku_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sku.id", ondelete="CASCADE"), nullable=False, index=True
    )
    location_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("location.id", ondelete="CASCADE"), nullable=False, index=True
    )
    date: Mapped[date] = mapped_column(Date, nullable=False)
    original_value: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    new_value: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    actor_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("app_user.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint("new_value >= 0", name="ck_forecast_override_new_value"),
    )


class InventoryPolicy(Base):
    __tablename__ = "inventory_policy"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenant.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Null sku_id and location_id hold the tenant default; the most specific row wins.
    sku_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("sku.id", ondelete="CASCADE"), nullable=True, index=True
    )
    location_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("location.id", ondelete="CASCADE"), nullable=True, index=True
    )
    review_interval_days: Mapped[int] = mapped_column(Integer, nullable=False)
    service_buffer_days: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "sku_id", "location_id", name="uq_inventory_policy_scope", postgresql_nulls_not_distinct=True),
        CheckConstraint("review_interval_days >= 1", name="ck_inventory_policy_review"),
        CheckConstraint("service_buffer_days >= 0", name="ck_inventory_policy_buffer"),
    )


class Scenario(Base):
    __tablename__ = "scenario"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenant.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    params: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    forecast_run_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("forecast_run.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_by_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("app_user.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ExportRecord(Base):
    __tablename__ = "export_record"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenant.id", ondelete="CASCADE"), nullable=False, index=True
    )
    run_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("recommendation_run.id", ondelete="CASCADE"), nullable=False, index=True
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False)
    user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("app_user.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
