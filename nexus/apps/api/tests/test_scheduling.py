from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, time, timedelta
from threading import Barrier
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy.exc import IntegrityError

from nexus.db import engine, execute, rows
from nexus.scheduling import utc_boundary
from nexus.seed import stable_id

from conftest import authorize

API = "/api/v1"


def start(client, tenant="auto"):
    response = client.post(f"{API}/public/sessions", json={"workspace": tenant})
    assert response.status_code == 201, response.text
    capsule = response.json()
    return f"{API}/public/sessions/{capsule['id']}", {"Authorization": "Bearer " + capsule["access_token"]}


def workday(workspace="auto"):
    today = datetime.now(ZoneInfo("Asia/Kolkata" if workspace == "auto" else "Europe/London")).date()
    for offset in range(1, 7):
        candidate = today + timedelta(days=offset)
        if workspace != "auto" or candidate.weekday() < 6:
            return candidate
    raise AssertionError("No available demo weekday")


def slot_payload(client, public_url, headers, tenant="auto", index=0):
    slug = "oil-service" if tenant == "auto" else "property-tour"
    service = stable_id(f"{tenant}/{slug}")
    day = workday(tenant)
    availability = client.get(
        public_url + "/availability", headers=headers, params={"service_id": str(service), "start": day, "end": day},
    )
    assert availability.status_code == 200, availability.text
    slot = availability.json()[index]
    return {
        "service_id": str(service), "resource_id": slot["resource_id"], "starts_at": slot["starts_at"],
        "email": "booking@example.test", "consent": True,
    }


def reserve(client, public_url, auth, data):
    response = client.post(public_url + "/holds", headers=auth, json=data)
    assert response.status_code == 201, response.text
    token = response.json()["confirmation_token"]
    return public_url + "/confirmations/" + token, token


def compete(functions):
    barrier = Barrier(len(functions))

    def synchronized(operation):
        barrier.wait(timeout=10)
        return operation()

    with ThreadPoolExecutor(max_workers=len(functions)) as threads:
        return list(threads.map(synchronized, functions))


def test_tenant_scoped_booking_approval_and_idempotent_retry(client):
    public_url, auth = start(client)
    other_url, other = start(client, "hospitality")
    same_tenant_url, same_tenant = start(client)
    staff = authorize(client)
    other_staff = authorize(client, "hospitality")

    assert client.get(f"{API}/bookings", headers=auth).status_code == 401
    assert client.get(public_url + "/services", headers=other).status_code == 401
    assert client.get(public_url + "/services", headers=staff).status_code == 401
    data = slot_payload(client, public_url, auth)
    assert client.get(other_url + "/availability", headers=other,
                      params={"service_id": data["service_id"], "start": workday("hospitality"),
                              "end": workday("hospitality")}).status_code == 404
    assert client.post(public_url + "/holds", headers=auth, json={**data, "consent": False}).status_code == 422
    assert client.post(public_url + "/holds", headers=auth,
                       json={**data, "email": "ineligible@example.org"}).status_code == 422
    confirm_url, token = reserve(client, public_url, auth, data)
    assert client.get(public_url + "/bookings", headers=auth).json() == []
    assert client.post(confirm_url, headers=auth, json={"approved": False}).status_code == 422
    for url, credential in [(other_url, other), (same_tenant_url, same_tenant)]:
        assert client.post(url + "/confirmations/" + token, headers=credential,
                           json={"approved": True}).status_code == 404
    wrong = "A" if token[-1] != "A" else "B"
    assert client.post(confirm_url[:-1] + wrong, headers=auth, json={"approved": True}).status_code == 404

    first, retry = compete([lambda: client.post(confirm_url, headers=auth, json={"approved": True})] * 2)
    assert first.status_code == retry.status_code == 200, (first.text, retry.text)
    assert first.json() == retry.json()
    assert client.get(public_url + "/bookings", headers=auth).json() == [first.json()]
    assert first.json() in client.get(f"{API}/bookings", headers=staff).json()
    assert first.json() not in client.get(f"{API}/bookings", headers=other_staff).json()
    audit = client.get(f"{API}/audit-events", headers=staff).json()
    assert len([event for event in audit if event["subject_id"] == first.json()["id"]]) == 1

    with engine().connect() as db:
        persisted = rows(db, """
            SELECT c.email, cc.purpose, b.id FROM bookings b
            JOIN customers c ON (b.tenant_id,b.customer_id)=(c.tenant_id,c.id)
            JOIN contact_consents cc ON (c.tenant_id,c.id)=(cc.tenant_id,cc.customer_id)
            WHERE b.id=:id
        """, id=first.json()["id"]).one()
        assert (persisted.email, persisted.purpose) == ("booking@example.test", "appointment")


