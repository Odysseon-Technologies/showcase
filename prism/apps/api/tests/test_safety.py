"""Hostile files, broken jobs, sign-in and database permissions, against a real database."""

from datetime import UTC, datetime, timedelta

import psycopg.errors
import pytest
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

from app.config import settings
from app.db import sessions
from app.pipeline import sandbox
from app.pipeline.sandbox import ChildFailed
from app.services import processing
from tests.conftest import DOCS, detail, drain, ready, upload

pytestmark = pytest.mark.usefixtures("clean")


# --- hostile or broken uploads ---------------------------------------------------------------

@pytest.mark.parametrize("name, data, code", [
    ("empty.pdf", b"", "EMPTY_FILE"),
    ("notes.pdf", b"just some text", "UNSUPPORTED_TYPE"),
    ("program.exe", b"MZ\x90\x00", "UNSUPPORTED_TYPE"),
    ("page.html", b"<script>alert(1)</script>", "UNSUPPORTED_TYPE"),
    ("photo.png", b"%PDF-1.7 pretending", "TYPE_MISMATCH"),
    ("broken.pdf", b"%PDF-1.7\nbroken", "CORRUPT_FILE"),
    ("broken.jpg", b"\xff\xd8\xff\xe0broken", "CORRUPT_FILE"),
])
def test_bad_files_are_refused_and_not_kept(sign_in, name, data, code):
    client = sign_in("uploader")
    reply = upload(client, name, data)
    assert reply.status_code == 422 and reply.json()["error"]["code"] == code
    assert client.get("/api/v1/documents").json()["documents"] == []
    assert list((settings().storage_dir / "quarantine").iterdir()) == []


def test_locked_pdf_is_refused(sign_in, tmp_path):
    from reportlab.pdfgen.canvas import Canvas

    path = tmp_path / "locked.pdf"
    canvas = Canvas(str(path), encrypt="a-password")
    canvas.drawString(50, 50, "secret")
    canvas.save()
    assert upload(sign_in("uploader"), "locked.pdf", path.read_bytes()).json()["error"]["code"] == "ENCRYPTED_PDF"


def test_too_large_is_refused(sign_in, monkeypatch):
    monkeypatch.setattr(settings(), "max_upload_bytes", 1000)
    client = sign_in("uploader")
    assert upload(client, "01-correct-total.pdf").json()["error"]["code"] == "FILE_TOO_LARGE"
    assert upload(client, "x.pdf", b"%PDF-" + b"0" * 200_000).status_code == 413


def test_dangerous_filename_is_only_a_label(sign_in):
    client = sign_in("uploader")
    reply = upload(client, "01-correct-total.pdf", filename="../../../evil\x07<b>.pdf")
    assert reply.status_code == 201 and "/" not in reply.json()["filename"] and "\x07" not in reply.json()["filename"]
    assert not list(settings().storage_dir.parent.glob("evil*"))


# --- background jobs -------------------------------------------------------------------------

def test_timeout_is_real_and_kills_the_child():
    with pytest.raises(ChildFailed, match="PROCESSING_TIMEOUT"):
        sandbox.run_child("extract", settings().storage_dir, "application/pdf", 0.01, out_dir=".", date_order="DMY")


def test_memory_limit_is_real(monkeypatch):
    monkeypatch.setattr(settings(), "child_memory_mb", 5)
    with pytest.raises(ChildFailed, match="PROCESSING_MEMORY_LIMIT"):
        sandbox.run_child("extract", DOCS / "03-scanned.pdf", "application/pdf", 60, out_dir=".", date_order="DMY")


def test_child_gets_no_secrets(monkeypatch):
    seen = {}
    monkeypatch.setattr(sandbox.subprocess, "Popen", lambda *a, **k: seen.update(k) or (_ for _ in ()).throw(OSError()))
    with pytest.raises(OSError):
        sandbox.run_child("inspect", settings().storage_dir, "application/pdf", 1)
    assert not [k for k in seen["env"] if "PRISM" in k or "DATABASE" in k]


