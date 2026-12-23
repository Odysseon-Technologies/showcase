from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from nexus.db import engine, execute
from nexus.seed import stable_id

from conftest import authorize
from test_scheduling import API, compete, reserve, start


def available(client, public_url, auth):
    day = datetime.now(ZoneInfo("Asia/Kolkata")).date() + timedelta(days=4)
    while day.weekday() == 6:
        day += timedelta(days=1)
    service = str(stable_id("auto/oil-service"))
    reply = client.get(public_url + "/availability", headers=auth, params={
        "service_id": service, "start": day.isoformat(), "end": day.isoformat(),
    })
    assert reply.status_code == 200, reply.text
    return reply.json()


def book(client, public_url, auth, slot):
    confirmation, _ = reserve(client, public_url, auth, {
        "service_id": str(stable_id("auto/oil-service")), "resource_id": slot["resource_id"],
        "starts_at": slot["starts_at"], "email": "change@example.test", "consent": True,
    })
    reply = client.post(confirmation, headers=auth, json={"approved": True})
    assert reply.status_code == 200, reply.text
    return reply.json()


def prepare_change(client, path, auth, slot, version):
    reply = client.post(path + "/reschedule/holds", headers=auth, json={
        "resource_id": slot["resource_id"], "starts_at": slot["starts_at"], "version": version,
    })
    assert reply.status_code == 201, reply.text
    return reply.json()["confirmation_token"]


def cancel_at(client, path, auth, version, *, approved=True):
    return client.post(path + "/cancel", headers=auth, json={"approved": approved, "version": version})


def test_customer_reschedule_moves_one_booking_and_records_history(client):
    url, auth = start(client)
    other_url, other = start(client)
    staff = authorize(client)
    outside = authorize(client, "hospitality")
    original_slot, replacement = available(client, url, auth)[:2]
    original = book(client, url, auth, original_slot)
    booking_id = original["id"]
    detail_path = url + "/bookings/" + booking_id
    staff_path = API + "/bookings/" + booking_id
    assert client.get(other_url + "/bookings/" + booking_id, headers=other).status_code == 404
    assert client.get(staff_path, headers=outside).status_code == 404
    assert cancel_at(client, other_url + "/bookings/" + booking_id, other, 1).status_code == 404

    token = prepare_change(client, detail_path, auth, replacement, 1)
    new_confirmation = detail_path + "/reschedule/confirmations/" + token
    held = {slot["starts_at"] for slot in available(client, other_url, other)}
    assert original_slot["starts_at"] not in held
    assert replacement["starts_at"] not in held
    assert client.post(url + "/confirmations/" + token, headers=auth, json={"approved": True}).status_code == 404
    other_confirmation = other_url + "/bookings/" + booking_id + "/reschedule/confirmations/" + token
    assert client.post(other_confirmation, headers=other, json={"approved": True}).status_code == 404
    assert client.post(new_confirmation, headers=auth, json={"approved": False}).status_code == 422
    assert client.get(detail_path, headers=auth).json()["booking"] == original

    first, retry = compete([lambda: client.post(new_confirmation, headers=auth, json={"approved": True})] * 2)
    assert first.status_code == retry.status_code == 200, (first.text, retry.text)
    moved = first.json()
    assert moved == retry.json()
    assert moved["id"] == booking_id and moved["version"] == 2 and datetime.fromisoformat(moved["starts_at"]) == datetime.fromisoformat(replacement["starts_at"])
    assert client.get(url + "/bookings", headers=auth).json() == [moved]
    assert original_slot["starts_at"] in {slot["starts_at"] for slot in available(client, other_url, other)}
    detail = client.get(staff_path, headers=staff).json()
    assert [event["kind"] for event in detail["events"]] == ["rescheduled", "confirmed"]
    assert datetime.fromisoformat(detail["events"][0]["previous_slot_start"]) == datetime.fromisoformat(original_slot["starts_at"])
    assert datetime.fromisoformat(detail["events"][0]["slot_start"]) == datetime.fromisoformat(replacement["starts_at"])
    assert detail["events"][0]["actor_kind"] == "public_session"

    assert cancel_at(client, detail_path, auth, 2, approved=False).status_code == 422
    assert cancel_at(client, detail_path, auth, 1).status_code == 409
    cancelled = cancel_at(client, detail_path, auth, 2)
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    assert cancel_at(client, detail_path, auth, 2).json() == cancelled.json()
    assert client.post(new_confirmation, headers=auth, json={"approved": True}).json() == cancelled.json()
    filtered = client.get(API + "/bookings?status=cancelled", headers=staff).json()
    assert booking_id in {row["id"] for row in filtered}
    assert all(row["status"] == "cancelled" for row in filtered)
    assert replacement["starts_at"] in {slot["starts_at"] for slot in available(client, other_url, other)}


