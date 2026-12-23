"""Re-check a document and record human corrections."""

import uuid
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.normalize import compact, normalize
from app.domain.schemas import all_schemas
from app.domain.states import ensure_transition
from app.domain.validation import Issue, Value, check
from app.errors import ApiError
from app.models import Document, ExtractedField, FieldCorrection, LineChoice, MatchRun, ProcessingJob, PurchaseOrderLine, Tenant, ValidationIssue
from app.services import approvals, audit, procurement, shipments

REVIEWABLE = ("needs_review", "ready_for_review")
CORRECTABLE = (*REVIEWABLE, "awaiting_approval", "approved")  # changing the last two cancels the submission or approval
CLAIMED = ("awaiting_approval", "approved", "exported")
MAX_LINES = 500
NAMED_BY = {"invoice": "invoice_number", "purchase_order": "po_number", "goods_receipt": "receipt_number", "delivery_note": "delivery_number"}


def current_fields(db: Session, document: Document) -> list[ExtractedField]:
    if document.current_run_id is None:
        return []
    return list(db.scalars(select(ExtractedField).where(
        ExtractedField.tenant_id == document.tenant_id, ExtractedField.run_id == document.current_run_id,
        ExtractedField.status != "removed")))


def revalidate(db: Session, document: Document, actor_id: uuid.UUID | None = None, *, because: str | None = None) -> None:
    """Run every check on the current values and move the document to the matching state.

    The caller holds the workspace lock. `because` is set when another document caused this check:
    then nothing is written unless the outcome is different, and a decision stands unless its facts changed.
    """
    tenant = db.get_one(Tenant, document.tenant_id)
    schema = all_schemas().get(document.document_type) if document.document_type else None
    fields = current_fields(db, document)
    header = {f.key: f.current_value for f in fields if f.row_index is None}
    values = [Value(f.key, f.current_value, f.row_index, f.engine_score, f.status in ("corrected", "confirmed")) for f in fields]
    old_order, order_id, snapshot = document.order_key, None, None
    if schema is None:
        issues = [Issue("UNKNOWN_DOCUMENT_TYPE", "blocking",
                        "PRISM could not tell what kind of document this is, so it did not guess any values.")]
    else:
        issues = check(schema, values, tolerance=Decimal(tenant.settings["amount_tolerance"]),
                       line_tolerance=Decimal(tenant.settings["line_tolerance"]))
        by_shipment = schema.key == "invoice" and shipments.used_by(tenant)
        number = "shipment_reference" if by_shipment else procurement.NUMBER_FIELD.get(schema.key)
        document.order_key = compact(header.get(number) or "") or None
    issues += duplicates(db, document, header)
    if schema and schema.key in ("purchase_order", "goods_receipt"):
        issues += procurement.record_document(db, document, values, issues)
    elif schema and schema.key == "invoice" and tenant.settings.get("matching") == "required":
        found, order_id, snapshot = procurement.compare(db, tenant, document, values)
        issues += found
    if schema and by_shipment:
        issues += shipments.check(db, document, header.get("shipment_reference"))
    approvals.allow_accepted(db, document, issues)

    if because is None:
        _store(db, document, issues, order_id, snapshot, actor_id, None)
        recheck_invoices(db, document.tenant_id, {old_order, document.order_key}, label_of(db, document), leave_out=document.id)
        return
    undermined = _undermined(db, document, issues, snapshot)
    if document.state == "exported":
        approval = approvals.open_one(db, document)
        if undermined and approval and approval.outdated_because is None:
            approval.outdated_because = because  # the file is out of our hands, so tell people instead
            audit.record(db, document.tenant_id, "export.outdated", document_id=document.id, because=because)
    elif undermined or (document.state != "approved" and _changed(db, document, issues, snapshot)):
        _store(db, document, issues, order_id, snapshot, actor_id, because, keep=document.state == "awaiting_approval" and not undermined)


def label_of(db: Session, document: Document) -> str:
    """How a document is named in the history of the others it affects."""
    schema = all_schemas().get(document.document_type) if document.document_type else None
    if schema is None:
        return document.original_filename
    number = next((f.current_value for f in current_fields(db, document) if f.row_index is None and f.key == NAMED_BY.get(schema.key)), None)
    return f"{schema.label.lower()} {number or document.original_filename}"


