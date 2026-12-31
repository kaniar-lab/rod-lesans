"""Assemblage des propositions : où faire le plein au meilleur coût réel."""

import math
from datetime import datetime, timedelta
from typing import Protocol

from pydantic import BaseModel

from rodlesans.autonomy import compute_autonomy
from rodlesans.cost import rank
from rodlesans.geo import truncate_line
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
from rodlesans.routing import Router
from rodlesans.stations_repo import StationRow

CORRIDORS_KM = (5, 10, 20)
ENOUGH_CANDIDATES = 3
NEARBY_RADIUS_KM = 15
MAX_ROUTED = 20
MAX_PROPOSALS = 3

NO_STATION_IN_RANGE = "aucune_station_a_portee"
NO_STATION_OPEN = "aucune_station_ouverte"


class ProposalRequest(BaseModel):
    position: LatLon
    destination: LatLon | None = None
    vehicle: Vehicle
    remaining: Remaining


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


def build_proposals(
    req: ProposalRequest, repo: _Repo, router: Router, now: datetime
) -> ProposalResult:
    autonomy = compute_autonomy(req.vehicle, req.remaining)
    fuel = req.vehicle.fuel
    direct = router.route(req.position, req.destination) if req.destination else None

    def result(proposals: list[StationProposal], reason: str | None) -> ProposalResult:
        approximate = router.approximate or bool(direct and direct.approximate)
        return ProposalResult(
            proposals=proposals, autonomy=autonomy, approximate=approximate, reason=reason
        )

    # 1. Stations candidates : autour de la voiture, ou le long du trajet atteignable.
    if autonomy.urgent:
        rows = repo.near(req.position, NEARBY_RADIUS_KM, fuel)
    elif direct is None:
        rows = repo.near(req.position, min(autonomy.safe_range_km, NEARBY_RADIUS_KM), fuel)
    else:
        reachable = truncate_line(direct.line, autonomy.safe_range_km)
        rows = []
        for corridor_km in CORRIDORS_KM:
            rows = repo.along(reachable, corridor_km, fuel)
            if len(rows) >= ENOUGH_CANDIDATES:
                break
    if not rows:
        return result([], NO_STATION_IN_RANGE)

    # 2. Distances par la route, pour les moins chères seulement.
    rows = sorted(rows, key=lambda r: (r.price.price, r.station.id))[:MAX_ROUTED]
    positions = [r.station.position for r in rows]
    outbound = router.legs_from(req.position, positions)
    onward = router.legs_to(positions, req.destination) if req.destination else None

    # 3. On écarte ce qui est hors de portée, puis ce qui sera fermé à l'arrivée.
    candidates: list[Candidate] = []
    by_id: dict[int, tuple[Station, bool | None]] = {}
    in_range = 0
    for index, row in enumerate(rows):
        out = outbound[index]
        back = onward[index] if onward is not None else None
        if not math.isfinite(out.km) or (back is not None and not math.isfinite(back.km)):
            continue
        if not autonomy.urgent and out.km > autonomy.safe_range_km:
            continue
        in_range += 1
        open_at_arrival = is_open_at(row.station.hours, now + timedelta(minutes=out.minutes))
        if open_at_arrival is False:
            continue
        if back is None or direct is None:
            detour_km, detour_min = 0.0, 0.0
        else:
            detour_km = max(out.km + back.km - direct.leg.km, 0.0)
            detour_min = max(out.minutes + back.minutes - direct.leg.minutes, 0.0)
        candidates.append(
            Candidate(
                station_id=row.station.id,
                price=row.price.price,
                price_updated_at=row.price.updated_at,
                detour_km=detour_km,
                detour_min=detour_min,
                distance_km=out.km,
            )
        )
        by_id[row.station.id] = (row.station, open_at_arrival)

    if not candidates:
        return result([], NO_STATION_OPEN if in_range else NO_STATION_IN_RANGE)

    # 4. Classement par coût réel (par distance en mode urgent).
    ranked = rank(
        candidates,
        req.vehicle,
        autonomy.liters_to_fill,
        now,
        urgent=autonomy.urgent,
        limit=MAX_PROPOSALS,
    )
    return result(
        [
            StationProposal(
                proposal=p, station=by_id[p.station_id][0], open_at_arrival=by_id[p.station_id][1]
            )
            for p in ranked
        ],
        None,
    )
