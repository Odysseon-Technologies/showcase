"""Database tables. Every tenant-owned row carries tenant_id, and child rows can only
point at a parent of the same tenant because the foreign key includes tenant_id."""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, Date, DateTime, Float, ForeignKey, ForeignKeyConstraint, Index, Integer, MetaData,
    Numeric, String, Text, UniqueConstraint, func, text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.domain.states import STATES

ROLES = ("tenant_admin", "uploader", "reviewer", "approver", "auditor")


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention={
        "ix": "ix_%(table_name)s_%(column_0_N_name)s", "uq": "uq_%(table_name)s_%(column_0_N_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s", "fk": "fk_%(table_name)s_%(column_0_N_name)s", "pk": "pk_%(table_name)s",
    })


def pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def now() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now())


def one_of(column: str, values: tuple[str, ...], name: str) -> CheckConstraint:
    return CheckConstraint(f"{column} IN ({', '.join(repr(v) for v in values)})", name=name)


def document_fk() -> ForeignKeyConstraint:
    return ForeignKeyConstraint(["tenant_id", "document_id"], ["document.tenant_id", "document.id"])


class Tenant(Base):
    __tablename__ = "tenant"
    id: Mapped[uuid.UUID] = pk()
    slug: Mapped[str] = mapped_column(String(60), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    settings: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = now()


class AppUser(Base):
    __tablename__ = "app_user"
    id: Mapped[uuid.UUID] = pk()
    email: Mapped[str] = mapped_column(String(254), unique=True)
    display_name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = now()


class Membership(Base):
    __tablename__ = "membership"
    __table_args__ = (one_of("role", ROLES, "role"),)
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenant.id"), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id"), primary_key=True)
    role: Mapped[str] = mapped_column(String(20))


class UserSession(Base):
    __tablename__ = "user_session"
    __table_args__ = (ForeignKeyConstraint(["tenant_id", "user_id"], ["membership.tenant_id", "membership.user_id"]),)
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = now()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Document(Base):
    __tablename__ = "document"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        one_of("state", STATES, "state"),
        ForeignKeyConstraint(["tenant_id", "duplicate_of_id"], ["document.tenant_id", "document.id"]),
        Index("ix_document_tenant_id_created_at", "tenant_id", "created_at"),
        Index("ix_document_tenant_id_sha256", "tenant_id", "sha256"),
        Index("ix_document_tenant_id_invoice_key", "tenant_id", "invoice_key"),
        Index("ix_document_tenant_id_order_key", "tenant_id", "order_key"),
    )
    id: Mapped[uuid.UUID] = pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenant.id"))
    storage_key: Mapped[str] = mapped_column(String(200), unique=True)
    original_filename: Mapped[str] = mapped_column(String(200))
    sha256: Mapped[str] = mapped_column(String(64))
    mime: Mapped[str] = mapped_column(String(60))
    byte_size: Mapped[int] = mapped_column(BigInteger)
    page_count: Mapped[int] = mapped_column(Integer)
    ingestion_source: Mapped[str] = mapped_column(String(30), default="upload")
    uploaded_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id"))
    state: Mapped[str] = mapped_column(String(30), default="queued")
    document_type: Mapped[str | None] = mapped_column(String(40))
    version: Mapped[int] = mapped_column(Integer, default=1)
    current_run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    validation_pass: Mapped[int] = mapped_column(Integer, default=0)
    duplicate_of_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    invoice_key: Mapped[str | None] = mapped_column(String(400))
    order_key: Mapped[str | None] = mapped_column(String(100))  # the order number this document is about
    failure_code: Mapped[str | None] = mapped_column(String(60))
    chosen_type: Mapped[str | None] = mapped_column(String(40))  # a person said what it is
    content_deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # the file and its text are gone, the values stay
    created_at: Mapped[datetime] = now()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class ProcessingJob(Base):
    __tablename__ = "processing_job"
    __table_args__ = (
        document_fk(),
        one_of("state", ("queued", "running", "succeeded", "failed"), "state"),
        Index("ix_processing_job_state_run_after", "state", "run_after"),
    )
    id: Mapped[uuid.UUID] = pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    state: Mapped[str] = mapped_column(String(20), default="queued")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    lease_token: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    run_after: Mapped[datetime] = now()
    error_code: Mapped[str | None] = mapped_column(String(60))
    created_at: Mapped[datetime] = now()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ExtractionRun(Base):
    __tablename__ = "extraction_run"
    __table_args__ = (document_fk(), UniqueConstraint("tenant_id", "id"), UniqueConstraint("job_id"))
    id: Mapped[uuid.UUID] = pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("processing_job.id"))
    schema_key: Mapped[str | None] = mapped_column(String(40))
    schema_version: Mapped[int | None] = mapped_column(Integer)
    engines: Mapped[dict] = mapped_column(JSONB)
    duration_ms: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = now()


