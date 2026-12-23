"""Tests drop and recreate tables, so they must never run on the application database."""
from __future__ import annotations

import os
from dataclasses import dataclass

import psycopg
import psycopg.sql
import pytest
from sqlalchemy.engine import make_url

_DEFAULT = "postgresql+psycopg://atlas:atlas@localhost:5433/atlas_test"

os.environ.setdefault("ATLAS_ENV", "test")
os.environ.setdefault("ATLAS_REQUESTS_PER_MINUTE", "0")
_url = make_url(os.environ.setdefault("ATLAS_DATABASE_URL", _DEFAULT))
if "test" not in (_url.database or ""):
    raise RuntimeError(f"Refusing to run tests on database {_url.database!r}: its name must contain 'test'")

try:
    with psycopg.connect(
        host=_url.host, port=_url.port, user=_url.username, password=_url.password, dbname="postgres",
        autocommit=True, connect_timeout=5,
    ) as _conn:
        if not _conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (_url.database,)).fetchone():
            _conn.execute(psycopg.sql.SQL("CREATE DATABASE {}").format(psycopg.sql.Identifier(_url.database)))
except psycopg.OperationalError:
    pass  # pure-domain tests still run without a database; database tests fail with their own error


# Shared fixtures. Use them instead of building users, tokens or schemas by hand:
#   def test_x(db, client, workspace):
#       a = workspace("a")                      # tenant, SKU "SKU-1", location "WH-1", planner user
#       client.get("/api/v1/skus", headers=a.headers)
#       viewer = a.sign_in(Role.viewer)         # headers for another user of the same tenant


@pytest.fixture(scope="session", autouse=True)
def _policies():
    """The API runs under the tenant policies in every test, as it does in production. Needs no database by itself."""
    from sqlalchemy import event

    from app import rls
    from app.db import Base

    event.listen(Base.metadata, "before_drop", lambda _, connection, **__: rls.remove(connection))
    event.listen(Base.metadata, "after_create", lambda _, connection, **__: rls.apply(connection))


@pytest.fixture(scope="session")
def _schema(_policies):
    from app.db import Base, engine

    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)


@pytest.fixture
def db(_schema):
    """A real session on an empty database. Commit what the API must see; call db.expire_all() to re-read."""
    from app.db import Base, engine, session_factory

    Base.metadata.create_all(engine)  # older modules drop the schema when they finish
    with session_factory() as session:
        yield session
        session.rollback()
        for table in reversed(Base.metadata.sorted_tables):
            session.execute(table.delete())
        session.commit()


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


@dataclass
class Workspace:
    db: object
    tenant_id: int
    slug: str
    sku_id: int
    location_id: int
    user_id: int
    headers: dict[str, str]

    def sign_in(self, role) -> dict[str, str]:
        """Add a user with `role` to this tenant and return request headers for them."""
        return _add_user(self.db, self.tenant_id, self.slug, role)[1]


def _add_user(db, tenant_id, slug, role):
    from app.auth import sign_session
    from app.config import settings
    from app.models import Membership, User

    user = User(email=f"{role.value}@{slug}.example.com", password_hash="unused")
    db.add(user)
    db.flush()
    db.add(Membership(tenant_id=tenant_id, user_id=user.id, role=role))
    db.commit()
    return user.id, {"Authorization": f"Bearer {sign_session(user.id, tenant_id, settings.session_secret)}"}


@pytest.fixture
def workspace(db):
    from app.models import Location, Role, Sku, Tenant

    def make(slug: str = "a", role: Role = Role.planner) -> Workspace:
        tenant = Tenant(slug=slug, name=slug, currency="INR")
        db.add(tenant)
        db.flush()
        sku = Sku(tenant_id=tenant.id, code="SKU-1", name="One", category="General", unit="unit")
        location = Location(tenant_id=tenant.id, code="WH-1", name="Main")
        db.add_all([sku, location])
        db.flush()
        user_id, headers = _add_user(db, tenant.id, slug, role)
        return Workspace(db, tenant.id, slug, sku.id, location.id, user_id, headers)

    return make