def test_competing_sessions_cannot_both_book_last_resource(client):
    one_url, one = start(client)
    two_url, two = start(client)
    payload = slot_payload(client, one_url, one)
    results = compete([
        lambda: client.post(one_url + "/holds", headers=one, json=payload),
        lambda: client.post(two_url + "/holds", headers=two, json=payload),
    ])
    assert sorted(response.status_code for response in results) == [201, 409]
    winner = results[0].status_code == 201
    winning_url, winning_auth = (one_url, one) if winner else (two_url, two)
    losing_url, losing_auth = (two_url, two) if winner else (one_url, one)
    token = (results[0] if winner else results[1]).json()["confirmation_token"]
    assert client.post(winning_url + "/confirmations/" + token, headers=winning_auth,
                       json={"approved": True}).status_code == 200
    assert client.post(losing_url + "/holds", headers=losing_auth, json=payload).status_code == 409


def test_database_exclusion_constraint_is_independent_of_api_lock(client):
    public_url, auth = start(client)
    data = slot_payload(client, public_url, auth)
    confirm_url, _ = reserve(client, public_url, auth, data)
    booked = client.post(confirm_url, headers=auth, json={"approved": True}).json()
    with pytest.raises(IntegrityError) as conflict:
        with engine().begin() as db:
            hold = execute(db, """
                INSERT INTO availability_holds
                    (tenant_id,id,session_id,service_id,resource_id,starts_at,ends_at,expires_at,token_hash,contact_email)
                SELECT h.tenant_id,gen_random_uuid(),h.session_id,h.service_id,h.resource_id,h.starts_at,h.ends_at,
                       h.expires_at,repeat('0',64),h.contact_email
                FROM availability_holds h JOIN bookings b ON (h.tenant_id,h.id)=(b.tenant_id,b.hold_id)
                WHERE b.id=:booking RETURNING id
            """, booking=booked["id"]).scalar_one()
            execute(db, """
                INSERT INTO bookings
                    (tenant_id,id,session_id,service_id,resource_id,customer_id,hold_id,starts_at,ends_at,timezone)
                SELECT tenant_id,gen_random_uuid(),session_id,service_id,resource_id,customer_id,:hold,
                       starts_at,ends_at,timezone FROM bookings WHERE id=:booking
            """, hold=hold, booking=booked["id"])
    assert conflict.value.orig.sqlstate == "23P01"


def test_expired_hold_releases_slot_and_expired_session_is_rejected(client):
    url, auth = start(client, "hospitality")
    data = slot_payload(client, url, auth, "hospitality")
    confirmation, _ = reserve(client, url, auth, data)
    session = url.split("/")[-1]
    with engine().begin() as db:
        execute(db, "UPDATE availability_holds SET expires_at=now() - interval '1 second' WHERE session_id=:id",
                id=session)
    assert client.post(confirmation, headers=auth, json={"approved": True}).status_code == 409
    reserve(client, url, auth, data)
    with engine().begin() as db:
        execute(db, "UPDATE public_sessions SET expires_at=now() - interval '1 second' WHERE id=:id", id=session)
    assert client.get(url + "/bookings", headers=auth).status_code == 401


def test_closure_and_date_range(client):
    url, auth = start(client, "hospitality")
    closure = datetime.now(ZoneInfo("Europe/London")).date() + timedelta(days=7)
    args = {"service_id": str(stable_id("hospitality/property-tour")), "start": closure, "end": closure}
    assert client.get(url + "/availability", headers=auth, params=args).json() == []
    assert client.get(url + "/availability", headers=auth,
                      params={**args, "end": closure + timedelta(days=14)}).status_code == 422


def test_dst_boundaries_select_valid_utc_instants():
    london = ZoneInfo("Europe/London")
    assert utc_boundary(date(2027, 3, 28), time(1, 30), london) is None
    assert utc_boundary(date(2027, 3, 28), time(10), london) == datetime(2027, 3, 28, 9, tzinfo=UTC)
    assert utc_boundary(date(2027, 10, 31), time(10), london) == datetime(2027, 10, 31, 10, tzinfo=UTC)
