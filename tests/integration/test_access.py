from app.config import settings
from app.services.access import install_access
from fastapi import FastAPI
from fastapi.testclient import TestClient


def test_access(monkeypatch):
    monkeypatch.setattr(settings, "workspace_key", "test-secret")
    monkeypatch.setattr(settings, "secure_cookie", False)
    monkeypatch.setattr(settings, "writes_per_minute", 2)
    app = FastAPI()
    install_access(app)
    with TestClient(app) as c:
        assert c.get("/metrics").status_code == 401
        assert c.post("/api/v1/session", json={"key": "bad"}).status_code == 401
        assert c.post("/api/v1/session", json={"key": "test-secret"}).status_code == 200
        assert c.get("/metrics").status_code == 200
        assert c.post("/api/v1/session", json={"key": "test-secret"}).status_code == 429
