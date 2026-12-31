import math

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


def test_valhalla_matrix_to_one_destination():
    body = {"sources_to_targets": [[{"distance": 3.2, "time": 300}],
                                   [{"distance": 9.0, "time": 600}]]}  # fmt: skip
    legs = ValhallaRouter(mock_client(200, body), "http://v", 2.0).legs_to([PARIS, PARIS], LYON)
    assert legs == [Leg(km=3.2, minutes=5.0), Leg(km=9.0, minutes=10.0)]


def test_unreachable_cell_becomes_an_infinite_leg():
    body = {"sources_to_targets": [[{"distance": None, "time": None}]]}
    [leg] = ValhallaRouter(mock_client(200, body), "http://v", 2.0).legs_from(PARIS, [LYON])
    assert math.isinf(leg.km) and math.isinf(leg.minutes)


def test_no_target_means_no_request():
    seen = []
    router = ValhallaRouter(mock_client(200, {}, seen), "http://v", 2.0)
    assert router.legs_from(PARIS, []) == [] and router.legs_to([], LYON) == []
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
    assert router.legs_to([LYON], PARIS)[0].km == pytest.approx(r.leg.km)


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
    assert len(router.legs_to([LYON], PARIS)) == 1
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
    router.legs_to([PARIS], LYON)
    assert len(seen) == 1
