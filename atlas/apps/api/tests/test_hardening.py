from __future__ import annotations

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine, select, text

from app import security
from app.api import auth_routes
from app.config import Settings
from app.models import AuditEvent, User
from app.security import hash_password

PASSWORD = "correct-horse-battery"
NEW = "a-much-better-phrase"


@pytest.fixture(autouse=True)
def _clean():
    auth_routes._failures.clear()
    yield
    auth_routes._failures.clear()


@pytest.fixture
def user(db, workspace):
    a = workspace("a")
    db.get(User, a.user_id).password_hash = hash_password(PASSWORD)
    db.commit()
    return a


def sign_in(client, password=PASSWORD, **change):
    return client.post("/api/v1/auth/login", json={"tenant_slug": "a", "email": "planner@a.example.com", "password": password, **change})


def me(client, token):
    client.cookies.clear()
    return client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code


def test_signing_out_ends_copied_sessions(db, client, user):
    assert sign_in(client).status_code == 200
    stolen = client.cookies["atlas_session"]
    assert client.post("/api/v1/auth/logout").status_code == 204
    assert me(client, stolen) == 401
    assert client.post("/api/v1/auth/logout").status_code == 204  # nothing to end


def test_changing_the_password(db, client, user):
    sign_in(client)
    old = client.cookies["atlas_session"]
    change = lambda current, new: client.post("/api/v1/auth/password", json={"current_password": current, "new_password": new}).status_code  # noqa: E731
    assert [change("wrong", NEW), change(PASSWORD, "short"), change(PASSWORD, PASSWORD), change(PASSWORD, "planner-planner")] == [422] * 4
    assert change(PASSWORD, NEW) == 204
    fresh = client.cookies["atlas_session"]
    assert (me(client, old), me(client, fresh)) == (401, 200)
    assert (sign_in(client).status_code, sign_in(client, NEW).status_code) == (401, 200)
    actions = db.scalars(select(AuditEvent.action).order_by(AuditEvent.id)).all()
    assert actions == ["auth.signed_in", "auth.password_changed", "auth.signed_in"]


def test_guessing_the_current_password_is_limited(client, user):
    sign_in(client)
    codes = [client.post("/api/v1/auth/password", json={"current_password": "x", "new_password": NEW}).status_code for _ in range(11)]
    assert codes == [422] * 10 + [429]


def test_one_address_cannot_try_many_accounts(client, user, monkeypatch):
    monkeypatch.setattr(auth_routes, "MAX_ADDRESS_FAILURES", 3)
    assert [sign_in(client, email=f"u{i}@a.example.com").status_code for i in range(4)] == [401, 401, 401, 429]
    assert sign_in(client).status_code == 429


@pytest.mark.parametrize(("headers", "status"), [
    ({"Sec-Fetch-Site": "cross-site"}, 403), ({"Sec-Fetch-Site": "same-site"}, 403), ({"Origin": "https://evil.example"}, 403), ({"Origin": "null"}, 403),
    ({"Sec-Fetch-Site": "same-origin", "Origin": "http://localhost:5173"}, 204), ({"Origin": "http://testserver"}, 204), ({}, 204),
])
def test_requests_from_other_websites_are_refused(client, headers, status):
    assert client.post("/api/v1/auth/logout", headers=headers).status_code == status


def test_oversized_and_unmeasured_bodies_are_refused(client):
    assert client.post("/api/v1/auth/login", content=b"x" * 70_000).status_code == 413
    assert client.post("/api/v1/auth/login", content=iter([b"x"])).status_code == 411


def test_production_refuses_the_development_database_password(monkeypatch):
    monkeypatch.setenv("ATLAS_ENV", "prod")
    monkeypatch.setenv("ATLAS_SESSION_SECRET", "x" * 40)
    for url in ("postgresql+psycopg://atlas:atlas@db/atlas", "postgresql+psycopg://atlas@db/atlas"):
        monkeypatch.setenv("ATLAS_DATABASE_URL", url)
        with pytest.raises(ValidationError):
            Settings(_env_file=None)


def test_an_older_password_hash_is_replaced_at_sign_in(db, client, user, monkeypatch):
    monkeypatch.setattr(security, "_SCRYPT_N", 2**15)
    old = hash_password(PASSWORD)
    monkeypatch.undo()
    row = db.get(User, user.user_id)
    row.password_hash = old
    db.commit()
    assert sign_in(client, "wrong-password").status_code == 401
    db.refresh(row)
    assert row.password_hash == old
    assert sign_in(client).status_code == 200
    db.refresh(row)
    assert row.password_hash.startswith("scrypt$131072$")
    assert client.get("/api/v1/auth/me").status_code == 200  # the session of that sign-in is valid
    assert sign_in(client).status_code == 200


