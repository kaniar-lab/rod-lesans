"""Assemblage des propositions : où faire le plein au meilleur coût réel.

Avec une destination, tout se mesure par rapport au trajet :
  - la distance jusqu'à une station suit le trajet, puis le quitte ;
  - le détour est local : entre un point du trajet 15 km avant la station et un point 15 km
    après, on compare le passage par la station au trajet direct.
On ne demande ainsi au calcul d'itinéraire que le trajet principal et de courts trajets
locaux, les seuls qu'un serveur Valhalla accepte toujours.
"""

import bisect
import math
from datetime import datetime, timedelta
from typing import Protocol

from pydantic import BaseModel, Field

from rodlesans.autonomy import compute_autonomy
from rodlesans.cost import rank, reference_cost
from rodlesans.geo import cumulative_km, point_at, project_on_line, truncate_line
from rodlesans.models import (
    Autonomy,
    Candidate,
    Fuel,
    LatLon,
    Proposal,
    Remaining,
    Station,
    Vehicle,
)
from rodlesans.opening import is_open_at
from rodlesans.routing import CROW_FLIGHT_FACTOR, CROW_FLIGHT_SPEED_KMH, Route, Router
from rodlesans.stations_repo import StationRow

CORRIDORS_KM = (5, 10, 20)
ENOUGH_CANDIDATES = 3
NEARBY_RADIUS_KM = 15
MAX_ROUTED = 20  # autour de la voiture : stations dont on demande la distance par la route
MAX_REFINED = 6  # sur un trajet : stations dont on demande le détour exact
DETOUR_WINDOW_KM = 15  # le détour se mesure de 15 km avant la station à 15 km après
MAX_PROPOSALS = 3

NO_STATION_IN_RANGE = "aucune_station_a_portee"
NO_STATION_OPEN = "aucune_station_ouverte"


class ProposalRequest(BaseModel):
    position: LatLon
    destination: LatLon | None = None
    vehicle: Vehicle
    remaining: Remaining
    # Option : ce que vaut une heure du conducteur, en euros. À 0, seul l'argent compte.
    time_value_eur_per_hour: float = Field(default=0.0, ge=0, le=100)


class StationProposal(BaseModel):
    proposal: Proposal
    station: Station
    open_at_arrival: bool | None


class ProposalResult(BaseModel):
    proposals: list[StationProposal]
    autonomy: Autonomy
    approximate: bool
    reason: str | None


class _Repo(Protocol):
    def near(self, center: LatLon, radius_km: float, fuel: Fuel) -> list[StationRow]: ...
    def along(self, line: list[LatLon], corridor_km: float, fuel: Fuel) -> list[StationRow]: ...


class _Found(BaseModel):
    """Une station retenue, avec ses distances (estimées, puis affinées par le routeur)."""

    row: StationRow
    distance_km: float
    minutes: float
    detour_km: float = 0.0
    detour_min: float = 0.0
    along_line_km: float = 0.0  # place sur le tracé du trajet, quand il y en a un

    def candidate(self) -> Candidate:
        return Candidate(
            station_id=self.row.station.id,
            price=self.row.price.price,
            price_updated_at=self.row.price.updated_at,
            detour_km=self.detour_km,
            detour_min=self.detour_min,
            distance_km=self.distance_km,
        )


