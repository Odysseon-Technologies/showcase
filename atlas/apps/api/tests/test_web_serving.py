from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.main import app, serve_web


def test_security_headers_are_on_every_answer():
    client = TestClient(app)
    health = client.get("/api/v1/health")
    assert health.headers["x-content-type-options"] == "nosniff"
    policy = health.headers["content-security-policy"]
    assert "default-src 'none'" in policy and "unsafe" not in policy and "http" not in policy  # our own files only
    assert health.headers["cache-control"] == "no-store"
    assert client.get("/api/v1/skus").headers["x-frame-options"] == "DENY"  # errors too
    assert "content-security-policy" not in client.get("/api/v1/docs").headers


def test_web_app_files_and_addresses(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "a.js").write_text("js")
    (tmp_path / "index.html").write_text("shell")
    (tmp_path / "favicon.svg").write_text("<svg/>")
    (tmp_path.parent / "secret.txt").write_text("secret")
    site = FastAPI()
    serve_web(site, tmp_path)
    client = TestClient(site)
    assert [client.get(p).text for p in ("/", "/planner", "/favicon.svg", "/assets/a.js")] == ["shell", "shell", "<svg/>", "js"]
    assert client.get("/api/v1/unknown").status_code == 404
    assert client.get("/planner").headers["cache-control"] == "no-cache"  # an old page would ask for files that are gone
    assert "immutable" in client.get("/assets/a.js").headers["cache-control"]
    for path in ("/../secret.txt", "/%2e%2e/secret.txt", "/assets/../../secret.txt", "/assets/%2e%2e/%2e%2e/secret.txt"):
        assert "secret" not in client.get(path).text
