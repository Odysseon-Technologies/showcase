"""Orders and receipts in the database: storing them, importing lists, and comparing invoices with them."""

import uuid
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.domain import matching
from app.domain.imports import BadFile, Imported, read_csv
from app.domain.matching import Item, Order, Receipt, Rules, same_party
from app.domain.normalize import compact
from app.domain.validation import Issue, Value, plain
from app.errors import ApiError
from app.models import (
    Approval, Document, ExtractedField, GoodsReceipt, GoodsReceiptLine, LineChoice, MatchRun, PurchaseOrder, PurchaseOrderLine, Tenant,
)
from app.services import approvals, audit

OPEN = ("needs_review", "ready_for_review", "awaiting_approval")  # invoices that still wait for a decision
NUMBER_FIELD = {"invoice": "po_reference", "purchase_order": "po_number", "goods_receipt": "po_reference", "delivery_note": "shipment_reference"}


def lock_workspace(db: Session, tenant_id: uuid.UUID) -> None:
    """One change at a time per workspace, held until commit. Take it before locking any document.

    A delivery changes the answer for every invoice on the same order, so these steps must not overlap.
    """
    db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(f"workspace|{tenant_id}", 0))))


# --- storing orders and receipts ----------------------------------------------------------------

def save(db: Session, tenant_id: uuid.UUID, record: Order | Receipt, source: str, document_id: uuid.UUID | None = None,
         row: PurchaseOrder | GoodsReceipt | None = None) -> None:
    """Add it, or bring `row` up to date."""
    is_order = isinstance(record, Order)
    if row is None:
        row = (PurchaseOrder if is_order else GoodsReceipt)(id=uuid.uuid4(), tenant_id=tenant_id, document_id=document_id)
        db.add(row)
    row.source_name = source
    row.vendor_name, row.vendor_key = record.vendor, compact(record.vendor)
    row.reference, row.reference_key = record.reference, compact(record.reference)
    row.active = True
    if is_order:
        row.currency = record.currency
        db.flush()
        db.execute(delete(PurchaseOrderLine).where(PurchaseOrderLine.order_id == row.id))
        db.add_all(PurchaseOrderLine(order_id=row.id, line_no=x.line, tenant_id=tenant_id, sku=x.sku, description=x.description, unit=x.unit,
                                     quantity=x.quantity, unit_price=x.price, billed_before=x.billed_before) for x in record.lines)
    else:
        row.order_reference, row.order_key = record.order_reference, compact(record.order_reference)
        row.received_on = date.fromisoformat(record.received_on)
        db.flush()
        db.execute(delete(GoodsReceiptLine).where(GoodsReceiptLine.receipt_id == row.id))
        db.add_all(GoodsReceiptLine(receipt_id=row.id, line_no=x.line, tenant_id=tenant_id, sku=x.sku, description=x.description, unit=x.unit,
                                    accepted=x.quantity, rejected=x.rejected) for x in record.lines)
    db.flush()


def existing(db: Session, tenant_id: uuid.UUID, record: Order | Receipt) -> PurchaseOrder | GoodsReceipt | None:
    table = PurchaseOrder if isinstance(record, Order) else GoodsReceipt
    return db.scalar(select(table).where(table.tenant_id == tenant_id, table.active, table.vendor_key == compact(record.vendor),
                                         table.reference_key == compact(record.reference)))


def record_document(db: Session, document: Document, values: list[Value], problems: list[Issue]) -> list[Issue]:
    """An order or receipt counts only while its own checks pass. Returns any problem found while storing it."""
    is_order = document.document_type == "purchase_order"
    table = PurchaseOrder if is_order else GoodsReceipt
    found: list[Issue] = []
    row = db.scalar(select(table).where(table.tenant_id == document.tenant_id, table.document_id == document.id))
    if not any(i.severity == "blocking" for i in problems):
        record = matching.order_from(values) if is_order else matching.receipt_from(values)
        other = existing(db, document.tenant_id, record)
        if other is None or other.document_id == document.id:
            save(db, document.tenant_id, record, document.original_filename, document.id, row)
            return found
        what = "order" if is_order else "receipt"
        found.append(Issue(f"DUPLICATE_{what.upper()}", "blocking",
                           f"{what.capitalize()} {other.reference} from {other.vendor_name} is already in PRISM, from {other.source_name}.",
                           ["po_number" if is_order else "receipt_number"], None,
                           {"document_id": str(other.document_id)} if other.document_id else {}))
    if row:
        row.active = False
        db.flush()
    return found


