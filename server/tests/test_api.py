import logging

import psycopg
import pytest
from fakes import LYON, NOW, PARIS, FakeRepo, idf_stations
from fastapi.testclient import TestClient

from rodlesans.api import app, get_now, get_repo, get_router
from rodlesans.routing import CrowFlightRouter

BODY = {
    "position": {"lat": PARIS.lat, "lon": PARIS.lon},
    "destination": {"lat": LYON.lat, "lon": LYON.lon},
    "vehicle": {"fuel": "E10", "tank_l": 50, "consumption_l_100km": 6},
    "remaining": {"kind": "gauge", "value": "HALF"},
}


NEARBY = {"position": {"lat": PARIS.lat, "lon": PARIS.lon}, "radius_km": 10, "fuel": "E10"}


def make_client(repo):
    app.dependency_overrides[get_repo] = lambda: repo
    app.dependency_overrides[get_router] = lambda: CrowFlightRouter()
    app.dependency_overrides[get_now] = lambda: NOW
    return TestClient(app)


@pytest.fixture
def client():
    yield make_client(FakeRepo(idf_stations()))
    app.dependency_overrides.clear()


@pytest.fixture
def client_empty_base():
    yield make_client(FakeRepo([]))
    app.dependency_overrides.clear()


def test_proposals_endpoint_returns_ranked_stations(client):
    r = client.post("/v1/proposals", json=BODY)
    assert r.status_code == 200
    body = r.json()
    assert [p["station"]["id"] for p in body["proposals"]] == [3, 2, 1]
    first = body["proposals"][0]
    expected = {"price", "price_age_h", "stale", "detour_km", "detour_min", "distance_km",
                "fill_cost", "detour_cost", "real_cost", "savings", "open_at_arrival"}  # fmt: skip
    assert expected <= set(first)
    assert {"id", "position", "address", "postcode", "city"} <= set(first["station"])
    assert body["approximate"] is True and body["reason"] is None
    assert body["autonomy"]["urgent"] is False
    assert body["autonomy"]["safe_range_km"] == pytest.approx(265.6, abs=0.1)


def test_every_answer_names_its_source_and_date(client):
    for r in (client.post("/v1/proposals", json=BODY),
              client.post("/v1/stations/nearby", json=NEARBY)):  # fmt: skip
        body = r.json()
        assert body["data_source"].startswith("Prix des carburants")
        assert body["data_date"] == "2026-12-31T11:00:00Z"


def test_empty_result_is_200_with_reason(client_empty_base):
    r = client_empty_base.post("/v1/proposals", json=BODY)
    assert r.status_code == 200
    assert r.json()["proposals"] == [] and r.json()["reason"] == "aucune_station_a_portee"
    assert r.json()["data_date"] is None


def test_request_without_destination_is_accepted(client):
    body = {k: v for k, v in BODY.items() if k != "destination"}
    r = client.post("/v1/proposals", json=body)
    assert r.status_code == 200 and [p["station"]["id"] for p in r.json()["proposals"]] == [8, 7]


@pytest.mark.parametrize(
    "change",
    [
        {"vehicle": {"fuel": "KEROSENE", "tank_l": 50, "consumption_l_100km": 6}},
        {"vehicle": {"fuel": "E10", "tank_l": -1, "consumption_l_100km": 6}},
        {"position": {"lat": 999, "lon": 2}},
        {"destination": {"lat": 45, "lon": -500}},
        {"remaining": {"kind": "gauge", "value": 12}},
        {"remaining": {"kind": "km", "value": -3}},
        {"position": None},
    ],
)
def test_bad_input_is_422_not_500(client, change):
    assert client.post("/v1/proposals", json={**BODY, **change}).status_code == 422


def test_garbage_body_is_422(client):
    assert client.post("/v1/proposals", content=b"pas du json").status_code == 422
    assert client.post("/v1/proposals", json=[1, 2]).status_code == 422


def test_stations_lists_what_is_around(client):
    r = client.post("/v1/stations/nearby", json=NEARBY)
    assert r.status_code == 200
    stations = r.json()["stations"]
    assert [s["id"] for s in stations] == [8, 7]
    assert stations[0]["price"] == 1.60 and stations[0]["price_age_h"] == 1.0
    assert stations[0]["stale"] is False and "open_now" in stations[0]


def test_stations_radius_defaults_to_10_km(client):
    body = {k: v for k, v in NEARBY.items() if k != "radius_km"}
    assert [s["id"] for s in client.post("/v1/stations/nearby", json=body).json()["stations"]] == [
        8,
        7,
    ]


@pytest.mark.parametrize(
    "change",
    [
        {"radius_km": 500},
        {"radius_km": 0},
        {"fuel": "CHARBON"},
        {"position": {"lat": 91, "lon": 2.6}},
        {"position": None},
    ],
)
def test_stations_rejects_bad_parameters(client, change):
    assert client.post("/v1/stations/nearby", json={**NEARBY, **change}).status_code == 422


def test_position_never_travels_in_a_url():
    """Une position dans une adresse finit dans les journaux des serveurs intermédiaires."""
    for route in app.routes:
        params = getattr(getattr(route, "dependant", None), "query_params", [])
        assert not {p.name for p in params} & {"lat", "lon", "latitude", "longitude"}, route.path


def test_database_down_is_503_not_500():
    def broken_repo():
        raise psycopg.OperationalError("connexion refusée")

    app.dependency_overrides[get_repo] = broken_repo
    app.dependency_overrides[get_router] = lambda: CrowFlightRouter()
    try:
        client = TestClient(app, raise_server_exceptions=False)
        for r in (client.post("/v1/proposals", json=BODY), client.get("/v1/health")):
            assert r.status_code == 503
            assert r.json() == {"detail": "base de données indisponible"}
    finally:
        app.dependency_overrides.clear()


def test_position_is_not_logged(client, caplog):
    with caplog.at_level(logging.DEBUG):
        client.post("/v1/proposals", json=BODY)
        client.post("/v1/stations/nearby", json=NEARBY)
    assert "48.8566" not in caplog.text and "2.3522" not in caplog.text


def test_value_of_time_is_optional_and_bounded(client):
    plain = client.post("/v1/proposals", json=BODY).json()
    assert all(p["time_cost"] == 0 for p in plain["proposals"])
    timed = client.post("/v1/proposals", json={**BODY, "time_value_eur_per_hour": 12})
    assert timed.status_code == 200 and "time_cost" in timed.json()["proposals"][0]
    for bad in (-1, 500, "beaucoup"):
        r = client.post("/v1/proposals", json={**BODY, "time_value_eur_per_hour": bad})
        assert r.status_code == 422
