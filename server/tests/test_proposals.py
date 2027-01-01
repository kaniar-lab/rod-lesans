import math

import pytest
from fakes import (
    CAR,
    LYON,
    NOW,
    PARIS,
    FakeRepo,
    idf_stations,
    north_west_of_paris,
    on_route,
    station,
)

from rodlesans.geo import haversine_km
from rodlesans.models import DayHours, Gauge, OpeningHours, Remaining
from rodlesans.proposals import ProposalRequest, build_proposals
from rodlesans.routing import CrowFlightRouter, Leg, Route, RoutingError

CLOSED_ALL_WEEK = OpeningHours(
    always_open=False, days={d: DayHours(closed=True, slots=[]) for d in range(1, 8)}
)


class ExactRouter(CrowFlightRouter):
    """Comme le routeur à vol d'oiseau, mais se présente comme exact."""

    approximate = False

    def route(self, origin, dest):
        return super().route(origin, dest).model_copy(update={"approximate": False})


def request(remaining, destination=LYON, position=PARIS):
    return ProposalRequest(position=position, destination=destination, vehicle=CAR,
                           remaining=remaining)  # fmt: skip


HALF = Remaining(kind="gauge", value=Gauge.HALF)  # 312,5 km, dont 265,6 km sûrs
QUARTER = Remaining(kind="gauge", value=Gauge.QUARTER)  # 104,2 km, dont 74,2 km sûrs
EMPTY = Remaining(kind="km", value=0)


@pytest.fixture
def idf_repo():
    return FakeRepo(idf_stations())


def ids(result):
    return [p.station.id for p in result.proposals]


def test_three_proposals_ranked_by_real_cost(idf_repo):
    res = build_proposals(request(HALF), idf_repo, CrowFlightRouter(), NOW)
    assert ids(res) == [3, 2, 1]
    costs = [p.proposal.real_cost for p in res.proposals]
    assert costs == sorted(costs)
    assert res.reason is None and res.autonomy.safe_range_km == pytest.approx(265.6, abs=0.1)


def test_no_proposal_is_out_of_range(idf_repo):
    res = build_proposals(request(QUARTER), idf_repo, CrowFlightRouter(), NOW)
    assert res.proposals
    assert all(p.proposal.distance_km <= res.autonomy.safe_range_km for p in res.proposals)
    assert 2 not in ids(res)  # dans le couloir, mais à 101 km par la route


def test_station_in_corridor_but_too_far_by_road_is_dropped(idf_repo):
    assert 4 not in ids(build_proposals(request(HALF), idf_repo, CrowFlightRouter(), NOW))


def test_closed_station_is_dropped_unknown_hours_kept():
    repo = FakeRepo([station(1, north_west_of_paris(3), 1.60, hours=CLOSED_ALL_WEEK),
                     station(2, north_west_of_paris(4), 1.90)])  # fmt: skip
    res = build_proposals(request(HALF, destination=None), repo, CrowFlightRouter(), NOW)
    assert ids(res) == [2]
    assert res.proposals[0].open_at_arrival is None


def test_opening_is_checked_at_arrival_time_not_now():
    from datetime import time

    opens_soon = OpeningHours(  # ouvre jeudi à 13 h 03 ; on y arrive à 13 h 05 environ
        always_open=False, days={4: DayHours(closed=False, slots=[(time(13, 3), time(20, 0))])}
    )
    repo = FakeRepo([station(1, north_west_of_paris(4), 1.60, hours=opens_soon)])
    res = build_proposals(request(HALF, destination=None), repo, CrowFlightRouter(), NOW)
    assert ids(res) == [1] and res.proposals[0].open_at_arrival is True


def test_only_closed_stations_gives_its_own_reason():
    repo = FakeRepo([station(1, north_west_of_paris(3), 1.60, hours=CLOSED_ALL_WEEK)])
    res = build_proposals(request(HALF, destination=None), repo, CrowFlightRouter(), NOW)
    assert res.proposals == [] and res.reason == "aucune_station_ouverte"


def test_corridor_widens_until_three_candidates():
    repo = FakeRepo([station(i, on_route(f, side_km=8), 1.70 + i / 100)
                     for i, f in ((1, 0.1), (2, 0.2), (3, 0.3))])  # fmt: skip
    res = build_proposals(request(HALF), repo, CrowFlightRouter(), NOW)
    assert len(res.proposals) == 3
    assert repo.corridors_asked == [5, 10]


