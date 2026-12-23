"""Delete the files of finished documents after a while.

The original file, the page pictures and the full text go. The values, the decisions and the history stay,
because they explain what was exported. Only "prism cleanup" runs this, with the owner's database user.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import Document, ExtractionRun, Tenant, TextSpan
from app.services import audit, storage

FINISHED = ("exported", "rejected")


def due(db: Session, tenant: Tenant, days: int) -> list[Document]:
    return list(db.scalars(select(Document).where(
        Document.tenant_id == tenant.id, Document.state.in_(FINISHED), Document.content_deleted_at.is_(None),
        Document.updated_at < datetime.now(UTC) - timedelta(days=days)).order_by(Document.created_at).with_for_update()))


def delete_content(db: Session, document: Document, days: int) -> None:
    """Commits before the files go: a crash in between leaves files to delete by hand, never a record without its reason."""
    runs = select(ExtractionRun.id).where(ExtractionRun.tenant_id == document.tenant_id, ExtractionRun.document_id == document.id)
    db.execute(delete(TextSpan).where(TextSpan.tenant_id == document.tenant_id, TextSpan.run_id.in_(runs)))
    document.content_deleted_at = datetime.now(UTC)
    document.version += 1
    audit.record(db, document.tenant_id, "content.deleted", document_id=document.id, after_days=days)
    db.commit()
    storage.remove_document(document.tenant_id, document.id)
