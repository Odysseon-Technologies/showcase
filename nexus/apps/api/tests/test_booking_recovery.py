from nexus.db import engine, execute
from nexus.recovery_mail import MailRelay
from nexus.security import digest
from nexus.seed import stable_id

from test_appointment_management import available, cancel_at, prepare_change
from test_scheduling import API, compete, reserve, start

RECOVERY = API + "/public/booking-recovery"


def create_booking(client, email, slot, url, auth):
    confirmation, _ = reserve(client, url, auth, {
        "service_id": str(stable_id("auto/oil-service")), "resource_id": slot["resource_id"],
        "starts_at": slot["starts_at"], "email": email, "consent": True,
    })
    response = client.post(confirmation, headers=auth, json={"approved": True})
    assert response.status_code == 200, response.text
    return response.json()


def capture_mail(monkeypatch):
    sent = {}
    monkeypatch.setenv("RECOVERY_SMTP_HOST", "127.0.0.1")
    monkeypatch.setenv("RECOVERY_SMTP_FROM", "nexus@example.test")
    monkeypatch.setenv("RECOVERY_SMTP_MODE", "local")
    monkeypatch.delenv("RECOVERY_SMTP_USERNAME", raising=False)
    monkeypatch.delenv("RECOVERY_SMTP_PASSWORD", raising=False)
    monkeypatch.setattr(MailRelay, "send", lambda _, recipient, workspace, token: sent.update({recipient: token}))
    return sent


def request(client, email, workspace="auto"):
    return client.post(RECOVERY + "/requests", json={"workspace": workspace, "email": email})


def verify(client, code, workspace="auto"):
    return client.post(RECOVERY + "/verifications", json={"workspace": workspace, "code": code})


def test_recover_and_manage_bookings_from_expired_sessions(client, monkeypatch):
    mail = capture_mail(monkeypatch)
    email = "recover@example.test"
    url, auth = start(client)
    other_url, other = start(client)
    original_slot, second_slot, unrelated_slot, replacement = available(client, url, auth)[:4]
    original = create_booking(client, email, original_slot, url, auth)
    second = create_booking(client, email, second_slot, other_url, other)
    unrelated = create_booking(client, "unrelated@example.test", unrelated_slot, other_url, other)
    with engine().begin() as db:
        execute(db, "UPDATE public_sessions SET expires_at=now() WHERE id=:id", id=url.rsplit("/", 1)[1])
    assert client.get(url + "/bookings", headers=auth).status_code == 401
    assert request(client, email.upper()).json() == {"status": "accepted"}
    assert verify(client, mail[email], workspace="hospitality").status_code == 400

    attempts = compete([lambda: verify(client, mail[email])] * 2)
    assert sorted(result.status_code for result in attempts) == [201, 400]
    restored = next(result.json() for result in attempts if result.status_code == 201)
    new_url = API + "/public/sessions/" + restored["id"]
    new_auth = {"Authorization": "Bearer " + restored["access_token"]}
    assert new_url not in {url, other_url}
    bookings = client.get(new_url + "/bookings", headers=new_auth).json()
    assert {booking["id"] for booking in bookings} == {original["id"], second["id"]}
    assert client.get(new_url + "/bookings", headers=other).status_code == 401
    assert client.get(new_url + "/bookings/" + unrelated["id"], headers=new_auth).status_code == 404
    assert cancel_at(client, new_url + "/bookings/" + unrelated["id"], new_auth, 1).status_code == 404
    blocked_change = client.post(new_url + "/bookings/" + unrelated["id"] + "/reschedule/holds", headers=new_auth, json={
        "resource_id": replacement["resource_id"], "starts_at": replacement["starts_at"], "version": 1,
    })
    assert blocked_change.status_code == 404
    conversation = client.get(new_url + "/events", headers=new_auth).json()
    assert conversation["messages"] == []

    path = new_url + "/bookings/" + original["id"]
    token = prepare_change(client, path, new_auth, replacement, 1)
    response = client.post(path + "/reschedule/confirmations/" + token, headers=new_auth, json={"approved": True})
    assert response.status_code == 200 and response.json()["id"] == original["id"], response.text
    assert cancel_at(client, path, new_auth, 2).json()["status"] == "cancelled"
    assert [event["kind"] for event in client.get(path, headers=new_auth).json()["events"]] == [
        "cancelled", "rescheduled", "confirmed",
    ]
    cancel_at(client, new_url + "/bookings/" + second["id"], new_auth, 1)
    cancel_at(client, other_url + "/bookings/" + unrelated["id"], other, 1)


def test_recovery_expiration_and_uniform_requests(client, monkeypatch):
    mail = capture_mail(monkeypatch)
    unknown = "no-bookings@example.test"
    assert request(client, "change@example.test").json() == request(client, unknown).json() == {"status": "accepted"}
    assert unknown in mail
    with engine().begin() as db:
        execute(db, "UPDATE booking_recovery_challenges SET expires_at=now() WHERE token_hash=:token",
                token=digest(mail[unknown]))
    assert verify(client, mail[unknown]).status_code == 400
    assert request(client, unknown).status_code == 202
    assert request(client, unknown).status_code == 429
    result = verify(client, mail[unknown]).json()
    assert client.get(API + "/public/sessions/" + result["id"] + "/bookings", headers={
        "Authorization": "Bearer " + result["access_token"],
    }).json() == []


def test_unconfigured_relay_and_demo_addresses(client, monkeypatch):
    monkeypatch.delenv("RECOVERY_SMTP_HOST", raising=False)
    assert request(client, "real@example.org").status_code == 422
    assert request(client, "unconfigured@example.test").status_code == 503
