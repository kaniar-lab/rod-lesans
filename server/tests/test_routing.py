import json
import math
from pathlib import Path

import httpx
import pytest

from rodlesans.models import LatLon
from rodlesans.routing import (
    CrowFlightRouter,
    FallbackRouter,
    Leg,
    RoutingError,
    ValhallaRouter,
)

PARIS, LYON = LatLon(lat=48.8566, lon=2.3522), LatLon(lat=45.7640, lon=4.8357)
MELUN = LatLon(lat=48.5397, lon=2.6608)
REAL = Path(__file__).parent / "fixtures" / "valhalla"


def real(name):
    """Une vraie réponse de Valhalla, relevée le 31 décembre 2026 sur valhalla1.openstreetmap.de."""
    return json.loads((REAL / name).read_text("utf-8"))


def mock_client(status, body, seen=None):
    def handler(request):
        if seen is not None:
            seen.append(request)
        return httpx.Response(status, json=body)

    return httpx.Client(transport=httpx.MockTransport(handler))


def timeout_client():
    def handler(request):
        raise httpx.ReadTimeout("trop long", request=request)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_valhalla_route_is_parsed():
    body = {"trip": {"summary": {"length": 465.2, "time": 16200},
                     "legs": [{"shape": "_izlhA~rlgdF"}]}}  # fmt: skip
    seen = []
    r = ValhallaRouter(mock_client(200, body, seen), "http://v", 2.0).route(PARIS, LYON)
    assert r.leg == Leg(km=465.2, minutes=270.0) and r.approximate is False
    assert r.line == [LatLon(lat=38.5, lon=-120.2)]
    assert seen[0].url == "http://v/route" and b'"auto"' in seen[0].content


def test_valhalla_matrix_from_one_origin():
    body = {"sources_to_targets": [[{"distance": 3.2, "time": 300},
                                    {"distance": 9.0, "time": 600}]]}  # fmt: skip
    legs = ValhallaRouter(mock_client(200, body), "http://v", 2.0).legs_from(PARIS, [LYON, LYON])
    assert legs == [Leg(km=3.2, minutes=5.0), Leg(km=9.0, minutes=10.0)]


def test_unreachable_cell_becomes_an_infinite_leg():
    body = {"sources_to_targets": [[{"distance": None, "time": None}]]}
    [leg] = ValhallaRouter(mock_client(200, body), "http://v", 2.0).legs_from(PARIS, [LYON])
    assert math.isinf(leg.km) and math.isinf(leg.minutes)


def test_no_target_means_no_request():
    seen = []
    router = ValhallaRouter(mock_client(200, {}, seen), "http://v", 2.0)
    assert router.legs_from(PARIS, []) == [] and router.vias([]) == []
    assert seen == []


def test_valhalla_failures_raise_routing_error():
    with pytest.raises(RoutingError):
        ValhallaRouter(mock_client(503, {}), "http://v", 2.0).route(PARIS, LYON)
    with pytest.raises(RoutingError):
        ValhallaRouter(timeout_client(), "http://v", 2.0).route(PARIS, LYON)
    with pytest.raises(RoutingError):  # réponse 200 mais sans le contenu attendu
        ValhallaRouter(mock_client(200, {"error": "x"}), "http://v", 2.0).route(PARIS, LYON)
    with pytest.raises(RoutingError):  # matrice de la mauvaise taille
        ValhallaRouter(mock_client(200, {"sources_to_targets": [[]]}), "http://v", 2.0).legs_from(
            PARIS, [LYON]
        )


def test_crow_flight_router_is_approximate():
    router = CrowFlightRouter()
    r = router.route(PARIS, LYON)
    assert r.approximate is True and router.approximate is True
    assert r.leg.km == pytest.approx(392 * 1.3, abs=5)
    assert r.leg.minutes == pytest.approx(r.leg.km)  # 60 km/h
    assert r.line == [PARIS, LYON]
    assert len(router.legs_from(PARIS, [LYON, PARIS])) == 2
    [(to_station, onward)] = router.vias([(PARIS, MELUN, LYON)])
    assert to_station.km == pytest.approx(41 * 1.3, abs=3) and onward.km > to_station.km


