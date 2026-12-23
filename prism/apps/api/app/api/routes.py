import base64
import binascii
import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import func, select, tuple_
from sqlalchemy.orm import Session, aliased

from app.config import settings
from app.db import get_db
from app.domain.schemas import all_schemas
from app.domain.states import STATES, ensure_transition
from app.errors import ApiError
from app.models import (
    AppUser, AuditEvent, Document, ExtractedField, ExtractionRun, MatchRun, Page, ProcessingJob, ValidationIssue,
)
from app.security.auth import (
    CAN_CORRECT, CAN_DOWNLOAD, CAN_EXPORT, CAN_IMPORT, CAN_UPLOAD, COOKIE, Actor, allow, current_actor, demo_accounts, sign_in, sign_out, valid_id,
)
from app.services import approvals, audit, decisions, exports, insights, procurement, shipments, storage
from app.services.intake import accept_upload, display_name
from app.services.review import (
    CORRECTABLE, NAMED_BY, REVIEWABLE, add_line, choose_order_line, choose_type, correct_field, lock_document, recheck_invoices, remove_line, revalidate,
)

router = APIRouter(prefix="/api/v1")
Db = Annotated[Session, Depends(get_db)]
Me = Annotated[Actor, Depends(current_actor)]


# --- sign-in ---------------------------------------------------------------------------------

class SignIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


def describe(actor: Actor) -> dict:
    return {"name": actor.user.display_name, "email": actor.user.email, "role": actor.role,
            "workspace": actor.tenant.name, "is_demo": actor.tenant.is_demo,
            "can_upload": actor.role in CAN_UPLOAD, "can_correct": actor.role in CAN_CORRECT,
            "can_import": actor.role in CAN_IMPORT, "can_export": actor.role in CAN_EXPORT, "can_download": actor.role in CAN_DOWNLOAD,
            "uses_orders": actor.tenant.settings.get("matching") == "required"}


@router.get("/auth/demo-accounts")
def list_demo_accounts(db: Db):
    return {"accounts": demo_accounts(db)}


@router.post("/auth/sign-in")
def post_sign_in(body: SignIn, request: Request, response: Response, db: Db):
    token, actor = sign_in(db, body.email, body.password, request.client.host if request.client else "")
    response.set_cookie(COOKIE, token, max_age=settings().session_hours * 3600, httponly=True, samesite="strict",
                        secure=settings().secure_cookies, path="/")
    return describe(actor)


@router.post("/auth/sign-out", status_code=204)
def post_sign_out(request: Request, response: Response, db: Db):
    sign_out(db, request.cookies.get(COOKIE))
    response.delete_cookie(COOKIE, path="/")


@router.get("/auth/me")
def me(actor: Me):
    return describe(actor)


# --- documents -------------------------------------------------------------------------------

def own_document(db: Session, actor: Actor, document_id: str) -> Document:
    document = db.scalar(select(Document).where(Document.tenant_id == actor.tenant.id, Document.id == valid_id(document_id)))
    if document is None:  # another tenant's document looks exactly like a missing one
        raise ApiError(404, "NOT_FOUND", "Document not found.")
    return document


def summary(document: Document) -> dict:
    return {"id": document.id, "filename": document.original_filename, "state": document.state,
            "document_type": document.document_type, "page_count": document.page_count, "bytes": document.byte_size,
            "mime": document.mime, "version": document.version, "failure_code": document.failure_code,
            "created_at": document.created_at, "updated_at": document.updated_at}


@router.post("/documents", status_code=201)
def upload(file: Annotated[UploadFile, File()], db: Db, actor: Annotated[Actor, Depends(allow(*CAN_UPLOAD))]):
    return summary(accept_upload(db, tenant_id=actor.tenant.id, actor_id=actor.user.id, filename=file.filename, stream=file.file))


def _read_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        created, document_id = base64.urlsafe_b64decode(cursor).decode().split("|")
        return datetime.fromisoformat(created), uuid.UUID(document_id)
    except (ValueError, binascii.Error):
        raise ApiError(422, "INVALID_CURSOR", "The page cursor is not valid.") from None


