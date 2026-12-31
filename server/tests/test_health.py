from datetime import timedelta

from fakes import NOW, FakeRepo, idf_stations
from fastapi.testclient import TestClient

from rodlesans.api import app, get_now, get_repo


def client_with(repo):
    app.dependency_overrides[get_repo] = lambda: repo
    app.dependency_overrides[get_now] = lambda: NOW
    return TestClient(app)


def teardown_function():
    app.dependency_overrides.clear()


def test_health_is_ok_when_the_feed_is_fresh():
    body = client_with(FakeRepo(idf_stations())).get("/v1/health").json()
    assert body["status"] == "ok" and body["feed_age_min"] == 4
    assert body["last_price_update"] is not None


def test_health_is_degraded_when_feed_is_old():
    repo = FakeRepo(idf_stations())
    repo.ingested_at = NOW - timedelta(hours=3)
    r = client_with(repo).get("/v1/health")
    assert r.status_code == 200
    assert r.json()["status"] == "degraded" and r.json()["feed_age_min"] == 180


def test_health_is_degraded_when_nothing_was_ever_imported():
    repo = FakeRepo([])
    repo.ingested_at = None
    body = client_with(repo).get("/v1/health").json()
    assert body == {"status": "degraded", "last_price_update": None, "feed_age_min": None}
