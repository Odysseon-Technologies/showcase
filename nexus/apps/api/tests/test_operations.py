from concurrent.futures import ThreadPoolExecutor
from threading import Event

from nexus.model import Decision, ModelResult

from conftest import authorize
from test_scheduling import reserve, slot_payload, start

API = "/api/v1"


def test_warranty_handoff_deduplicates_and_staff_reply_reaches_customer(client):
    public_url, public = start(client)
    operator = authorize(client, role="operator")
    viewer = authorize(client, role="viewer")
    outside = authorize(client, "hospitality")
    answer = client.post(public_url + "/messages", headers=public,
                         json={"text": "Can you decide whether this is covered under warranty?"})
    assert answer.json()["state"] == "queued"
    assert answer.json()["assistant"] is None
    queued = client.get(f"{API}/conversations?state=queued", headers=operator).json()[0]
    path = f"{API}/conversations/{queued['id']}"
    assert client.get(path, headers=outside).status_code == 404
    handoff = client.post(public_url + "/handoff", headers=public).json()
    assert handoff["ticket"]["priority"] == "high"
    assert len(client.get(path, headers=operator).json()["tickets"]) == 1
    assert client.post(path + "/takeover", headers=viewer, json={"version": queued["version"]}).status_code == 403
    takeover = client.post(path + "/takeover", headers=operator, json={"version": queued["version"]})
    assert takeover.status_code == 200, takeover.text
    version = takeover.json()["version"]
    assert client.post(path + "/takeover", headers=operator, json={"version": queued["version"]}).status_code == 409
    during = client.post(public_url + "/messages", headers=public, json={"text": "I can wait for staff."}).json()
    assert during["state"] == "human" and during["assistant"] is None
    reply = client.post(path + "/reply", headers=operator, json={"version": version, "text": "We can review that."})
    assert reply.status_code == 200, reply.text
    messages = client.get(public_url + "/events", headers=public).json()["messages"]
    assert [message["author"] for message in messages] == ["customer", "customer", "operator"]
    ticket = client.get(path, headers=operator).json()["tickets"][0]
    resolved = client.patch(f"{API}/tickets/{ticket['id']}", headers=operator,
                            json={"version": ticket["version"], "state": "resolved"})
    assert resolved.json()["state"] == "resolved"
    assert client.post(path + "/resume", headers=operator, json={"version": version}).json()["state"] == "open"


def test_inflight_model_reply_is_suppressed_after_takeover(client, monkeypatch):
    public_url, public = start(client)
    staff = authorize(client)
    entered, release = Event(), Event()
    monkeypatch.setenv("MODEL_PROVIDER", "llama_cpp")
    monkeypatch.setenv("MODEL_NAME", "test-double")

    def model(*_):
        entered.set()
        assert release.wait(5)
        return ModelResult(Decision(action="booking", source=0), "ok", 25)

    monkeypatch.setattr("nexus.conversations.decide", model)
    with ThreadPoolExecutor(max_workers=1) as executor:
        request = executor.submit(client.post, public_url + "/messages",
                                  headers=public, json={"text": "I want an appointment"})
        try:
            assert entered.wait(5)
            active = next(row for row in client.get(f"{API}/conversations", headers=staff).json()
                          if row["latest_message"] == "I want an appointment")
            response = client.post(f"{API}/conversations/{active['id']}/takeover",
                                   headers=staff, json={"version": active["version"]})
            assert response.status_code == 200, response.text
        finally:
            release.set()
        result = request.result(timeout=8).json()
    assert result["state"] == "human"
    assert result["assistant"] is None
    assert len(client.get(public_url + "/events", headers=public).json()["messages"]) == 1