@router.get("/documents")
def list_documents(db: Db, actor: Me, state: str | None = None, cursor: str | None = None,
                   limit: Annotated[int, Query(ge=1, le=100)] = 25):
    if state and state not in STATES:
        raise ApiError(422, "INVALID_STATE", "Unknown document state.")
    mine = Document.tenant_id == actor.tenant.id
    counts = dict(db.execute(select(Document.state, func.count()).where(mine).group_by(Document.state)).all())

    def issues(severity: str):
        return select(func.count()).where(
            ValidationIssue.document_id == Document.id, ValidationIssue.tenant_id == Document.tenant_id,
            ValidationIssue.pass_no == Document.validation_pass, ValidationIssue.severity == severity).scalar_subquery()

    query = select(Document, AppUser.display_name, issues("blocking"), issues("warning")).join(AppUser, AppUser.id == Document.uploaded_by).where(mine)
    columns = {"vendor_name": ("vendor_name",), "number": tuple(NAMED_BY.values()), "currency": ("currency",),
               "total": ("grand_total", "order_total")}
    for keys in columns.values():  # a document has at most one field of each group
        f = aliased(ExtractedField)
        query = query.add_columns(f.current_value).outerjoin(
            f, (f.tenant_id == Document.tenant_id) & (f.run_id == Document.current_run_id) & f.key.in_(keys) & f.row_index.is_(None))
    if state:
        query = query.where(Document.state == state)
    if cursor:
        query = query.where(tuple_(Document.created_at, Document.id) < tuple_(*_read_cursor(cursor)))
    rows = db.execute(query.order_by(Document.created_at.desc(), Document.id.desc()).limit(limit + 1)).all()

    next_cursor = None
    if len(rows) > limit:
        rows = rows[:limit]
        last = rows[-1][0]
        next_cursor = base64.urlsafe_b64encode(f"{last.created_at.isoformat()}|{last.id}".encode()).decode()
    return {"counts": {s: counts.get(s, 0) for s in STATES}, "next_cursor": next_cursor,
            "documents": [{**summary(r[0]), "uploaded_by": r[1], "blocking_issues": r[2], "warnings": r[3],
                           **dict(zip(columns, r[4:]))}
                          for r in rows]}


@router.get("/documents/{document_id}")
def get_document(document_id: str, db: Db, actor: Me):
    document = own_document(db, actor, document_id)
    schema = all_schemas().get(document.document_type) if document.document_type else None
    run = db.get(ExtractionRun, document.current_run_id) if document.current_run_id else None
    pages, fields, lines, columns = [], [], [], []
    if run:
        pages = [{"index": p.page_index, "width": p.width, "height": p.height, "text_source": p.text_source,
                  "mean_engine_score": p.mean_engine_score}
                 for p in db.scalars(select(Page).where(Page.run_id == run.id).order_by(Page.page_index))] if document.content_deleted_at is None else []
        found = list(db.scalars(select(ExtractedField).where(
            ExtractedField.tenant_id == actor.tenant.id, ExtractedField.run_id == run.id, ExtractedField.status != "removed")))
        if schema:
            by_slot = {(f.row_index, f.key): f for f in found}
            fields = [_field(by_slot[(None, d.key)], d.label, d.required) for d in schema.fields if (None, d.key) in by_slot]
            columns = [{"key": d.key, "label": d.label, "kind": d.kind} for d in schema.line_columns
                       if any(f.row_index is not None and f.key == d.key for f in found)]
            for row in sorted({f.row_index for f in found if f.row_index is not None}):
                lines.append({"row": row, "cells": {d.key: _field(by_slot[(row, d.key)], d.label, d.required)
                                                    for d in schema.line_columns if (row, d.key) in by_slot}})
    issues = db.scalars(select(ValidationIssue).where(
        ValidationIssue.tenant_id == actor.tenant.id, ValidationIssue.document_id == document.id,
        ValidationIssue.pass_no == document.validation_pass))
    match = db.scalar(select(MatchRun.snapshot).where(MatchRun.tenant_id == actor.tenant.id, MatchRun.document_id == document.id,
                                                      MatchRun.pass_no == document.validation_pass))
    actions, not_yours = decisions.actions(db, actor, document)
    return {
        **summary(document), "sha256": document.sha256, "schema_label": schema.label if schema else None,
        "can_correct": actor.role in CAN_CORRECT and document.state in CORRECTABLE,
        "can_choose_type": actor.role in CAN_CORRECT and document.state in REVIEWABLE and document.content_deleted_at is None,
        "chosen_type": document.chosen_type, "content_deleted_at": document.content_deleted_at,
        "types": [{"key": s.key, "label": s.label} for s in all_schemas().values()],
        "shipment": shipments.describe(db, document) if shipments.used_by(actor.tenant) else None,
        "actions": actions, "not_yours": not_yours, "decision": decisions.describe(db, document),
        "run": run and {"schema_key": run.schema_key, "schema_version": run.schema_version, "engines": run.engines,
                        "duration_ms": run.duration_ms, "created_at": run.created_at},
        "pages": pages, "fields": fields, "line_columns": columns, "lines": lines, "match": match,
        "order": procurement.order_of(db, document) if document.document_type in ("purchase_order", "goods_receipt") else None,
        "matching": document.document_type == "invoice" and actor.tenant.settings.get("matching") == "required",
        "issues": sorted(({"code": i.code, "severity": i.severity, "message": i.message, "field_keys": i.field_keys,
                           "row": i.row_index, "details": i.details,
                           "acceptable": "accept" in actions and i.severity == "blocking" and i.code in approvals.ACCEPTABLE} for i in issues), key=lambda i: i["severity"]),
    }


