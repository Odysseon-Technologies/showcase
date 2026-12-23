"""Demo workspaces: fictional companies, fictional people, synthetic documents.

Sample documents go through the normal upload path, so the real worker reads them.
Nothing here writes extraction results.
"""

import os
import sys
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from argon2 import PasswordHasher  # noqa: E402
from sqlalchemy import create_engine, delete, select, text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.config import settings  # noqa: E402
from app.models import AppUser, Base, Document, ExtractionRun, FieldCorrection, Membership, ProcessingJob, Tenant  # noqa: E402
from app.pipeline.child import RULES  # noqa: E402
from app.services import audit, storage  # noqa: E402
from app.services.intake import accept_upload  # noqa: E402
from app.services.procurement import import_list, lock_workspace, withdraw  # noqa: E402

MATCHING = {"matching": "required", "price_tolerance": "1.00", "price_tolerance_percent": "1",
            "units": {"PCS": ["PCS", "1"], "NOS": ["PCS", "1"], "DOZEN": ["PCS", "12"]}}
SHIPMENTS = {"shipments": "required"}
SETTINGS = {"date_order": "DMY", "currency": "INR", "amount_tolerance": "1.00", "line_tolerance": "0.05", "retention_days": 180}
WORKSPACES = {
    "meridian-castings": ("Meridian Castings (fictional)", MATCHING, [
        ("admin@meridian.example.test", "Asha Rao", "tenant_admin"),
        ("uploader@meridian.example.test", "Dev Menon", "uploader"),
        ("reviewer@meridian.example.test", "Neha Kulkarni", "reviewer"),
        ("approver@meridian.example.test", "Farhan Shaikh", "approver"),
        ("auditor@meridian.example.test", "Leena Joshi", "auditor"),
    ]),
    "harbourline-freight": ("Harbourline Freight (fictional)", SHIPMENTS, [
        ("uploader@harbourline.example.test", "Tara D'Souza", "uploader"),
        ("reviewer@harbourline.example.test", "Sam Pinto", "reviewer"),
        ("approver@harbourline.example.test", "Imran Sheikh", "approver"),
    ]),
}
LISTS = ["orders.csv", "receipts.csv"]
# 01, 04, 06 and 13 are left out so they can be uploaded live during a demo.
SAMPLES = {"meridian-castings": ["02-wrong-total.pdf", "03-scanned.pdf", "05-two-pages.pdf", "07-missing-date.pdf",
           "08-hidden-instruction.pdf", "09-unreadable-scan.pdf", "10-purchase-order.pdf", "11-goods-receipt.pdf",
           "12-goods-receipt-scanned.pdf", "14-too-many-billed.pdf", "15-price-increase.pdf"],
           # 41 is left out: it is the proof of delivery that bill 36 waits for.
           "harbourline-freight": ["36-freight-bill.pdf", "37-freight-bill-scanned.pdf", "42-delivery-note-short-scanned.pdf",
                                   "43-proof-of-delivery.pdf"]}


def reset(db: Session) -> None:
    tenants = list(db.scalars(select(Tenant).where(Tenant.is_demo)))
    ids = [t.id for t in tenants]
    users = list(db.scalars(select(Membership.user_id).where(Membership.tenant_id.in_(ids))))
    documents = list(db.execute(select(Document.tenant_id, Document.id).where(Document.tenant_id.in_(ids))))
    for table in reversed(Base.metadata.sorted_tables):
        if "tenant_id" in table.c:
            db.execute(delete(table).where(table.c.tenant_id.in_(ids)))
    db.execute(delete(AppUser).where(AppUser.id.in_(users)))
    db.execute(delete(Tenant).where(Tenant.id.in_(ids)))
    db.commit()
    for tenant_id, document_id in documents:
        storage.remove_document(tenant_id, document_id)
    print(f"Removed {len(ids)} demo workspaces and {len(documents)} documents.")


def read_again(db: Session, tenant_id) -> None:
    """Documents read by an older version of the rules, unless a person has corrected something on them."""
    lock_workspace(db, tenant_id)
    old = list(db.scalars(select(Document).join(ExtractionRun, ExtractionRun.id == Document.current_run_id).where(
        Document.tenant_id == tenant_id, Document.state.in_(["needs_review", "ready_for_review"]), Document.content_deleted_at.is_(None),
        ExtractionRun.engines["extraction"].astext != RULES, ~select(FieldCorrection.id).where(FieldCorrection.document_id == Document.id).exists())))
    for document in old:
        withdraw(db, document)
        document.state, document.version = "queued", document.version + 1
        db.add(ProcessingJob(tenant_id=tenant_id, document_id=document.id))
        audit.record(db, tenant_id, "processing.requested", document_id=document.id)
    db.commit()
    print(f"{len(old)} documents will be read again with the current rules.")


def main() -> None:
    if settings().env == "production":
        sys.exit("Refusing to touch demo data: PRISM_ENV is production.")
    db = Session(create_engine(os.environ["PRISM_OWNER_DATABASE_URL"]), expire_on_commit=False)
    if "--reset" in sys.argv:
        reset(db)
    password_hash = PasswordHasher().hash(os.environ["PRISM_DEMO_PASSWORD"])
    for slug, (name, rules, people) in WORKSPACES.items():
        tenant = db.scalar(select(Tenant).where(Tenant.slug == slug))
        new = tenant is None
        if new:
            tenant = Tenant(slug=slug, name=name, is_demo=True, settings=SETTINGS | rules)
            db.add(tenant)
        elif not tenant.is_demo:
            continue
        else:  # made by an older version: add what is missing and leave the rest alone
            tenant.settings = SETTINGS | rules | tenant.settings
        db.flush()
        users = {}
        for email, person, role in people:
            users[role] = db.scalar(select(AppUser).where(AppUser.email == email))
            if users[role] is None:
                users[role] = AppUser(email=email, display_name=person, password_hash=password_hash)
                db.add(users[role])
                db.flush()
                db.add(Membership(tenant_id=tenant.id, user_id=users[role].id, role=role))
        db.commit()
        present = set(db.scalars(select(Document.sha256).where(Document.tenant_id == tenant.id)))
        if present and "--add" not in sys.argv:
            continue
        if slug == "meridian-castings" and (new or present):
            for name_of_list in LISTS:
                import_list(db, tenant, users["tenant_admin"].id, name_of_list, (ROOT / "fixtures" / "procurement" / name_of_list).read_bytes())
            db.commit()
        if present:
            read_again(db, tenant.id)
        missing = [sample for sample in SAMPLES[slug] if sha256((ROOT / "fixtures" / "documents" / sample).read_bytes()).hexdigest() not in present]
        for sample in missing:
            with (ROOT / "fixtures" / "documents" / sample).open("rb") as file:
                accept_upload(db, tenant_id=tenant.id, actor_id=users["uploader"].id, filename=sample, stream=file)
        print(f"Added {len(missing)} documents to {name}.")
    waiting = db.scalar(text("SELECT count(*) FROM processing_job WHERE state = 'queued'"))
    print(f"{waiting} documents are waiting for the worker.")


if __name__ == "__main__":
    main()