def test_failed_job_retries_then_stops_and_can_be_restarted(sign_in, owner_engine, monkeypatch):
    client = sign_in("uploader")
    document_id = upload(client, "01-correct-total.pdf").json()["id"]
    real = processing.run_child
    monkeypatch.setattr(processing, "run_child", lambda *a, **k: (_ for _ in ()).throw(ChildFailed("PROCESSING_CRASHED", True)))
    for attempt in (1, 2, 3):
        with owner_engine.begin() as db:
            db.execute(text("UPDATE processing_job SET run_after = now()"))
        assert processing.process_one(sessions())
        assert detail(client, document_id)["state"] == ("failed" if attempt == 3 else "queued")
    assert detail(client, document_id)["failure_code"] == "PROCESSING_CRASHED"

    monkeypatch.setattr(processing, "run_child", real)
    assert client.post(f"/api/v1/documents/{document_id}/process").status_code == 202
    drain()
    assert detail(client, document_id)["state"] == "ready_for_review"
    assert client.post(f"/api/v1/documents/{document_id}/process").status_code == 409


def test_lost_worker_job_is_recovered_and_late_result_ignored(sign_in, owner_engine, monkeypatch):
    client = sign_in("uploader")
    document_id = upload(client, "01-correct-total.pdf").json()["id"]
    real = processing.run_child

    def slow(*args, **kwargs):
        with owner_engine.begin() as db:
            db.execute(text("UPDATE processing_job SET lease_expires_at = :t"), {"t": datetime.now(UTC) - timedelta(minutes=1)})
        with sessions()() as db:
            assert processing.recover_abandoned(db) == 1
        return real(*args, **kwargs)

    monkeypatch.setattr(processing, "run_child", slow)
    assert processing.process_one(sessions())
    assert detail(client, document_id)["state"] == "queued" and detail(client, document_id)["run"] is None


def test_two_workers_never_take_the_same_job(sign_in):
    client = sign_in("uploader")
    upload(client, "01-correct-total.pdf")
    upload(client, "02-wrong-total.pdf")
    with sessions()() as one, sessions()() as two, sessions()() as three:
        first, second = processing.claim(one), processing.claim(two)
        assert first.id != second.id and processing.claim(three) is None


# --- sign-in and request safety --------------------------------------------------------------

def test_sign_in_is_required_and_failures_are_limited(sign_in):
    client = sign_in("auditor")
    client.post("/api/v1/auth/sign-out")
    assert client.get("/api/v1/documents").status_code == 401
    attempt = {"email": "nobody@alpha.example.test", "password": "wrong"}
    statuses = [client.post("/api/v1/auth/sign-in", json=attempt).status_code for _ in range(settings().login_attempts + 1)]
    assert set(statuses[:-1]) == {401} and statuses[-1] == 429


def test_requests_from_other_sites_are_refused(sign_in):
    client = sign_in("uploader")
    del client.headers["X-PRISM-Request"]
    assert upload(client, "01-correct-total.pdf").json()["error"]["code"] == "MISSING_REQUEST_HEADER"


def test_pages_are_served_as_private_pictures(sign_in):
    client = sign_in("reviewer")
    document = ready(client, "01-correct-total.pdf")
    reply = client.get(f"/api/v1/documents/{document['id']}/pages/0/image")
    assert reply.headers["content-type"] == "image/jpeg" and "no-store" in reply.headers["cache-control"]
    assert reply.content[:3] == b"\xff\xd8\xff"
    assert client.get(f"/api/v1/documents/{document['id']}/pages/9/image").status_code == 404


def test_queue_pages_through_everything_once(sign_in):
    client = sign_in("uploader")
    ids = {upload(client, "01-correct-total.pdf").json()["id"] for _ in range(3)}
    seen, cursor = [], None
    while True:
        reply = client.get("/api/v1/documents", params={"limit": 2, **({"cursor": cursor} if cursor else {})}).json()
        seen += [d["id"] for d in reply["documents"]]
        cursor = reply["next_cursor"]
        if not cursor:
            break
    assert len(seen) == 3 and set(seen) == ids
    assert client.get("/api/v1/documents", params={"cursor": "rubbish"}).status_code == 422


@pytest.mark.parametrize("statement", [
    "UPDATE audit_event SET action = 'x'", "DELETE FROM audit_event", "UPDATE field_correction SET reason = 'x'",
    "UPDATE extracted_field SET raw_value = 'x'", "UPDATE document SET sha256 = 'x'", "DELETE FROM document",
    "UPDATE membership SET role = 'tenant_admin'",
])
def test_the_application_cannot_rewrite_history(statement):
    with sessions()() as db, pytest.raises(ProgrammingError) as caught:
        db.execute(text(statement))
    assert isinstance(caught.value.orig, psycopg.errors.InsufficientPrivilege)
