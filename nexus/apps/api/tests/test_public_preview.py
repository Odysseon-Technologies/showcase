from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from nexus.public_preview import ALLOWED_QUESTIONS, create_app


def test_public_preview_rejects_operator_routes_inputs_and_wrong_origins(tmp_path, monkeypatch, test_database):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<title>NEXUS preview</title>")
    monkeypatch.setenv("NEXUS_PREVIEW_ORIGIN", "https://preview.example.test")
    monkeypatch.setenv("NEXUS_PREVIEW_DIST", str(tmp_path))
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://preview@127.0.0.1/nexus_public_preview")
    monkeypatch.setenv("NEXUS_PREVIEW_EXPIRES", (datetime.now(UTC) + timedelta(hours=1)).isoformat())
    with TestClient(create_app(), base_url="https://preview.example.test") as client:
        assert client.get("/").status_code == 200
        details = client.get("/api/v1/preview").json()
        assert {question for collection in details["questions"].values() for question in collection} == ALLOWED_QUESTIONS
        assert client.get("/api/v1/staff/me").status_code == 404
        assert client.post("/api/v1/auth/login", json={}).status_code == 404
        assert client.get("/docs").status_code == 404
        session = "/api/v1/public/sessions/00000000-0000-0000-0000-000000000000"
        assert client.post(session + "/messages/stream", json={}).status_code == 404
        assert client.post(session + "/messages", json={"text": "custom text"}).status_code == 422
        assert client.post(session + "/holds", json={"email": "other@example.test"}).status_code == 422
        assert client.get("/", headers={"Origin": "https://unapproved.example.test"}).status_code == 403
        assert client.get("/", headers={"Host": "unapproved.example.test"}).status_code == 400
        for _ in range(2):
            assert client.post(session + "/messages", json={"text": []}).status_code == 422
        assert client.post(session + "/messages", json={"text": None}).status_code == 422
        assert client.post(session + "/messages", json={"text": None}).status_code == 429