def build_proposals(
    req: ProposalRequest, repo: _Repo, router: Router, now: datetime
) -> ProposalResult:
    autonomy = compute_autonomy(req.vehicle, req.remaining)
    direct = router.route(req.position, req.destination) if req.destination else None

    if direct is None or direct.leg.km <= 0 or len(direct.line) < 2:
        found = _around_the_car(req, repo, router, autonomy)
        trip = None
    else:
        trip = _Trip(direct)
        found = _along_the_trip(req, repo, autonomy, trip)

    def result(proposals: list[StationProposal], reason: str | None) -> ProposalResult:
        approximate = router.approximate or bool(direct and direct.approximate)
        return ProposalResult(
            proposals=proposals, autonomy=autonomy, approximate=approximate, reason=reason
        )

    if not found:
        return result([], NO_STATION_IN_RANGE)
    open_ones = _drop_closed(found, now)
    if not open_ones:
        return result([], NO_STATION_OPEN)

    # L'économie se mesure par rapport à la première station ouverte sur la route.
    reference = reference_cost(
        [f.candidate() for f in open_ones], req.vehicle, autonomy.liters_to_fill
    )

    if trip is not None:
        # Le routeur n'affine que les meilleures : il précise le détour et la distance.
        best = _rank(open_ones, req, autonomy, now, MAX_REFINED)
        refined = _refine(best, router, trip, autonomy)
        if not refined:
            return result([], NO_STATION_IN_RANGE)
        open_ones = _drop_closed(refined, now)
        if not open_ones:
            return result([], NO_STATION_OPEN)

    by_id = {f.row.station.id: f for f in open_ones}
    ranked = rank(
        [f.candidate() for f in open_ones],
        req.vehicle,
        autonomy.liters_to_fill,
        now,
        urgent=autonomy.urgent,
        limit=MAX_PROPOSALS,
        reference=reference,
        time_value_eur_per_hour=req.time_value_eur_per_hour,
    )
    return result(
        [
            StationProposal(
                proposal=p,
                station=by_id[p.station_id].row.station,
                open_at_arrival=_open_at_arrival(by_id[p.station_id], now),
            )
            for p in ranked
        ],
        None,
    )


class _Trip:
    """Le trajet principal : son tracé, et de quoi convertir une place sur le tracé en route."""

    def __init__(self, direct: Route):
        self.line = direct.line
        self.cumulative = cumulative_km(direct.line)
        self.line_km = self.cumulative[-1]
        # Le tracé d'un vrai itinéraire a la longueur de la route (rapport 1). Le tracé de
        # repli est une ligne droite, plus courte que la route estimée (rapport 1,3).
        self.road_per_line = direct.leg.km / self.line_km if self.line_km > 0 else 1.0
        self._minutes_per_km = direct.leg.minutes / direct.leg.km
        self._profile_km = [km for km, _ in direct.profile]
        self._profile_min = [minutes for _, minutes in direct.profile]

    def minutes_at(self, road_km: float) -> float:
        """Minutes écoulées depuis le départ après `road_km` de route.

        Suit le profil du trajet (lent en ville, rapide sur autoroute) quand il est connu.
        """
        if not self._profile_km:
            return road_km * self._minutes_per_km
        if road_km <= 0:
            return 0.0
        if road_km >= self._profile_km[-1]:
            return self._profile_min[-1]
        index = bisect.bisect_left(self._profile_km, road_km)
        km0, km1 = self._profile_km[index - 1], self._profile_km[index]
        min0, min1 = self._profile_min[index - 1], self._profile_min[index]
        return min1 if km1 == km0 else min0 + (min1 - min0) * (road_km - km0) / (km1 - km0)


def _around_the_car(
    req: ProposalRequest, repo: _Repo, router: Router, autonomy: Autonomy
) -> list[_Found]:
    radius = NEARBY_RADIUS_KM if autonomy.urgent else min(autonomy.safe_range_km, NEARBY_RADIUS_KM)
    rows = repo.near(req.position, radius, req.vehicle.fuel)
    rows = sorted(rows, key=lambda r: (r.price.price, r.station.id))[:MAX_ROUTED]
    legs = router.legs_from(req.position, [r.station.position for r in rows])
    return [
        _Found(row=row, distance_km=leg.km, minutes=leg.minutes)
        for row, leg in zip(rows, legs, strict=True)
        if math.isfinite(leg.km) and (autonomy.urgent or leg.km <= autonomy.safe_range_km)
    ]


