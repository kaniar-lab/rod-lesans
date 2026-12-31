from fastapi.testclient import TestClient

from rodlesans.api import app


def test_health_answers():
    r = TestClient(app).get("/v1/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
