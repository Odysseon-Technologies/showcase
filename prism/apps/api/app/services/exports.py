"""Approved invoices as a file. Each invoice leaves PRISM once, exactly as it was approved. Nothing is paid or booked."""

import csv
import io
import json
import re
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domain.schemas import all_schemas
from app.domain.states import ensure_transition
from app.errors import ApiError
from app.models import Approval, AppUser, Document, ExportBatch, ExportLine, ExtractionRun, MatchRun, Tenant, ValidationIssue
from app.security.auth import Actor
from app.services import audit
from app.services.procurement import lock_workspace
from app.services.review import current_fields

FORMAT = "prism.invoice-export.v1"
MAX_INVOICES = 500
_NUMBER = re.compile(r"-?\d+(\.\d+)?")


def ready(db: Session, tenant: Tenant) -> list[dict]:
    rows = db.execute(select(Document, Approval, AppUser.display_name)
                      .join(Approval, (Approval.document_id == Document.id) & (Approval.status == "approved"))
                      .join(AppUser, AppUser.id == Approval.decided_by)
                      .where(Document.tenant_id == tenant.id, Document.state == "approved").order_by(Approval.decided_at).limit(MAX_INVOICES)).all()
    result = []
    for document, approval, approver in rows:
        head = {f.key: f.current_value for f in current_fields(db, document) if f.row_index is None}
        result.append({"id": document.id, "version": document.version, "vendor": head["vendor_name"], "number": head["invoice_number"],
                       "currency": head["currency"], "total": head["grand_total"], "approved_by": approver, "approved_at": approval.decided_at})
    return result


def create(db: Session, actor: Actor, request_key: uuid.UUID, chosen: list[tuple[uuid.UUID, int]]) -> ExportBatch:
    """`chosen`: invoice and version as shown on the person's screen. All of them are exported, or none."""
    tenant = actor.tenant
    lock_workspace(db, tenant.id)
    known = db.scalar(select(ExportBatch).where(ExportBatch.tenant_id == tenant.id, ExportBatch.request_key == request_key))
    if known:
        return known
    ids = [document_id for document_id, _ in chosen]
    documents = {d.id: d for d in db.scalars(select(Document).where(Document.tenant_id == tenant.id, Document.id.in_(ids)).order_by(Document.id)
                                             .with_for_update())}
    if len(set(ids)) != len(ids) or len(documents) != len(ids):
        raise ApiError(404, "NOT_FOUND", "One of these invoices was not found.")
    if any(documents[i].state != "approved" or documents[i].version != version for i, version in chosen):
        raise ApiError(409, "NOT_APPROVED", "One of these invoices changed or was already exported. Reload the list and try again.")

    last = db.scalar(select(func.max(ExportBatch.number)).where(ExportBatch.tenant_id == tenant.id)) or 0
    batch = ExportBatch(id=uuid.uuid4(), tenant_id=tenant.id, number=last + 1, request_key=request_key, created_by=actor.user.id)
    db.add(batch)
    db.flush()
    for position, document_id in enumerate(ids):
        document = documents[document_id]
        approval = db.scalar(select(Approval).where(Approval.tenant_id == tenant.id, Approval.document_id == document.id, Approval.status == "approved"))
        db.add(ExportLine(batch_id=batch.id, position=position, tenant_id=tenant.id, document_id=document.id, approval_id=approval.id,
                          record=_record(db, document, approval)))
        ensure_transition(document.state, "exported")
        document.state = "exported"
        document.version += 1
        audit.record(db, tenant.id, "document.exported", actor_id=actor.user.id, document_id=document.id, export=batch.number)
    audit.record(db, tenant.id, "export.created", actor_id=actor.user.id, export=batch.number, invoices=len(ids))
    db.flush()
    return batch