def _along_the_trip(
    req: ProposalRequest, repo: _Repo, autonomy: Autonomy, trip: _Trip
) -> list[_Found]:
    fuel = req.vehicle.fuel
    if autonomy.urgent:
        # Presque à sec : on regarde autour de la voiture, pas plus loin sur la route.
        start = truncate_line(trip.line, 2 * NEARBY_RADIUS_KM / trip.road_per_line)
        cumulative = cumulative_km(start)
        placed = [
            (row, *project_on_line(row.station.position, start, cumulative))
            for row in repo.near(req.position, NEARBY_RADIUS_KM, fuel)
        ]
    else:
        reachable = truncate_line(trip.line, autonomy.safe_range_km / trip.road_per_line)
        reachable_km = cumulative_km(reachable)[-1]
        rows: list[StationRow] = []
        for corridor_km in CORRIDORS_KM:
            rows = repo.along(reachable, corridor_km, fuel)
            if len(rows) >= ENOUGH_CANDIDATES:
                break
        placed = [(row, (row.along_fraction or 0.0) * reachable_km, row.offset_km or 0.0)
                  for row in rows]  # fmt: skip

    found = []
    for row, along_line_km, offset_km in placed:
        hop_km = offset_km * CROW_FLIGHT_FACTOR
        hop_min = hop_km / CROW_FLIGHT_SPEED_KMH * 60
        on_trip_km = along_line_km * trip.road_per_line
        distance_km = on_trip_km + hop_km
        if not autonomy.urgent and distance_km > autonomy.safe_range_km:
            continue
        found.append(
            _Found(
                row=row,
                distance_km=distance_km,
                minutes=trip.minutes_at(on_trip_km) + hop_min,
                detour_km=2 * hop_km,
                detour_min=2 * hop_min,
                along_line_km=along_line_km,
            )
        )
    return found


def _refine(found: list[_Found], router: Router, trip: _Trip, autonomy: Autonomy) -> list[_Found]:
    """Demande au routeur le vrai passage par chaque station, sur une fenêtre locale du trajet."""
    window = DETOUR_WINDOW_KM / trip.road_per_line
    spans = [
        (max(f.along_line_km - window, 0.0), min(f.along_line_km + window, trip.line_km))
        for f in found
    ]
    legs = router.vias(
        [
            (
                point_at(trip.line, trip.cumulative, before),
                f.row.station.position,
                point_at(trip.line, trip.cumulative, after),
            )
            for f, (before, after) in zip(found, spans, strict=True)
        ]
    )
    refined = []
    for f, (before, after), (to_station, onward) in zip(found, spans, legs, strict=True):
        if not (math.isfinite(to_station.km) and math.isfinite(onward.km)):
            continue
        before_km = before * trip.road_per_line
        direct_km = (after - before) * trip.road_per_line
        direct_min = trip.minutes_at(before_km + direct_km) - trip.minutes_at(before_km)
        distance_km = before_km + to_station.km
        if not autonomy.urgent and distance_km > autonomy.safe_range_km:
            continue
        refined.append(
            f.model_copy(
                update={
                    "distance_km": distance_km,
                    "minutes": trip.minutes_at(before_km) + to_station.minutes,
                    "detour_km": max(to_station.km + onward.km - direct_km, 0.0),
                    "detour_min": max(to_station.minutes + onward.minutes - direct_min, 0.0),
                }
            )
        )
    return refined


def _open_at_arrival(found: _Found, now: datetime) -> bool | None:
    return is_open_at(found.row.station.hours, now + timedelta(minutes=found.minutes))


def _drop_closed(found: list[_Found], now: datetime) -> list[_Found]:
    """Écarte les stations fermées à l'heure d'arrivée (horaires inconnus : on garde)."""
    return [f for f in found if _open_at_arrival(f, now) is not False]


def _rank(
    found: list[_Found], req: ProposalRequest, autonomy: Autonomy, now: datetime, limit: int
) -> list[_Found]:
    by_id = {f.row.station.id: f for f in found}
    ranked = rank(
        [f.candidate() for f in found],
        req.vehicle,
        autonomy.liters_to_fill,
        now,
        urgent=autonomy.urgent,
        limit=limit,
        time_value_eur_per_hour=req.time_value_eur_per_hour,
    )
    return [by_id[p.station_id] for p in ranked]
