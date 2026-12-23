"""Stage, validate and commit import files. The API and the demo loader share this one path."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import Date, ScalarSelect, and_, bindparam, cast, column, false, func, literal, select, text, update
from sqlalchemy.dialects.postgresql import ARRAY, insert
from sqlalchemy.orm import Session

from app.domain.imports import ValidationReport, validate_csv
from app.models import (
    AuditEvent,
    DatasetVersion,
    DemandObservation,
    ImportBatch,
    ImportBatchStatus,
    InventorySnapshot,
    Location,
    PoLine,
    PurchaseOrder,
    Sku,
    Supplier,
    SupplierItem,
    Tenant,
    ValidationError,
)

MAX_WAITING = 5  # uploads per tenant whose text is kept until they are committed
BATCH_ROWS = 5_000
MAX_FILLED = 500_000  # days without a row that one file may add as days without a sale
NO_STOCKOUTS = "The file does not say when an item was out of stock. Sales on such days understate demand, so orders for these items can be too low."


class CommitRefused(Exception):
    """The batch has nothing that can be committed."""


def local_today(db: Session, tenant_id: int) -> date:
    """Today where the tenant works, so an evening upload is not refused as sales from the future."""
    zone = db.scalar(select(Tenant.timezone).where(Tenant.id == tenant_id))
    try:
        return datetime.now(ZoneInfo(zone or "UTC")).date()
    except (ZoneInfoNotFoundError, ValueError):
        return datetime.now(UTC).date()


def _ids(db: Session, model: Any, tenant_id: int) -> dict[str, int]:
    return dict(db.execute(select(model.code, model.id).where(model.tenant_id == tenant_id)).all())


def _validate(db: Session, tenant_id: int, kind: str, text: str, today: date) -> ValidationReport:
    return validate_csv(kind, text, set(_ids(db, Sku, tenant_id)), set(_ids(db, Location, tenant_id)), today)


def _sold_before(tenant_id: int, location_ids: set[int], last: date) -> Any:
    """The first recorded day of every SKU sold at these locations up to a day."""
    d = DemandObservation
    return (select(d.sku_id, d.location_id, func.min(d.date).label("first"))
            .where(d.tenant_id == tenant_id, d.location_id.in_(location_ids), d.date <= last).group_by(d.sku_id, d.location_id))


def _missing_days(db: Session, tenant_id: int, rows: list[dict[str, Any]]) -> int:
    """Days without a row between the first and the last day of a sales file, for every SKU its locations have sold so far.

    An estimate for the question to the person who imports: a day that is stored already counts at most once.
    """
    if not rows:
        return 0
    first, last = min(r["date"] for r in rows), max(r["date"] for r in rows)
    skus, locations = _ids(db, Sku, tenant_id), _ids(db, Location, tenant_id)
    started: dict[tuple[int, int], date] = {}
    given: Counter[tuple[int, int]] = Counter()
    for r in rows:
        key = skus[r["sku_code"]], locations[r["location_code"]]
        started[key] = min(started.get(key, r["date"]), r["date"])
        given[key] += 1
    places = {location for _, location in given}
    for sku_id, location_id, day in db.execute(_sold_before(tenant_id, places, last)):
        started[sku_id, location_id] = min(started.get((sku_id, location_id), day), day)
    d = DemandObservation
    stored: dict[tuple[int, int], int] = {(sku_id, location_id): n for sku_id, location_id, n in db.execute(
        select(d.sku_id, d.location_id, func.count())
        .where(d.tenant_id == tenant_id, d.location_id.in_(places), d.date.between(first, last)).group_by(d.sku_id, d.location_id))}
    return sum(max(0, (last - max(first, day)).days + 1 - max(given[key], stored.get(key, 0))) for key, day in started.items())


def _replaced_days(db: Session, tenant_id: int, rows: list[dict[str, Any]]) -> int:
    """Days of a sales file that are stored already with another quantity above zero. The file replaces them."""
    skus, locations = _ids(db, Sku, tenant_id), _ids(db, Location, tenant_id)
    d, found = DemandObservation, 0
    for start in range(0, len(rows), BATCH_ROWS):
        part = rows[start:start + BATCH_ROWS]
        columns = {"sku_id": [skus[r["sku_code"]] for r in part], "location_id": [locations[r["location_code"]] for r in part],
                   "date": [r["date"] for r in part], "quantity": [r["quantity_sold"] for r in part]}
        given = func.unnest(*(bindparam(n, v, type_=ARRAY(d.__table__.c[n].type)) for n, v in columns.items())).table_valued(
            *(column(n, d.__table__.c[n].type) for n in columns)).render_derived()
        found += db.scalar(select(func.count()).select_from(d).join(given, and_(
            d.sku_id == given.c.sku_id, d.location_id == given.c.location_id, d.date == given.c.date,
        )).where(d.tenant_id == tenant_id, d.quantity > 0, d.quantity != given.c.quantity)) or 0
    return found


def _open_elsewhere(db: Session, tenant_id: int, rows: list[dict[str, Any]]) -> int:
    """Open order lines of earlier files that this file does not name."""
    given = {(r["po_number"], r["line_number"]) for r in rows}
    stored = db.execute(select(PurchaseOrder.po_number, PoLine.line_number).join(PurchaseOrder, PurchaseOrder.id == PoLine.po_id)
                        .where(PurchaseOrder.tenant_id == tenant_id, PoLine.status == "open", PoLine.qty_open > 0))
    return sum((number, line) not in given for number, line in stored)


def _fill_days(db: Session, batch: ImportBatch, rows: list[dict[str, Any]]) -> int:
    """Store a zero for every day without a row, because the file is said to hold every sale of its locations and days."""
    first, last = min(r["date"] for r in rows), max(r["date"] for r in rows)
    locations = _ids(db, Location, batch.tenant_id)
    sold = _sold_before(batch.tenant_id, {locations[r["location_code"]] for r in rows}, last).subquery()
    if (db.scalar(select(func.sum(literal(last, Date) - func.greatest(sold.c.first, literal(first, Date)) + 1))) or 0) > MAX_FILLED:
        raise CommitRefused(f"The file spans more than {MAX_FILLED:,} days of all its items together. Split it into shorter periods.")
    filled = 0
    while first <= last:  # a month at a time, so that no statement comes near the time limit
        end = min(last, first + timedelta(days=30))
        day = cast(func.generate_series(func.greatest(sold.c.first, literal(first, Date)), literal(end, Date), text("interval '1 day'")), Date)
        zeros = select(literal(batch.tenant_id), sold.c.sku_id, sold.c.location_id, day, literal(0), false(), false(), literal(batch.id))
        added = insert(DemandObservation).from_select(
            ["tenant_id", "sku_id", "location_id", "date", "quantity", "stockout_flag", "promotion", "batch_id"], zeros,
        ).on_conflict_do_nothing(index_elements=("tenant_id", "sku_id", "location_id", "date")).returning(DemandObservation.id).cte("added")
        filled += db.scalar(select(func.count()).select_from(added)) or 0
        first = end + timedelta(days=1)
    return filled


def _audit(db: Session, batch: ImportBatch, user_id: int | None, action: str, **more: Any) -> None:
    db.add(
        AuditEvent(
            tenant_id=batch.tenant_id,
            actor_user_id=user_id,
            action=action,
            entity="import_batch",
            entity_id=str(batch.id),
            detail={"kind": batch.kind, "filename": batch.filename, "checksum": batch.checksum,
                    "rows_total": batch.rows_total, "rows_valid": batch.rows_valid, **more},
        )
    )


def _one_at_a_time(db: Session, tenant_id: int) -> None:
    """Imports of one workspace wait for each other until the transaction ends, so that the order of commits is certain."""
    db.scalar(select(Tenant.id).where(Tenant.id == tenant_id).with_for_update())


def _note_errors(db: Session, batch: ImportBatch, report: ValidationReport) -> None:
    db.query(ValidationError).filter(ValidationError.batch_id == batch.id).delete()
    if report.errors:
        db.execute(
            insert(ValidationError),
            [{"batch_id": batch.id, "row": e.row, "column": e.column[:64], "code": e.code, "message": e.message}
             for e in report.errors],
        )


def stage(
    db: Session, tenant_id: int, kind: str, filename: str, text: str, user_id: int | None, today: date, warnings: list[str] | None = None,
) -> ImportBatch:
    """Validate a file and keep it for review. The caller commits the transaction.

    The file that was committed last returns its existing batch if it would change nothing: every row was valid and no day
    is in doubt. Otherwise it is checked again, because its unknown SKUs or locations may have been imported since. An older
    file may also be committed again: it puts its values back.
    """
    _one_at_a_time(db, tenant_id)
    checksum = hashlib.sha256(text.encode("utf-8")).hexdigest()
    same_kind = select(ImportBatch).where(ImportBatch.tenant_id == tenant_id, ImportBatch.kind == kind)
    newest = db.scalar(same_kind.where(ImportBatch.status == ImportBatchStatus.committed)
                       .order_by(ImportBatch.updated_at.desc(), ImportBatch.id.desc()).limit(1))
    if newest is not None and newest.checksum == checksum and newest.rows_valid == newest.rows_total and not newest.missing_days:
        return newest
    batch = db.scalar(same_kind.where(ImportBatch.status != ImportBatchStatus.committed, ImportBatch.checksum == checksum))
    if batch is None:
        batch = ImportBatch(tenant_id=tenant_id, kind=kind, checksum=checksum)
        db.add(batch)
        db.flush()

    report = _validate(db, tenant_id, kind, text, today)
    batch.filename = filename[:256]
    batch.warnings = [*(warnings or []), *report.notes]
    batch.missing_days = _missing_days(db, tenant_id, report.valid_rows) if kind == "sales" else 0
    if kind == "sales" and report.valid_rows and "stockout_flag" not in report.valid_rows[0]:
        batch.warnings.append(NO_STOCKOUTS)
    if kind == "sales" and (replaced := _replaced_days(db, tenant_id, report.valid_rows)):
        batch.warnings.append(f"Days already stored with another quantity: {replaced:,}. This file replaces them, it does not add to them. "
                              "If a day is split over several files, put all its rows into one file.")
    if kind == "open_purchase_orders" and report.valid_rows and (kept_open := _open_elsewhere(db, tenant_id, report.valid_rows)):
        batch.warnings.append(f"Open order lines from earlier files that are not in this one: {kept_open:,}. They stay open and count as stock "
                              "on its way. To close one, import it with the status closed.")
    batch.created_by_user_id = user_id
    batch.created_at = func.now()  # the same file sent again is the newest upload
    batch.payload = text.encode("utf-8") if report.rows_valid else None  # a refused file can never be committed
    batch.rows_total = report.rows_total
    batch.rows_valid = report.rows_valid
    batch.status = ImportBatchStatus.validated if report.rows_valid else ImportBatchStatus.rejected
    _note_errors(db, batch, report)
    _audit(db, batch, user_id, "import.staged")
    db.flush()
    # Older uploads that nobody committed lose their text, so that repeated uploads cannot fill the disk.
    kept = select(ImportBatch.id).where(ImportBatch.tenant_id == tenant_id, ImportBatch.payload.is_not(None)).order_by(
        ImportBatch.created_at.desc(), ImportBatch.id.desc()).limit(MAX_WAITING)
    db.execute(update(ImportBatch).where(
        ImportBatch.tenant_id == tenant_id, ImportBatch.payload.is_not(None), ImportBatch.id != batch.id, ImportBatch.id.not_in(kept),
    ).values(payload=None).execution_options(synchronize_session=False))
    return batch


def _upsert(db: Session, model: Any, rows: list[dict[str, Any]], key: tuple[str, ...]) -> None:
    """Insert rows; a row whose natural key exists is corrected in place. All rows must have the same columns.

    One array per column: about twice as fast as one statement per row, which matters for a file of 200,000 rows.
    """
    if not rows:
        return
    names, types = list(rows[0]), model.__table__.c
    for start in range(0, len(rows), BATCH_ROWS):
        part = rows[start:start + BATCH_ROWS]
        given = func.unnest(*(bindparam(n, [r[n] for r in part], type_=ARRAY(types[n].type)) for n in names)).table_valued(
            *(column(n, types[n].type) for n in names)).render_derived()
        statement = insert(model).from_select(names, select(*(given.c[n] for n in names)))
        changed: dict[str, Any] = {n: statement.excluded[n] for n in names if n not in key}
        if "updated_at" in types:
            changed["updated_at"] = func.now()
        db.execute(statement.on_conflict_do_update(index_elements=key, set_=changed))


def _given(row: dict[str, Any], column: str) -> dict[str, Any]:
    """An optional column that the file does not have must not overwrite what is stored."""
    return {column: row[column]} if column in row else {}


def _write(db: Session, batch: ImportBatch, rows: list[dict[str, Any]]) -> None:
    tenant = {"tenant_id": batch.tenant_id}
    if batch.kind == "skus":
        _upsert(db, Sku, [{**tenant, "code": r["sku_code"], "name": r["name"], "category": r["category"], "unit": r["unit"]}
                          for r in rows], ("tenant_id", "code"))
        return
    if batch.kind == "locations":
        _upsert(db, Location, [{**tenant, "code": r["location_code"], "name": r["name"]} for r in rows], ("tenant_id", "code"))
        return

    skus, locations = _ids(db, Sku, batch.tenant_id), _ids(db, Location, batch.tenant_id)
    if batch.kind == "supplier_items":
        names = sorted({r["supplier_code"] for r in rows})
        db.execute(insert(Supplier).on_conflict_do_nothing(), [{**tenant, "code": c, "name": c} for c in names])
        suppliers = _ids(db, Supplier, batch.tenant_id)
        _upsert(db, SupplierItem, [
            {**tenant, "supplier_id": suppliers[r["supplier_code"]], "sku_id": skus[r["sku_code"]],
             "lead_time_days": r["lead_time_days"], "moq": r["min_order_qty"], "pack_qty": r["pack_qty"],
             "unit_cost": r["unit_cost"], "currency": r["currency"], **_given(r, "capacity_qty")} for r in rows
        ], ("supplier_id", "sku_id"))
    elif batch.kind == "sales":
        _upsert(db, DemandObservation, [
            {**tenant, "sku_id": skus[r["sku_code"]], "location_id": locations[r["location_code"]], "date": r["date"],
             "quantity": r["quantity_sold"], **_given(r, "stockout_flag"), **_given(r, "promotion"),
             **_given(r, "unit_price"), "batch_id": batch.id} for r in rows
        ], ("tenant_id", "sku_id", "location_id", "date"))
    elif batch.kind == "inventory":
        _upsert(db, InventorySnapshot, [
            {**tenant, "sku_id": skus[r["sku_code"]], "location_id": locations[r["location_code"]],
             "as_of": datetime.combine(r["as_of"], time.min, UTC),  # a bare date would mean midnight in the time zone of the database
             "on_hand": r["on_hand"], "reserved": r["reserved"], **_given(r, "unusable")} for r in rows
        ], ("tenant_id", "sku_id", "location_id", "as_of"))
    elif batch.kind == "open_purchase_orders":
        numbers = sorted({r["po_number"] for r in rows})
        db.execute(insert(PurchaseOrder).on_conflict_do_nothing(), [{**tenant, "po_number": n} for n in numbers])
        orders: dict[str, int] = dict(db.execute(
            select(PurchaseOrder.po_number, PurchaseOrder.id).where(PurchaseOrder.tenant_id == batch.tenant_id)
        ).all())
        _upsert(db, PoLine, [
            {"po_id": orders[r["po_number"]], "line_number": r["line_number"], "sku_id": skus[r["sku_code"]],
             "location_id": locations[r["location_code"]], "qty_open": r["qty_open"],
             "expected_arrival": r["expected_arrival"], "status": r["status"]} for r in rows
        ], ("po_id", "line_number"))


def commit(
    db: Session, batch_id: int, tenant_id: int, user_id: int | None, today: date, *, no_row_means_no_sale: bool = False,
) -> ImportBatch | None:
    """Write a staged batch's valid rows. Returns None when the tenant has no such batch. The caller commits.

    With `no_row_means_no_sale`, days without a row in a sales file are stored as zero. Otherwise they stay unknown.
    A second commit of the same batch waits, then finds it committed and changes nothing.
    """
    _one_at_a_time(db, tenant_id)
    batch = db.execute(
        select(ImportBatch).where(ImportBatch.id == batch_id, ImportBatch.tenant_id == tenant_id).with_for_update()
    ).scalar_one_or_none()
    if batch is None or batch.status is ImportBatchStatus.committed:
        return batch
    if batch.payload is None:
        raise CommitRefused("The uploaded file is no longer stored. Upload it again.")
    report = _validate(db, tenant_id, batch.kind, batch.payload.decode("utf-8"), today)
    if not report.valid_rows:
        raise CommitRefused("No valid rows to commit.")
    if no_row_means_no_sale and report.unread_rows:  # their days would become zero, although something was sold
        raise CommitRefused(f"{report.unread_rows:,} rows were refused for their values, so the file does not show every sale. "
                            "Correct them and upload the file again, or answer that you do not know.")
    _write(db, batch, report.valid_rows)
    filled = 0
    if no_row_means_no_sale and batch.kind == "sales":
        filled = _fill_days(db, batch, report.valid_rows)
        batch.missing_days = 0
        batch.warnings = [*batch.warnings, f"{filled:,} days without a row were stored as days without a sale."]
    _note_errors(db, batch, report)  # some may be gone, when the SKUs were imported after the check
    batch.rows_valid = report.rows_valid
    batch.status = ImportBatchStatus.committed
    batch.payload = None
    _audit(db, batch, user_id, "import.committed", **({"filled_days": filled} if filled else {}))
    db.flush()
    return batch


def sales_imports(tenant_id: int) -> ScalarSelect[int]:
    """How many sales files were imported."""
    return select(func.count()).select_from(ImportBatch).where(
        ImportBatch.tenant_id == tenant_id, ImportBatch.kind == "sales", ImportBatch.status == ImportBatchStatus.committed).scalar_subquery()


def holds_newest_sales(version: DatasetVersion, imported: int) -> bool:
    """False once sales were imported after this version was recorded."""
    return sum(b["kind"] == "sales" for b in version.manifest.get("batches", [])) == imported


def current_dataset_version(db: Session, tenant_id: int) -> DatasetVersion | None:
    """The version naming exactly the committed imports the tenant's data comes from; None without sales."""
    as_of = db.scalar(select(func.max(DemandObservation.date)).where(DemandObservation.tenant_id == tenant_id))
    if as_of is None:
        return None
    batches = db.execute(
        select(ImportBatch.id, ImportBatch.kind, ImportBatch.checksum, ImportBatch.rows_valid)
        .where(ImportBatch.tenant_id == tenant_id, ImportBatch.status == ImportBatchStatus.committed)
        .order_by(ImportBatch.id)
    ).all()
    manifest = {"batches": [dict(b._mapping) for b in batches], "as_of": as_of.isoformat()}
    checksum = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
    version = db.scalar(select(DatasetVersion).where(DatasetVersion.tenant_id == tenant_id, DatasetVersion.checksum == checksum))
    if version is None:
        db.execute(insert(DatasetVersion).on_conflict_do_nothing(constraint="uq_dataset_version_tenant_checksum"),
                   {"tenant_id": tenant_id, "as_of": as_of, "manifest": manifest, "checksum": checksum})
        version = db.scalars(select(DatasetVersion).where(DatasetVersion.tenant_id == tenant_id, DatasetVersion.checksum == checksum)).one()
    return version