class Page(Base):
    __tablename__ = "page"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id", "run_id"], ["extraction_run.tenant_id", "extraction_run.id"]),
        one_of("text_source", ("native", "ocr"), "text_source"),
    )
    run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    page_index: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    rotation: Mapped[int] = mapped_column(Integer)
    skew_degrees: Mapped[float] = mapped_column(Float)
    text_source: Mapped[str] = mapped_column(String(10))
    mean_engine_score: Mapped[float | None] = mapped_column(Float)
    image_key: Mapped[str] = mapped_column(String(200))


class TextSpan(Base):
    """Everything that was read, kept unchanged even after corrections."""

    __tablename__ = "text_span"
    __table_args__ = (ForeignKeyConstraint(["run_id", "page_index"], ["page.run_id", "page.page_index"]),)
    run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    page_index: Mapped[int] = mapped_column(Integer, primary_key=True)
    span_index: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenant.id"))
    text: Mapped[str] = mapped_column(Text)
    box: Mapped[list] = mapped_column(JSONB)
    engine_score: Mapped[float | None] = mapped_column(Float)


class ExtractedField(Base):
    __tablename__ = "extracted_field"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id", "run_id"], ["extraction_run.tenant_id", "extraction_run.id"]),
        UniqueConstraint("tenant_id", "id"),
        Index("uq_extracted_field_slot", "run_id", "key", "row_index", unique=True, postgresql_nulls_not_distinct=True),
        one_of("status", ("extracted", "unresolved", "corrected", "confirmed", "removed"), "status"),
        one_of("evidence", ("box", "page", "none"), "evidence"),
    )
    id: Mapped[uuid.UUID] = pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    key: Mapped[str] = mapped_column(String(60))
    row_index: Mapped[int | None] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(20))
    raw_value: Mapped[str | None] = mapped_column(Text)
    normalized_value: Mapped[str | None] = mapped_column(Text)
    current_value: Mapped[str | None] = mapped_column(Text)
    page_index: Mapped[int | None] = mapped_column(Integer)
    box: Mapped[list | None] = mapped_column(JSONB)
    evidence: Mapped[str] = mapped_column(String(10))
    method: Mapped[str | None] = mapped_column(String(80))
    engine_score: Mapped[float | None] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(20))


class FieldCorrection(Base):
    __tablename__ = "field_correction"
    __table_args__ = (
        document_fk(),
        ForeignKeyConstraint(["tenant_id", "field_id"], ["extracted_field.tenant_id", "extracted_field.id"]),
    )
    id: Mapped[uuid.UUID] = pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    field_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    old_value: Mapped[str | None] = mapped_column(Text)
    new_value: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(String(500))
    actor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = now()


class ValidationIssue(Base):
    """One row per finding per validation pass. The document points at its latest pass."""

    __tablename__ = "validation_issue"
    __table_args__ = (
        document_fk(),
        one_of("severity", ("blocking", "warning"), "severity"),
        Index("ix_validation_issue_document_id_pass_no", "document_id", "pass_no"),
    )
    id: Mapped[uuid.UUID] = pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    pass_no: Mapped[int] = mapped_column(Integer)
    code: Mapped[str] = mapped_column(String(60))
    severity: Mapped[str] = mapped_column(String(10))
    message: Mapped[str] = mapped_column(Text)
    field_keys: Mapped[list] = mapped_column(JSONB)
    row_index: Mapped[int | None] = mapped_column(Integer)
    details: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = now()