def withdraw(db: Session, document: Document) -> None:
    """The document turned out to be something else, so what it said about an order no longer counts."""
    for table in (PurchaseOrder, GoodsReceipt):
        for row in db.scalars(select(table).where(table.tenant_id == document.tenant_id, table.document_id == document.id)):
            row.active = False
    db.flush()


def import_list(db: Session, tenant: Tenant, actor_id: uuid.UUID, filename: str, data: bytes) -> tuple[Imported, set[str]]:
    """Returns what happened, and the order numbers whose invoices must be checked again.

    The same list may be sent again, for example every evening: changed orders are brought up to date.
    """
    try:
        result = read_csv(data, tenant.settings["date_order"])
    except BadFile as error:
        raise ApiError(422, "BAD_LIST", str(error)) from None
    added, keys = [], set()
    for record in result.records:
        row = existing(db, tenant.id, record)
        if row is None:
            save(db, tenant.id, record, filename)
            added.append(record.reference)
        elif row.document_id:
            result.refuse(0, record.reference, f"{record.reference} was already read from {row.source_name}. Correct it there.")
            continue
        else:
            [stored] = (load_orders(db, tenant.id, PurchaseOrder.id == row.id) if isinstance(record, Order)
                        else [r for r in load_receipts(db, tenant.id, [row.order_key]) if r.row is row])
            if stored.record == record:
                result.unchanged += 1
                continue
            if isinstance(record, Receipt):
                keys.add(row.order_key)
            save(db, tenant.id, record, filename, row=row)
            result.updated.append(record.reference)
        keys.add(compact(record.reference if isinstance(record, Order) else record.order_reference))
    result.records = added
    audit.record(db, tenant.id, "procurement.imported", actor_id=actor_id, filename=filename, kind=result.kind, added=added,
                 updated=result.updated, refused=len(result.refused))
    return result, keys


# --- reading them back --------------------------------------------------------------------------

@dataclass
class Stored:
    row: PurchaseOrder | GoodsReceipt
    record: Order | Receipt


def load_orders(db: Session, tenant_id: uuid.UUID, *where) -> list[Stored]:
    rows = list(db.scalars(select(PurchaseOrder).where(PurchaseOrder.tenant_id == tenant_id, PurchaseOrder.active, *where)
                           .order_by(PurchaseOrder.created_at, PurchaseOrder.id)))
    lines = defaultdict(list)
    for x in db.scalars(select(PurchaseOrderLine).where(PurchaseOrderLine.tenant_id == tenant_id, PurchaseOrderLine.order_id.in_([r.id for r in rows]))
                        .order_by(PurchaseOrderLine.line_no)):
        lines[x.order_id].append(Item(x.line_no, x.sku, x.description, x.quantity, x.unit, x.unit_price, x.billed_before))
    return [Stored(r, Order(r.vendor_name, r.reference, r.currency, tuple(lines[r.id]))) for r in rows]


def load_receipts(db: Session, tenant_id: uuid.UUID, order_keys: Iterable[str]) -> list[Stored]:
    rows = list(db.scalars(select(GoodsReceipt).where(GoodsReceipt.tenant_id == tenant_id, GoodsReceipt.active,
                                                      GoodsReceipt.order_key.in_(list(order_keys)))
                           .order_by(GoodsReceipt.received_on, GoodsReceipt.reference)))
    lines = defaultdict(list)
    for x in db.scalars(select(GoodsReceiptLine).where(GoodsReceiptLine.tenant_id == tenant_id, GoodsReceiptLine.receipt_id.in_([r.id for r in rows]))
                        .order_by(GoodsReceiptLine.line_no)):
        lines[x.receipt_id].append(Item(x.line_no, x.sku, x.description, x.accepted, x.unit, rejected=x.rejected))
    return [Stored(r, Receipt(r.vendor_name, r.reference, r.order_reference, r.received_on.isoformat(), tuple(lines[r.id]))) for r in rows]


def waiting_on(db: Session, tenant_id: uuid.UUID, order_ids: Iterable[uuid.UUID], *, apart_from: Document | None = None) -> list[tuple[Document, MatchRun]]:
    """Invoices nobody has decided on yet, with their latest comparison. An exact copy of a file is left out.

    `apart_from` also leaves out suspected copies of that invoice: those are already reported as duplicates.
    """
    where = []
    if apart_from:
        where.append(Document.id != apart_from.id)
        if apart_from.invoice_key:
            where.append(Document.invoice_key.is_distinct_from(apart_from.invoice_key))
    return [(d, m) for d, m in db.execute(
        select(Document, MatchRun).join(MatchRun, (MatchRun.document_id == Document.id) & (MatchRun.pass_no == Document.validation_pass))
        .where(Document.tenant_id == tenant_id, MatchRun.tenant_id == tenant_id, MatchRun.order_id.in_(list(order_ids)),
               Document.state.in_(OPEN), Document.duplicate_of_id.is_(None), *where)
        .order_by(Document.created_at)).all()]


