from datetime import datetime, timedelta
import re

from nexus.db import engine, execute
from nexus.recovery_mail import MailRelay
from nexus.reminder_worker import tick
from nexus.security import issue_token
from nexus.seed import stable_id

from conftest import authorize
from test_appointment_management import available
from test_scheduling import API, compete, reserve, start
from test_waitlist import active_code, request_for, setup_waitlist

REMINDER = API + "/public/appointment-reminders"


def test_reminder_confirmation_reschedule_and_cancellation_offer(client, monkeypatch):
    setup_waitlist(monkeypatch)
    monkeypatch.setenv("REMINDER_APP_URL", "http://127.0.0.1:8013")
    address = "reminder-test@example.test"
    sent = []

    def deliver(_, recipient, subject, body, *, html=None):
        if recipient == address:
            assert subject == "Your NEXUS appointment reminder" and html and "Confirm attendance" in html
            sent.append(re.search(r"reminder=([A-Za-z0-9_-]{43})", body).group(1))

    monkeypatch.setattr(MailRelay, "deliver", deliver)
    public, auth = start(client)
    old, replacement = available(client, public, auth)[:2]
    path, _ = reserve(client, public, auth, {
        "service_id": str(stable_id("auto/oil-service")), "resource_id": old["resource_id"],
        "starts_at": old["starts_at"], "email": address, "consent": True,
    })
    original = client.post(path, headers=auth, json={"approved": True}).json()
    begins = datetime.fromisoformat(original["starts_at"])
    monkeypatch.setattr("nexus.reminder_worker.clock", lambda db: begins - timedelta(hours=24, seconds=1))
    tick()
    assert sent == []
    monkeypatch.setattr("nexus.reminder_worker.clock", lambda db: begins - timedelta(hours=23))
    for _ in range(8):
        tick()
        if sent:
            break
    tick()
    assert len(sent) == 1
    proof = {"workspace": "auto", "code": sent[0]}
    assert client.post(REMINDER + "/review", json={**proof, "workspace": "hospitality"}).status_code == 404
    assert client.post(REMINDER + "/review", json=proof).json()["id"] == original["id"]
    assert client.post(REMINDER + "/confirm", json=proof).status_code == 422
    responses = compete([lambda: client.post(REMINDER + "/confirm", json={**proof, "approved": True})] * 2)
    assert all(r.status_code == 200 for r in responses)
    assert all(r.json()["attendance_confirmed_at"] for r in responses)
    assert responses[0].json() == responses[1].json()
    booking_path = public + "/bookings/" + original["id"]
    assert [item["kind"] for item in client.get(booking_path, headers=auth).json()["events"]] == [
        "attendance_confirmed", "confirmed",
    ]

    hold = client.post(REMINDER + "/reschedule/hold", json={
        **proof, "resource_id": replacement["resource_id"], "starts_at": replacement["starts_at"],
    })
    assert hold.status_code == 200, hold.text
    response = client.post(REMINDER + "/reschedule/confirm", json={
        **proof, "approved": True, "confirmation_token": hold.json()["confirmation_token"],
    })
    assert response.status_code == 200, response.text
    moved = response.json()
    assert moved["id"] == original["id"] and moved["attendance_confirmed_at"] is None
    assert datetime.fromisoformat(moved["starts_at"]) == datetime.fromisoformat(replacement["starts_at"])
    assert client.post(REMINDER + "/cancel", json={**proof, "approved": True}).status_code == 409

    request_for(client, "reminder-next@example.test", replacement)
    for _ in range(8):
        tick()
        if len(sent) == 2:
            break
    assert len(sent) == 2 and sent[0] != sent[1]
    updated_proof = {"workspace": "auto", "code": sent[1], "approved": True}
    assert client.post(REMINDER + "/cancel", json=updated_proof).json()["status"] == "cancelled"
    assert active_code(original["id"]).email == "reminder-next@example.test"
    assert client.post(REMINDER + "/cancel", json=updated_proof).status_code == 409
    staff = authorize(client)
    day = client.get(API + "/staff/today", headers=staff).json()
    assert next(item for item in day["cancellations"] if item["id"] == original["id"])["waitlist_status"] == "offered"


def test_expired_reminder_link_cannot_change_booking(client, monkeypatch):
    setup_waitlist(monkeypatch)
    monkeypatch.setenv("REMINDER_APP_URL", "http://127.0.0.1:8013")
    public, auth = start(client)
    slot = available(client, public, auth)[0]
    path, _ = reserve(client, public, auth, {
        "service_id": str(stable_id("auto/oil-service")), "resource_id": slot["resource_id"],
        "starts_at": slot["starts_at"], "email": "expired-reminder@example.test", "consent": True,
    })
    booking = client.post(path, headers=auth, json={"approved": True}).json()
    code, token = issue_token()
    with engine().begin() as db:
        execute(db, """
            INSERT INTO appointment_reminders (tenant_id,booking_id,booking_version,expires_at,token_hash)
            SELECT tenant_id,id,version,now()-interval '1 second',:token FROM bookings WHERE id=:id
        """, token=token, id=booking["id"])
    assert client.post(REMINDER + "/cancel", json={
        "workspace": "auto", "code": code, "approved": True,
    }).status_code == 410
    assert client.get(public + "/bookings/" + booking["id"], headers=auth).json()["booking"]["status"] == "confirmed"
