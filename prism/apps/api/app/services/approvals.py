"""Records of decisions, and how much of an order they use up."""

import uuid
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.matching import Item, Order, Rules, find_line, same_party
from app.domain.normalize import compact
from app.domain.validation import Issue, plain
from app.models import AcceptedDifference, Approval, ApprovalLine, AppUser, AuditEvent, Document, FieldCorrection, LineChoice
from app.services import audit

# Differences an approver may allow. Billing more than arrived on an order is not one of them:
# correct the quantity, wait for the delivery, or reject the invoice.
ACCEPTABLE = ("PRICE_HIGHER", "NOT_ON_ORDER", "DELIVERY_DIFFERENCE", "NO_PROOF_OF_DELIVERY", "SHIPMENT_ALREADY_BILLED")


def latest(db: Session, document: Document) -> Approval | None:
    return db.scalar(select(Approval).where(Approval.tenant_id == document.tenant_id, Approval.document_id == document.id)
                     .order_by(Approval.created_at.desc()).limit(1))


def open_one(db: Session, document: Document) -> Approval | None:
    return db.scalar(select(Approval).where(Approval.tenant_id == document.tenant_id, Approval.document_id == document.id,
                                            Approval.status.in_(("submitted", "approved"))))


def cancel(db: Session, document: Document, because: str, actor_id: uuid.UUID | None) -> None:
    """Goods used up by an approval are free again from here on."""
    approval = open_one(db, document)
    if approval is None:
        return
    audit.record(db, document.tenant_id, "approval.cancelled" if approval.status == "approved" else "submission.cancelled",
                 actor_id=actor_id, document_id=document.id, because=because)
    approval.status, approval.cancelled_because = "cancelled", because
    db.flush()


def worked_on(db: Session, document: Document, user_id: uuid.UUID) -> bool:
    """Uploading, correcting, changing its lines or type, choosing an order line or submitting all count as working on it."""
    if document.uploaded_by == user_id or db.scalar(select(AuditEvent.id).where(
            AuditEvent.tenant_id == document.tenant_id, AuditEvent.document_id == document.id, AuditEvent.actor_id == user_id,
            AuditEvent.action.in_(("line.added", "line.removed", "type.chosen"))).limit(1)):
        return True
    return any(db.scalar(select(table.id).where(table.tenant_id == document.tenant_id, table.document_id == document.id, person == user_id).limit(1))
               for table, person in ((FieldCorrection, FieldCorrection.actor_id), (LineChoice, LineChoice.actor_id), (Approval, Approval.submitted_by)))


def allow_accepted(db: Session, document: Document, issues: list[Issue]) -> None:
    """A difference that a person accepted no longer blocks, as long as every number is still the same."""
    if not any(i.severity == "blocking" and i.code in ACCEPTABLE for i in issues):
        return
    rows = db.execute(select(AcceptedDifference, AppUser.display_name).join(AppUser, AppUser.id == AcceptedDifference.actor_id).where(
        AcceptedDifference.tenant_id == document.tenant_id, AcceptedDifference.document_id == document.id,
        AcceptedDifference.run_id == document.current_run_id).order_by(AcceptedDifference.created_at)).all()
    for issue in issues:
        for accepted, name in rows:
            if issue.severity == "blocking" and (accepted.code, accepted.row_index) == (issue.code, issue.row) and _same(accepted.details, issue.details):
                issue.severity = "warning"
                issue.details = {**issue.details, "accepted_by": name, "accepted_reason": accepted.reason}


def _same(a: dict[str, str], b: dict[str, str]) -> bool:
    """259 and 259.00 are the same price."""
    def number(text: str) -> Decimal | str:
        try:
            return Decimal(text)
        except InvalidOperation:
            return text

    return a.keys() == b.keys() and all(number(a[k]) == number(b[k]) for k in a)


def with_billed(db: Session, tenant_id: uuid.UUID, order: Order, rules: Rules, leave_out: uuid.UUID | None = None) -> tuple[Order, list[Issue]]:
    """The order with everything approved so far added to "already billed".

    An order can be sent again with its lines moved, so each approved quantity is found again by item.
    One that cannot be found is reported: ignoring it would allow the same goods to be billed twice.
    """
    used: dict[int, Decimal] = {}
    lost = []
    for line in db.scalars(select(ApprovalLine).join(Approval, Approval.id == ApprovalLine.approval_id).where(
            Approval.tenant_id == tenant_id, Approval.status == "approved", Approval.vendor_key == compact(order.vendor),
            Approval.order_key == compact(order.reference), Approval.document_id != (leave_out or uuid.UUID(int=0)))):
        target = next((x for x in order.lines if x.line == line.order_line and compact(x.sku or "") == compact(line.sku or "")
                       and same_party(x.description, line.description)), None)
        if target is None:
            target, _, _ = find_line(Item(0, line.sku, line.description, None, None), order.lines)
        factor = rules.factor(line.unit, target.unit) if target else None
        if factor is None:
            lost.append(Issue("BILLED_ITEM_MISSING", "blocking", f"{plain(line.quantity)} of {line.description} were already approved on order "
                              f"{order.reference}, but that item is no longer on it. Correct the order first."))
        else:
            used[target.line] = used.get(target.line, Decimal("0")) + line.quantity * factor
    lines = tuple(replace(x, billed_before=x.billed_before + used.get(x.line, Decimal("0"))) for x in order.lines)
    return replace(order, lines=lines), lost


def now() -> datetime:
    return datetime.now(UTC)