def _store(db: Session, document: Document, issues: list[Issue], order_id: uuid.UUID | None, snapshot: dict | None,
           actor_id: uuid.UUID | None, because: str | None, keep: bool = False) -> None:
    """`keep`: numbers changed around a submitted invoice, but nothing the reviewer relied on."""
    document.validation_pass += 1
    for issue in issues:
        db.add(ValidationIssue(tenant_id=document.tenant_id, document_id=document.id, pass_no=document.validation_pass,
                               code=issue.code, severity=issue.severity, message=issue.message,
                               field_keys=issue.field_keys, row_index=issue.row, details=issue.details))
    if order_id:
        db.add(MatchRun(tenant_id=document.tenant_id, document_id=document.id, pass_no=document.validation_pass, order_id=order_id,
                        snapshot=snapshot))
    blocking = sum(i.severity == "blocking" for i in issues)
    new_state = "needs_review" if blocking else document.state if keep else "ready_for_review"
    if document.state in ("awaiting_approval", "approved") and new_state != document.state:
        approvals.cancel(db, document, because or "the invoice itself was changed", actor_id)
    ensure_transition(document.state, new_state)
    audit.record(db, document.tenant_id, "document.checked", actor_id=actor_id, document_id=document.id,
                 state=new_state, blocking=blocking, warnings=len(issues) - blocking, codes=sorted({i.code for i in issues}),
                 because=because)
    document.state = new_state
    document.version += 1
    db.flush()


def _changed(db: Session, document: Document, issues: list[Issue], snapshot: dict | None) -> bool:
    run = db.get(MatchRun, (document.id, document.validation_pass))
    before = db.execute(select(ValidationIssue.code, ValidationIssue.severity, ValidationIssue.message, ValidationIssue.row_index).where(
        ValidationIssue.tenant_id == document.tenant_id, ValidationIssue.document_id == document.id,
        ValidationIssue.pass_no == document.validation_pass)).all()
    return (run.snapshot if run else None) != snapshot or {tuple(b) for b in before} != {
        (i.code, i.severity, i.message, i.row) for i in issues}


def _undermined(db: Session, document: Document, issues: list[Issue], snapshot: dict | None) -> bool:
    """True when a decision can no longer stand: a new blocking problem, a change to what was ordered, or fewer goods.

    More goods arriving, or another invoice being approved within the limit, does not undermine it.
    """
    if any(i.severity == "blocking" for i in issues):
        return True
    run = db.get(MatchRun, (document.id, document.validation_pass))
    old = run.snapshot if run else None
    if old is None or snapshot is None:
        return old is not snapshot

    def terms(s: dict) -> list:
        return [[s["order"][k] for k in ("reference", "vendor", "currency")]] + [
            [line.get(k) for k in ("row", "quantity", "price", "sku", "description", "unit", "order_price", "ordered")] for line in s["lines"]]

    arrived = {r["reference"] for r in snapshot["receipts"]}
    return terms(old) != terms(snapshot) or not {r["reference"] for r in old["receipts"]} <= arrived or any(
        Decimal(b.get("accepted", "0")) < Decimal(a.get("accepted", "0")) for a, b in zip(old["lines"], snapshot["lines"], strict=True))


def recheck_invoices(db: Session, tenant_id: uuid.UUID, order_keys: set[str | None], because: str, leave_out: uuid.UUID | None = None) -> None:
    """An order, a delivery or another invoice changed, so invoices on the same order may have a new answer."""
    keys = [k for k in order_keys if k]
    if not keys:
        return
    documents = list(db.scalars(select(Document).where(
        Document.tenant_id == tenant_id, Document.document_type == "invoice", Document.state.in_((*CORRECTABLE, "exported")),
        Document.order_key.in_(keys), Document.id != (leave_out or uuid.UUID(int=0)))
        .order_by(Document.created_at, Document.id).with_for_update()))
    again = True
    while again:  # a cancelled approval frees goods, which can change the answer for the others
        again = False
        for document in documents:
            approved = document.state == "approved"
            revalidate(db, document, because=because)
            again = again or (approved and document.state != "approved")