def test_replacing_an_old_hash_never_undoes_a_password_change(db, client, user, monkeypatch):
    """The password changes in another session right after this sign-in checked the old one."""
    monkeypatch.setattr(security, "_SCRYPT_N", 2**15)
    old, newer = hash_password(PASSWORD), hash_password("another-long-password")
    monkeypatch.undo()
    row = db.get(User, user.user_id)
    row.password_hash = old
    db.commit()

    def slow(password, stored):
        right = security.verify_password(password, stored)
        if stored == old:
            row.password_hash = newer
            db.commit()
        return right

    monkeypatch.setattr("app.api.auth_routes._password_ok", slow)
    assert sign_in(client).status_code == 401
    db.refresh(row)
    assert row.password_hash == newer


def test_readiness_asks_the_database(client, monkeypatch):
    assert client.get("/api/v1/ready").status_code == 200
    monkeypatch.setattr("app.main.app_engine", create_engine("postgresql+psycopg://x:x@127.0.0.1:1/x"))
    assert client.get("/api/v1/ready").status_code == 503


def test_a_runaway_statement_is_stopped_and_explained(client, workspace, monkeypatch):
    from app import db as database
    from app.services import stock_health_service

    a = workspace("a")
    monkeypatch.setattr(database, "STATEMENT_TIMEOUT", "50ms")
    monkeypatch.setattr(stock_health_service, "newest_count", lambda db, *_: db.execute(text("SELECT pg_sleep(5)")))
    answer = client.get("/api/v1/operations/stock-health", headers=a.headers)
    assert answer.status_code == 503 and "too long" in answer.json()["detail"]
    monkeypatch.undo()
    assert client.get("/api/v1/operations/stock-health", headers=a.headers).status_code == 200  # the limit stays inside its transaction


def test_an_unexpected_error_gives_a_number_that_is_in_the_log(client, monkeypatch, caplog):
    def broken():
        raise RuntimeError("secret detail")

    monkeypatch.setattr("app.main.app_engine.connect", broken)
    answer = client.get("/api/v1/ready")
    number = answer.headers["X-Request-ID"]
    assert answer.status_code == 500 and number in answer.json()["detail"] and "secret" not in answer.text
    assert number in caplog.text and "secret detail" in caplog.text
    assert answer.headers["X-Content-Type-Options"] == "nosniff"


def test_dates_outside_the_calendar_are_refused(client, workspace):
    headers = workspace("a").headers
    for day in ("0001-01-01", "9999-12-31"):
        assert client.get("/api/v1/inventory", headers=headers, params={"as_of": day}).status_code == 422


def test_the_same_calendar_event_twice_is_explained(client, workspace):
    from app.models import Role

    headers = workspace("a", role=Role.admin).headers
    event = {"date": "2026-12-25", "kind": "holiday", "name": "Christmas", "known_at": "2026-01-01"}
    answers = [client.post("/api/v1/settings/calendar-events", headers=headers, json=event) for _ in range(2)]
    assert [a.status_code for a in answers] == [201, 409] and "already" in answers[1].json()["detail"]


def test_production_refuses_the_owner_of_the_tables(monkeypatch):
    """On a managed server the owner is often no superuser, but tenant policies do not apply to it either."""
    from sqlalchemy import create_engine, text

    from app import db as database

    with database.engine.begin() as connection:
        connection.execute(text("DROP ROLE IF EXISTS atlas_test_member"))
        connection.execute(text("CREATE ROLE atlas_test_member LOGIN PASSWORD 'test-only' IN ROLE atlas_app"))
    url = database.engine.url.set(username="atlas_test_member", password="test-only")
    monkeypatch.setattr(type(database.settings), "relaxed", property(lambda _: False))
    member = create_engine(url)
    try:
        monkeypatch.setattr(database, "app_engine", member)
        database.refuse_superuser()  # a plain member is fine
        with database.engine.begin() as connection:
            connection.execute(text(f"GRANT {connection.scalar(text('SELECT current_user'))} TO atlas_test_member"))
        with pytest.raises(RuntimeError, match="owner of the tables"):
            database.refuse_superuser()
    finally:
        member.dispose()
        with database.engine.begin() as connection:
            connection.execute(text("DROP ROLE atlas_test_member"))
