"""Background processing: claim one job, read the file in the child process, save the result."""

import logging
import time
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings
from app.domain.schemas import all_schemas
from app.domain.states import ensure_transition
from app.models import Document, ExtractedField, ExtractionRun, Page, ProcessingJob, Tenant, TextSpan
from app.pipeline.sandbox import ChildFailed, run_child
from app.services import audit, storage
from app.services.procurement import lock_workspace
from app.services.review import revalidate

log = logging.getLogger("prism.worker")


def claim(db: Session) -> ProcessingJob | None:
    job = db.scalar(select(ProcessingJob).where(ProcessingJob.state == "queued", ProcessingJob.run_after <= func.now())
                    .order_by(ProcessingJob.created_at).limit(1).with_for_update(skip_locked=True))
    if job is None:
        return None
    document = db.get_one(Document, job.document_id, with_for_update=True)
    ensure_transition(document.state, "processing")
    document.state, document.failure_code = "processing", None
    document.version += 1
    job.state, job.attempts, job.lease_token = "running", job.attempts + 1, uuid.uuid4()
    job.lease_expires_at = datetime.now(UTC) + timedelta(seconds=settings().extract_timeout_seconds + 60)
    db.commit()
    return job


def recover_abandoned(db: Session) -> int:
    """Jobs whose worker disappeared go back to the queue, or fail once their attempts are used up."""
    jobs = list(db.scalars(select(ProcessingJob).where(
        ProcessingJob.state == "running", ProcessingJob.lease_expires_at < func.now()).with_for_update(skip_locked=True)))
    for job in jobs:
        _fail(db, job, db.get_one(Document, job.document_id, with_for_update=True), "WORKER_LOST", retryable=True)
    db.commit()
    return len(jobs)


def process_one(make_session: sessionmaker[Session]) -> bool:
    """Returns False when there was nothing to do."""
    with make_session() as db:
        recover_abandoned(db)
        job = claim(db)
        if job is None:
            return False
        document = db.get_one(Document, job.document_id)
        date_order = db.get_one(Tenant, job.tenant_id).settings["date_order"]
        token = job.lease_token
        source = storage.path_for(document.tenant_id, document.storage_key)
        mime, chosen_type = document.mime, document.chosen_type
        db.commit()  # do not hold a transaction open while the file is being read

        started, result, failure = time.perf_counter(), None, None
        try:
            result = run_child("extract", source, mime, settings().extract_timeout_seconds,
                               out_dir=str(source.parent), date_order=date_order, kind=chosen_type)
        except ChildFailed as error:
            failure = error

        lock_workspace(db, job.tenant_id)
        job = db.scalar(select(ProcessingJob).where(ProcessingJob.id == job.id, ProcessingJob.state == "running",
                                                    ProcessingJob.lease_token == token).with_for_update())
        if job is None:
            log.warning("a job finished after its lease was taken over; result discarded")
            return True
        document = db.get_one(Document, job.document_id, with_for_update=True, populate_existing=True)
        if failure:
            _fail(db, job, document, failure.code, failure.retryable)
        else:
            _save(db, job, document, result, int((time.perf_counter() - started) * 1000))
        db.commit()
        log.info("job %s document %s -> %s", job.id, document.id, document.state)
        return True


def _fail(db: Session, job: ProcessingJob, document: Document, code: str, retryable: bool) -> None:
    again = retryable and job.attempts < settings().job_max_attempts
    job.error_code, job.lease_token, job.lease_expires_at = code, None, None
    job.state = "queued" if again else "failed"
    if again:
        job.run_after = datetime.now(UTC) + timedelta(seconds=5 * 2 ** job.attempts)
    else:
        job.finished_at = datetime.now(UTC)
    new_state = "queued" if again else "failed"
    ensure_transition(document.state, new_state)
    document.state, document.failure_code = new_state, code
    document.version += 1
    audit.record(db, document.tenant_id, "processing.failed", document_id=document.id, code=code,
                 attempt=job.attempts, will_retry=again)


def _save(db: Session, job: ProcessingJob, document: Document, result: dict, duration_ms: int) -> None:
    kind = result["document_type"]
    schema = all_schemas().get(kind) if kind else None
    tenant_id = document.tenant_id
    run = ExtractionRun(id=uuid.uuid4(), tenant_id=tenant_id, document_id=document.id, job_id=job.id, schema_key=kind,
                        schema_version=schema.version if schema else None, engines=result["engines"], duration_ms=duration_ms)
    db.add(run)
    db.flush()
    for page in result["pages"]:
        db.add(Page(run_id=run.id, tenant_id=tenant_id, page_index=page["index"], width=page["width"], height=page["height"],
                    rotation=page["rotation"], skew_degrees=page["skew"], text_source=page["source"],
                    mean_engine_score=page["mean_score"],
                    image_key=storage.document_key(tenant_id, document.id, f"page-{page['index']}.jpg")))
    db.flush()
    for page in result["pages"]:
        db.add_all(TextSpan(run_id=run.id, tenant_id=tenant_id, page_index=page["index"], span_index=i, text=s["text"],
                            box=s["box"], engine_score=s["score"]) for i, s in enumerate(page["spans"]))
    for f in result["fields"]:
        db.add(ExtractedField(tenant_id=tenant_id, run_id=run.id, key=f["key"], row_index=f["row"], kind=f["kind"],
                              raw_value=f["raw"], normalized_value=f["value"], current_value=f["value"],
                              page_index=f["page"], box=f["box"],
                              evidence="box" if f["box"] else "page" if f["page"] is not None else "none",
                              method=f["method"], engine_score=f["score"],
                              status="extracted" if f["value"] is not None else "unresolved"))
    document.document_type, document.current_run_id = kind, run.id
    job.state, job.finished_at, job.error_code = "succeeded", datetime.now(UTC), None
    job.lease_token = job.lease_expires_at = None
    audit.record(db, tenant_id, "document.read", document_id=document.id, document_type=kind, engines=result["engines"],
                 schema_version=run.schema_version, duration_ms=duration_ms,
                 pages={"native": sum(p["source"] == "native" for p in result["pages"]),
                        "ocr": sum(p["source"] == "ocr" for p in result["pages"])},
                 unresolved=sum(f["value"] is None for f in result["fields"]))
    db.flush()
    revalidate(db, document)
