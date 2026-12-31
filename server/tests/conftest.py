"""Outils communs aux tests. Les tests marqués `integration` ont besoin d'une base PostGIS."""

import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from rodlesans import db
from rodlesans.models import Fuel, FuelPrice, LatLon, Station
from rodlesans.stations_repo import StationsRepo

TEST_DATABASE_URL = os.environ.get(
    "RODLESANS_TEST_DATABASE_URL", "postgresql://rodlesans:rodlesans@localhost:5432/rodlesans"
)
T0 = datetime(2026, 12, 31, 8, 0, tzinfo=UTC)


@pytest.fixture
def conn():
    """Une connexion sur un schéma vide, détruit à la fin du test."""
    connection = db.connect(TEST_DATABASE_URL)
    schema = f"test_{uuid.uuid4().hex[:12]}"
    connection.execute("create extension if not exists postgis")
    connection.execute(f'create schema "{schema}"')
    connection.execute(f'set search_path to "{schema}", public')
    connection.commit()
    try:
        db.migrate(connection)
        yield connection
    finally:
        connection.rollback()
        connection.execute(f'drop schema "{schema}" cascade')
        connection.commit()
        connection.close()


@pytest.fixture
def repo(conn):
    return StationsRepo(conn)


@pytest.fixture
def make_station():
    def _make(station_id, lat, lon, *, out_of_stock=False, hours_later=0, hours=None, **prices):
        when = T0 + timedelta(hours=hours_later)
        return Station(
            id=station_id,
            position=LatLon(lat=lat, lon=lon),
            address=f"{station_id} rue du Test",
            postcode="77680",
            city="Roissy-en-Brie",
            hours=hours,
            prices=[
                FuelPrice(fuel=Fuel[name.upper()], price=value, updated_at=when,
                          out_of_stock=out_of_stock)
                for name, value in prices.items()
            ],
        )  # fmt: skip

    return _make