def _field(f: ExtractedField, label: str, required: bool) -> dict:
    return {"id": f.id, "key": f.key, "label": label, "kind": f.kind, "required": required, "raw": f.raw_value,
            "read_value": f.normalized_value, "value": f.current_value, "status": f.status, "page": f.page_index,
            "box": f.box, "evidence": f.evidence, "method": f.method, "engine_score": f.engine_score}


@router.get("/documents/{document_id}/pages/{page_index}/image")
def page_image(document_id: str, page_index: int, db: Db, actor: Me):
    """Pages are served as plain pictures, so nothing active inside a PDF ever reaches the browser."""
    document = own_document(db, actor, document_id)
    page = db.scalar(select(Page).where(Page.tenant_id == actor.tenant.id, Page.run_id == document.current_run_id,
                                        Page.page_index == page_index))
    path = storage.path_for(actor.tenant.id, page.image_key) if page else None
    if path is None or not path.is_file():
        raise ApiError(404, "NOT_FOUND", "Page not found.")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, no-store"})


class Correction(BaseModel):
    value: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]
    expected_version: int


@router.patch("/documents/{document_id}/fields/{field_id}")
def patch_field(document_id: str, field_id: str, body: Correction, db: Db,
                actor: Annotated[Actor, Depends(allow(*CAN_CORRECT))]):
    correct_field(db, tenant=actor.tenant, actor_id=actor.user.id, document_id=valid_id(document_id),
                  field_id=valid_id(field_id), text=body.value, reason=body.reason, expected_version=body.expected_version)
    db.commit()
    return get_document(document_id, db, actor)


class LineChange(BaseModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]
    expected_version: int


@router.post("/documents/{document_id}/lines")
def post_line(document_id: str, body: LineChange, db: Db, actor: Annotated[Actor, Depends(allow(*CAN_CORRECT))]):
    """Add an empty line item for something that was not read."""
    add_line(db, tenant=actor.tenant, actor_id=actor.user.id, document_id=valid_id(document_id), reason=body.reason, expected_version=body.expected_version)
    db.commit()
    return get_document(document_id, db, actor)


@router.post("/documents/{document_id}/lines/{row}/remove")
def post_line_removal(document_id: str, row: int, body: LineChange, db: Db, actor: Annotated[Actor, Depends(allow(*CAN_CORRECT))]):
    remove_line(db, tenant=actor.tenant, actor_id=actor.user.id, document_id=valid_id(document_id), row=row, reason=body.reason,
                expected_version=body.expected_version)
    db.commit()
    return get_document(document_id, db, actor)


