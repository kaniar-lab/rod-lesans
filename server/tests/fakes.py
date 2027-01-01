"""Faux dépôt de stations et points de repère, communs à plusieurs fichiers de test."""

import math
from datetime import UTC, datetime, timedelta

from rodlesans.geo import cumulative_km, haversine_km, project_on_line
from rodlesans.models import Fuel, FuelPrice, LatLon, Station, Vehicle
from rodlesans.stations_repo import StationRow

NOW = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)  # jeudi, 13 h à Paris
PARIS, LYON = LatLon(lat=48.8566, lon=2.3522), LatLon(lat=45.7640, lon=4.8357)
CAR = Vehicle(fuel=Fuel.E10, tank_l=50, consumption_l_100km=6.0)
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


class FakeRepo:
    def __init__(self, stations):
        self.stations = stations
        self.corridors_asked = []
        self.radii_asked = []
        self.ingested_at = NOW - timedelta(minutes=4)

    def _rows(self, keep):
        rows = [StationRow(station=s, price=s.prices[0]) for s in self.stations if keep(s)]
        return sorted(rows, key=lambda r: (r.price.price, r.station.id))

    def near(self, center, radius_km, fuel):
        self.radii_asked.append(radius_km)
        return self._rows(lambda s: haversine_km(center, s.position) <= radius_km)

    def along(self, line, corridor_km, fuel):
        self.corridors_asked.append(corridor_km)
        cumulative = cumulative_km(line)
        rows = []
        for s in self.stations:
            along, aside = project_on_line(s.position, line, cumulative)
            if aside <= corridor_km:
                rows.append(
                    StationRow(
                        station=s,
                        price=s.prices[0],
                        along_fraction=along / cumulative[-1] if cumulative[-1] else 0.0,
                        offset_km=aside,
                    )
                )
        return sorted(rows, key=lambda r: (r.price.price, r.station.id))

    def last_price_update(self):
        dates = [s.prices[0].updated_at for s in self.stations]
        return max(dates) if dates else None

    def last_ingest(self):
        return self.ingested_at


def idf_stations():
    return [
        station(1, on_route(0.05), 1.85),  # 20 km de Paris, sur la route
        station(2, on_route(0.20, side_km=2), 1.75),  # 78 km
        station(3, on_route(0.40), 1.70),  # 157 km
        station(4, on_route(0.60), 1.65),  # 235 km à vol d'oiseau, 305 km par la route
        station(5, on_route(0.90), 1.50),  # hors de portée
        station(7, north_west_of_paris(6), 2.10),
        station(8, north_west_of_paris(9), 1.60),
    ]
