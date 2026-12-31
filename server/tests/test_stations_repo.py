from datetime import time

import pytest

from rodlesans.models import DayHours, Fuel, LatLon, OpeningHours

pytestmark = pytest.mark.integration


def test_near_filters_by_radius_fuel_and_shortage(repo, make_station):
    repo.upsert([
        make_station(1, 48.80, 2.65, e10=1.80),
        make_station(2, 48.80, 2.66, gazole=1.70),  # autre carburant
        make_station(3, 48.80, 2.67, e10=1.75, out_of_stock=True),
        make_station(4, 45.76, 4.84, e10=1.60),  # Lyon
    ])  # fmt: skip
    rows = repo.near(LatLon(lat=48.80, lon=2.65), radius_km=10, fuel=Fuel.E10)
    assert [r.station.id for r in rows] == [1]
    assert rows[0].price.fuel is Fuel.E10 and rows[0].price.price == 1.80


def test_near_returns_cheapest_first(repo, make_station):
    repo.upsert([make_station(1, 48.80, 2.65, e10=1.90), make_station(2, 48.81, 2.65, e10=1.70)])
    rows = repo.near(LatLon(lat=48.80, lon=2.65), 10, Fuel.E10)
    assert [r.station.id for r in rows] == [2, 1]


def test_along_keeps_stations_inside_corridor(repo, make_station):
    repo.upsert([
        make_station(1, 48.80, 2.70, e10=1.8),  # ~0 km de la ligne
        make_station(2, 48.90, 2.70, e10=1.8),  # ~11 km au nord
    ])  # fmt: skip
    line = [LatLon(lat=48.80, lon=2.60), LatLon(lat=48.80, lon=2.80)]
    assert [r.station.id for r in repo.along(line, 5, Fuel.E10)] == [1]
    assert {r.station.id for r in repo.along(line, 20, Fuel.E10)} == {1, 2}


def test_along_with_degenerate_line(repo, make_station):
    repo.upsert([make_station(1, 48.80, 2.70, e10=1.8)])
    assert repo.along([], 5, Fuel.E10) == []
    point = [LatLon(lat=48.80, lon=2.70)]
    assert [r.station.id for r in repo.along(point, 5, Fuel.E10)] == [1]


def test_upsert_updates_price_and_writes_history_once(repo, make_station, conn):
    repo.upsert([make_station(1, 48.8, 2.6, e10=1.80)])
    repo.upsert([make_station(1, 48.8, 2.6, e10=1.80)])  # identique
    repo.upsert([make_station(1, 48.8, 2.6, e10=1.85, hours_later=1)])
    assert repo.near(LatLon(lat=48.8, lon=2.6), 1, Fuel.E10)[0].price.price == 1.85
    assert conn.execute("select count(*) from price_history").fetchone()[0] == 2


def test_upsert_returns_count_and_handles_empty_list(repo, make_station):
    assert repo.upsert([]) == 0
    assert repo.upsert([make_station(1, 48.8, 2.6, e10=1.8), make_station(2, 48.9, 2.6)]) == 2


def test_fuel_no_longer_sold_disappears(repo, make_station):
    repo.upsert([make_station(1, 48.8, 2.6, e10=1.80, gazole=1.70)])
    repo.upsert([make_station(1, 48.8, 2.6, gazole=1.70, hours_later=1)])
    here = LatLon(lat=48.8, lon=2.6)
    assert repo.near(here, 1, Fuel.E10) == []
    assert len(repo.near(here, 1, Fuel.GAZOLE)) == 1


def test_station_details_survive_the_round_trip(repo, make_station):
    hours = OpeningHours(
        always_open=False,
        days={1: DayHours(closed=False, slots=[(time(6, 30), time(22, 0))]),
              7: DayHours(closed=True, slots=[])},
    )  # fmt: skip
    original = make_station(1, 48.8, 2.6, hours=hours, e10=1.80)
    repo.upsert([original])
    row = repo.near(LatLon(lat=48.8, lon=2.6), 1, Fuel.E10)[0]
    assert row.station.hours == hours
    assert row.station.position.lat == pytest.approx(48.8)
    assert row.station.position.lon == pytest.approx(2.6)
    assert (row.station.address, row.station.postcode, row.station.city) == (
        "1 rue du Test", "77680", "Roissy-en-Brie")  # fmt: skip
    assert row.price.updated_at == original.prices[0].updated_at


def test_last_price_update(repo, make_station):
    assert repo.last_price_update() is None
    newest = make_station(2, 48.9, 2.6, e10=1.8, hours_later=3)
    repo.upsert([make_station(1, 48.8, 2.6, e10=1.8), newest])
    assert repo.last_price_update() == newest.prices[0].updated_at


def test_last_ingest_is_recorded(repo):
    from rodlesans.feed.ingest import IngestReport

    assert repo.last_ingest() is None
    repo.record_ingest(IngestReport(received=10, stored=9, skipped=1))
    assert repo.last_ingest() is not None
    assert repo.last_ingest().tzinfo is not None


def test_remove_missing_drops_stations_and_prices_but_keeps_history(repo, make_station, conn):
    repo.upsert([make_station(1, 48.8, 2.6, e10=1.8), make_station(2, 48.9, 2.6, e10=1.9)])
    assert repo.count() == 2
    assert repo.remove_missing({2}) == 1
    assert repo.count() == 1
    assert conn.execute("select count(*) from prices where station_id = 1").fetchone()[0] == 0
    history = "select count(*) from price_history where station_id = 1"
    assert conn.execute(history).fetchone()[0] == 1


def test_remove_missing_with_nothing_seen_removes_nothing(repo, make_station):
    repo.upsert([make_station(1, 48.8, 2.6, e10=1.8)])
    assert repo.remove_missing(set()) == 0 and repo.count() == 1


def test_along_tells_where_each_station_sits_on_the_line(repo, make_station):
    repo.upsert([
        make_station(1, 48.80, 2.65, e10=1.8),  # au quart de la ligne, dessus
        make_station(2, 48.89, 2.75, e10=1.9),  # aux trois quarts, 10 km au nord
    ])  # fmt: skip
    line = [LatLon(lat=48.80, lon=2.60), LatLon(lat=48.80, lon=2.80)]
    rows = {r.station.id: r for r in repo.along(line, 20, Fuel.E10)}
    assert rows[1].along_fraction == pytest.approx(0.25, abs=0.01)
    assert rows[1].offset_km == pytest.approx(0.0, abs=0.05)
    assert rows[2].along_fraction == pytest.approx(0.75, abs=0.01)
    assert rows[2].offset_km == pytest.approx(10.0, abs=0.1)


def test_near_does_not_place_stations_on_a_line(repo, make_station):
    repo.upsert([make_station(1, 48.80, 2.65, e10=1.8)])
    [row] = repo.near(LatLon(lat=48.80, lon=2.65), 5, Fuel.E10)
    assert row.along_fraction is None and row.offset_km is None
