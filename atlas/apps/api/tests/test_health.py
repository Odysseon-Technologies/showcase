from fastapi.testclient import TestClient

from app import __version__
from app.main import app

client = TestClient(app)


def test_health_endpoint() -> None:
    """The /api/v1/health endpoint must return status ok and the package version."""
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    json_body = response.json()
    assert json_body["status"] == "ok"
    # The version is defined in app/__init__.py; ensure it matches.
    assert json_body["version"] == __version__
