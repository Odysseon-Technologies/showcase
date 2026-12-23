"""Members, one-time password links and two-step sign-in, mostly from the side of somebody who should not get in."""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import second_factor as two_step
from app.api import auth_routes
from app.main import app
from app.models import AuditEvent, Membership, Role, User
from app.security import hash_password

API = "/api/v1"
PASSWORD = "correct-horse-battery"
HASHED = hash_password(PASSWORD)


@pytest.fixture(autouse=True)
def _no_limits():
    auth_routes._failures.clear()
    yield
    auth_routes._failures.clear()


@pytest.fixture
def clock(monkeypatch):
    """A clock for codes that moves only when a test says so."""
    now = [int(time.time())]
    monkeypatch.setattr(two_step.time, "time", lambda: now[0])
    return now


@pytest.fixture
def team(db, workspace):
    """Workspace "a" with an admin and a planner who both have PASSWORD."""
    space = workspace("a")
    space.admin = space.sign_in(Role.admin)
    for user in db.scalars(select(User)):
        user.password_hash = HASHED
    db.commit()
    space.admin_id = db.scalars(select(User.id).where(User.email.startswith("admin"))).one()
    return space


def token_of(answer) -> str:
    return parse_qs(answer.json()["link_path"].split("#")[1])["token"][0]


def use(token, password="another-long-password", slug="a"):
    return TestClient(app).post(f"{API}/auth/link", json={"tenant_slug": slug, "token": token, "new_password": password})


def sign_in(email="planner@a.example.com", password=PASSWORD, code=None, slug="a", client=None):
    return (client or TestClient(app)).post(
        f"{API}/auth/login", json={"email": email, "password": password, "tenant_slug": slug, "code": code})


