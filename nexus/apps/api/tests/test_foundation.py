from sqlalchemy.exc import IntegrityError
import pytest

from nexus.db import engine, execute, rows
from nexus.seed import stable_id
from nexus.security import digest

from conftest import PASSWORD, authorize

API = "/api/v1"


def test_migration_demo_seed_and_readiness(client):
    assert client.get("/health/ready").json() == {"status": "ready"}
    workspaces = client.get(f"{API}/demo/workspaces").json()
    assert [workspace["slug"] for workspace in workspaces] == ["auto", "hospitality"]
    assert all(workspace["is_demo"] for workspace in workspaces)
    with engine().connect() as db:
        assert execute(db, "SELECT count(*) FROM memberships").scalar_one() == 8
        assert execute(db, "SELECT count(*) FROM services").scalar_one() == 4


@pytest.mark.parametrize("role", ["admin", "supervisor", "operator", "viewer"])
def test_roles_enforced(role, client):
    headers = authorize(client, role=role)
    assert client.get(f"{API}/staff/me", headers=headers).json()["role"] == role
    assert client.get(f"{API}/services", headers=headers).status_code == 200
    audit = client.get(f"{API}/audit-events", headers=headers)
    assert audit.status_code == (200 if role == "admin" else 403)


def test_staff_tenant_scope(client):
    assert client.get(f"{API}/services").status_code == 401
    auto = authorize(client)
    hospitality = authorize(client, "hospitality")
    get_services = f"{API}/services"
    auto_rows = client.get(get_services, headers={**auto, "X-Tenant-ID": "hospitality"}).json()
    hospitality_rows = client.get(get_services, headers=hospitality).json()
    assert {row["slug"] for row in auto_rows} == {"oil-service", "inspection"}
    assert {row["slug"] for row in hospitality_rows} == {"property-tour", "dining-enquiry"}
    wrong_tenant = client.post(f"{API}/auth/login", json={
        "workspace": "hospitality", "email": "admin.auto@example.test", "password": PASSWORD,
    })
    assert wrong_tenant.status_code == 401


def test_credential_storage_revocation_and_role_refresh(client):
    headers = authorize(client)
    token = headers["Authorization"].split()[1]
    tenant = stable_id("auto")
    staff = stable_id("admin.auto@example.test")
    try:
        with engine().begin() as db:
            user = rows(db, "SELECT password_hash FROM staff_users WHERE id=:id", id=staff).one()
            assert user.password_hash.startswith("$argon2id$")
            assert token not in user.password_hash
            assert rows(db, "SELECT token_hash FROM staff_sessions WHERE token_hash=:hash",
                        hash=digest(token)).one().token_hash == digest(token)
            execute(db, "UPDATE memberships SET role='viewer' WHERE tenant_id=:tenant AND user_id=:id",
                    tenant=tenant, id=staff)
        assert client.get(f"{API}/audit-events", headers=headers).status_code == 403
        assert client.post(f"{API}/auth/logout", headers=headers).status_code == 204
        assert client.get(f"{API}/staff/me", headers=headers).status_code == 401
    finally:
        with engine().begin() as db:
            execute(db, "UPDATE memberships SET role='admin' WHERE tenant_id=:tenant AND user_id=:id",
                    tenant=tenant, id=staff)


def test_database_rejects_cross_tenant_session():
    with pytest.raises(IntegrityError):
        with engine().begin() as db:
            execute(db, """
                INSERT INTO staff_sessions(token_hash, tenant_id, user_id, expires_at)
                VALUES (:token, :tenant, :user, now())
            """, token=digest("synthetic"), tenant=stable_id("hospitality"),
                user=stable_id("admin.auto@example.test"))


def test_origin_policy_and_login_limit(client):
    headers = authorize(client)
    denied = client.get(f"{API}/services", headers={**headers, "Origin": "https://unapproved.example.test"})
    assert denied.status_code == 403
    assert denied.headers["Cache-Control"] == "no-store"
    form = {"workspace": "auto", "email": "unknown@example.test", "password": PASSWORD}
    for _ in range(11):
        assert client.post(f"{API}/auth/login", json=form).status_code == 401
    assert client.post(f"{API}/auth/login", json=form).status_code == 429


def test_openapi_contract(client):
    specification = client.get("/openapi.json").json()
    assert specification["paths"][f"{API}/services"]["get"]["security"] == [{"HTTPBearer": []}]
    assert f"{API}/auth/login" in specification["paths"]


def test_request_size_limit_and_secret_safe_errors(client):
    response = client.post(f"{API}/auth/login", content=b"x" * (385 * 1024),
                           headers={"Content-Type": "application/json"})
    assert response.status_code == 413
    assert response.json()["request_id"] == response.headers["X-Request-ID"]
    secret = "private-fixture-" * 15
    invalid = client.post(f"{API}/auth/login", json={
        "workspace": "auto", "email": "admin.auto@example.test", "password": secret,
    })
    assert invalid.status_code == 422
    assert secret not in invalid.text
