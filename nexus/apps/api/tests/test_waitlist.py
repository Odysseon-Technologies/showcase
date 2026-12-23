from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from nexus.customer_sessions import create_session
from nexus.db import engine, execute
from nexus.recovery_mail import MailRelay
from nexus.seed import stable_id
from nexus.waitlist_worker import tick

from conftest import authorize
from test_appointment_management import available, book, cancel_at
from test_scheduling import API, compete, start

OFFER = API + "/public/waitlist/offers/"
SERVICE = str(stable_id("auto/oil-service"))


def verified(email):
    with engine().begin() as db:
        session = create_session(db, SimpleNamespace(id=stable_id("auto")), verified_email=email,
                                 commit=False, with_workspace=False)
    return API + "/public/sessions/" + str(session["id"]), {"Authorization": "Bearer " + session["access_token"]}


def setup_waitlist(monkeypatch):
    monkeypatch.setenv("WAITLIST_APP_URL", "http://127.0.0.1:8013")
    monkeypatch.setenv("RECOVERY_SMTP_HOST", "127.0.0.1")
    monkeypatch.setenv("RECOVERY_SMTP_MODE", "local")
    monkeypatch.setenv("RECOVERY_SMTP_FROM", "nexus@example.test")
    monkeypatch.delenv("RECOVERY_SMTP_USERNAME", raising=False)
    monkeypatch.delenv("RECOVERY_SMTP_PASSWORD", raising=False)


def request_for(client, email, slot, period="any"):
    url, auth = verified(email)
    date = slot["starts_at"][:10]
    reply = client.post(url + "/waitlist", headers=auth, json={
        "service_id": SERVICE, "date_from": date, "date_until": date, "period": period, "consent": True,
    })
    assert reply.status_code == 201, reply.text
    return url, auth


def active_code(booking_id):
    with engine().connect() as db:
        return execute(db, """
            SELECT o.delivery_code,e.email FROM waitlist_offers o
            JOIN waitlist_entries e ON (o.tenant_id,o.entry_id)=(e.tenant_id,e.id)
            WHERE o.opening_id=:id AND o.status='offered'
        """, id=booking_id).one()


def action(client, name, code, workspace="auto", **extra):
    return client.post(OFFER + name, json={"workspace": workspace, "code": code, **extra})


def test_offer_moves_to_next_on_pass_and_claims_once(client, monkeypatch):
    setup_waitlist(monkeypatch)
    url, auth = start(client)
    slot = available(client, url, auth)[0]
    original = book(client, url, auth, slot)
    local = datetime.fromisoformat(slot["starts_at"]).astimezone(ZoneInfo("Asia/Kolkata"))
    wrong_period = "morning" if local.hour >= 12 else "afternoon"
    wrong_url, wrong_auth = request_for(client, "wrong-time@example.test", slot, wrong_period)
    first_url, first_auth = request_for(client, "first-wait@example.test", slot)
    second_url, second_auth = request_for(client, "second-wait@example.test", slot)

    before = client.get(url + "/waitlist", headers=auth)
    assert before.status_code == 403
    staff = authorize(client)
    outside = authorize(client, "hospitality")
    booking_path = url + "/bookings/" + original["id"]
    assert cancel_at(client, booking_path, auth, 1).status_code == 200
    assert cancel_at(client, booking_path, auth, 1).status_code == 200
    offer = active_code(original["id"])
    assert offer.email == "first-wait@example.test"
    assert slot["starts_at"] not in {item["starts_at"] for item in available(client, url, auth)}
    assert action(client, "review", offer.delivery_code, "hospitality").status_code == 404
    assert action(client, "claim", offer.delivery_code, approved=False).status_code == 422
    assert action(client, "pass", offer.delivery_code).json() == {"status": "passed"}
    assert action(client, "claim", offer.delivery_code, approved=True).status_code == 409
    second = active_code(original["id"])
    assert second.email == "second-wait@example.test"
    message = {}
    monkeypatch.setattr(MailRelay, "deliver", lambda _, recipient, subject, body: message.update({recipient: body}))
    tick()
    assert second.delivery_code in message[second.email]
    right = lambda: action(client, "claim", second.delivery_code, approved=True)
    first, retry = compete([right, right])
    assert first.status_code == retry.status_code == 200
    claimed = first.json()
    assert claimed == retry.json() and claimed["id"] != original["id"]
    assert claimed["starts_at"] == original["starts_at"]
    assert client.get(url + "/bookings/" + claimed["id"], headers=auth).status_code == 404
    assert client.get(API + "/waitlist", headers=outside).json()["summary"]["recovered"] == 0
    assert client.get(API + "/waitlist", headers=staff).json()["summary"]["recovered"] == 1
    # The same verified email can recover the booking from an existing session.
    assert client.get(second_url + "/bookings/" + claimed["id"], headers=second_auth).status_code == 200
    for waiting_url, waiting_auth in ((first_url, first_auth), (wrong_url, wrong_auth)):
        request_id = client.get(waiting_url + "/waitlist", headers=waiting_auth).json()[0]["id"]
        assert client.post(waiting_url + "/waitlist/" + request_id + "/leave", headers=waiting_auth).status_code == 200


def test_expired_offer_hands_off_to_next_candidate(client, monkeypatch):
    setup_waitlist(monkeypatch)
    url, auth = start(client)
    slot = available(client, url, auth)[0]
    original = book(client, url, auth, slot)
    request_for(client, "expire-first@example.test", slot)
    request_for(client, "expire-next@example.test", slot)
    staff = authorize(client)
    response = cancel_at(client, API + "/bookings/" + original["id"], staff, 1)
    assert response.status_code == 200, response.text
    offer = active_code(original["id"])
    assert offer.email == "expire-first@example.test"
    with engine().begin() as db:
        execute(db, """
            UPDATE availability_holds SET expires_at=now()-interval '1 second' WHERE id IN (
                SELECT hold_id FROM waitlist_offers WHERE opening_id=:id
            )
        """, id=original["id"])
    assert action(client, "review", offer.delivery_code).json()["status"] == "expired"
    assert action(client, "claim", offer.delivery_code, approved=True).status_code == 409
    monkeypatch.setattr(MailRelay, "deliver", lambda *args: None)
    tick()
    with engine().connect() as db:
        next_offer = execute(db, """
            SELECT e.email,o.sent_at FROM waitlist_offers o JOIN waitlist_entries e
            ON (e.tenant_id,e.id)=(o.tenant_id,o.entry_id)
            WHERE o.opening_id=:id AND o.status='offered'
        """, id=original["id"]).one()
    assert next_offer.email == "expire-next@example.test" and next_offer.sent_at is not None