def add_up(runs: Iterable[MatchRun]) -> dict[int, Decimal]:
    total: dict[int, Decimal] = defaultdict(Decimal)
    for run in runs:
        for line in run.snapshot["lines"]:
            if line["order_line"] is not None and line["quantity"] is not None:
                total[line["order_line"]] += Decimal(line["quantity"])
    return total


# --- comparing one invoice ----------------------------------------------------------------------

def compare(db: Session, tenant: Tenant, document: Document, values: list[Value]) -> tuple[list[Issue], uuid.UUID | None, dict | None]:
    """Returns the problems, the order's id and a snapshot of the numbers that were compared."""
    invoice = matching.invoice_from(values)
    rules = Rules.from_settings(tenant.settings)
    key = document.order_key
    orders = load_orders(db, tenant.id, PurchaseOrder.reference_key == key) if key else []
    receipts = load_receipts(db, tenant.id, [key]) if key else []
    mine = next((o for o in orders if same_party(o.record.vendor, invoice.vendor)), None)
    chosen, waiting, lost = {}, {}, []
    if mine:
        mine.record, lost = approvals.with_billed(db, tenant.id, mine.record, rules, leave_out=document.id)
        chosen = {c.row_index: c.order_line for c in db.scalars(select(LineChoice).where(
            LineChoice.tenant_id == tenant.id, LineChoice.document_id == document.id, LineChoice.run_id == document.current_run_id,
            LineChoice.order_id == mine.row.id).order_by(LineChoice.created_at))}
        waiting = add_up(run for _, run in waiting_on(db, tenant.id, [mine.row.id], apart_from=document))
    result = matching.match(invoice, [o.record for o in orders], [r.record for r in receipts], rules, chosen=chosen, waiting=waiting)
    if result.order is None:
        return result.issues, None, None

    order = orders[result.order]
    result.issues += lost
    receipts = [r for r in receipts if same_party(r.record.vendor, order.record.vendor)]
    unread = db.execute(select(Document.id, Document.original_filename).where(
        Document.tenant_id == tenant.id, Document.document_type == "goods_receipt", Document.order_key == key,
        Document.state == "needs_review", Document.duplicate_of_id.is_(None)).order_by(Document.created_at)).all()
    for document_id, filename in unread:
        result.issues.append(Issue("RECEIPT_NOT_READY", "warning", f"Receipt {filename} still needs review, so it was not counted.",
                                   [], None, {"document_id": str(document_id)}))
    balances = {b.item.line: b for b in matching.balances(order.record, [r.record for r in receipts], rules)[0]}
    lines = []
    for line in result.lines:
        item = {"row": line.row, "order_line": line.order_line, "how": line.how, "quantity": _text(line.quantity), "price": _text(line.price)}
        lines.append(item | (describe(balances[line.order_line], waiting) if line.order_line is not None else {}))
    snapshot = {
        "order": {"id": str(order.row.id), "reference": order.record.reference, "vendor": order.record.vendor, "currency": order.record.currency},
        "receipts": [describe_receipt(r) for r in receipts], "lines": lines,
    }
    return result.issues, order.row.id, snapshot


def _text(value: Decimal | None) -> str | None:
    return None if value is None else plain(value)


def describe(balance: matching.Balance, waiting: dict[int, Decimal]) -> dict:
    item = balance.item
    return {"sku": item.sku, "description": item.description, "unit": item.unit, "order_price": f"{item.price:f}",
            "ordered": plain(item.quantity), "accepted": plain(balance.accepted), "rejected": plain(balance.rejected),
            "billed_before": plain(balance.billed_before), "waiting": plain(waiting.get(item.line, Decimal("0"))), "left": plain(balance.left)}


def describe_receipt(receipt: Stored) -> dict:
    row = receipt.row
    return {"reference": row.reference, "received_on": row.received_on.isoformat(), "source": row.source_name,
            "document_id": str(row.document_id) if row.document_id else None}