class PurchaseOrder(Base):
    """What was ordered. Read from a document whose checks passed, or imported from a list."""

    __tablename__ = "purchase_order"
    __table_args__ = (
        document_fk(), UniqueConstraint("tenant_id", "id"), UniqueConstraint("document_id"),
        Index("uq_purchase_order_active", "tenant_id", "vendor_key", "reference_key", unique=True, postgresql_where=text("active")),
        Index("ix_purchase_order_tenant_id_reference_key", "tenant_id", "reference_key"),
    )
    id: Mapped[uuid.UUID] = pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenant.id"))
    vendor_name: Mapped[str] = mapped_column(String(300))
    vendor_key: Mapped[str] = mapped_column(String(300))
    reference: Mapped[str] = mapped_column(String(60))
    reference_key: Mapped[str] = mapped_column(String(60))
    currency: Mapped[str] = mapped_column(String(3))
    document_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    source_name: Mapped[str] = mapped_column(String(200))
    active: Mapped[bool] = mapped_column(Boolean, default=True)  # false while its document has open problems
    created_at: Mapped[datetime] = now()


class PurchaseOrderLine(Base):
    __tablename__ = "purchase_order_line"
    __table_args__ = (ForeignKeyConstraint(["tenant_id", "order_id"], ["purchase_order.tenant_id", "purchase_order.id"]),)
    order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    line_no: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    sku: Mapped[str | None] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(String(300))
    unit: Mapped[str | None] = mapped_column(String(300))
    quantity: Mapped[Decimal] = mapped_column(Numeric)
    unit_price: Mapped[Decimal] = mapped_column(Numeric)
    billed_before: Mapped[Decimal] = mapped_column(Numeric, default=Decimal("0"))


class GoodsReceipt(Base):
    """What arrived. Tied to its order by supplier and order number, because it may be recorded first."""

    __tablename__ = "goods_receipt"
    __table_args__ = (
        document_fk(), UniqueConstraint("tenant_id", "id"), UniqueConstraint("document_id"),
        Index("uq_goods_receipt_active", "tenant_id", "vendor_key", "reference_key", unique=True, postgresql_where=text("active")),
        Index("ix_goods_receipt_tenant_id_order_key", "tenant_id", "order_key"),
    )
    id: Mapped[uuid.UUID] = pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenant.id"))
    vendor_name: Mapped[str] = mapped_column(String(300))
    vendor_key: Mapped[str] = mapped_column(String(300))
    reference: Mapped[str] = mapped_column(String(60))
    reference_key: Mapped[str] = mapped_column(String(60))
    order_reference: Mapped[str] = mapped_column(String(60))
    order_key: Mapped[str] = mapped_column(String(60))
    received_on: Mapped[date] = mapped_column(Date)
    document_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    source_name: Mapped[str] = mapped_column(String(200))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = now()


class GoodsReceiptLine(Base):
    __tablename__ = "goods_receipt_line"
    __table_args__ = (ForeignKeyConstraint(["tenant_id", "receipt_id"], ["goods_receipt.tenant_id", "goods_receipt.id"]),)
    receipt_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    line_no: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    sku: Mapped[str | None] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(String(300))
    unit: Mapped[str | None] = mapped_column(String(300))
    accepted: Mapped[Decimal] = mapped_column(Numeric)
    rejected: Mapped[Decimal] = mapped_column(Numeric)


class LineChoice(Base):
    """A person said which order line an invoice line belongs to. The newest row counts."""

    __tablename__ = "line_choice"
    __table_args__ = (
        document_fk(), ForeignKeyConstraint(["tenant_id", "run_id"], ["extraction_run.tenant_id", "extraction_run.id"]),
        ForeignKeyConstraint(["tenant_id", "order_id"], ["purchase_order.tenant_id", "purchase_order.id"]),
        Index("ix_line_choice_document_id", "document_id"),
    )
    id: Mapped[uuid.UUID] = pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    row_index: Mapped[int] = mapped_column(Integer)
    order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    order_line: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(500))
    actor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = now()