def test_corridor_stops_at_20_km_with_what_it_found():
    repo = FakeRepo([station(1, on_route(0.1, side_km=15), 1.70)])
    res = build_proposals(request(HALF), repo, CrowFlightRouter(), NOW)
    assert ids(res) == [1] and repo.corridors_asked == [5, 10, 20]


def test_empty_base_gives_reason_not_error():
    res = build_proposals(request(HALF), FakeRepo([]), CrowFlightRouter(), NOW)
    assert res.proposals == [] and res.reason == "aucune_station_a_portee"


def test_urgent_mode_returns_nearest_even_if_beyond_margin(idf_repo):
    res = build_proposals(request(EMPTY, destination=None), idf_repo, CrowFlightRouter(), NOW)
    assert res.autonomy.urgent is True
    assert ids(res) == [7, 8]  # la plus proche d'abord, même plus chère
    assert idf_repo.radii_asked == [15]


def test_urgent_mode_with_a_destination_still_looks_around_the_car(idf_repo):
    res = build_proposals(request(EMPTY), idf_repo, CrowFlightRouter(), NOW)
    assert ids(res) == [7, 8] and idf_repo.corridors_asked == []


def test_without_destination_there_is_no_detour(idf_repo):
    res = build_proposals(request(HALF, destination=None), idf_repo, CrowFlightRouter(), NOW)
    assert ids(res) == [8, 7]  # la moins chère d'abord
    assert all(p.proposal.detour_km == 0 and p.proposal.detour_min == 0 for p in res.proposals)
    assert res.proposals[0].proposal.distance_km == pytest.approx(9 * 1.3, abs=0.2)
    assert idf_repo.radii_asked == [15]


def test_search_radius_never_exceeds_safe_range():
    repo = FakeRepo([])
    short = Remaining(kind="km", value=40)  # 10 km sûrs
    build_proposals(request(short, destination=None), repo, CrowFlightRouter(), NOW)
    assert repo.radii_asked == [10]


def test_approximate_flag_follows_router(idf_repo):
    assert build_proposals(request(HALF), idf_repo, CrowFlightRouter(), NOW).approximate is True
    assert build_proposals(request(HALF), idf_repo, ExactRouter(), NOW).approximate is False


def test_detour_is_never_negative(idf_repo):
    res = build_proposals(request(HALF), idf_repo, CrowFlightRouter(), NOW)
    assert all(p.proposal.detour_km >= 0 and p.proposal.detour_min >= 0 for p in res.proposals)


def test_station_unreachable_by_road_is_dropped_even_when_urgent(idf_repo):
    class IslandRouter(CrowFlightRouter):
        def legs_from(self, origin, targets):
            legs = super().legs_from(origin, targets)
            return [Leg(km=math.inf, minutes=math.inf), *legs[1:]]

    res = build_proposals(request(EMPTY, destination=None), idf_repo, IslandRouter(), NOW)
    assert len(res.proposals) == 1
    assert all(math.isfinite(p.proposal.distance_km) for p in res.proposals)


def test_only_the_six_best_candidates_are_refined_by_the_router():
    class CountingRouter(CrowFlightRouter):
        refined = 0

        def vias(self, triples):
            CountingRouter.refined = len(triples)
            return super().vias(triples)

    repo = FakeRepo([station(i, on_route(0.01 * i), 1.50 + i / 1000) for i in range(1, 31)])
    res = build_proposals(request(HALF), repo, CountingRouter(), NOW)
    assert CountingRouter.refined == 6 and len(res.proposals) == 3


def test_around_the_car_distances_are_asked_for_twenty_stations_at_most():
    class CountingRouter(CrowFlightRouter):
        asked = 0

        def legs_from(self, origin, targets):
            CountingRouter.asked = len(targets)
            return super().legs_from(origin, targets)

    repo = FakeRepo(
        [station(i, north_west_of_paris(1 + i / 10), 1.50 + i / 1000) for i in range(1, 31)]
    )
    res = build_proposals(request(HALF, destination=None), repo, CountingRouter(), NOW)
    assert CountingRouter.asked == 20 and len(res.proposals) == 3