def duplicates(db: Session, document: Document, header: dict[str, str | None]) -> list[Issue]:
    issues = []
    if document.duplicate_of_id:
        issues.append(Issue("DUPLICATE_FILE", "blocking", "This exact file was already uploaded.", [], None,
                            {"document_id": str(document.duplicate_of_id)}))
    parts = [compact(header.get(k) or "") for k in ("vendor_name", "invoice_number", "currency")]
    document.invoice_key = "|".join(parts) if all(parts) else None
    if document.invoice_key and not document.duplicate_of_id:
        db.flush()
        other = db.scalar(select(Document).where(
            Document.tenant_id == document.tenant_id, Document.invoice_key == document.invoice_key,
            Document.id != document.id,
            # A rejected invoice may be replaced by a corrected one with the same number, but not the other way round.
            ((Document.created_at <= document.created_at) & (Document.state != "rejected")) | Document.state.in_(CLAIMED)).order_by(Document.created_at).limit(1))
        if other:
            issues.append(Issue("DUPLICATE_INVOICE", "blocking",
                                "Another document has the same vendor, invoice number and currency. It may be a duplicate.",
                                ["invoice_number"], None, {"document_id": str(other.id)}))
    return issues


def lock_document(db: Session, tenant_id: uuid.UUID, document_id: uuid.UUID, expected_version: int | None = None) -> Document:
    document = db.scalar(select(Document).where(Document.tenant_id == tenant_id, Document.id == document_id).with_for_update())
    if document is None:
        raise ApiError(404, "NOT_FOUND", "Document not found.")
    if expected_version is not None and document.version != expected_version:
        raise ApiError(409, "VERSION_CONFLICT", "Someone else changed this document. Reload it and try again.")
    return document


def correct_field(db: Session, *, tenant: Tenant, actor_id: uuid.UUID, document_id: uuid.UUID, field_id: uuid.UUID,
                  text: str, reason: str, expected_version: int) -> Document:
    procurement.lock_workspace(db, tenant.id)
    document = lock_document(db, tenant.id, document_id, expected_version)
    if document.state not in CORRECTABLE:
        raise ApiError(409, "NOT_REVIEWABLE", "This document cannot be corrected in its current state.")
    field = db.scalar(select(ExtractedField).where(
        ExtractedField.tenant_id == tenant.id, ExtractedField.id == field_id, ExtractedField.run_id == document.current_run_id,
        ExtractedField.status != "removed"))
    if field is None:
        raise ApiError(404, "NOT_FOUND", "Field not found on this document.")
    value = normalize(field.kind, text, tenant.settings["date_order"])
    if value is None:
        raise ApiError(422, "INVALID_VALUE", f"That is not a valid {field.kind}.")

    old = field.current_value
    confirmed = old == value
    # normalized_value, raw_value and the evidence stay exactly as they were read.
    field.current_value = value
    field.status = "confirmed" if confirmed else "corrected"
    db.add(FieldCorrection(tenant_id=tenant.id, document_id=document.id, field_id=field.id, old_value=old,
                           new_value=value, reason=reason, actor_id=actor_id))
    audit.record(db, tenant.id, "field.confirmed" if confirmed else "field.corrected", actor_id=actor_id,
                 document_id=document.id, field=field.key, row=field.row_index, old=old, new=value, reason=reason)
    db.flush()
    revalidate(db, document, actor_id)
    return document


def _correctable(db: Session, tenant: Tenant, document_id: uuid.UUID, expected_version: int) -> Document:
    procurement.lock_workspace(db, tenant.id)
    document = lock_document(db, tenant.id, document_id, expected_version)
    if document.state not in CORRECTABLE or document.document_type is None:
        raise ApiError(409, "NOT_REVIEWABLE", "The line items cannot be changed in the document's current state.")
    return document


