"""Freight bills: is there proof that the shipment arrived, and was it billed before?

Used in workspaces whose settings say "shipments": "required". Bills and delivery notes meet on the shipment number.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.validation import Issue
from app.models import Document, ExtractedField, Tenant

DECIDED = ("awaiting_approval", "approved", "exported")


def used_by(tenant: Tenant) -> bool:
    return tenant.settings.get("shipments") == "required"


def same_shipment(db: Session, document: Document, kind: str) -> list[Document]:
    if not document.order_key:
        return []
    return list(db.scalars(select(Document).where(
        Document.tenant_id == document.tenant_id, Document.document_type == kind, Document.order_key == document.order_key,
        Document.id != document.id, Document.duplicate_of_id.is_(None), Document.state != "rejected").order_by(Document.created_at)))


def check(db: Session, document: Document, reference: str | None) -> list[Issue]:
    if not document.order_key:
        return [Issue("SHIPMENT_MISSING", "blocking", "The bill does not say which shipment it is for.", ["shipment_reference"])]
    issues = []
    notes = same_shipment(db, document, "delivery_note")
    if not notes:
        issues.append(Issue("NO_PROOF_OF_DELIVERY", "blocking", f"There is no delivery note for shipment {reference} yet.",
                            ["shipment_reference"], None, {"shipment": document.order_key}))
    for note in notes:
        if note.state != "ready_for_review":
            issues.append(Issue("DELIVERY_NOT_CLEAR", "blocking", f"Delivery note {note.original_filename} has an open question. Settle that first.",
                                ["shipment_reference"], None, {"document_id": str(note.id)}))
    for other in same_shipment(db, document, "invoice"):
        if other.state in DECIDED or other.created_at <= document.created_at:
            issues.append(Issue("SHIPMENT_ALREADY_BILLED", "blocking", f"Shipment {reference} was already billed, in {other.original_filename}.",
                                ["shipment_reference"], None, {"document_id": str(other.id)}))
            break
    return issues


def describe(db: Session, document: Document) -> dict | None:
    """The other side of the shipment, for the review screen."""
    kind = {"invoice": "delivery_note", "delivery_note": "invoice"}.get(document.document_type or "")
    if kind is None or not document.order_key:
        return None
    reference = db.scalar(select(ExtractedField.current_value).where(
        ExtractedField.tenant_id == document.tenant_id, ExtractedField.run_id == document.current_run_id,
        ExtractedField.key == "shipment_reference", ExtractedField.row_index.is_(None)))
    return {"reference": reference, "documents": [{"id": d.id, "filename": d.original_filename, "type": kind, "state": d.state}
                                                  for d in same_shipment(db, document, kind)]}