def test_fallback_uses_valhalla_when_it_answers():
    body = {"trip": {"summary": {"length": 465.2, "time": 16200}, "legs": [{"shape": ""}]}}
    router = FallbackRouter(ValhallaRouter(mock_client(200, body), "http://v", 2.0),
                            CrowFlightRouter())  # fmt: skip
    assert router.route(PARIS, LYON).approximate is False
    assert router.approximate is False


def test_fallback_switches_when_valhalla_fails():
    router = FallbackRouter(ValhallaRouter(mock_client(503, {}), "http://v", 2.0),
                            CrowFlightRouter())  # fmt: skip
    assert router.route(PARIS, LYON).approximate is True
    assert router.approximate is True


def test_fallback_switches_on_timeout():
    router = FallbackRouter(ValhallaRouter(timeout_client(), "http://v", 2.0), CrowFlightRouter())
    assert len(router.legs_from(PARIS, [LYON])) == 1
    assert len(router.vias([(PARIS, MELUN, LYON)])) == 1
    assert router.approximate is True


def test_after_one_failure_the_fallback_stops_asking_valhalla():
    """Revue finale : un Valhalla qui ne répond pas ne doit coûter qu'un seul délai par requête.

    Sinon trois appels (trajet, aller, retour) à 2 s chacun font dépasser les 3 secondes promises.
    """
    seen = []
    router = FallbackRouter(ValhallaRouter(mock_client(503, {}, seen), "http://v", 2.0),
                            CrowFlightRouter())  # fmt: skip
    router.route(PARIS, LYON)
    router.legs_from(PARIS, [LYON])
    router.vias([(PARIS, MELUN, LYON)])
    assert len(seen) == 1


# --- Contre de vraies réponses de Valhalla -----------------------------------------


def test_real_route_through_a_station_is_parsed():
    seen = []
    router = ValhallaRouter(mock_client(200, real("route_via.json"), seen), "http://v", 2.0)
    [(to_station, onward)] = router.vias([(PARIS, MELUN, LYON)])
    assert to_station.km == 18.319 and to_station.minutes == pytest.approx(16.05, abs=0.01)
    assert onward.km == 21.725 and onward.minutes == pytest.approx(18.21, abs=0.01)
    sent = json.loads(seen[0].content)
    assert seen[0].url == "http://v/route" and len(sent["locations"]) == 3
    assert sent["locations"][1] == {"lat": MELUN.lat, "lon": MELUN.lon}


def test_real_matrix_is_parsed():
    router = ValhallaRouter(mock_client(200, real("matrix_one_to_two.json")), "http://v", 2.0)
    legs = router.legs_from(PARIS, [MELUN, LYON])
    assert [leg.km for leg in legs] == [33.202, 50.918]
    assert legs[0].minutes == pytest.approx(33.32, abs=0.01)


def test_real_distance_limit_error_raises_routing_error():
    """Valhalla refuse une matrice dont les points sont trop éloignés (erreur 154)."""
    router = ValhallaRouter(mock_client(400, real("matrix_too_far.json")), "http://v", 2.0)
    with pytest.raises(RoutingError):
        router.legs_from(PARIS, [LYON])


def test_requests_name_the_app_and_ask_for_no_spoken_instructions():
    seen = []
    router = ValhallaRouter(mock_client(200, real("route_via.json"), seen), "http://v", 2.0)
    router.vias([(PARIS, MELUN, LYON)])
    router.route(PARIS, LYON)
    assert json.loads(seen[0].content)["directions_type"] == "none"
    assert json.loads(seen[1].content)["directions_type"] == "maneuvers"  # pour les durées
    assert all(r.headers["user-agent"].startswith("rod-lesans/") for r in seen)