def code(secret, clock, steps=0):
    return two_step.code_at(secret, clock[0] // two_step.STEP + steps)


def turn_on(email, clock):
    """Sign in, set two-step sign-in up and return the signed-in client, the secret and the recovery codes."""
    client = TestClient(app)
    assert sign_in(email, client=client).json()["status"] == "signed_in"
    secret = client.post(f"{API}/auth/second-factor/start", json={"password": PASSWORD}).json()["secret"]
    done = client.post(f"{API}/auth/second-factor/confirm", json={"code": code(secret, clock)})
    assert done.status_code == 200
    clock[0] += two_step.STEP
    return client, secret, done.json()["recovery_codes"]


# Codes

def test_codes_match_the_published_examples_of_rfc_6238():
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # the ASCII text 12345678901234567890
    assert [two_step.code_at(secret, t // 30) for t in (59, 1111111109, 20000000000)] == ["287082", "081804", "353130"]


def test_a_code_works_for_one_step_either_side_and_never_twice(clock):
    secret = two_step.new_secret()
    now = clock[0] // 30
    assert [two_step.matching_step(secret, code(secret, clock, d), 0) for d in (-2, -1, 0, 1, 2)] == [None, now - 1, now, now + 1, None]
    assert two_step.matching_step(secret, code(secret, clock), now) is None


def test_non_ascii_digits_are_a_wrong_code_and_not_an_error(team, clock):
    turn_on("planner@a.example.com", clock)
    assert sign_in(code="١٢٣٤٥٦").status_code == 401


# Members

def test_an_added_person_gets_in_only_through_the_link(db, client, team):
    made = client.post(f"{API}/members", headers=team.admin, json={"email": "New@A.example.com", "role": "viewer"})
    assert made.status_code == 201
    token = token_of(made)
    stored = db.scalars(select(User).where(User.email == "new@a.example.com")).one()
    assert (stored.password_hash, token in str(vars(stored))) == ("", False)
    assert sign_in("new@a.example.com", "").status_code == 401
    assert use(token, "short").status_code == 422
    assert use(token).status_code == 204
    assert use(token, "yet-another-password").status_code == 422  # once only
    assert sign_in("new@a.example.com", "another-long-password").json() == {"status": "signed_in", "tenant": "a", "role": "viewer"}
    db.expire_all()
    actions = db.scalars(select(AuditEvent.action).where(AuditEvent.entity_id == str(stored.id)).order_by(AuditEvent.id)).all()
    assert actions == ["member.added", "auth.password_set_by_link", "auth.signed_in"]


@pytest.mark.parametrize("role", [Role.planner, Role.approver, Role.analyst, Role.viewer])
def test_only_admins_manage_members(db, client, workspace, role):
    space = workspace("a", Role.admin)
    headers = space.sign_in(role)
    target = f"{API}/members/{space.user_id}"
    answers = [client.get(f"{API}/members", headers=headers),
               client.post(f"{API}/members", headers=headers, json={"email": "x@a.example.com", "role": "admin"}),
               client.patch(target, headers=headers, json={"role": "viewer"}),
               client.post(f"{target}/link", headers=headers), client.post(f"{target}/second-factor/reset", headers=headers),
               client.put(f"{API}/members/second-factor-rule", headers=headers, json={"required": True})]
    assert [a.status_code for a in answers] == [403] * 6


def test_another_workspace_is_out_of_reach(db, client, team, workspace):
    b = workspace("b", Role.admin)
    target = f"{API}/members/{b.user_id}"
    assert client.patch(target, headers=team.admin, json={"active": False}).status_code == 404
    assert client.post(f"{target}/link", headers=team.admin).status_code == 404
    assert client.post(f"{target}/second-factor/reset", headers=team.admin).status_code == 404
    assert client.post(f"{API}/members", headers=team.admin, json={"email": "admin@b.example.com", "role": "viewer"}).status_code == 409
    assert {m["email"] for m in client.get(f"{API}/members", headers=team.admin).json()} == {"admin@a.example.com", "planner@a.example.com"}
    assert db.scalars(select(Membership).where(Membership.user_id == b.user_id)).one().tenant_id == b.tenant_id


def test_a_link_works_only_in_its_own_workspace(client, team, workspace):
    workspace("b")
    token = token_of(client.post(f"{API}/members/{team.user_id}/link", headers=team.admin))
    assert use(token, slug="b").status_code == 422
    assert use(token, slug="nowhere").status_code == 422
    assert use(token).status_code == 204


def test_an_old_or_replaced_link_is_dead(db, client, team):
    url = f"{API}/members/{team.user_id}/link"
    first, second = token_of(client.post(url, headers=team.admin)), token_of(client.post(url, headers=team.admin))
    assert use(first).status_code == 422
    db.get_one(User, team.user_id).link_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db.commit()
    assert use(second).status_code == 422
    assert sign_in().status_code == 200  # the old password stays until a link is used


def test_a_new_password_through_a_link_ends_sessions_and_keeps_the_second_step(client, team, clock):
    inside, secret, _ = turn_on("planner@a.example.com", clock)
    assert use(token_of(client.post(f"{API}/members/{team.user_id}/link", headers=team.admin))).status_code == 204
    assert inside.get(f"{API}/auth/me").status_code == 401
    assert sign_in(password="another-long-password").json()["status"] == "code_required"


def test_changing_the_password_kills_an_open_link(client, team):
    token = token_of(client.post(f"{API}/members/{team.user_id}/link", headers=team.admin))
    changed = client.post(f"{API}/auth/password", headers=team.headers, json={"current_password": PASSWORD, "new_password": "my-own-new-secret"})
    assert changed.status_code == 204
    assert use(token).status_code == 422


def test_access_off_works_at_once_and_old_sessions_never_return(client, team):
    url = f"{API}/members/{team.user_id}"
    token = token_of(client.post(f"{url}/link", headers=team.admin))
    assert client.patch(url, headers=team.admin, json={"active": False}).json()["status"] == "off"
    assert client.get(f"{API}/skus", headers=team.headers).status_code == 403
    assert client.get(f"{API}/auth/me", headers=team.headers).status_code == 403
    assert (sign_in().status_code, use(token).status_code) == (401, 422)
    assert client.post(f"{url}/link", headers=team.admin).status_code == 409
    assert client.patch(url, headers=team.admin, json={"active": True}).json()["status"] == "active"
    assert client.get(f"{API}/skus", headers=team.headers).status_code == 401
    assert (sign_in().status_code, use(token).status_code) == (200, 422)


def test_a_role_change_counts_at_once(client, team):
    assert client.patch(f"{API}/members/{team.user_id}", headers=team.admin, json={"role": "viewer"}).json()["role"] == "viewer"
    assert client.post(f"{API}/members", headers=team.headers, json={"email": "x@a.example.com", "role": "admin"}).status_code == 403


def test_admins_cannot_change_themselves(client, team):
    url = f"{API}/members/{team.admin_id}"
    assert client.patch(url, headers=team.admin, json={"role": "viewer"}).status_code == 409
    assert client.patch(url, headers=team.admin, json={"active": False}).status_code == 409
    assert client.post(f"{url}/link", headers=team.admin).status_code == 409


def test_two_admins_cannot_remove_each_other(db, client, team):
    made = client.post(f"{API}/members", headers=team.admin, json={"email": "second@a.example.com", "role": "admin"})
    assert use(token_of(made)).status_code == 204
    other = TestClient(app)
    sign_in("second@a.example.com", "another-long-password", client=other)
    with ThreadPoolExecutor(2) as pool:
        one = pool.submit(client.patch, f"{API}/members/{made.json()['user_id']}", headers=team.admin, json={"active": False})
        two = pool.submit(other.patch, f"{API}/members/{team.admin_id}", json={"active": False})
        assert sorted([one.result().status_code, two.result().status_code]) == [200, 403]
    db.expire_all()
    assert len(db.scalars(select(Membership).where(Membership.role == Role.admin, Membership.active)).all()) == 1


# Two-step sign-in

def test_the_second_step_is_needed_and_a_code_works_once(client, team, clock):
    _, secret, _ = turn_on("planner@a.example.com", clock)
    first = sign_in()
    assert first.json() == {"status": "code_required", "tenant": None, "role": None}
    assert "set-cookie" not in first.headers
    assert sign_in(password="wrong-password-here", code=code(secret, clock)).status_code == 401
    assert sign_in(code="000000").status_code == 401
    good = code(secret, clock)
    assert sign_in(code=f"{good[:3]} {good[3:]}").json()["status"] == "signed_in"
    assert sign_in(code=good).status_code == 401


def test_one_code_in_many_requests_opens_one_session(team, clock):
    _, secret, _ = turn_on("planner@a.example.com", clock)
    good = code(secret, clock)
    with ThreadPoolExecutor(4) as pool:
        answers = list(pool.map(lambda _: sign_in(code=good).status_code, range(4)))
    assert sorted(answers) == [200, 401, 401, 401]


def test_a_recovery_code_works_once_and_in_any_spelling(db, team, clock):
    _, _, codes = turn_on("planner@a.example.com", clock)
    assert len(set(codes)) == 10
    assert codes[0] not in str(db.get_one(User, team.user_id).recovery_hashes)
    assert sign_in(code=codes[0].lower().replace("-", " ")).json()["status"] == "signed_in"
    assert sign_in(code=codes[0]).status_code == 401
    assert sign_in(code=codes[1]).json()["status"] == "signed_in"


def test_guessing_codes_runs_into_the_limit(team, clock):
    _, secret, _ = turn_on("planner@a.example.com", clock)
    for _ in range(auth_routes.MAX_FAILURES):
        assert sign_in(code="000000").status_code == 401
    assert sign_in(code=code(secret, clock)).status_code == 429


def test_the_secret_is_encrypted_and_setup_needs_the_password(db, team, clock):
    client, secret, _ = turn_on("planner@a.example.com", clock)
    assert secret not in db.get_one(User, team.user_id).second_factor_secret
    assert client.post(f"{API}/auth/second-factor/start", json={"password": PASSWORD}).status_code == 409  # no silent replacement
    other = TestClient(app)
    sign_in("admin@a.example.com", client=other)
    assert other.post(f"{API}/auth/second-factor/start", json={"password": "wrong-password"}).status_code == 422
    assert other.post(f"{API}/auth/second-factor/confirm", json={"code": "123456"}).status_code == 409


def test_an_unconfirmed_setup_changes_nothing(team, clock):
    client = TestClient(app)
    sign_in(client=client)
    assert client.post(f"{API}/auth/second-factor/start", json={"password": PASSWORD}).status_code == 200
    assert client.post(f"{API}/auth/second-factor/confirm", json={"code": "000000"}).status_code == 422
    assert sign_in().json()["status"] == "signed_in"


def test_turning_it_off_needs_password_and_code(team, clock):
    client, secret, codes = turn_on("planner@a.example.com", clock)
    url = f"{API}/auth/second-factor/off"
    assert client.post(url, json={"password": PASSWORD, "code": "000000"}).status_code == 422
    assert client.post(url, json={"password": "wrong-password", "code": code(secret, clock)}).status_code == 422
    assert client.post(url, json={"password": PASSWORD, "code": code(secret, clock)}).status_code == 204
    assert sign_in().json()["status"] == "signed_in"
    assert client.get(f"{API}/auth/me").json()["second_factor"] is False


def test_an_admin_can_reset_it_for_a_lost_phone(client, team, clock):
    inside, _, _ = turn_on("planner@a.example.com", clock)
    assert client.post(f"{API}/members/{team.user_id}/second-factor/reset", headers=team.admin).status_code == 204
    assert inside.get(f"{API}/auth/me").status_code == 401
    assert sign_in().json()["status"] == "signed_in"


def test_the_workspace_rule_locks_everything_but_the_setup(client, team, clock):
    rule = f"{API}/members/second-factor-rule"
    assert client.put(rule, headers=team.admin, json={"required": True}).status_code == 409  # the admin goes first
    admin, secret, _ = turn_on("admin@a.example.com", clock)
    assert admin.put(rule, json={"required": True}).status_code == 204
    assert admin.post(f"{API}/auth/second-factor/off", json={"password": PASSWORD, "code": code(secret, clock)}).status_code == 409

    planner = TestClient(app)
    sign_in(client=planner)
    assert planner.get(f"{API}/auth/me").json()["second_factor_missing"] is True
    paths = [path for path, methods in app.openapi()["paths"].items()
             if "get" in methods and path not in ("/api/v1/health", "/api/v1/ready", "/api/v1/auth/me")]
    assert len(paths) > 15
    for path in paths:
        url = path
        for part in [p for p in path.split("/") if p.startswith("{")]:
            url = url.replace(part, "sales.csv" if part.endswith(".csv") else "1")
        assert (path, planner.get(url).status_code) == (path, 403)
    secret = planner.post(f"{API}/auth/second-factor/start", json={"password": PASSWORD}).json()["secret"]
    assert planner.post(f"{API}/auth/second-factor/confirm", json={"code": code(secret, clock)}).status_code == 200
    assert planner.get(f"{API}/skus").status_code == 200


# Traffic

def test_a_flood_from_one_address_is_refused(client, monkeypatch):
    from app import main, traffic
    monkeypatch.setattr(main.settings, "requests_per_minute", 5)
    monkeypatch.setattr(traffic.time, "monotonic", lambda: 6_000_000.0)
    traffic._seen.clear()
    assert [client.get(f"{API}/auth/me").status_code for _ in range(7)] == [401] * 5 + [429] * 2
    assert client.get(f"{API}/ready").status_code == 429  # it asks the database, so it must not be free
    monkeypatch.setattr(traffic.time, "monotonic", lambda: 6_000_060.0)
    assert client.get(f"{API}/auth/me").status_code == 401


def test_metrics_need_their_own_token(db, client, team, monkeypatch):
    from app import main
    url = f"{API}/metrics"
    assert client.get(url).status_code == 404
    monkeypatch.setattr(main.settings, "metrics_token", "m" * 32)
    assert client.get(url).status_code == 404
    assert client.get(url, headers=team.admin).status_code == 404
    answer = client.get(url, headers={"Authorization": "Bearer " + "m" * 32})
    assert answer.status_code == 200 and "atlas_requests_total" in answer.text and "example.com" not in answer.text


# The operator's script

def test_the_operator_creates_a_workspace_and_rescues_its_admin(db, monkeypatch, capsys, clock):
    from scripts import workspace as script

    def run(*args):
        monkeypatch.setattr("sys.argv", ["workspace.py", *args])
        script.main()
        return parse_qs(capsys.readouterr().out.strip().rsplit("#", 1)[1])["token"][0]

    assert use(run("create", "acme", "Acme", "anna@acme.example")).status_code == 422  # wrong workspace name, link stays good
    token = run("rescue", "acme", "anna@acme.example")
    assert use(token, slug="acme").status_code == 204
    assert sign_in("anna@acme.example", "another-long-password", slug="acme").json()["role"] == "admin"
    with pytest.raises(SystemExit):
        run("create", "acme", "Acme", "other@acme.example")
    with pytest.raises(SystemExit):
        run("rescue", "acme", "nobody@acme.example")


def test_more_requests_than_connections_all_get_an_answer(client, team):
    """Before, a crowd filled all threads with waiting requests, and every page stood still for 30 seconds."""
    from app.db import CONNECTIONS
    with TestClient(app) as shared, ThreadPoolExecutor(CONNECTIONS * 5) as pool:
        started = time.monotonic()
        answers = list(pool.map(lambda _: shared.get(f"{API}/auth/me", headers=team.headers).status_code, range(CONNECTIONS * 10)))
    assert set(answers) == {200} and time.monotonic() - started < 20


# Found in review

def test_an_account_without_a_password_cannot_be_opened(db, client, team, monkeypatch):
    client.post(f"{API}/members", headers=team.admin, json={"email": "new@a.example.com", "role": "admin"})
    monkeypatch.setattr(auth_routes, "_password_ok", lambda *_: True)  # even if somebody guessed the stand-in password
    assert sign_in("new@a.example.com", "no-such-user-exists").status_code == 401


def test_a_rescued_admin_cannot_be_impersonated_with_the_old_password(db, team, monkeypatch):
    from scripts import workspace as script
    monkeypatch.setattr("sys.argv", ["workspace.py", "rescue", "a", "admin@a.example.com"])
    script.main()
    assert sign_in("admin@a.example.com").status_code == 401


def test_the_first_step_does_not_use_up_the_limit_of_the_office(team, clock):
    _, secret, _ = turn_on("planner@a.example.com", clock)
    auth_routes._failures.clear()
    assert sign_in().json()["status"] == "code_required"
    assert sign_in(code=code(secret, clock)).json()["status"] == "signed_in"
    assert not auth_routes._failures.get(("address", "testclient"))


def test_guessing_the_setup_code_runs_into_the_limit(team, clock):
    client = TestClient(app)
    sign_in(client=client)
    client.post(f"{API}/auth/second-factor/start", json={"password": PASSWORD})
    answers = [client.post(f"{API}/auth/second-factor/confirm", json={"code": "000000"}).status_code for _ in range(auth_routes.MAX_FAILURES + 1)]
    assert answers == [422] * auth_routes.MAX_FAILURES + [429]


def test_it_can_be_set_up_again_right_after_a_reset(client, team, clock):
    turn_on("planner@a.example.com", clock)
    assert client.post(f"{API}/members/{team.user_id}/second-factor/reset", headers=team.admin).status_code == 204
    clock[0] -= two_step.STEP  # the same moment as the last code
    turn_on("planner@a.example.com", clock)