class LimitedRouter(ExactRouter):
    """Comme le vrai Valhalla : refuse tout calcul entre des points éloignés de plus de 150 km."""

    LIMIT_KM = 150

    def _check(self, a, b):
        if haversine_km(a, b) > self.LIMIT_KM:
            raise RoutingError("Path distance exceeds the max distance limit")

    def legs_from(self, origin, targets):
        for t in targets:
            self._check(origin, t)
        return super().legs_from(origin, targets)

    def vias(self, triples):
        for a, s, b in triples:
            self._check(a, s)
            self._check(s, b)
        return super().vias(triples)


def test_a_long_trip_only_asks_the_router_for_short_hops(idf_repo):
    """Bug du 31/12/2026, trouvé contre un vrai Valhalla.

    On demandait la distance de chaque station jusqu'à la destination (des centaines de km).
    Valhalla refuse ces calculs : chaque long trajet retombait sur des distances approximatives.
    """
    res = build_proposals(request(HALF), idf_repo, LimitedRouter(), NOW)
    assert ids(res) == [3, 2, 1] and res.approximate is False


def test_urgent_trip_also_stays_within_the_router_limit(idf_repo):
    res = build_proposals(request(EMPTY), idf_repo, LimitedRouter(), NOW)
    assert ids(res) == [7, 8] and res.approximate is False


def test_station_on_the_route_costs_no_detour_and_one_aside_costs_a_local_one():
    repo = FakeRepo([station(1, on_route(0.2), 1.80), station(2, on_route(0.3, side_km=8), 1.70)])
    res = build_proposals(request(HALF), repo, CrowFlightRouter(), NOW)
    by_id = {p.station.id: p.proposal for p in res.proposals}
    assert by_id[1].detour_km == pytest.approx(0, abs=0.2)
    assert 4 < by_id[2].detour_km < 9  # quitter la route sur 8 km puis la rejoindre plus loin
    assert by_id[2].detour_min > 0


def test_distance_to_a_station_follows_the_route(idf_repo):
    res = build_proposals(request(HALF), idf_repo, CrowFlightRouter(), NOW)
    by_id = {p.station.id: p.proposal for p in res.proposals}
    assert by_id[3].distance_km == pytest.approx(0.40 * 391.5 * 1.3, abs=3)  # 204 km par la route


def test_savings_compare_with_the_first_station_on_the_route(idf_repo):
    res = build_proposals(request(HALF), idf_repo, CrowFlightRouter(), NOW)
    by_id = {p.station.id: p.proposal for p in res.proposals}
    assert by_id[1].savings == 0  # à 20 km de Paris : la première sur la route
    assert by_id[3].savings == pytest.approx((1.85 - 1.70) * 31.25, abs=0.05)
    assert by_id[3].savings > by_id[2].savings > 0


def test_detour_minutes_use_the_real_speed_of_that_part_of_the_trip():
    """Trouvé contre un vrai Valhalla : à la vitesse moyenne du trajet (autoroute comprise),
    un passage par une station de sortie de ville affichait 20 minutes de détour au lieu de 0."""

    class SlowStartRouter(CrowFlightRouter):
        def route(self, origin, dest):
            r = super().route(origin, dest)
            # Les 50 premiers km prennent 2 heures (ville), le reste file à 130 km/h.
            total_min = 120.0 + (r.leg.km - 50.0) / 130 * 60
            profile = [(0.0, 0.0), (50.0, 120.0), (r.leg.km, total_min)]
            return Route(
                leg=Leg(km=r.leg.km, minutes=total_min),
                line=r.line,
                approximate=True,
                profile=profile,
            )

    repo = FakeRepo([station(1, on_route(0.05), 1.80)])  # à 26 km par la route, dessus
    [p] = build_proposals(request(HALF), repo, SlowStartRouter(), NOW).proposals
    assert p.proposal.detour_min == 0


def test_value_of_time_is_an_option_of_the_request():
    stations = [station(1, on_route(0.2), 1.80), station(2, on_route(0.3, side_km=8), 1.70)]
    plain = build_proposals(request(HALF), FakeRepo(stations), CrowFlightRouter(), NOW)
    assert ids(plain) == [2, 1]  # 10 centimes de moins valent bien 6 km de détour
    hurried = request(HALF).model_copy(update={"time_value_eur_per_hour": 30.0})
    timed = build_proposals(hurried, FakeRepo(stations), CrowFlightRouter(), NOW)
    assert ids(timed) == [1, 2]  # mais pas 6 minutes, pour qui compte son temps à 30 €/h
    assert timed.proposals[1].proposal.time_cost > 2
