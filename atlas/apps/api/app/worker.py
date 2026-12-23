"""One background worker thread with a bounded queue.

Job rows in the database are the record of progress; the queue only says what to run next. This suits one API
process. Running several would need a claim step (SELECT ... FOR UPDATE SKIP LOCKED) in place of the queue.
"""

from __future__ import annotations

import logging
import queue
import threading
import uuid
from collections.abc import Callable
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.db import app_session_factory, set_tenant
from app.models import Job, JobStatus

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
MAX_QUEUED = 16


def _open() -> Session:
    """A session that may look up any job, but no other data until its tenant is set."""
    return app_session_factory(info={"worker": True})


class JobCancelled(Exception):
    """Raised by JobContext.progress once cancellation was requested."""


class JobRefused(Exception):
    """The job cannot succeed with this data. Not retried; the message is shown to the user."""


class JobContext:
    def __init__(self, db: Session, job_id: uuid.UUID) -> None:
        self.db = db
        self.job_id = job_id

    def progress(self, share: float) -> None:
        """Commit the work so far with its progress, and stop here if the user cancelled."""
        self.db.execute(update(Job).where(Job.id == self.job_id).values(progress=min(max(share, 0.0), 1.0)))
        self.db.commit()
        if self.db.scalar(select(Job.cancel_requested).where(Job.id == self.job_id)):
            raise JobCancelled


Handler = Callable[[Session, JobContext], None]


class Worker:
    def __init__(self, handlers: dict[str, Handler]) -> None:
        self.handlers = handlers
        self._queue: queue.Queue[uuid.UUID | None] = queue.Queue(maxsize=MAX_QUEUED)
        self._thread: threading.Thread | None = None
        self._stopping = threading.Event()

    def start(self) -> None:
        self._stopping.clear()
        with _open() as db:
            db.execute(update(Job).where(Job.status == JobStatus.running).values(status=JobStatus.failed, error="interrupted"))
            db.commit()
            waiting = db.scalars(select(Job.id).where(Job.status == JobStatus.queued).order_by(Job.created_at)).all()
        for job_id in waiting:
            if not self.submit(job_id):
                self._finish(job_id, JobStatus.failed, "The queue was full after a restart. Start the run again.")
        self._thread = threading.Thread(target=self._loop, name="atlas-worker", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 10.0) -> None:
        """Stop after the current job. Jobs still queued stay queued in the database for the next start."""
        self._stopping.set()
        try:
            self._queue.put_nowait(None)
        except queue.Full:
            pass  # the loop sees the stop flag after its current job
        if self._thread:
            self._thread.join(timeout)
            self._thread = None
        self._queue = queue.Queue(maxsize=MAX_QUEUED)

    def submit(self, job_id: uuid.UUID) -> bool:
        """Queue a committed job. False when the queue is full."""
        try:
            self._queue.put_nowait(job_id)
            return True
        except queue.Full:
            return False

    def _loop(self) -> None:
        jobs = self._queue
        while not self._stopping.is_set():
            job_id = jobs.get()
            if job_id is None:
                return
            try:
                self.run(job_id)
            except Exception:  # one broken job must not stop the worker
                log.exception("job %s could not be recorded", job_id)

    def run(self, job_id: uuid.UUID) -> None:
        """Run one job to a final state."""
        for attempt in range(1, MAX_ATTEMPTS + 1):
            with _open() as db:
                job = db.get(Job, job_id)
                if job is None or job.status not in (JobStatus.queued, JobStatus.running):
                    return
                if job.cancel_requested:
                    break
                job.status, job.attempts, job.progress, job.error = JobStatus.running, attempt, 0.0, None
                kind = job.kind
                set_tenant(db, job.tenant_id)
                db.commit()
                try:
                    self.handlers[kind](db, JobContext(db, job_id))
                    db.commit()
                except JobCancelled:
                    break
                except JobRefused as refusal:
                    db.rollback()
                    self._finish(job_id, JobStatus.failed, str(refusal))
                    return
                except Exception as error:
                    db.rollback()
                    log.exception("job %s failed on attempt %s", job_id, attempt)
                    if attempt == MAX_ATTEMPTS:
                        # Details stay in the server log; they may name internals.
                        self._finish(job_id, JobStatus.failed, f"Internal error ({type(error).__name__})")
                        return
                else:
                    self._finish(job_id, JobStatus.succeeded, None)
                    return
        self._finish(job_id, JobStatus.cancelled, None)

    def _finish(self, job_id: uuid.UUID, status: JobStatus, error: str | None) -> None:
        values: dict[str, Any] = {"status": status, "error": error}
        if status is JobStatus.succeeded:
            values["progress"] = 1.0
        with _open() as db:
            db.execute(update(Job).where(Job.id == job_id).values(**values))
            db.commit()