def test_cancel_requires_role_approval_and_version_and_releases_slot(client):
    public_url, public = start(client, "hospitality")
    data = slot_payload(client, public_url, public, "hospitality")
    confirmation, _ = reserve(client, public_url, public, data)
    booked = client.post(confirmation, headers=public, json={"approved": True}).json()
    admin = authorize(client, "hospitality")
    viewer = authorize(client, "hospitality", "viewer")
    outside = authorize(client)
    path = f"{API}/bookings/{booked['id']}/cancel"
    approval = {"version": booked["version"], "approved": True}
    assert client.post(path, headers=public, json=approval).status_code == 401
    assert client.post(path, headers=viewer, json=approval).status_code == 403
    assert client.post(path, headers=outside, json=approval).status_code == 404
    assert client.post(path, headers=admin, json={**approval, "approved": False}).status_code == 422
    assert client.post(path, headers=admin, json={**approval, "version": 9}).status_code == 409
    before = client.get(f"{API}/leads", headers=admin).json()
    assert next(item for item in before if item["booking_id"] == booked["id"])["stage"] == "booked"
    assert booked["id"] not in {item["booking_id"] for item in client.get(f"{API}/leads", headers=outside).json()}
    result = client.post(path, headers=admin, json=approval)
    assert result.status_code == 200, result.text
    assert result.json()["status"] == "cancelled"
    assert client.post(path, headers=admin, json=approval).json() == result.json()
    leads = client.get(f"{API}/leads", headers=admin).json()
    assert next(item for item in leads if item["booking_id"] == booked["id"])["stage"] == "cancelled"
    assert any(item["email"] == data["email"] for item in client.get(f"{API}/customers", headers=admin).json())
    reserve(client, public_url, public, data)


def test_schedule_settings_require_manager_and_current_version(client):
    admin = authorize(client)
    operator = authorize(client, role="operator")
    settings = client.get(f"{API}/settings", headers=admin).json()
    service = settings["services"][0]
    changes = {"version": service["version"], "name": service["name"], "duration_minutes": service["duration_minutes"]}
    path = f"{API}/settings/services/{service['id']}"
    assert client.patch(path, headers=operator, json=changes).status_code == 403
    assert client.patch(path, headers=admin, json=changes).json()["version"] == service["version"] + 1
    assert client.patch(path, headers=admin, json=changes).status_code == 409
    schedule = settings["schedule"][0]
    path = f"{API}/settings/resources/{schedule['resource_id']}/hours/{schedule['weekday']}"
    assert client.patch(path, headers=admin, json={
        "version": schedule["version"], "opens": schedule["opens"], "closes": schedule["closes"],
    }).json()["version"] == schedule["version"] + 1


def test_membership_edit_is_tenant_scoped_versioned_and_keeps_an_admin(client):
    admin = authorize(client)
    viewer = authorize(client, role="viewer")
    hotel = authorize(client, "hospitality")
    path = f"{API}/settings/memberships"
    assert client.get(path, headers=viewer).status_code == 403
    members = client.get(path, headers=admin).json()
    assert len(members) == 4
    current_admin = next(member for member in members if member["role"] == "admin")
    owner_path = f"{path}/{current_admin['user_id']}"
    request = {"role": "viewer", "last_updated": current_admin["updated_at"]}
    assert client.patch(owner_path, headers=admin, json=request).status_code == 409
    assert client.patch(owner_path, headers=hotel, json=request).status_code == 404
    member = next(member for member in members if member["role"] == "viewer")
    member_path = f"{path}/{member['user_id']}"
    changes = {"role": "operator", "last_updated": member["updated_at"]}
    updated = client.patch(member_path, headers=admin, json=changes)
    assert updated.status_code == 200, updated.text
    try:
        assert client.get(f"{API}/staff/me", headers=viewer).json()["role"] == "operator"
        assert client.patch(member_path, headers=admin, json=changes).status_code == 409
    finally:
        restored = client.patch(member_path, headers=admin, json={
            "role": "viewer", "last_updated": updated.json()["updated_at"],
        })
        assert restored.status_code == 200, restored.text
