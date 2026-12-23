import uuid

from sqlalchemy.orm import Session

from app.models import AuditEvent


def record(db: Session, tenant_id: uuid.UUID, action: str, *, actor_id: uuid.UUID | None = None,
           document_id: uuid.UUID | None = None, **details) -> None:
    """Add a history entry in the caller's transaction, so the change and its record succeed or fail together."""
    db.add(AuditEvent(tenant_id=tenant_id, actor_id=actor_id, document_id=document_id, action=action, details=details))
