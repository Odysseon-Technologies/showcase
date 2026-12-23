"""Submitting, approving, rejecting and reopening an invoice, and accepting a known difference.

Every step holds the workspace lock and checks the invoice again, so two approvals cannot use the same goods.
"""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.normalize import compact
from app.domain.states import ensure_transition
from app.errors import ApiError
from app.models import AcceptedDifference, Approval, ApprovalLine, AppUser, Document, MatchRun, ValidationIssue
from app.security.auth import CAN_CORRECT, CAN_DECIDE, Actor
from app.services import approvals, audit, procurement
from app.services.review import label_of, lock_document, recheck_invoices, revalidate

UNDECIDED = ("needs_review", "ready_for_review", "awaiting_approval")
OWN_WORK = "You worked on this document yourself, so another person has to decide."


def actions(db: Session, actor: Actor, document: Document) -> tuple[list[str], str | None]:
    """What this person may do now, and why a decision is not theirs to make."""
    if document.document_type == "delivery_note":  # nothing to approve, but a shortage can be accepted
        able = actor.role in CAN_DECIDE and document.state == "needs_review" and not approvals.worked_on(db, document, actor.user.id)
        return (["accept"] if able else []), None
    if document.document_type != "invoice":
        return [], None
    state, can = document.state, []
    if actor.role in CAN_CORRECT:
        can += {"ready_for_review": ["submit"], "rejected": ["reopen"]}.get(state, [])
    if actor.role in CAN_DECIDE and state in (*UNDECIDED, "approved"):
        if approvals.worked_on(db, document, actor.user.id):
            return can, OWN_WORK if state == "awaiting_approval" else None
        can += {"needs_review": ["accept", "reject"], "ready_for_review": ["reject"], "awaiting_approval": ["approve", "reject"], "approved": ["reject"]}[state]
    return can, None


@contextmanager
def _deciding(db: Session, actor: Actor, document_id: uuid.UUID, expected_version: int, action: str) -> Iterator[Document]:
    if actor.role not in (CAN_CORRECT if action in ("submit", "reopen") else CAN_DECIDE):
        raise ApiError(403, "NOT_ALLOWED", "Your role does not allow this action.")
    procurement.lock_workspace(db, actor.tenant.id)
    document = lock_document(db, actor.tenant.id, document_id, expected_version)
    can, refusal = actions(db, actor, document)
    if action not in can:
        own = refusal or (action not in ("submit", "reopen") and approvals.worked_on(db, document, actor.user.id))
        raise ApiError(403, "OWN_WORK", OWN_WORK) if own else ApiError(409, "NOT_POSSIBLE", "This is not possible for this document now.")
    yield document
    document.version += 1
    db.flush()
    recheck_invoices(db, document.tenant_id, {document.order_key}, label_of(db, document), leave_out=document.id)


def _move(document: Document, state: str) -> None:
    ensure_transition(document.state, state)
    document.state = state


def _still_true(db: Session, document: Document) -> None:
    """Check once more. Keep the new result and stop when the answer is no longer the one on the person's screen."""
    before = document.state
    revalidate(db, document, because="a last check before the decision")
    if document.state != before:
        db.commit()
        raise ApiError(409, "RESULT_CHANGED", "The checks give a different result now. Reload the document and look again.")


def submit(db: Session, actor: Actor, document_id: uuid.UUID, expected_version: int) -> None:
    with _deciding(db, actor, document_id, expected_version, "submit") as document:
        _still_true(db, document)
        db.add(Approval(tenant_id=document.tenant_id, document_id=document.id, status="submitted", submitted_by=actor.user.id,
                        created_at=approvals.now()))
        audit.record(db, document.tenant_id, "document.submitted", actor_id=actor.user.id, document_id=document.id)
        _move(document, "awaiting_approval")


