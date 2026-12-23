from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from nexus.db import engine, execute
from nexus.security import digest
from nexus.seed import stable_id

from conftest import authorize
from test_scheduling import API, reserve, start, workday

TODAY = API + "/staff/today"


def test_today_schedule_uses_workspace_day_and_excludes_holds_and_closures(client, monkeypatch):
    zone = ZoneInfo("Asia/Kolkata")
    day = workday()
    now = datetime.combine(day, time(0, 20), zone)
    monkeypatch.setattr("nexus.today_api.clock", lambda db: now)
    public, auth = start(client)
    staff = authorize(client)
    service = str(stable_id("auto/oil-service"))
    found = client.get(public + "/availability", headers=auth, params={
        "service_id": service, "start": day, "end": day,
    })
    upcoming, cancelled, held = found.json()[:3]

    def hold(slot):
        return reserve(client, public, auth, {
            "service_id": service, "resource_id": slot["resource_id"], "starts_at": slot["starts_at"],
            "email": "today-regression@example.test", "consent": True,
        })

    path, _ = hold(upcoming)
    booked = client.post(path, headers=auth, json={"approved": True}).json()
    path, _ = hold(cancelled)
    voided = client.post(path, headers=auth, json={"approved": True}).json()
    assert client.post(public + "/bookings/" + voided["id"] + "/cancel",
                       headers=auth, json={"version": 1, "approved": True}).status_code == 200
    _, token = hold(held)
    with engine().begin() as db:
        execute(db, "UPDATE availability_holds SET expires_at=:end WHERE token_hash=:token",
                end=now + timedelta(hours=1), token=digest(token))
        execute(db, "UPDATE booking_events SET created_at=:when WHERE booking_id=:booking AND kind='cancelled'",
                when=now - timedelta(minutes=5), booking=voided["id"])
    assert client.get(TODAY, headers=auth).status_code == 401
    data = client.get(TODAY, headers=staff).json()
    assert data["date"] == day.isoformat() and data["timezone"] == "Asia/Kolkata"
    assert booked["id"] in {item["id"] for item in data["upcoming"]}
    assert voided["id"] not in {item["id"] for item in data["upcoming"]}
    assert {item["id"] for item in data["cancellations"]} == {voided["id"]}
    gaps = [(datetime.fromisoformat(item["starts_at"]), datetime.fromisoformat(item["ends_at"]))
            for item in data["gaps"] if item["resource_id"] == upcoming["resource_id"]]
    to_time = datetime.fromisoformat
    assert (to_time(cancelled["starts_at"]), to_time(held["starts_at"])) in gaps
    assert all(end <= to_time(held["starts_at"]) or start >= to_time(held["ends_at"]) for start, end in gaps)

    with engine().begin() as db:
        execute(db, """
            INSERT INTO schedule_exceptions (tenant_id,resource_id,local_date,reason)
            VALUES (:tenant,:resource,:day,'Today test closure')
        """, tenant=stable_id("auto"), resource=upcoming["resource_id"], day=day)
    try:
        assert not client.get(TODAY, headers=staff).json()["gaps"]
        other = client.get(TODAY, headers=authorize(client, "hospitality", "viewer")).json()
        assert other["timezone"] == "Europe/London"
        assert all(item["id"] != booked["id"] for item in other["upcoming"])
        assert all(item["id"] != voided["id"] for item in other["cancellations"])
    finally:
        with engine().begin() as db:
            execute(db, "DELETE FROM schedule_exceptions WHERE tenant_id=:tenant AND resource_id=:resource AND local_date=:day",
                    tenant=stable_id("auto"), resource=upcoming["resource_id"], day=day)
            execute(db, "UPDATE availability_holds SET expires_at=now() WHERE token_hash=:token", token=digest(token))


def test_today_reply_queue_tracks_handoff_replies_and_follow_ups(client):
    public, auth = start(client)
    staff = authorize(client, role="operator")
    other = authorize(client, "hospitality")
    text = "Can I talk to a person about my Today test?"
    assert client.post(public + "/messages", headers=auth, json={"text": text}).json()["state"] == "queued"

    def pending():
        return client.get(TODAY, headers=staff).json()["replies"]

    queued = next(item for item in pending() if item["preview"] == text)
    assert queued["state"] == "queued"
    assert all(item["id"] != queued["id"] for item in client.get(TODAY, headers=other).json()["replies"])
    path = API + "/conversations/" + queued["id"]
    version = client.get(path, headers=staff).json()["conversation"]["version"]
    response = client.post(path + "/takeover", headers=staff, json={"version": version})
    assert response.status_code == 200, response.text
    version = response.json()["version"]
    assert next(item for item in pending() if item["id"] == queued["id"])["state"] == "human"
    assert client.post(path + "/reply", headers=staff, json={
        "version": version, "text": "I can help with this appointment.",
    }).status_code == 200
    assert all(item["id"] != queued["id"] for item in pending())
    follow_up = "Can I bring the vehicle in early?"
    client.post(public + "/messages", headers=auth, json={"text": follow_up})
    assert next(item for item in pending() if item["id"] == queued["id"])["preview"] == follow_up
    assert client.post(path + "/resume", headers=staff, json={"version": version}).status_code == 200
    assert all(item["id"] != queued["id"] for item in pending())
