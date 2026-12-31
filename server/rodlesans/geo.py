"""Distances à vol d'oiseau et lignes de trajet."""

import bisect
import math

from rodlesans.models import LatLon

EARTH_RADIUS_KM = 6371.0088


def haversine_km(a: LatLon, b: LatLon) -> float:
    lat1, lat2 = math.radians(a.lat), math.radians(b.lat)
    dlat, dlon = lat2 - lat1, math.radians(b.lon - a.lon)
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(h))


def decode_polyline6(encoded: str) -> list[LatLon]:
    """Décode une polyligne encodée à 6 décimales (format des tracés Valhalla)."""
    points: list[LatLon] = []
    index, lat, lon = 0, 0, 0
    while index < len(encoded):
        deltas = []
        for _ in range(2):
            shift, result = 0, 0
            while True:
                if index >= len(encoded):
                    raise ValueError("polyligne tronquée")
                byte = ord(encoded[index]) - 63
                index += 1
                result |= (byte & 0x1F) << shift
                shift += 5
                if byte < 0x20:
                    break
            deltas.append(~(result >> 1) if result & 1 else result >> 1)
        lat += deltas[0]
        lon += deltas[1]
        points.append(LatLon(lat=lat / 1e6, lon=lon / 1e6))
    return points


def truncate_line(line: list[LatLon], max_km: float) -> list[LatLon]:
    """Garde le début de la ligne, sur `max_km` au plus. Le dernier point est interpolé."""
    if not line:
        return []
    kept = [line[0]]
    remaining = max_km
    for start, end in zip(line, line[1:], strict=False):
        if remaining <= 0:
            break
        segment = haversine_km(start, end)
        if segment <= remaining:
            kept.append(end)
            remaining -= segment
            continue
        ratio = remaining / segment
        kept.append(
            LatLon(
                lat=start.lat + (end.lat - start.lat) * ratio,
                lon=start.lon + (end.lon - start.lon) * ratio,
            )
        )
        break
    return kept


def cumulative_km(line: list[LatLon]) -> list[float]:
    """Distance parcourue depuis le début de la ligne, à chacun de ses points."""
    if not line:
        return []
    cumulative = [0.0]
    for start, end in zip(line, line[1:], strict=False):
        cumulative.append(cumulative[-1] + haversine_km(start, end))
    return cumulative


def point_at(line: list[LatLon], cumulative: list[float], km: float) -> LatLon:
    """Le point situé à `km` du début de la ligne (borné à ses extrémités)."""
    if km <= 0:
        return line[0]
    if km >= cumulative[-1]:
        return line[-1]
    index = bisect.bisect_left(cumulative, km)
    before, after = cumulative[index - 1], cumulative[index]
    if after == km or after == before:
        return line[index]
    ratio = (km - before) / (after - before)
    start, end = line[index - 1], line[index]
    return LatLon(
        lat=start.lat + (end.lat - start.lat) * ratio,
        lon=start.lon + (end.lon - start.lon) * ratio,
    )


def project_on_line(
    point: LatLon, line: list[LatLon], cumulative: list[float]
) -> tuple[float, float]:
    """Où un point se place par rapport à une ligne : (km depuis le début, km d'écart).

    Calcul à plat autour du point, suffisant sur quelques dizaines de kilomètres.
    À réserver aux lignes courtes : le coût croît avec le nombre de points.
    """
    kx = 111.19 * math.cos(math.radians(point.lat))
    ky = 111.19
    best_along, best_aside = 0.0, math.inf
    if len(line) == 1:
        return 0.0, haversine_km(point, line[0])
    for index in range(len(line) - 1):
        a, b = line[index], line[index + 1]
        ax, ay = (a.lon - point.lon) * kx, (a.lat - point.lat) * ky
        bx, by = (b.lon - point.lon) * kx, (b.lat - point.lat) * ky
        dx, dy = bx - ax, by - ay
        length_sq = dx * dx + dy * dy
        ratio = 0.0 if length_sq == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / length_sq))
        aside = math.hypot(ax + ratio * dx, ay + ratio * dy)
        if aside < best_aside:
            segment = cumulative[index + 1] - cumulative[index]
            best_along, best_aside = cumulative[index] + ratio * segment, aside
    return best_along, best_aside