def order_of(db: Session, document: Document) -> dict | None:
    """The order that a purchase order or goods receipt counts towards."""
    query = select(PurchaseOrder.id, PurchaseOrder.reference).where(PurchaseOrder.tenant_id == document.tenant_id, PurchaseOrder.active)
    if document.document_type == "goods_receipt":
        query = query.join(GoodsReceipt, (GoodsReceipt.tenant_id == PurchaseOrder.tenant_id) & (GoodsReceipt.order_key == PurchaseOrder.reference_key)
                           & (GoodsReceipt.vendor_key == PurchaseOrder.vendor_key)).where(GoodsReceipt.document_id == document.id, GoodsReceipt.active)
    else:
        query = query.where(PurchaseOrder.document_id == document.id)
    found = db.execute(query).first()
    return {"id": found.id, "reference": found.reference} if found else None


# --- the orders screens -------------------------------------------------------------------------

def _source(row: PurchaseOrder) -> dict:
    return {"id": row.id, "reference": row.reference, "vendor": row.vendor_name, "currency": row.currency, "source": row.source_name,
            "document_id": row.document_id, "created_at": row.created_at}


def list_orders(db: Session, tenant: Tenant, search: str, limit: int) -> dict:
    where = [PurchaseOrder.reference_key.contains(compact(search), autoescape=True)
             | PurchaseOrder.vendor_key.contains(compact(search), autoescape=True)] if compact(search) else []
    total = db.scalar(select(func.count()).select_from(PurchaseOrder).where(PurchaseOrder.tenant_id == tenant.id, PurchaseOrder.active, *where))
    newest = list(db.scalars(select(PurchaseOrder.id).where(PurchaseOrder.tenant_id == tenant.id, PurchaseOrder.active, *where)
                             .order_by(PurchaseOrder.created_at.desc(), PurchaseOrder.reference.desc()).limit(limit)))
    orders = {o.row.id: o for o in load_orders(db, tenant.id, PurchaseOrder.id.in_(newest))}
    receipts = load_receipts(db, tenant.id, {o.row.reference_key for o in orders.values()})
    rules = Rules.from_settings(tenant.settings)
    waiting = defaultdict(int)
    for _, run in waiting_on(db, tenant.id, orders):
        waiting[run.order_id] += 1
    result = []
    for order in (orders[i] for i in newest):
        lines, _ = matching.balances(order.record, [r.record for r in receipts if r.row.order_key == order.row.reference_key
                                                    and r.row.vendor_key == order.row.vendor_key], rules)
        result.append({**_source(order.row), "items": len(lines),
                       "complete_items": sum(b.accepted >= b.item.quantity for b in lines), "started_items": sum(b.accepted > 0 for b in lines),
                       "waiting_invoices": waiting[order.row.id]})
    return {"total": total, "orders": result}


def order_detail(db: Session, tenant: Tenant, order_id: uuid.UUID) -> dict:
    found = load_orders(db, tenant.id, PurchaseOrder.id == order_id)
    if not found:
        raise ApiError(404, "NOT_FOUND", "Order not found.")
    [order] = found
    receipts = [r for r in load_receipts(db, tenant.id, [order.row.reference_key]) if r.row.vendor_key == order.row.vendor_key]
    rules = Rules.from_settings(tenant.settings)
    record, lost = approvals.with_billed(db, tenant.id, order.record, rules)
    lines, uncounted = matching.balances(record, [r.record for r in receipts], rules)
    open_ones = waiting_on(db, tenant.id, [order_id])
    waiting = add_up(run for _, run in open_ones)
    approved = db.scalars(select(Document).join(Approval, Approval.document_id == Document.id).where(
        Approval.tenant_id == tenant.id, Approval.status == "approved", Approval.vendor_key == order.row.vendor_key,
        Approval.order_key == order.row.reference_key).order_by(Approval.decided_at))
    invoices = [d for d, _ in open_ones] + list(approved)
    numbers = dict(db.execute(select(ExtractedField.run_id, ExtractedField.current_value).where(
        ExtractedField.tenant_id == tenant.id, ExtractedField.key == "invoice_number", ExtractedField.row_index.is_(None),
        ExtractedField.run_id.in_([d.current_run_id for d in invoices]))).all())
    return {**_source(order.row), "lines": [{"line": b.item.line, **describe(b, waiting)} for b in lines],
            "receipts": [describe_receipt(r) for r in receipts],
            "not_counted": [f"{item.description} on receipt {receipt.reference}" for receipt, item in uncounted],
            "invoices": [{"document_id": d.id, "number": numbers.get(d.current_run_id) or d.original_filename, "state": d.state} for d in invoices],
            "problems": [i.message for i in lost]}