def approve(db: Session, actor: Actor, document_id: uuid.UUID, expected_version: int) -> None:
    with _deciding(db, actor, document_id, expected_version, "approve") as document:
        _still_true(db, document)
        approval = approvals.open_one(db, document)
        run = db.get(MatchRun, (document.id, document.validation_pass))
        approval.status, approval.decided_by, approval.decided_at = "approved", actor.user.id, approvals.now()
        approval.pass_no, approval.document_version = document.validation_pass, expected_version
        if run:
            approval.vendor_key, approval.order_key = compact(run.snapshot["order"]["vendor"]), document.order_key
            used: dict[int, ApprovalLine] = {}
            for line in run.snapshot["lines"]:
                if line["order_line"] is None:
                    continue  # an accepted item that is not on the order
                if line["order_line"] not in used:
                    used[line["order_line"]] = ApprovalLine(approval_id=approval.id, order_line=line["order_line"], tenant_id=document.tenant_id,
                                                            sku=line["sku"], description=line["description"], unit=line["unit"], quantity=Decimal("0"))
                used[line["order_line"]].quantity += Decimal(line["quantity"])
            db.add_all(used.values())
        audit.record(db, document.tenant_id, "document.approved", actor_id=actor.user.id, document_id=document.id,
                     version=expected_version, check=document.validation_pass)
        _move(document, "approved")


def reject(db: Session, actor: Actor, document_id: uuid.UUID, expected_version: int, reason: str) -> None:
    with _deciding(db, actor, document_id, expected_version, "reject") as document:
        approval = approvals.open_one(db, document)
        if approval is None:
            approval = Approval(tenant_id=document.tenant_id, document_id=document.id, created_at=approvals.now())
            db.add(approval)
        approval.status, approval.decided_by, approval.decided_at, approval.reason = "rejected", actor.user.id, approvals.now(), reason
        audit.record(db, document.tenant_id, "document.rejected", actor_id=actor.user.id, document_id=document.id, reason=reason)
        _move(document, "rejected")


def reopen(db: Session, actor: Actor, document_id: uuid.UUID, expected_version: int, reason: str) -> None:
    with _deciding(db, actor, document_id, expected_version, "reopen") as document:
        audit.record(db, document.tenant_id, "document.reopened", actor_id=actor.user.id, document_id=document.id, reason=reason)
        revalidate(db, document, actor.user.id)


def accept(db: Session, actor: Actor, document_id: uuid.UUID, expected_version: int, code: str, row: int | None, reason: str) -> None:
    with _deciding(db, actor, document_id, expected_version, "accept") as document:
        issue = db.scalar(select(ValidationIssue).where(
            ValidationIssue.tenant_id == document.tenant_id, ValidationIssue.document_id == document.id, ValidationIssue.severity == "blocking",
            ValidationIssue.pass_no == document.validation_pass, ValidationIssue.code == code, ValidationIssue.row_index.is_not_distinct_from(row)))
        if issue is None:
            raise ApiError(404, "NOT_FOUND", "That problem was not found.")
        if code not in approvals.ACCEPTABLE:
            raise ApiError(422, "CANNOT_BE_ACCEPTED", "This problem has to be solved. It cannot be accepted.")
        db.add(AcceptedDifference(tenant_id=document.tenant_id, document_id=document.id, run_id=document.current_run_id, code=code, row_index=row,
                                  details=issue.details, reason=reason, actor_id=actor.user.id))
        audit.record(db, document.tenant_id, "difference.accepted", actor_id=actor.user.id, document_id=document.id, problem=issue.message, reason=reason)
        db.flush()
        revalidate(db, document, actor.user.id)


def describe(db: Session, document: Document) -> dict | None:
    """The latest decision, for the review screen."""
    approval = approvals.latest(db, document)
    if approval is None:
        return None
    names = dict(db.execute(select(AppUser.id, AppUser.display_name).where(AppUser.id.in_([approval.submitted_by, approval.decided_by]))).all())
    return {"status": approval.status, "submitted_by": names.get(approval.submitted_by), "submitted_at": approval.created_at,
            "decided_by": names.get(approval.decided_by), "decided_at": approval.decided_at, "reason": approval.reason,
            "cancelled_because": approval.cancelled_because, "outdated_because": approval.outdated_because}