def test_real_long_route_gives_a_time_profile():
    """Le long d'un trajet, la vitesse change : 27 km/h en ville, 110 sur l'autoroute."""
    router = ValhallaRouter(mock_client(200, real("route_long.json")), "http://v", 2.0)
    r = router.route(PARIS, LYON)
    assert r.leg.km == 466.75 and r.leg.minutes == pytest.approx(285.1, abs=0.1)
    assert r.profile[0] == (0.0, 0.0)
    assert r.profile[-1][0] == pytest.approx(466.75, abs=0.05)
    assert r.profile[-1][1] == pytest.approx(285.1, abs=0.1)
    kms = [km for km, _ in r.profile]
    assert kms == sorted(kms) and len(r.profile) == 30  # 29 manœuvres
    slow_start = next(minutes for km, minutes in r.profile if km >= 4.0)
    assert slow_start == pytest.approx(8.5, abs=0.2)  # 4,3 km en 8,5 min : la sortie de ville


def test_route_without_maneuvers_has_no_profile():
    body = {"trip": {"summary": {"length": 465.2, "time": 16200}, "legs": [{"shape": ""}]}}
    assert ValhallaRouter(mock_client(200, body), "http://v", 2.0).route(PARIS, LYON).profile == []


def test_vias_keep_the_order_of_the_stations():
    def handler(request):
        middle = json.loads(request.content)["locations"][1]["lat"]
        leg = {"summary": {"length": middle, "time": 60}}
        return httpx.Response(200, json={"trip": {"legs": [leg, leg]}})

    router = ValhallaRouter(httpx.Client(transport=httpx.MockTransport(handler)), "http://v", 2.0)
    stations = [LatLon(lat=40 + i, lon=2) for i in range(12)]
    legs = router.vias([(PARIS, s, LYON) for s in stations])
    assert [to_station.km for to_station, _ in legs] == [40.0 + i for i in range(12)]


def test_one_failed_via_fails_the_batch():
    def handler(request):
        middle = json.loads(request.content)["locations"][1]["lat"]
        if middle == 41:
            return httpx.Response(500)
        leg = {"summary": {"length": 1.0, "time": 60}}
        return httpx.Response(200, json={"trip": {"legs": [leg, leg]}})

    router = ValhallaRouter(httpx.Client(transport=httpx.MockTransport(handler)), "http://v", 2.0)
    with pytest.raises(RoutingError):
        router.vias([(PARIS, LatLon(lat=40 + i, lon=2), LYON) for i in range(3)])


def test_via_answer_without_two_legs_raises():
    body = {"trip": {"legs": [{"summary": {"length": 1.0, "time": 60}}]}}
    with pytest.raises(RoutingError):
        ValhallaRouter(mock_client(200, body), "http://v", 2.0).vias([(PARIS, MELUN, LYON)])


# --- Budget de temps : une réponse en moins de 3 secondes, quoi que fasse Valhalla ---


class FakeClock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def test_each_call_gets_only_the_time_left_in_the_budget():
    seen, clock = [], FakeClock()
    body = {"trip": {"summary": {"length": 1.0, "time": 60}, "legs": [{"shape": ""}]}}
    client = mock_client(200, body, seen)
    router = ValhallaRouter(client, "http://v", 2.0, budget_s=2.5, clock=clock)
    router.route(PARIS, LYON)
    assert seen[0].extensions["timeout"]["read"] == 2.0  # le délai habituel
    clock.now += 1.8  # l'itinéraire a pris 1,8 s : il reste 0,7 s
    router.route(PARIS, LYON)
    assert seen[1].extensions["timeout"]["read"] == pytest.approx(0.7)


def test_once_the_budget_is_spent_valhalla_is_not_asked_anymore():
    seen, clock = [], FakeClock()
    router = ValhallaRouter(mock_client(200, {}, seen), "http://v", 2.0, budget_s=2.5, clock=clock)
    clock.now += 2.6
    with pytest.raises(RoutingError):
        router.vias([(PARIS, MELUN, LYON)])
    with pytest.raises(RoutingError):
        router.legs_from(PARIS, [MELUN])
    assert seen == []


def test_without_budget_the_usual_timeout_applies():
    seen, clock = [], FakeClock()
    body = {"trip": {"summary": {"length": 1.0, "time": 60}, "legs": [{"shape": ""}]}}
    router = ValhallaRouter(mock_client(200, body, seen), "http://v", 2.0, clock=clock)
    clock.now += 500
    router.route(PARIS, LYON)
    assert seen[0].extensions["timeout"]["read"] == 2.0
