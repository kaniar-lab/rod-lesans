"""Distances et durées par la route : client Valhalla, et repli à vol d'oiseau."""

import math
from typing import Protocol

import httpx
from pydantic import BaseModel

from rodlesans.geo import decode_polyline6, haversine_km
from rodlesans.models import LatLon

CROW_FLIGHT_FACTOR = 1.3  # une route fait en moyenne 30 % de plus que la ligne droite
CROW_FLIGHT_SPEED_KMH = 60.0


class RoutingError(Exception):
    """Le calcul d'itinéraire n'a pas abouti."""


class Leg(BaseModel):
    km: float
    minutes: float


class Route(BaseModel):
    leg: Leg
    line: list[LatLon]
    approximate: bool


class Router(Protocol):
    approximate: bool

    def route(self, origin: LatLon, dest: LatLon) -> Route: ...
    def legs_from(self, origin: LatLon, targets: list[LatLon]) -> list[Leg]: ...
    def legs_to(self, sources: list[LatLon], dest: LatLon) -> list[Leg]: ...


def _loc(p: LatLon) -> dict[str, float]:
    return {"lat": p.lat, "lon": p.lon}


class ValhallaRouter:
    approximate = False

    def __init__(self, client: httpx.Client, base_url: str, timeout_s: float):
        self._client = client
        self._base_url = base_url.rstrip("/")
        self._timeout_s = timeout_s

    def _post(self, path: str, payload: dict) -> dict:
        try:
            response = self._client.post(
                f"{self._base_url}{path}", json=payload, timeout=self._timeout_s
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
            {"locations": [_loc(origin), _loc(dest)], "costing": "auto", "units": "kilometers"},
        )
        try:
            trip = body["trip"]
            leg = Leg(km=float(trip["summary"]["length"]), minutes=trip["summary"]["time"] / 60)
            line = [p for part in trip["legs"] for p in decode_polyline6(part["shape"])]
        except (KeyError, TypeError, ValueError) as error:
            raise RoutingError("Valhalla /route : réponse incomplète") from error
        return Route(leg=leg, line=line, approximate=False)

    def legs_from(self, origin: LatLon, targets: list[LatLon]) -> list[Leg]:
        if not targets:
            return []
        return self._matrix([origin], targets)[0]

    def legs_to(self, sources: list[LatLon], dest: LatLon) -> list[Leg]:
        if not sources:
            return []
        return [row[0] for row in self._matrix(sources, [dest])]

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

    def legs_to(self, sources: list[LatLon], dest: LatLon) -> list[Leg]:
        return [self._leg(s, dest) for s in sources]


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

    def legs_to(self, sources: list[LatLon], dest: LatLon) -> list[Leg]:
        return self._call("legs_to", sources, dest)
