from datetime import datetime
from zoneinfo import ZoneInfo

from conftest import authorize
from test_scheduling import start


def test_tenant_scoped_analytics_and_evaluation(client):
    auto = authorize(client)
    hotel = authorize(client, "hospitality")
    public_url, public = start(client)
    path = "/api/v1/analytics"
    day = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    params = {"start": day, "end": day}
    before = client.get(path, params=params, headers=auto).json()
    hotel_day = datetime.now(ZoneInfo("Europe/London")).date()
    hotel_params = {"start": hotel_day, "end": hotel_day}
    hotel_before = client.get(path, params=hotel_params, headers=hotel).json()
    assert client.post(public_url + "/messages", headers=public,
                       json={"text": "Talk to a person please"}).status_code == 200
    after = client.get(path, params=params, headers=auto).json()
    assert after["measures"]["new_enquiries"] == before["measures"]["new_enquiries"] + 1
    assert after["measures"]["escalation_requests"] == before["measures"]["escalation_requests"] + 1
    assert hotel_before == client.get(path, params=hotel_params, headers=hotel).json()
    assert client.get("/api/v1/evaluation", headers=auto).json() == []
    assert client.get(path, params=params, headers=public).status_code == 401


def test_sse_stream_has_progress_and_persisted_result(client, monkeypatch):
    monkeypatch.setenv("MODEL_PROVIDER", "disabled")
    public_url, public = start(client)
    response = client.post(public_url + "/messages/stream", headers=public, json={"text": "When are appointments?"})
    assert response.status_code == 200
    assert response.headers["Content-Type"].startswith("text/event-stream")
    assert response.text.startswith("event: accepted\n")
    assert "event: result\n" in response.text
    assert '"model_disabled"' in response.text
    assert len(client.get(public_url + "/events", headers=public).json()["messages"]) == 2