class TypeChoice(BaseModel):
    document_type: str = Field(max_length=40)
    expected_version: int


@router.post("/documents/{document_id}/type")
def post_type(document_id: str, body: TypeChoice, db: Db, actor: Annotated[Actor, Depends(allow(*CAN_CORRECT))]):
    """Say what the document is. It is read again with the rules for that type."""
    choose_type(db, tenant=actor.tenant, actor_id=actor.user.id, document_id=valid_id(document_id), document_type=body.document_type,
                expected_version=body.expected_version)
    db.commit()
    return get_document(document_id, db, actor)


class Choice(BaseModel):
    order_line: Annotated[int, Field(ge=0)]
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]
    expected_version: int


@router.post("/documents/{document_id}/lines/{row}/order-line")
def post_order_line(document_id: str, row: int, body: Choice, db: Db, actor: Annotated[Actor, Depends(allow(*CAN_CORRECT))]):
    choose_order_line(db, tenant=actor.tenant, actor_id=actor.user.id, document_id=valid_id(document_id), row=row,
                      order_line=body.order_line, reason=body.reason, expected_version=body.expected_version)
    db.commit()
    return get_document(document_id, db, actor)


# --- decisions -------------------------------------------------------------------------------

Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]


class Decision(BaseModel):
    expected_version: int


class ReasonedDecision(Decision):
    reason: Reason


class Acceptance(ReasonedDecision):
    code: str = Field(max_length=60)
    row: int | None = None


@router.post("/documents/{document_id}/submit")
def submit(document_id: str, body: Decision, db: Db, actor: Me):
    decisions.submit(db, actor, valid_id(document_id), body.expected_version)
    db.commit()
    return get_document(document_id, db, actor)


@router.post("/documents/{document_id}/approve")
def approve(document_id: str, body: Decision, db: Db, actor: Me):
    decisions.approve(db, actor, valid_id(document_id), body.expected_version)
    db.commit()
    return get_document(document_id, db, actor)


@router.post("/documents/{document_id}/reject")
def reject(document_id: str, body: ReasonedDecision, db: Db, actor: Me):
    decisions.reject(db, actor, valid_id(document_id), body.expected_version, body.reason)
    db.commit()
    return get_document(document_id, db, actor)


@router.post("/documents/{document_id}/reopen")
def reopen(document_id: str, body: ReasonedDecision, db: Db, actor: Me):
    decisions.reopen(db, actor, valid_id(document_id), body.expected_version, body.reason)
    db.commit()
    return get_document(document_id, db, actor)


@router.post("/documents/{document_id}/accept")
def accept(document_id: str, body: Acceptance, db: Db, actor: Me):
    """Allow a known difference, such as an agreed price rise."""
    decisions.accept(db, actor, valid_id(document_id), body.expected_version, body.code, body.row, body.reason)
    db.commit()
    return get_document(document_id, db, actor)


@router.post("/documents/{document_id}/validate")
def validate(document_id: str, db: Db, actor: Annotated[Actor, Depends(allow(*CAN_CORRECT))]):
    procurement.lock_workspace(db, actor.tenant.id)
    document = lock_document(db, actor.tenant.id, valid_id(document_id))
    if document.state not in REVIEWABLE:
        raise ApiError(409, "NOT_REVIEWABLE", "This document cannot be checked in its current state.")
    revalidate(db, document, actor.user.id)
    db.commit()
    return get_document(document_id, db, actor)


@router.post("/documents/{document_id}/process", status_code=202)
def retry(document_id: str, db: Db, actor: Annotated[Actor, Depends(allow(*CAN_UPLOAD))]):
    """Try a failed document again."""
    document = lock_document(db, actor.tenant.id, valid_id(document_id))
    if document.state != "failed":
        raise ApiError(409, "NOT_FAILED", "Only failed documents can be tried again.")
    ensure_transition(document.state, "queued")
    document.state, document.failure_code = "queued", None
    document.version += 1
    job = ProcessingJob(id=uuid.uuid4(), tenant_id=actor.tenant.id, document_id=document.id)
    db.add(job)
    audit.record(db, actor.tenant.id, "processing.requested", actor_id=actor.user.id, document_id=document.id)
    db.commit()
    return {"job_id": job.id}


