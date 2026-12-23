"""Figures about one workspace. Every number is counted from its own documents when the page is opened."""

import json
from functools import lru_cache

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import ROOT
from app.domain.schemas import all_schemas
from app.models import Document, ExtractedField, ExtractionRun, Page, Tenant, ValidationIssue

SHOWN_SETTINGS = ("currency", "date_order", "amount_tolerance", "line_tolerance", "price_tolerance", "price_tolerance_percent", "matching",
                  "shipments", "retention_days")


def describe(db: Session, tenant: Tenant) -> dict:
    mine = Document.tenant_id == tenant.id
    current = select(Document.current_run_id).where(mine, Document.current_run_id.is_not(None))
    kinds = db.execute(select(Document.document_type, func.count()).where(mine, Document.current_run_id.is_not(None)).group_by(Document.document_type)).all()
    first_problem = select(func.count(func.distinct(ValidationIssue.document_id))).where(
        ValidationIssue.tenant_id == tenant.id, ValidationIssue.pass_no == 1, ValidationIssue.severity == "blocking")
    sources = dict(db.execute(select(Page.text_source, func.count()).where(Page.tenant_id == tenant.id, Page.run_id.in_(current)).group_by(Page.text_source)).all())
    speed = {}
    scanned = select(Page.run_id).where(Page.tenant_id == tenant.id, Page.text_source == "ocr")
    for name, where in (("digital", ExtractionRun.id.not_in(scanned)), ("scanned", ExtractionRun.id.in_(scanned))):
        count, middle, slow = db.execute(select(
            func.count(), func.percentile_cont(0.5).within_group(ExtractionRun.duration_ms), func.percentile_cont(0.95).within_group(ExtractionRun.duration_ms))
            .where(ExtractionRun.tenant_id == tenant.id, where)).one()
        speed[name] = {"documents": count, "p50_ms": middle, "p95_ms": slow}
    statuses = dict(db.execute(select(ExtractedField.status, func.count()).where(
        ExtractedField.tenant_id == tenant.id, ExtractedField.run_id.in_(current),
        ExtractedField.current_value.is_not(None)).group_by(ExtractedField.status)).all())
    problems = db.execute(select(ValidationIssue.code, func.count(func.distinct(Document.id))).join(
        Document, (Document.id == ValidationIssue.document_id) & (Document.tenant_id == ValidationIssue.tenant_id)).where(
        mine, ValidationIssue.pass_no == Document.validation_pass, ValidationIssue.severity == "blocking")
        .group_by(ValidationIssue.code).order_by(func.count(func.distinct(Document.id)).desc(), ValidationIssue.code).limit(8)).all()
    engines = db.scalar(select(ExtractionRun.engines).where(ExtractionRun.tenant_id == tenant.id).order_by(ExtractionRun.created_at.desc()).limit(1))
    read = sum(n for _, n in kinds)
    return {
        "documents": read, "first_check_failed": db.scalar(first_problem), "types": [{"type": t, "documents": n} for t, n in kinds],
        "pages": {"digital": sources.get("native", 0), "scanned": sources.get("ocr", 0)}, "speed": speed,
        "values": {k: statuses.get(k, 0) for k in ("extracted", "confirmed", "corrected")},
        "problems": [{"code": c, "documents": n} for c, n in problems],
        "settings": {k: tenant.settings[k] for k in SHOWN_SETTINGS if k in tenant.settings},
        "schemas": [{"key": s.key, "label": s.label, "version": s.version} for s in all_schemas().values()],
        "engines": engines, "language_model": None, "evaluation": evaluation(),
    }


@lru_cache
def evaluation() -> dict | None:
    """The accuracy test that ships with this version, or nothing."""
    path = ROOT / "docs" / "evaluation-results.json"
    return json.loads(path.read_text(encoding="utf-8")).get("cohorts") if path.is_file() else None
