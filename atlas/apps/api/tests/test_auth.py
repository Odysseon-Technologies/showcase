from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.auth import InvalidSession, sign_session, verify_session
from app.config import DEV_SECRET, Settings
from app.db import Base, engine, session_factory
from app.main import app
from app.models import Membership, Role, Tenant, User
from app.security import hash_password

LOGIN = {"email": "user@example.com", "password": "correct-horse-battery", "tenant_slug": "test-tenant"}


@pytest.fixture
def db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    session = session_factory()
    yield session
    session.close()
    Base.metadata.drop_all(engine)


@pytest.fixture
def membership(db):
    tenant = Tenant(slug="test-tenant", name="Test Tenant", currency="USD", timezone="UTC")
    user = User(email="user@example.com", password_hash=hash_password("correct-horse-battery"))
    db.add_all([tenant, user])
    db.flush()
    m = Membership(tenant_id=tenant.id, user_id=user.id, role=Role.planner)
    db.add(m)
    db.commit()
    return m


@pytest.fixture
def client(membership):
    return TestClient(app)


def login(client) -> dict[str, str]:
    r = client.post("/api/v1/auth/login", json=LOGIN)
    assert r.status_code == 200
    assert "token" not in r.json()  # scripts in the page must not see it
    token = client.cookies["atlas_session"]
    client.cookies.clear()  # use the header alone, so the cookie cannot mask a header bug
    return {"Authorization": f"Bearer {token}"}


# ----------------------------------------------------------------------
# Unit tests for sign/verify utilities
# ----------------------------------------------------------------------
def test_sign_verify_roundtrip():
    token = sign_session(user_id=42, tenant_id=1, secret="super-secret")
    payload = verify_session(token, "super-secret")
    assert payload == {"user_id": 42, "tenant_id": 1, "iat": payload["iat"], "exp": payload["exp"], "ver": 0}


def test_tampered_payload_rejected():
    token = sign_session(user_id=42, tenant_id=1, secret="secret")
    parts = token.split(".")
    # Corrupt the payload (base64 part)
    corrupted_payload = ("A" if parts[1][0] != "A" else "B") + parts[1][1:]
    token_tampered = f"v1.{corrupted_payload}.{parts[2]}"
    with pytest.raises(InvalidSession):
        verify_session(token_tampered, "secret")


def test_tampered_signature_rejected():
    token = sign_session(user_id=42, tenant_id=1, secret="secret")
    parts = token.split(".")
    # Corrupt the signature (base64 part)
    corrupted_sig = parts[2][:-1] + ("B" if parts[2][-1] != "B" else "C")
    token_tampered = f"v1.{parts[1]}.{corrupted_sig}"
    with pytest.raises(InvalidSession):
        verify_session(token_tampered, "secret")


def test_expired_token_rejected():
    token = sign_session(user_id=42, tenant_id=1, secret="secret", ttl_seconds=-1)
    with pytest.raises(InvalidSession):
        verify_session(token, "secret")


def test_malformed_token_rejected():
    malformed = [
        "v1.",                     # missing payload and signature
        "v1.abc",                  # missing signature
        "v1.abc.def.ghi",          # too many parts
        "invalid.token.here",      # wrong prefix
        "v1..",                    # empty payload
        "v1.\u00e9.\u00e9",          # non-ASCII must be rejected, not crash
        "",
    ]
    for bad in malformed:
        with pytest.raises(InvalidSession):
            verify_session(bad, "secret")


# ----------------------------------------------------------------------
# Configuration
# ----------------------------------------------------------------------
@pytest.mark.parametrize("secret", [None, DEV_SECRET, "short"])
def test_production_refuses_weak_secret(monkeypatch, secret):
    monkeypatch.setenv("ATLAS_ENV", "production")
    if secret is None:
        monkeypatch.delenv("ATLAS_SESSION_SECRET", raising=False)
    else:
        monkeypatch.setenv("ATLAS_SESSION_SECRET", secret)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_production_accepts_strong_secret(monkeypatch):
    monkeypatch.setenv("ATLAS_ENV", "production")
    monkeypatch.setenv("ATLAS_SESSION_SECRET", "x" * 40)
    monkeypatch.setenv("ATLAS_DATABASE_URL", "postgresql+psycopg://atlas_app:a-long-password@db/atlas")
    with pytest.raises(ValidationError, match="ATLAS_DATA_KEY"):
        Settings(_env_file=None)
    monkeypatch.setenv("ATLAS_DATA_KEY", "y" * 40)
    assert Settings(_env_file=None).env == "production"


# ----------------------------------------------------------------------
# Integration tests with the real database
# ----------------------------------------------------------------------
def test_login_returns_tenant_role_and_httponly_cookie(client):
    r = client.post("/api/v1/auth/login", json=LOGIN)
    assert r.status_code == 200
    assert r.json()["tenant"] == "test-tenant"
    assert r.json()["role"] == "planner"
    assert "httponly" in r.headers["set-cookie"].lower()


@pytest.mark.parametrize("change", [{"password": "wrong"}, {"email": "nobody@example.com"}, {"tenant_slug": "other"}])
def test_bad_credentials_all_look_the_same(client, change):
    r = client.post("/api/v1/auth/login", json={**LOGIN, **change})
    assert r.status_code == 401
    assert r.json()["detail"] == "Invalid credentials"


def test_me_role_comes_from_database_not_token(client, db, membership):
    headers = login(client)
    assert client.get("/api/v1/auth/me", headers=headers).json()["role"] == "planner"
    membership.role = Role.viewer
    db.commit()
    assert client.get("/api/v1/auth/me", headers=headers).json()["role"] == "viewer"


def test_client_cannot_choose_its_role(client):
    headers = login(client) | {"X-Role": "admin", "X-Tenant-Id": "999"}
    assert client.get("/api/v1/auth/me", headers=headers).json()["role"] == "planner"


def test_deleted_membership_gives_403(client, db, membership):
    headers = login(client)
    db.delete(membership)
    db.commit()
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 403


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer v1.bad.token"}, {"Authorization": "Basic abc"}])
def test_missing_or_invalid_token_gives_401(client, headers):
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401


def test_logout_clears_the_session_cookie(client):
    assert client.post("/api/v1/auth/login", json=LOGIN).status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 200
    assert client.post("/api/v1/auth/logout").status_code == 204
    assert client.get("/api/v1/auth/me").status_code == 401