@router.get("/jobs/{job_id}")
def get_job(job_id: str, db: Db, actor: Me):
    job = db.scalar(select(ProcessingJob).where(ProcessingJob.tenant_id == actor.tenant.id, ProcessingJob.id == valid_id(job_id)))
    if job is None:
        raise ApiError(404, "NOT_FOUND", "Job not found.")
    return {"id": job.id, "document_id": job.document_id, "state": job.state, "attempts": job.attempts,
            "error_code": job.error_code, "created_at": job.created_at, "finished_at": job.finished_at}


@router.get("/documents/{document_id}/history")
def history(document_id: str, db: Db, actor: Me):
    document = own_document(db, actor, document_id)
    rows = db.execute(select(AuditEvent, AppUser.display_name).outerjoin(AppUser, AppUser.id == AuditEvent.actor_id)
                      .where(AuditEvent.tenant_id == actor.tenant.id, AuditEvent.document_id == document.id)
                      .order_by(AuditEvent.id.desc()).limit(200))
    return {"events": [{"id": e.id, "action": e.action, "actor": name, "details": e.details, "at": e.created_at}
                       for e, name in rows]}


@router.get("/insights")
def get_insights(db: Db, actor: Me):
    return insights.describe(db, actor.tenant)


# --- orders and deliveries -------------------------------------------------------------------

MAX_LIST_BYTES = 2 * 1024 * 1024


@router.get("/orders")
def list_orders(db: Db, actor: Me, q: Annotated[str, Query(max_length=100)] = "", limit: Annotated[int, Query(ge=1, le=200)] = 100):
    return procurement.list_orders(db, actor.tenant, q, limit)


@router.get("/orders/{order_id}")
def get_order(order_id: str, db: Db, actor: Me):
    return procurement.order_detail(db, actor.tenant, valid_id(order_id))


@router.post("/procurement/imports", status_code=201)
def import_list(file: Annotated[UploadFile, File()], db: Db, actor: Annotated[Actor, Depends(allow(*CAN_IMPORT))]):
    """Orders or receipts from a CSV file. The column names decide which."""
    data = file.file.read(MAX_LIST_BYTES + 1)
    if len(data) > MAX_LIST_BYTES:
        raise ApiError(422, "FILE_TOO_LARGE", "The list is larger than 2 MB. Split it into smaller files.")
    name = display_name(file.filename)
    procurement.lock_workspace(db, actor.tenant.id)
    result, keys = procurement.import_list(db, actor.tenant, actor.user.id, name, data)
    recheck_invoices(db, actor.tenant.id, keys, name)
    db.commit()
    return {"kind": result.kind, "added": result.records, "updated": result.updated, "unchanged": result.unchanged, "refused": result.refused}


# --- export ----------------------------------------------------------------------------------

class ExportItem(BaseModel):
    id: uuid.UUID
    version: int


class ExportRequest(BaseModel):
    request_key: uuid.UUID
    invoices: Annotated[list[ExportItem], Field(min_length=1, max_length=exports.MAX_INVOICES)]


@router.get("/exports")
def list_exports(db: Db, actor: Me):
    return {"ready": exports.ready(db, actor.tenant), "exports": exports.list_batches(db, actor.tenant)}


@router.post("/exports", status_code=201)
def post_export(body: ExportRequest, db: Db, actor: Annotated[Actor, Depends(allow(*CAN_EXPORT))]):
    batch = exports.create(db, actor, body.request_key, [(i.id, i.version) for i in body.invoices])
    db.commit()
    return {"id": batch.id, "number": batch.number}


@router.get("/exports/{export_id}/download")
def download_export(export_id: str, db: Db, actor: Annotated[Actor, Depends(allow(*CAN_DOWNLOAD))], format: Literal["csv", "json"] = "csv"):
    name, data = exports.download(db, actor, valid_id(export_id), format)
    db.commit()
    return Response(data, media_type="text/csv; charset=utf-8" if format == "csv" else "application/json",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "private, no-store"})
