from .config import ROOT
from .db import rows
from .knowledge import ingest, publish

DOCUMENTS = {
    "auto": (
        ("service-policies", "Service policies", "public", ("auto-superseded.md", "auto-current.md")),
        ("staff-notes", "Staff operating notes", "staff", ("auto-staff.md",)),
    ),
    "hospitality": (
        ("service-policies", "Service policies", "public", ("hospitality-current.md",)),
        ("training-faq", "Training FAQ", "public", ("hospitality-adversarial.md",)),
    ),
}


def seed_knowledge(db, pack, tenant, stable_id):
    for slug, title, visibility, filenames in DOCUMENTS[pack["slug"]]:
        exists = rows(db, """
            SELECT id FROM knowledge_documents WHERE tenant_id=:tenant AND slug=:slug
        """, tenant=tenant, slug=slug).one_or_none()
        if exists is not None:
            continue
        for filename in filenames:
            source = (ROOT / "fixtures/knowledge" / filename).read_bytes()
            document, version = ingest(db, tenant, slug, title, visibility, "md", source)
        publish(db, tenant, document, version, stable_id(f"admin.{pack['slug']}@example.test"))
