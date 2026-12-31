import math
from datetime import UTC, datetime, timedelta

import pytest

from rodlesans.geo import haversine_km
from rodlesans.models import (
    DayHours,
    Fuel,
    FuelPrice,
    Gauge,
    LatLon,
    OpeningHours,
    Remaining,
    Station,
    Vehicle,
)
from rodlesans.proposals import ProposalRequest, build_proposals
from rodlesans.routing import CrowFlightRouter, Leg
from rodlesans.stations_repo import StationRow

NOW = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)  # jeudi, 13 h à Paris
PARIS, LYON = LatLon(lat=48.8566, lon=2.3522), LatLon(lat=45.7640, lon=4.8357)
CAR = Vehicle(fuel=Fuel.E10, tank_l=50, consumption_l_100km=6.0)
CLOSED_ALL_WEEK = OpeningHours(
    always_open=False, days={d: DayHours(closed=True, slots=[]) for d in range(1, 8)}
)
KM_PER_DEG_LAT = 111.19


def on_route(fraction, side_km=0.0):
    """Un point à `fraction` du trajet Paris → Lyon, décalé de `side_km` sur le côté."""
    lat = PARIS.lat + fraction * (LYON.lat - PARIS.lat)
    lon = PARIS.lon + fraction * (LYON.lon - PARIS.lon)
    km_per_deg_lon = KM_PER_DEG_LAT * math.cos(math.radians(lat))
    dy, dx = (LYON.lat - PARIS.lat) * KM_PER_DEG_LAT, (LYON.lon - PARIS.lon) * km_per_deg_lon
    norm = math.hypot(dx, dy)
    return LatLon(lat=lat + side_km * dx / norm / KM_PER_DEG_LAT,
                  lon=lon - side_km * dy / norm / km_per_deg_lon)  # fmt: skip


def north_west_of_paris(km):
    return LatLon(lat=PARIS.lat + km * 0.7071 / KM_PER_DEG_LAT,
                  lon=PARIS.lon - km * 0.7071 / (KM_PER_DEG_LAT * 0.658))  # fmt: skip


def station(sid, position, price, hours=None, age_h=1):
    return Station(
        id=sid, position=position, address="", postcode="", city="", hours=hours,
        prices=[FuelPrice(fuel=Fuel.E10, price=price, updated_at=NOW - timedelta(hours=age_h),
                          out_of_stock=False)],
    )  # fmt: skip


def distance_to_line_km(p, line):
    """Distance d'un point à une ligne brisée, par échantillonnage fin (suffisant en test)."""
    best = min(haversine_km(p, q) for q in line)
    for a, b in zip(line, line[1:], strict=False):
        for i in range(1, 400):
            q = LatLon(lat=a.lat + (b.lat - a.lat) * i / 400, lon=a.lon + (b.lon - a.lon) * i / 400)
            best = min(best, haversine_km(p, q))
    return best


class FakeRepo:
    def __init__(self, stations):
        self.stations = stations
        self.corridors_asked = []
        self.radii_asked = []

    def _rows(self, keep):
        rows = [StationRow(station=s, price=s.prices[0]) for s in self.stations if keep(s)]
        return sorted(rows, key=lambda r: (r.price.price, r.station.id))

    def near(self, center, radius_km, fuel):
        self.radii_asked.append(radius_km)
        return self._rows(lambda s: haversine_km(center, s.position) <= radius_km)

    def along(self, line, corridor_km, fuel):
        self.corridors_asked.append(corridor_km)
        return self._rows(lambda s: distance_to_line_km(s.position, line) <= corridor_km)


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
    return FakeRepo([
        station(1, on_route(0.05), 1.85),  # 20 km de Paris, sur la route
        station(2, on_route(0.20, side_km=2), 1.75),  # 78 km
        station(3, on_route(0.40), 1.70),  # 157 km
        station(4, on_route(0.60), 1.65),  # 235 km à vol d'oiseau, 305 km par la route
        station(5, on_route(0.90), 1.50),  # hors de portée
        station(7, north_west_of_paris(6), 2.10),
        station(8, north_west_of_paris(9), 1.60),
    ])  # fmt: skip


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


def test_detours_are_computed_for_twenty_stations_at_most():
    class CountingRouter(CrowFlightRouter):
        asked = 0

        def legs_from(self, origin, targets):
            CountingRouter.asked = len(targets)
            return super().legs_from(origin, targets)

    repo = FakeRepo([station(i, on_route(0.01 * i), 1.50 + i / 1000) for i in range(1, 31)])
    res = build_proposals(request(HALF), repo, CountingRouter(), NOW)
    assert CountingRouter.asked == 20 and len(res.proposals) == 3
