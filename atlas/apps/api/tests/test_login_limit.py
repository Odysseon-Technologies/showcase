from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException

from app.api import auth_routes
from app.models import User
from app.security import hash_password

LOGIN = "/api/v1/auth/login"
PASSWORD = "correct-horse-battery"


@pytest.fixture(autouse=True)
def _clean():
    auth_routes._failures.clear()
    yield
    auth_routes._failures.clear()


def test_repeated_failures_lock_one_account_only(db, client, workspace, monkeypatch):
    for slug in "ab":
        db.get(User, workspace(slug).user_id).password_hash = hash_password(PASSWORD)
    db.commit()

    def sign_in(slug, password):
        body = {"tenant_slug": slug, "email": f"planner@{slug}.example.com", "password": password}
        return client.post(LOGIN, json=body).status_code

    assert [sign_in("a", "wrong-password") for _ in range(auth_routes.MAX_FAILURES)] == [401] * auth_routes.MAX_FAILURES
    assert sign_in("a", PASSWORD) == 429
    assert sign_in("b", PASSWORD) == 200
    monkeypatch.setattr(auth_routes, "FAILURE_WINDOW", -1)
    assert sign_in("a", PASSWORD) == 200


def test_a_successful_sign_in_resets_the_count(db, client, workspace):
    a = workspace("a")
    db.get(User, a.user_id).password_hash = hash_password(PASSWORD)
    db.commit()
    body = {"tenant_slug": "a", "email": "planner@a.example.com"}
    for _ in range(3):
        for _ in range(auth_routes.MAX_FAILURES - 1):
            client.post(LOGIN, json={**body, "password": "wrong-password"})
        assert client.post(LOGIN, json={**body, "password": PASSWORD}).status_code == 200


def test_tracking_is_bounded(monkeypatch):
    monkeypatch.setattr(auth_routes, "_MAX_TRACKED", 3)
    for i in range(10):
        auth_routes._start_attempt(("a", str(i)))
    assert len(auth_routes._failures) == 3


def test_a_flood_of_names_does_not_lift_a_block(monkeypatch):
    monkeypatch.setattr(auth_routes, "_MAX_TRACKED", 3)
    for _ in range(auth_routes.MAX_FAILURES):
        auth_routes._start_attempt(("account", "victim"))
    for i in range(10):
        auth_routes._start_attempt(("account", str(i)))
    with pytest.raises(HTTPException) as refused:
        auth_routes._start_attempt(("account", "victim"))
    assert refused.value.status_code == 429


def test_parallel_guesses_cannot_pass_the_limit_together(client, workspace, monkeypatch):
    """Every request waits inside the password check until all others arrived, which is the worst case."""
    workspace("a")
    checked = []

    def slow(*_):
        checked.append(1)
        time.sleep(0.3)
        return False

    monkeypatch.setattr(auth_routes, "_password_ok", slow)
    body = {"tenant_slug": "a", "email": "planner@a.example.com", "password": "guess"}
    with ThreadPoolExecutor(20) as pool:
        codes = list(pool.map(lambda _: client.post(LOGIN, json=body).status_code, range(20)))
    assert len(checked) == auth_routes.MAX_FAILURES
    assert sorted(codes) == [401] * auth_routes.MAX_FAILURES + [429] * (20 - auth_routes.MAX_FAILURES)
