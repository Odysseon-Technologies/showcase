"""Load a folder of import files into a workspace, through the same checks as an upload."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ImportBatchStatus, Membership, Role, Tenant, User
from app.packs import get_pack
from app.security import hash_password
from app.services import ingest

# Master data first: the later files refer to it.
FILES = ("skus", "locations", "supplier_items", "sales", "inventory", "open_purchase_orders")


def load_tenant(
    db: Session, slug: str, name: str, folder: Path, *, industry_pack: str = "wholesale_distributor", currency: str = "INR",
    today: date | None = None,
) -> dict[str, dict[str, int | str]]:
    """Create the workspace if needed and import its files, one transaction each. Safe to repeat."""
    get_pack(industry_pack)
    tenant = db.scalar(select(Tenant).where(Tenant.slug == slug))
    if tenant is None:
        tenant = Tenant(slug=slug, name=name, currency=currency, timezone="Asia/Kolkata", industry_pack=industry_pack)
        db.add(tenant)
        db.commit()

    summary: dict[str, dict[str, int | str]] = {}
    for kind in FILES:
        path = folder / f"{kind}.csv"
        batch = ingest.stage(db, tenant.id, kind, path.name, path.read_text(encoding="utf-8"), None, today or date.today())
        already = batch.status is ImportBatchStatus.committed
        if batch.status is ImportBatchStatus.validated:
            ingest.commit(db, batch.id, tenant.id, None, today or date.today())
        db.commit()
        summary[kind] = {
            "status": "already loaded" if already else batch.status.value,
            "loaded": 0 if already else batch.rows_valid,
            "rejected": batch.rows_total - batch.rows_valid,
        }
    return summary


def create_demo_users(db: Session, tenant: Tenant, password: str) -> list[str]:
    """One user per role that the demo needs. Existing users keep their password."""
    if not password:
        raise ValueError("Set ATLAS_DEMO_PASSWORD (at least 12 characters) to create demo users")
    emails = []
    for role in (Role.planner, Role.approver, Role.admin, Role.viewer):
        email = f"{role.value}@{tenant.slug}.demo"
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            user = User(email=email, password_hash=hash_password(password))
            db.add(user)
            db.flush()
        if not db.scalar(select(Membership).where(Membership.user_id == user.id, Membership.tenant_id == tenant.id)):
            db.add(Membership(user_id=user.id, tenant_id=tenant.id, role=role))
        emails.append(email)
    db.commit()
    return emails
