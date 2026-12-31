"""Distances et durées par la route : client Valhalla, et repli à vol d'oiseau.

Valhalla refuse les matrices dont les points sont éloignés (150 km sur le serveur public,
400 km par défaut). On ne lui demande donc que deux choses : l'itinéraire principal, et de
courts trajets locaux (autour de la voiture, ou d'un point du trajet à un autre en passant
par une station).
"""

import math
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Protocol

import httpx
from pydantic import BaseModel

from rodlesans.geo import decode_polyline6, haversine_km
from rodlesans.models import LatLon

CROW_FLIGHT_FACTOR = 1.3  # une route fait en moyenne 30 % de plus que la ligne droite
CROW_FLIGHT_SPEED_KMH = 60.0
USER_AGENT = "rod-lesans/0.1 (+https://github.com/kaniar-lab/rod-lesans)"
MAX_PARALLEL_VIAS = 8

Via = tuple[LatLon, LatLon, LatLon]  # (point du trajet avant, station, point du trajet après)


class RoutingError(Exception):
    """Le calcul d'itinéraire n'a pas abouti."""


class Leg(BaseModel):
    km: float
    minutes: float


class Route(BaseModel):
    leg: Leg
    line: list[LatLon]
    approximate: bool
    # Temps de passage le long du trajet : (km depuis le départ, minutes depuis le départ).
    # Vide quand le routeur ne le connaît pas : on suppose alors une vitesse constante.
    profile: list[tuple[float, float]] = []


class Router(Protocol):
    approximate: bool

    def route(self, origin: LatLon, dest: LatLon) -> Route: ...
    def legs_from(self, origin: LatLon, targets: list[LatLon]) -> list[Leg]:
        """Trajets d'un point vers des cibles proches (quelques dizaines de km au plus)."""
        ...

    def vias(self, triples: list[Via]) -> list[tuple[Leg, Leg]]:
        """Pour chaque (avant, station, après) : les trajets avant → station et station → après."""
        ...


def _loc(p: LatLon) -> dict[str, float]:
    return {"lat": p.lat, "lon": p.lon}


class ValhallaRouter:
    approximate = False

    def __init__(
        self,
        client: httpx.Client,
        base_url: str,
        timeout_s: float,
        budget_s: float | None = None,
        clock: Callable[[], float] = time.monotonic,
    ):
        """`budget_s` : temps total accordé à Valhalla sur la vie de ce routeur (une requête)."""
        self._client = client
        self._base_url = base_url.rstrip("/")
        self._timeout_s = timeout_s
        self._clock = clock
        self._deadline = None if budget_s is None else clock() + budget_s

    def _time_left(self) -> float:
        if self._deadline is None:
            return self._timeout_s
        return min(self._timeout_s, self._deadline - self._clock())

    def _post(self, path: str, payload: dict) -> dict:
        timeout = self._time_left()
        if timeout <= 0:
            raise RoutingError(f"Valhalla {path} : budget de temps épuisé")
        try:
            response = self._client.post(
                f"{self._base_url}{path}",
                json=payload,
                timeout=timeout,
                headers={"User-Agent": USER_AGENT},
            )
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise RoutingError(f"Valhalla {path} : {type(error).__name__}") from error
        if not isinstance(body, dict):
            raise RoutingError(f"Valhalla {path} : réponse inattendue")
        return body

    def route(self, origin: LatLon, dest: LatLon) -> Route:
        body = self._post(
            "/route",
            {
                "locations": [_loc(origin), _loc(dest)],
                "costing": "auto",
                "units": "kilometers",
                # Les manœuvres donnent la durée de chaque tronçon, sans les consignes parlées.
                "directions_type": "maneuvers",
            },
        )
        try:
            trip = body["trip"]
            leg = Leg(km=float(trip["summary"]["length"]), minutes=trip["summary"]["time"] / 60)
            line = [p for part in trip["legs"] for p in decode_polyline6(part["shape"])]
            profile = _profile(trip["legs"])
        except (KeyError, TypeError, ValueError) as error:
            raise RoutingError("Valhalla /route : réponse incomplète") from error
        return Route(leg=leg, line=line, approximate=False, profile=profile)

    def legs_from(self, origin: LatLon, targets: list[LatLon]) -> list[Leg]:
        if not targets:
            return []
        return self._matrix([origin], targets)[0]

    def vias(self, triples: list[Via]) -> list[tuple[Leg, Leg]]:
        if not triples:
            return []
        with ThreadPoolExecutor(max_workers=min(MAX_PARALLEL_VIAS, len(triples))) as pool:
            return list(pool.map(self._via, triples))

    def _via(self, triple: Via) -> tuple[Leg, Leg]:
        body = self._post(
            "/route",
            {
                "locations": [_loc(p) for p in triple],
                "costing": "auto",
                "units": "kilometers",
                "directions_type": "none",
            },
        )
        try:
            first, second = (part["summary"] for part in body["trip"]["legs"])
            return (
                Leg(km=float(first["length"]), minutes=first["time"] / 60),
                Leg(km=float(second["length"]), minutes=second["time"] / 60),
            )
        except (KeyError, TypeError, ValueError) as error:
            raise RoutingError("Valhalla /route : réponse incomplète") from error

    def _matrix(self, sources: list[LatLon], targets: list[LatLon]) -> list[list[Leg]]:
        body = self._post(
            "/sources_to_targets",
            {
                "sources": [_loc(p) for p in sources],
                "targets": [_loc(p) for p in targets],
                "costing": "auto",
                "units": "kilometers",
            },
        )
        try:
            rows = [[_cell(cell) for cell in row] for row in body["sources_to_targets"]]
        except (KeyError, TypeError, ValueError) as error:
            raise RoutingError("Valhalla /sources_to_targets : réponse incomplète") from error
        if len(rows) != len(sources) or any(len(row) != len(targets) for row in rows):
            raise RoutingError("Valhalla /sources_to_targets : taille inattendue")
        return rows