def add_line(db: Session, *, tenant: Tenant, actor_id: uuid.UUID, document_id: uuid.UUID, reason: str, expected_version: int) -> None:
    """An empty line for something PRISM missed. It blocks the document until a person has filled it in."""
    document = _correctable(db, tenant, document_id, expected_version)
    schema = all_schemas()[document.document_type]
    fields = list(db.scalars(select(ExtractedField).where(ExtractedField.tenant_id == tenant.id, ExtractedField.run_id == document.current_run_id,
                                                          ExtractedField.row_index.is_not(None))))
    row = max((f.row_index for f in fields), default=-1) + 1  # the number of a removed line is not used again
    if row >= MAX_LINES:
        raise ApiError(422, "TOO_MANY_LINES", f"A document can have at most {MAX_LINES} lines.")
    shown = {f.key for f in fields if f.status != "removed"} or {"sku", "unit"}
    for d in schema.line_columns:
        if d.required or d.key in shown:
            db.add(ExtractedField(tenant_id=tenant.id, run_id=document.current_run_id, key=d.key, row_index=row, kind=d.kind,
                                  evidence="none", method="added by a person", status="unresolved"))
    audit.record(db, tenant.id, "line.added", actor_id=actor_id, document_id=document.id, row=row, reason=reason)
    db.flush()
    revalidate(db, document, actor_id)


def remove_line(db: Session, *, tenant: Tenant, actor_id: uuid.UUID, document_id: uuid.UUID, row: int, reason: str, expected_version: int) -> None:
    """The line no longer counts. What was read stays stored, and the history says who removed it."""
    document = _correctable(db, tenant, document_id, expected_version)
    fields = [f for f in current_fields(db, document) if f.row_index == row]
    if not fields:
        raise ApiError(404, "NOT_FOUND", "That line was not found.")
    for f in fields:
        f.status = "removed"
    audit.record(db, tenant.id, "line.removed", actor_id=actor_id, document_id=document.id, row=row, reason=reason,
                 values={f.key: f.current_value for f in fields if f.current_value is not None})
    db.flush()
    revalidate(db, document, actor_id)


def choose_type(db: Session, *, tenant: Tenant, actor_id: uuid.UUID, document_id: uuid.UUID, document_type: str, expected_version: int) -> None:
    """A person says what the document is, and PRISM reads it again with the rules for that type."""
    procurement.lock_workspace(db, tenant.id)
    document = lock_document(db, tenant.id, document_id, expected_version)
    if document_type not in all_schemas():
        raise ApiError(422, "UNKNOWN_TYPE", "PRISM has no rules for that type of document.")
    if document.state not in REVIEWABLE:
        raise ApiError(409, "NOT_REVIEWABLE", "The type cannot be changed in the document's current state.")
    if document.content_deleted_at:
        raise ApiError(409, "FILE_DELETED", "The file was deleted, so it cannot be read again.")
    audit.record(db, tenant.id, "type.chosen", actor_id=actor_id, document_id=document.id, old=document.document_type, new=document_type)
    procurement.withdraw(db, document)
    ensure_transition(document.state, "queued")
    document.chosen_type, document.state = document_type, "queued"
    document.version += 1
    db.add(ProcessingJob(tenant_id=tenant.id, document_id=document.id))
    db.flush()
    recheck_invoices(db, tenant.id, {document.order_key}, label_of(db, document), leave_out=document.id)


def choose_order_line(db: Session, *, tenant: Tenant, actor_id: uuid.UUID, document_id: uuid.UUID, row: int, order_line: int,
                      reason: str, expected_version: int) -> None:
    """A person ties an invoice line to an order line that PRISM would not tie by itself."""
    procurement.lock_workspace(db, tenant.id)
    document = lock_document(db, tenant.id, document_id, expected_version)
    if document.state not in CORRECTABLE:
        raise ApiError(409, "NOT_REVIEWABLE", "This document cannot be changed in its current state.")
    run = db.get(MatchRun, (document.id, document.validation_pass))
    target = db.get(PurchaseOrderLine, (run.order_id, order_line)) if run else None
    if target is None or row not in {line["row"] for line in run.snapshot["lines"]}:
        raise ApiError(404, "NOT_FOUND", "That line was not found.")
    db.add(LineChoice(tenant_id=tenant.id, document_id=document.id, run_id=document.current_run_id, row_index=row, order_id=run.order_id,
                      order_line=order_line, reason=reason, actor_id=actor_id))
    audit.record(db, tenant.id, "line.chosen", actor_id=actor_id, document_id=document.id, row=row, order_line=order_line,
                 order=run.snapshot["order"]["reference"], item=target.description, reason=reason)
    db.flush()
    revalidate(db, document, actor_id)
