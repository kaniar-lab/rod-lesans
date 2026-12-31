"""Lecture et écriture des stations dans PostGIS."""

from datetime import datetime

import psycopg
from pydantic import BaseModel

from rodlesans.models import Fuel, FuelPrice, LatLon, OpeningHours, Station


class StationRow(BaseModel):
    """Une station et son prix pour le carburant demandé."""

    station: Station
    price: FuelPrice
    # Renseignés seulement par `along` : place de la station par rapport à la ligne.
    along_fraction: float | None = None  # 0 = début de la ligne, 1 = fin
    offset_km: float | None = None  # écart à la ligne


_SELECT = """
    select s.id, ST_Y(s.geom::geometry), ST_X(s.geom::geometry), s.address, s.postcode, s.city,
           s.hours, p.price, p.updated_at, p.out_of_stock, {along}, {offset}
    from stations s
    join prices p on p.station_id = s.id
    where p.fuel = %(fuel)s and not p.out_of_stock and {where}
    order by p.price, s.id
"""


class StationsRepo:
    def __init__(self, conn: psycopg.Connection):
        self._conn = conn

    def upsert(self, stations: list[Station]) -> int:
        """Enregistre les stations et leurs prix. Renvoie le nombre de stations traitées.

        L'historique ne reçoit une ligne que si le prix ou sa date a changé.
        Un carburant absent de la nouvelle version d'une station est retiré.
        """
        if not stations:
            return 0
        with self._conn.cursor() as cur:
            cur.execute(
                "create temp table tmp_stations (id bigint, lat float8, lon float8, address text,"
                " postcode text, city text, hours jsonb) on commit drop"
            )
            cur.execute(
                "create temp table tmp_prices (station_id bigint, fuel text, price numeric(5,3),"
                " updated_at timestamptz, out_of_stock boolean) on commit drop"
            )
            cur.executemany(
                "insert into tmp_stations values (%s, %s, %s, %s, %s, %s, %s)",
                [
                    (s.id, s.position.lat, s.position.lon, s.address, s.postcode, s.city,
                     s.hours.model_dump_json() if s.hours else None)
                    for s in stations
                ],  # fmt: skip
            )
            prices = [
                (s.id, p.fuel.value, p.price, p.updated_at, p.out_of_stock)
                for s in stations
                for p in s.prices
            ]
            if prices:
                cur.executemany("insert into tmp_prices values (%s, %s, %s, %s, %s)", prices)
            cur.execute(
                """
                insert into stations (id, geom, address, postcode, city, hours, updated_at)
                select id, ST_SetSRID(ST_MakePoint(lon, lat), 4326)::geography,
                       address, postcode, city, hours, now()
                from tmp_stations
                on conflict (id) do update set
                    geom = excluded.geom, address = excluded.address,
                    postcode = excluded.postcode, city = excluded.city,
                    hours = excluded.hours, updated_at = excluded.updated_at
                """
            )
            cur.execute(
                """
                insert into price_history (station_id, fuel, price, updated_at)
                select t.station_id, t.fuel, t.price, t.updated_at
                from tmp_prices t
                left join prices p on p.station_id = t.station_id and p.fuel = t.fuel
                where p.station_id is null or p.price <> t.price or p.updated_at <> t.updated_at
                on conflict do nothing
                """
            )
            cur.execute(
                """
                insert into prices (station_id, fuel, price, updated_at, out_of_stock)
                select station_id, fuel, price, updated_at, out_of_stock from tmp_prices
                on conflict (station_id, fuel) do update set
                    price = excluded.price, updated_at = excluded.updated_at,
                    out_of_stock = excluded.out_of_stock
                """
            )
            cur.execute(
                """
                delete from prices p using tmp_stations s
                where p.station_id = s.id and not exists (
                    select 1 from tmp_prices t
                    where t.station_id = p.station_id and t.fuel = p.fuel)
                """
            )
        self._conn.commit()
        return len(stations)

    def near(self, center: LatLon, radius_km: float, fuel: Fuel) -> list[StationRow]:
        """Stations qui vendent `fuel`, sans rupture, dans le rayon. Les moins chères d'abord."""
        where = (
            "ST_DWithin(s.geom,"
            " ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326)::geography, %(meters)s)"
        )
        params = {"fuel": fuel.value, "lon": center.lon, "lat": center.lat,
                  "meters": radius_km * 1000}  # fmt: skip
        sql = _SELECT.format(where=where, along="null::float8", offset="null::float8")
        return self._rows(sql, params, fuel)

    def along(self, line: list[LatLon], corridor_km: float, fuel: Fuel) -> list[StationRow]:
        """Stations à moins de `corridor_km` de la ligne. Les moins chères d'abord.

        Chaque station porte sa place sur la ligne (`along_fraction`) et son écart (`offset_km`).
        """
        if not line:
            return []
        if len(line) == 1:
            return self.near(line[0], corridor_km, fuel)
        wkt = "LINESTRING(" + ", ".join(f"{p.lon:.6f} {p.lat:.6f}" for p in line) + ")"
        where = "ST_DWithin(s.geom, ST_GeogFromText(%(wkt)s), %(meters)s)"
        params = {"fuel": fuel.value, "wkt": wkt, "meters": corridor_km * 1000}
        sql = _SELECT.format(
            where=where,
            along="ST_LineLocatePoint(ST_GeogFromText(%(wkt)s), s.geom)",
            offset="ST_Distance(s.geom, ST_GeogFromText(%(wkt)s)) / 1000",
        )
        return self._rows(sql, params, fuel)

    def last_price_update(self) -> datetime | None:
        return self._conn.execute("select max(updated_at) from prices").fetchone()[0]

    def count(self) -> int:
        return self._conn.execute("select count(*) from stations").fetchone()[0]

    def remove_missing(self, seen_ids: set[int]) -> int:
        """Retire les stations absentes de `seen_ids` (sorties du flux). L'historique reste.

        Une liste vide ne retire rien : on ne vide jamais la base sur un import douteux.
        """
        if not seen_ids:
            return 0
        removed = self._conn.execute(
            "delete from stations where not (id = any(%s))", (list(seen_ids),)
        ).rowcount
        self._conn.commit()
        return removed

    def record_ingest(self, report) -> None:
        """Note un import terminé (un `IngestReport`)."""
        self._conn.execute(
            "insert into ingest_runs (received, stored, skipped) values (%s, %s, %s)",
            (report.received, report.stored, report.skipped),
        )
        self._conn.commit()

    def last_ingest(self) -> datetime | None:
        """Heure de fin du dernier import réussi."""
        return self._conn.execute("select max(finished_at) from ingest_runs").fetchone()[0]

    def _rows(self, sql: str, params: dict, fuel: Fuel) -> list[StationRow]:
        rows = []
        for (
            sid, lat, lon, address, postcode, city, hours, price, updated_at, oos, along, offset
        ) in self._conn.execute(sql, params):  # fmt: skip
            fuel_price = FuelPrice(fuel=fuel, price=float(price), updated_at=updated_at,
                                   out_of_stock=oos)  # fmt: skip
            station = Station(
                id=sid,
                position=LatLon(lat=lat, lon=lon),
                address=address,
                postcode=postcode,
                city=city,
                hours=OpeningHours.model_validate(hours) if hours else None,
                prices=[fuel_price],
            )
            rows.append(
                StationRow(
                    station=station, price=fuel_price, along_fraction=along, offset_km=offset
                )
            )
        return rows
