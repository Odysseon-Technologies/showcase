import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from dotenv import load_dotenv
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url

from nexus.config import ROOT
from nexus.db import engine, execute
from nexus.main import app
from nexus.seed import seed

load_dotenv(ROOT / ".env")
PASSWORD = "synthetic-test-password"
API = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session", autouse=True)
def test_database():
    url = os.environ.get("TEST_DATABASE_URL", "")
    target = make_url(url) if url else None
    if target is None or target.database != "nexus_test" or target.host not in {"127.0.0.1", "::1", "localhost"}:
        pytest.fail("TEST_DATABASE_URL must point to a dedicated nexus_test database")
    with pytest.MonkeyPatch.context() as config:
        config.setenv("DATABASE_URL", url)
        config.setenv("MIGRATION_DATABASE_URL", url)
        config.setenv("NEXUS_DEMO", "1")
        config.setenv("DEMO_STAFF_PASSWORD", PASSWORD)
        engine.cache_clear()
        alembic = Config(str(API / "alembic.ini"))
        command.downgrade(alembic, "base")
        command.upgrade(alembic, "head")
        seed()
        seed()
        yield
        engine().dispose()
        engine.cache_clear()


@pytest.fixture
def client():
    with engine().begin() as db:
        execute(db, "DELETE FROM request_buckets")
    with TestClient(app) as http:
        yield http


def authorize(client, workspace="auto", role="admin"):
    response = client.post("/api/v1/auth/login", json={
        "workspace": workspace, "email": f"{role}.{workspace}@example.test", "password": PASSWORD,
    })
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["access_token"]}
