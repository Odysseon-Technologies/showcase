"""Upload, check and commit import files."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import Latest, get_db, get_principal
from app.domain.column_mapping import detect_delimiter, headers, remap, suggest
from app.domain.excel_import import xlsx_to_csv_text
from app.domain.imports import KINDS, MAX_ROWS
from app.models import ImportBatch, ImportBatchStatus, ValidationError
from app.security import Permission, Principal, require
from app.services import ingest

router = APIRouter(prefix="/api/v1/imports", tags=["imports"])

MAX_UPLOAD_BYTES = 20 * 1024 * 1024


class BatchOut(BaseModel):
    id: int
    kind: str
    filename: str | None
    status: ImportBatchStatus
    rows_total: int
    rows_valid: int
    rows_rejected: int
    warnings: list[str]
    missing_days: int
    created_at: datetime


class ErrorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    row: int
    column: str | None
    code: str
    message: str


class ValidationOut(BaseModel):
    batch: BatchOut
    total: int
    items: list[ErrorOut]


def _batch(batch: ImportBatch) -> dict:
    fields = ("id", "kind", "filename", "status", "rows_total", "rows_valid", "warnings", "missing_days", "created_at")
    return {**{f: getattr(batch, f) for f in fields}, "rows_rejected": batch.rows_total - batch.rows_valid}


def _own_batch(db: Session, principal: Principal, batch_id: int) -> ImportBatch:
    batch = db.scalar(select(ImportBatch).where(ImportBatch.id == batch_id, ImportBatch.tenant_id == principal.tenant_id))
    if batch is None:
        raise HTTPException(404, "Import not found")
    return batch


def _read(file: UploadFile, kind: str) -> tuple[str, str, list[str]]:
    """The name of the file, its rows as CSV text, and warnings."""
    if kind not in KINDS:
        raise HTTPException(422, f"Unknown import kind. Use one of: {', '.join(KINDS)}")
    data = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "The file is larger than 20 MB")
    name = file.filename or "upload"
    warnings: list[str] = []
    try:
        if name.lower().endswith(".xlsx"):
            converted = xlsx_to_csv_text(data, max_bytes=MAX_UPLOAD_BYTES)
            text, warnings = converted.csv_text, converted.warnings
        elif name.lower().endswith(".csv"):
            text = data.decode("utf-8-sig")
        else:
            raise HTTPException(415, "Upload a .csv or .xlsx file")
    except UnicodeDecodeError:
        raise HTTPException(400, "The CSV file must use UTF-8 encoding") from None
    except ValueError as error:
        raise HTTPException(400, f"The workbook was refused: {error}") from None
    return name, text, warnings


class ColumnOut(BaseModel):
    name: str
    required: bool
    suggestion: str | None  # a column of the file


class ColumnsOut(BaseModel):
    matches: bool  # the file can be checked without a choice
    headers: list[str]
    columns: list[ColumnOut]


@router.post("/columns", response_model=ColumnsOut)
def columns(
    file: Annotated[UploadFile, File()], kind: Annotated[str, Form()], principal: Principal = Depends(get_principal),
) -> dict:
    """Compare the columns of a file with the expected ones. Nothing is stored."""
    require(principal, Permission.import_data)
    _, text, _ = _read(file, kind)
    try:
        found = headers(text, detect_delimiter(text))
    except ValueError as error:
        raise HTTPException(400, str(error)) from None
    spec = KINDS[kind]
    chosen = suggest(found, list(spec.parsers))
    return {
        "matches": len(set(found)) == len(found) and set(spec.columns) <= set(found) <= set(spec.parsers),
        "headers": [h for h in dict.fromkeys(found) if h],
        "columns": [{"name": c, "required": c in spec.columns, "suggestion": chosen[c]} for c in spec.parsers],
    }


def _chosen(mapping: str, kind: str) -> dict[str, str]:
    try:
        value = json.loads(mapping)
    except (ValueError, RecursionError):
        value = None
    if not isinstance(value, dict) or not all(isinstance(v, str) for v in value.values()):
        raise HTTPException(422, "The column choice must be a JSON object of field and column names")
    spec = KINDS[kind]
    if missing := [c for c in spec.columns if c not in value]:
        raise HTTPException(422, f"Choose a column for: {', '.join(missing)}")
    if any(c not in spec.parsers for c in value):
        raise HTTPException(422, "The column choice names a field that this kind of file does not have")
    return {c: value[c] for c in spec.parsers if c in value}


@router.post("", response_model=BatchOut)
def upload(
    file: Annotated[UploadFile, File()],
    kind: Annotated[str, Form()],
    mapping: Annotated[str | None, Form(max_length=10_000)] = None,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    """Check a CSV or XLSX file and keep it for review. Nothing reaches the planning data until it is committed.

    `mapping` is a JSON object from field name to the column of the file, for files with other column names.
    """
    require(principal, Permission.import_data)
    name, text, warnings = _read(file, kind)
    delimiter = detect_delimiter(text)
    try:
        if mapping is not None:
            chosen = _chosen(mapping, kind)
            unused = [h for h in headers(text, delimiter) if h and h not in chosen.values()]
            text = remap(text, delimiter, chosen, MAX_ROWS)
            renamed = [f'"{source}" as {column}' for column, source in chosen.items() if source != column]
            warnings += [f"Columns read under another name: {', '.join(renamed)}."] if renamed else []
            warnings += [f"Columns not used: {', '.join(unused)[:500]}."] if unused else []
        elif delimiter != ",":
            text = remap(text, delimiter, {h: h for h in headers(text, delimiter)}, MAX_ROWS)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    batch = ingest.stage(db, principal.tenant_id, kind, name, text, principal.user_id, ingest.local_today(db, principal.tenant_id), warnings)
    db.commit()
    return _batch(batch)


@router.get("", response_model=list[BatchOut])
def list_imports(limit: Latest = 20, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[dict]:
    require(principal, Permission.view)
    query = select(ImportBatch).where(ImportBatch.tenant_id == principal.tenant_id).order_by(
        ImportBatch.created_at.desc(), ImportBatch.id.desc()).limit(limit)
    return [_batch(b) for b in db.scalars(query)]


@router.get("/templates/{kind}.csv")
def template(kind: str, principal: Principal = Depends(get_principal)) -> Response:
    require(principal, Permission.view)
    if kind not in KINDS:
        raise HTTPException(404, "Unknown template")
    return Response(
        ",".join(KINDS[kind].parsers) + "\n",
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{kind}-template.csv"'},
    )


@router.get("/{batch_id}/validation", response_model=ValidationOut)
def validation(
    batch_id: int,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    require(principal, Permission.view)
    batch = _own_batch(db, principal, batch_id)
    errors = select(ValidationError).where(ValidationError.batch_id == batch.id)
    return {
        "batch": _batch(batch),
        "total": db.scalar(select(func.count()).select_from(errors.subquery())),
        "items": db.scalars(errors.order_by(ValidationError.row, ValidationError.id).limit(limit).offset(offset)).all(),
    }


class CommitIn(BaseModel):
    days_without_row: Literal["unknown", "no_sale"] = "unknown"  # sales only


@router.post("/{batch_id}/commit", response_model=BatchOut)
def commit(
    batch_id: int, body: CommitIn | None = None, principal: Principal = Depends(get_principal), db: Session = Depends(get_db),
) -> dict:
    """Write the valid rows. Repeating the call changes nothing and returns the same result."""
    require(principal, Permission.import_data)
    try:
        batch = ingest.commit(db, batch_id, principal.tenant_id, principal.user_id, ingest.local_today(db, principal.tenant_id),
                              no_row_means_no_sale=body is not None and body.days_without_row == "no_sale")
    except ingest.CommitRefused as refusal:
        raise HTTPException(409, str(refusal)) from None
    if batch is None:
        raise HTTPException(404, "Import not found")
    db.commit()
    return _batch(batch)
