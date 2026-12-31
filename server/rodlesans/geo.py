"""Distances à vol d'oiseau et lignes de trajet."""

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
