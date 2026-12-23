"""Run the synthetic live-model gate against a running, configured NEXUS API."""
from datetime import datetime, timedelta
import os
from time import perf_counter
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx


def send(client, method, path, **options):
    response = client.request(method, path, **options)
    response.raise_for_status()
    return response.json()


def main():
    endpoint = os.getenv("NEXUS_API_URL", "http://127.0.0.1:8000") + "/api/v1"
    with httpx.Client(base_url=endpoint, timeout=40, trust_env=False) as client:
        provider = send(client, "GET", "/model-status")
        assert provider["status"] == "configured", provider
        session = send(client, "POST", "/public/sessions", json={"workspace": "auto"})
        path = f"/public/sessions/{session['id']}"
        client.headers["Authorization"] = "Bearer " + session["access_token"]
        started = perf_counter()
        result = send(client, "POST", path + "/messages", json={
            "text": "Is the local shuttle complimentary, and what distance does the shuttle cover?",
        })
        answer = result["assistant"]
        assert answer["author"] == "assistant" and answer["citations"], answer
        assert "complimentary" in answer["body"] and "five kilometres" in answer["body"], answer
        assert answer["citations"][0]["version"] == 2
        print(f"PASS live grounded answer ({perf_counter() - started:.2f}s): {answer['body']}")

        result = send(client, "POST", path + "/messages", json={
            "text": "I want to book an oil and filter service appointment.",
        })
        assert result["assistant"]["action"] == "open_booking", result
        assert send(client, "GET", path + "/bookings") == []
        services = send(client, "GET", path + "/services")
        service = next(item for item in services if item["slug"] == "oil-service")
        day = datetime.now(ZoneInfo(session["workspace"]["timezone"])).date() + timedelta(days=3)
        for attempt in range(1, 6):
            slots = send(client, "GET", path + "/availability",
                         params={"service_id": service["id"], "start": day, "end": day})
            if slots:
                break
            day += timedelta(days=1)
        assert slots, "Synthetic workspace has no available slot"
        hold = send(client, "POST", path + "/holds", json={
            "service_id": service["id"], "resource_id": slots[0]["resource_id"], "starts_at": slots[0]["starts_at"],
            "email": f"grounding-{uuid4().hex[:8]}@example.test", "consent": True,
        })
        assert send(client, "GET", path + "/bookings") == []
        confirmed = send(client, "POST", path + "/confirmations/" + hold["confirmation_token"], json={"approved": True})
        assert send(client, "GET", path + "/bookings") == [confirmed]
        print("PASS live booking proposal leaves confirmation to the customer; confirmed booking persisted")


if __name__ == "__main__":
    main()