def _record(db: Session, document: Document, approval: Approval) -> dict:
    schema = all_schemas()["invoice"]
    fields = {(f.row_index, f.key): f.current_value for f in current_fields(db, document)}
    run = db.get_one(ExtractionRun, document.current_run_id)
    match = db.get(MatchRun, (document.id, approval.pass_no))
    order_lines = {x["row"]: x for x in match.snapshot["lines"]} if match else {}
    names = dict(db.execute(select(AppUser.id, AppUser.display_name).where(AppUser.id.in_([approval.submitted_by, approval.decided_by]))).all())
    accepted = db.scalars(select(ValidationIssue).where(ValidationIssue.tenant_id == document.tenant_id, ValidationIssue.document_id == document.id,
                                                        ValidationIssue.pass_no == approval.pass_no, ValidationIssue.details.has_key("accepted_by")))
    return {
        "document_id": str(document.id), "source_file": document.original_filename, "source_sha256": document.sha256,
        "read_with": f"{run.schema_key} rules v{run.schema_version}",
        "approval": {"id": str(approval.id), "document_version": approval.document_version, "submitted_by": names[approval.submitted_by],
                     "approved_by": names[approval.decided_by], "approved_at": approval.decided_at.isoformat()},
        "accepted_differences": [{"problem": i.message, "accepted_by": i.details["accepted_by"], "reason": i.details["accepted_reason"]} for i in accepted],
        "invoice": {f.key: fields.get((None, f.key)) for f in schema.fields},
        "lines": [{"line": row + 1, **{c.key: fields.get((row, c.key)) for c in schema.line_columns},
                   "order_item": order_lines.get(row, {}).get("description")}
                  for row in sorted({r for r, _ in fields if r is not None})],
    }


def list_batches(db: Session, tenant: Tenant) -> list[dict]:
    rows = db.execute(select(ExportBatch, AppUser.display_name, func.count(ExportLine.position)).join(AppUser, AppUser.id == ExportBatch.created_by)
                      .join(ExportLine, ExportLine.batch_id == ExportBatch.id).where(ExportBatch.tenant_id == tenant.id)
                      .group_by(ExportBatch.id, AppUser.display_name).order_by(ExportBatch.number.desc()).limit(100)).all()
    return [{"id": b.id, "number": b.number, "created_by": name, "created_at": b.created_at, "invoices": n} for b, name, n in rows]


def download(db: Session, actor: Actor, batch_id: uuid.UUID, kind: str) -> tuple[str, bytes]:
    batch = db.scalar(select(ExportBatch).where(ExportBatch.tenant_id == actor.tenant.id, ExportBatch.id == batch_id))
    if batch is None:
        raise ApiError(404, "NOT_FOUND", "Export not found.")
    records = list(db.scalars(select(ExportLine.record).where(ExportLine.tenant_id == actor.tenant.id, ExportLine.batch_id == batch.id)
                              .order_by(ExportLine.position)))
    audit.record(db, actor.tenant.id, "export.downloaded", actor_id=actor.user.id, export=batch.number, format=kind)
    if kind == "json":
        body = {"format": FORMAT, "export_number": batch.number, "exported_at": batch.created_at.isoformat(), "invoices": records}
        data = json.dumps(body, ensure_ascii=False, indent=2).encode()
    else:
        data = to_csv(batch.number, records)
    return f"prism-export-{batch.number}.{kind}", data


def to_csv(number: int, records: list[dict]) -> bytes:
    """One row per invoice line. The invoice's own totals repeat on each of its rows."""
    schema = all_schemas()["invoice"]
    columns = [f.key for f in schema.line_columns]
    out = io.StringIO(newline="")
    write = csv.writer(out)
    write.writerow(["export_number", "document_id", "source_file", "approved_by", "approved_at", *(f.key for f in schema.fields),
                    "line", *(f"line_{c}" if not c.startswith("line_") else c for c in columns), "order_item"])
    for r in records:
        for line in r["lines"]:
            write.writerow([safe(x) for x in (number, r["document_id"], r["source_file"], r["approval"]["approved_by"], r["approval"]["approved_at"],
                                              *(r["invoice"][f.key] for f in schema.fields), line["line"], *(line[c] for c in columns),
                                              line["order_item"])])
    return out.getvalue().encode("utf-8-sig")  # the mark at the start makes Excel read it as UTF-8


def safe(value: object) -> str:
    """Text that a spreadsheet would run as a formula gets a quote in front. Plain numbers stay numbers."""
    text = "" if value is None else str(value)
    return f"'{text}" if text.lstrip()[:1] in ("=", "+", "-", "@") and not _NUMBER.fullmatch(text) or text[:1] in ("\t", "\r", "\n") else text