class MatchRun(Base):
    """What an invoice was compared with, and the numbers at that moment. One per check, never changed."""

    __tablename__ = "match_run"
    __table_args__ = (
        document_fk(), ForeignKeyConstraint(["tenant_id", "order_id"], ["purchase_order.tenant_id", "purchase_order.id"]),
        Index("ix_match_run_order_id", "order_id"),
    )
    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    pass_no: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    snapshot: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = now()


class Approval(Base):
    """One trip of an invoice to a decision. What an approved one bills counts against its order.

    The order is remembered by supplier and number, because its row can be replaced by a newer one.
    """

    __tablename__ = "approval"
    __table_args__ = (
        document_fk(), UniqueConstraint("tenant_id", "id"),
        one_of("status", ("submitted", "approved", "rejected", "cancelled"), "status"),
        Index("uq_approval_open", "document_id", unique=True, postgresql_where=text("status IN ('submitted', 'approved')")),
        Index("ix_approval_tenant_id_order_key", "tenant_id", "order_key"),
    )
    id: Mapped[uuid.UUID] = pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    status: Mapped[str] = mapped_column(String(20))
    submitted_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))  # empty when rejected without being submitted
    created_at: Mapped[datetime] = now()
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str | None] = mapped_column(String(500))
    pass_no: Mapped[int | None] = mapped_column(Integer)  # the check that was approved
    document_version: Mapped[int | None] = mapped_column(Integer)
    vendor_key: Mapped[str | None] = mapped_column(String(300))
    order_key: Mapped[str | None] = mapped_column(String(100))
    cancelled_because: Mapped[str | None] = mapped_column(Text)
    outdated_because: Mapped[str | None] = mapped_column(Text)  # something changed after the export


class ApprovalLine(Base):
    """How much of an order line an approval uses up, in the order's unit."""

    __tablename__ = "approval_line"
    __table_args__ = (ForeignKeyConstraint(["tenant_id", "approval_id"], ["approval.tenant_id", "approval.id"]),)
    approval_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    order_line: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    sku: Mapped[str | None] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(String(300))
    unit: Mapped[str | None] = mapped_column(String(300))
    quantity: Mapped[Decimal] = mapped_column(Numeric)


class AcceptedDifference(Base):
    """A known difference that a person allowed. It covers exactly these numbers and nothing else."""

    __tablename__ = "accepted_difference"
    __table_args__ = (
        document_fk(), ForeignKeyConstraint(["tenant_id", "run_id"], ["extraction_run.tenant_id", "extraction_run.id"]),
        Index("ix_accepted_difference_document_id", "document_id"),
    )
    id: Mapped[uuid.UUID] = pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    code: Mapped[str] = mapped_column(String(60))
    row_index: Mapped[int | None] = mapped_column(Integer)
    details: Mapped[dict] = mapped_column(JSONB)
    reason: Mapped[str] = mapped_column(String(500))
    actor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = now()


class ExportBatch(Base):
    __tablename__ = "export_batch"
    __table_args__ = (UniqueConstraint("tenant_id", "id"), UniqueConstraint("tenant_id", "number"), UniqueConstraint("tenant_id", "request_key"))
    id: Mapped[uuid.UUID] = pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenant.id"))
    number: Mapped[int] = mapped_column(Integer)
    request_key: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))  # the same request sent twice gives the same batch
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = now()


class ExportLine(Base):
    """One invoice exactly as it was exported. The database refuses the same invoice twice."""

    __tablename__ = "export_line"
    __table_args__ = (
        document_fk(), ForeignKeyConstraint(["tenant_id", "batch_id"], ["export_batch.tenant_id", "export_batch.id"]),
        ForeignKeyConstraint(["tenant_id", "approval_id"], ["approval.tenant_id", "approval.id"]),
        UniqueConstraint("document_id"),
    )
    batch_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    position: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    approval_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    record: Mapped[dict] = mapped_column(JSONB)


class AuditEvent(Base):
    """The application's database user may add rows here but not change or delete them."""

    __tablename__ = "audit_event"
    __table_args__ = (Index("ix_audit_event_tenant_id_document_id_id", "tenant_id", "document_id", "id"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenant.id"))
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    document_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    action: Mapped[str] = mapped_column(String(60))
    details: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = now()
