import os
import shutil
import tempfile
from pathlib import Path

import pytest

STORAGE = Path(tempfile.mkdtemp(prefix="prism-test-"))
DATABASE = os.environ.get("PRISM_TEST_DATABASE", "prism_test")  # test groups running side by side each get their own
assert DATABASE.startswith("prism_test")
OWNER_URL = os.environ["PRISM_OWNER_DATABASE_URL"].rsplit("/", 1)[0] + f"/{DATABASE}"
os.environ |= {
    "PRISM_ENV": "test", "PRISM_STORAGE_DIR": str(STORAGE), "PRISM_OWNER_DATABASE_URL": OWNER_URL,
    "PRISM_DATABASE_URL": os.environ["PRISM_DATABASE_URL"].rsplit("/", 1)[0] + f"/{DATABASE}",
}
DOCS = Path(__file__).resolve().parents[3] / "fixtures" / "documents"
PASSWORD = "test-only-password"


@pytest.fixture(scope="session", autouse=True)
def _storage():
    yield
    shutil.rmtree(STORAGE, ignore_errors=True)


@pytest.fixture(scope="session")
def owner_engine():
    """A real, empty PostgreSQL database built by the real migrations."""
    import psycopg
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine

    admin = OWNER_URL.replace("+psycopg", "").rsplit("/", 1)[0] + "/postgres"
    with psycopg.connect(admin, autocommit=True) as db:
        db.execute(f"DROP DATABASE IF EXISTS {DATABASE} WITH (FORCE)")
        db.execute(f"CREATE DATABASE {DATABASE}")
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "migrations"))
    command.upgrade(config, "head")
    engine = create_engine(OWNER_URL)
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def people(owner_engine):
    from argon2 import PasswordHasher
    from sqlalchemy.orm import Session

    from app.models import AppUser, Membership, Tenant

    hashed = PasswordHasher(time_cost=1, memory_cost=1024).hash(PASSWORD)
    settings = {"date_order": "DMY", "currency": "INR", "amount_tolerance": "1.00", "line_tolerance": "0.05"}
    with Session(owner_engine) as db:
        matching = {"matching": "required", "price_tolerance": "1.00", "price_tolerance_percent": "1", "units": {"PCS": ["PCS", "1"], "NOS": ["PCS", "1"]}}
        for slug in ("alpha", "beta", "gamma"):  # only gamma compares invoices with orders
            tenant = Tenant(slug=slug, name=slug.title(), settings=settings | (matching if slug == "gamma" else {}))
            db.add(tenant)
            db.flush()
            for role in ("uploader", "reviewer", "approver", "auditor"):
                user = AppUser(email=f"{role}@{slug}.example.test", display_name=f"{slug} {role}", password_hash=hashed)
                db.add(user)
                db.flush()
                db.add(Membership(tenant_id=tenant.id, user_id=user.id, role=role))
        db.commit()


@pytest.fixture
def sign_in(people):
    from fastapi.testclient import TestClient

    from app.main import app

    def _sign_in(role: str, workspace: str = "alpha") -> TestClient:
        client = TestClient(app, headers={"X-PRISM-Request": "1"})
        reply = client.post("/api/v1/auth/sign-in", json={"email": f"{role}@{workspace}.example.test", "password": PASSWORD})
        assert reply.status_code == 200, reply.text
        return client

    return _sign_in


def drain() -> None:
    from app.db import sessions
    from app.services.processing import process_one

    while process_one(sessions()):
        pass


@pytest.fixture
def clean(owner_engine, people):
    """Start with no documents."""
    from sqlalchemy import text

    with owner_engine.begin() as db:
        db.execute(text("TRUNCATE document, processing_job, extraction_run, page, text_span, extracted_field, "
                        "field_correction, validation_issue, audit_event, purchase_order, purchase_order_line, goods_receipt, "
                        "goods_receipt_line, line_choice, match_run, approval, approval_line, accepted_difference, export_batch, export_line"))


def upload(client, name: str, data: bytes | None = None, filename: str | None = None):
    content = data if data is not None else (DOCS / name).read_bytes()
    return client.post("/api/v1/documents", files={"file": (filename or name, content)})


def detail(client, document_id):
    return client.get(f"/api/v1/documents/{document_id}").json()


def field(document, key):
    return next(f for f in document["fields"] if f["key"] == key)


def ready(client, name):
    reply = upload(client, name)
    assert reply.status_code == 201, reply.text
    drain()
    return detail(client, reply.json()["id"])


def correct(client, document, key, value, reason="Checked against the page", **changes):
    body = {"value": value, "reason": reason, "expected_version": document["version"], **changes}
    return client.patch(f"/api/v1/documents/{document['id']}/fields/{field(document, key)['id']}", json=body)