def _profile(legs: list[dict]) -> list[tuple[float, float]]:
    """Temps de passage cumulés, d'après la longueur et la durée de chaque manœuvre."""
    marks = [(0.0, 0.0)]
    for part in legs:
        for maneuver in part.get("maneuvers", []):
            km, minutes = marks[-1]
            marks.append((km + float(maneuver["length"]), minutes + maneuver["time"] / 60))
    return marks if len(marks) > 1 else []


def _cell(cell: dict) -> Leg:
    """Une case de la matrice. Une destination inatteignable donne un trajet infini."""
    distance, seconds = cell["distance"], cell["time"]
    if distance is None or seconds is None:
        return Leg(km=math.inf, minutes=math.inf)
    return Leg(km=float(distance), minutes=seconds / 60)


class CrowFlightRouter:
    """Estimation sans carte : distance à vol d'oiseau × 1,3, à 60 km/h."""

    approximate = True

    def _leg(self, a: LatLon, b: LatLon) -> Leg:
        km = haversine_km(a, b) * CROW_FLIGHT_FACTOR
        return Leg(km=km, minutes=km / CROW_FLIGHT_SPEED_KMH * 60)

    def route(self, origin: LatLon, dest: LatLon) -> Route:
        return Route(leg=self._leg(origin, dest), line=[origin, dest], approximate=True)

    def legs_from(self, origin: LatLon, targets: list[LatLon]) -> list[Leg]:
        return [self._leg(origin, t) for t in targets]

    def vias(self, triples: list[Via]) -> list[tuple[Leg, Leg]]:
        return [(self._leg(a, s), self._leg(s, b)) for a, s, b in triples]


class FallbackRouter:
    """Essaie `primary` ; s'il échoue, répond avec `backup` et se déclare approximatif."""

    def __init__(self, primary: Router, backup: Router):
        self._primary = primary
        self._backup = backup
        self.approximate = False

    def _call(self, method: str, *args):
        # Après un premier échec, on ne redemande plus rien à `primary` : un serveur
        # d'itinéraires muet ne doit coûter qu'un seul délai d'attente par requête.
        if not self.approximate:
            try:
                return getattr(self._primary, method)(*args)
            except RoutingError:
                self.approximate = True
        return getattr(self._backup, method)(*args)

    def route(self, origin: LatLon, dest: LatLon) -> Route:
        return self._call("route", origin, dest)

    def legs_from(self, origin: LatLon, targets: list[LatLon]) -> list[Leg]:
        return self._call("legs_from", origin, targets)

    def vias(self, triples: list[Via]) -> list[tuple[Leg, Leg]]:
        return self._call("vias", triples)