def test_superseded_and_expired_replacements_preserve_the_original(client):
    url, auth = start(client)
    original_slot, first_replacement, second_replacement = available(client, url, auth)[:3]
    original = book(client, url, auth, original_slot)
    path = url + "/bookings/" + original["id"]
    previous_token = prepare_change(client, path, auth, first_replacement, 1)
    token = prepare_change(client, path, auth, second_replacement, 1)
    assert token != previous_token
    assert client.post(path + "/reschedule/confirmations/" + previous_token, headers=auth,
                       json={"approved": True}).status_code == 409
    assert first_replacement["starts_at"] in {slot["starts_at"] for slot in available(client, url, auth)}
    with engine().begin() as db:
        execute(db, """UPDATE availability_holds SET expires_at=clock_timestamp() - interval '1 second'
                    WHERE replacement_booking_id=:booking""", booking=original["id"])
    assert client.post(path + "/reschedule/confirmations/" + token, headers=auth,
                       json={"approved": True}).status_code == 409
    detail = client.get(path, headers=auth).json()
    assert detail["booking"] == original
    assert [event["kind"] for event in detail["events"]] == ["confirmed"]
    assert cancel_at(client, path, auth, 1).status_code == 200


def test_staff_cancel_and_customer_move_serialize(client):
    url, auth = start(client)
    staff = authorize(client)
    original_slot, replacement = available(client, url, auth)[:2]
    original = book(client, url, auth, original_slot)
    path = url + "/bookings/" + original["id"]
    token = prepare_change(client, path, auth, replacement, 1)
    cancel, reschedule = compete([
        lambda: cancel_at(client, API + "/bookings/" + original["id"], staff, 1),
        lambda: client.post(path + "/reschedule/confirmations/" + token, headers=auth, json={"approved": True}),
    ])
    assert sorted([cancel.status_code, reschedule.status_code]) == [200, 409], (cancel.text, reschedule.text)
    result = client.get(path, headers=auth).json()
    assert len(result["events"]) == 2
    if cancel.status_code == 200:
        assert result["booking"]["status"] == "cancelled"
        assert replacement["starts_at"] in {slot["starts_at"] for slot in available(client, url, auth)}
    else:
        assert datetime.fromisoformat(result["booking"]["starts_at"]) == datetime.fromisoformat(replacement["starts_at"])
        assert cancel_at(client, path, auth, 2).status_code == 200


def test_started_appointment_cannot_be_cancelled_or_moved_by_customer(client):
    url, auth = start(client)
    original_slot, replacement = available(client, url, auth)[:2]
    original = book(client, url, auth, original_slot)
    path = url + "/bookings/" + original["id"]
    with engine().begin() as db:
        execute(db, """UPDATE bookings SET starts_at=now()-interval '2 days', ends_at=now()-interval '47 hours'
                    WHERE id=:id""", id=original["id"])
    assert cancel_at(client, path, auth, 1).status_code == 409
    assert client.post(path + "/reschedule/holds", headers=auth, json={
        "resource_id": replacement["resource_id"], "starts_at": replacement["starts_at"], "version": 1,
    }).status_code == 409
