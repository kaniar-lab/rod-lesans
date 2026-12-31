import json
from datetime import time
from pathlib import Path

from rodlesans.feed.parser import parse_record
from rodlesans.models import Fuel

RECORDS = json.loads(
    Path(__file__).parent.joinpath("fixtures/feed_sample.json").read_text("utf-8")
)
HOURS = {
    "@automate-24-24": "",
    "jour": [
        {"@id": "1", "@nom": "Lundi", "@ferme": "",
         "horaire": [{"@ouverture": "08.00", "@fermeture": "12.00"},
                     {"@ouverture": "14.00", "@fermeture": "19.00"}]},
        {"@id": "2", "@nom": "Mardi", "@ferme": "",
         "horaire": {"@ouverture": "06.30", "@fermeture": "22.00"}},
        {"@id": "3", "@nom": "Mercredi", "@ferme": ""},
        {"@id": "7", "@nom": "Dimanche", "@ferme": "1"},
    ],
}  # fmt: skip


def test_valid_record_becomes_station():
    s = parse_record(RECORDS[0])
    assert s is not None and s.id == 25115001
    assert s.position.lat == 47.257413021458 and s.position.lon == 5.9240872885659
    assert s.city == "Pouilley-les-Vignes" and s.postcode == "25115"
    assert all(0.3 < p.price < 5.0 for p in s.prices)
    assert all(p.updated_at.tzinfo is not None for p in s.prices)


def test_fuels_and_prices_are_read_from_their_columns():
    prices = {p.fuel: p.price for p in parse_record(RECORDS[0]).prices}
    assert prices == {
        Fuel.GAZOLE: 1.919,
        Fuel.E85: 0.899,
        Fuel.GPLC: 1.099,
        Fuel.E10: 1.959,
        Fuel.SP98: 2.039,
    }


def test_every_real_record_parses():
    stations = [parse_record(r) for r in RECORDS[:50]]
    assert all(s is not None for s in stations)
    assert all({p.fuel for p in s.prices} <= set(Fuel) for s in stations)


def test_record_without_coordinates_is_skipped():
    assert parse_record({"id": 1, "geom": None}) is None
    assert parse_record(RECORDS[50]) is None


def test_empty_price_drops_that_fuel_only():
    r = dict(RECORDS[0], gazole_prix=None)
    s = parse_record(r)
    assert s is not None and Fuel.GAZOLE not in {p.fuel for p in s.prices}
    assert parse_record(RECORDS[51]).prices == []


def test_unreadable_date_drops_that_fuel_only():
    r = dict(RECORDS[0], sp98_prix=1.9, sp98_maj="pas une date")
    assert Fuel.SP98 not in {p.fuel for p in parse_record(r).prices}
    assert parse_record(RECORDS[52]).prices == []


def test_absurd_price_drops_that_fuel_only():
    for bad in (0.002, 19.99, -1.5, "abc"):
        r = dict(RECORDS[0], e10_prix=bad)
        assert Fuel.E10 not in {p.fuel for p in parse_record(r).prices}


def test_ongoing_shortage_is_flagged():
    r = dict(RECORDS[0], e10_prix=1.8, e10_maj="2026-12-30T10:00:00+01:00",
             e10_rupture_debut="2026-12-31T08:00:00+01:00")  # fmt: skip
    prices = {p.fuel: p for p in parse_record(r).prices}
    assert prices[Fuel.E10].out_of_stock is True
    assert prices[Fuel.GAZOLE].out_of_stock is False


def test_date_without_timezone_is_read_as_paris_time():
    r = dict(RECORDS[0], gazole_maj="2026-07-01 08:00:00")
    gazole = next(p for p in parse_record(r).prices if p.fuel is Fuel.GAZOLE)
    assert gazole.updated_at.utcoffset().total_seconds() == 7200


def test_automate_means_always_open():
    assert parse_record(RECORDS[0]).hours.always_open is True


def test_hours_are_parsed_per_day():
    h = parse_record(dict(RECORDS[0], horaires=json.dumps(HOURS))).hours
    assert h.always_open is False
    assert h.days[1].slots == [(time(8, 0), time(12, 0)), (time(14, 0), time(19, 0))]
    assert h.days[2].slots == [(time(6, 30), time(22, 0))]
    assert h.days[3].closed is False and h.days[3].slots == []
    assert h.days[7].closed is True
    assert 4 not in h.days


def test_missing_or_broken_hours_give_none():
    assert parse_record(dict(RECORDS[0], horaires=None)).hours is None
    assert parse_record(dict(RECORDS[0], horaires="{pas du json")).hours is None
    assert parse_record(dict(RECORDS[0], horaires='{"jour": "x"}')).hours is None


def test_garbage_never_raises():
    for bad in ({}, {"id": "x"}, {"id": 3, "geom": {"lat": "a", "lon": 2}}, None, [], "texte",
                {"id": 4, "geom": {"lat": 95.0, "lon": 2.0}}):  # fmt: skip
        assert parse_record(bad) is None


def test_feed_dates_are_paris_wall_clock_despite_their_utc_label():
    """Bug du 31/12/2026 : le flux étiquette +00:00 des heures qui sont en réalité celles de Paris.

    Un prix saisi à 16 h 50 (heure de Paris) arrivait daté de 16 h 50 UTC, soit une heure dans
    le futur au moment du téléchargement (17 h 22 à Paris).
    """
    from datetime import UTC, datetime

    winter = dict(RECORDS[0], gazole_maj="2026-12-31T16:50:08+00:00")
    gazole = next(p for p in parse_record(winter).prices if p.fuel is Fuel.GAZOLE)
    assert gazole.updated_at == datetime(2026, 12, 31, 15, 50, 8, tzinfo=UTC)

    summer = dict(RECORDS[0], gazole_maj="2026-07-01T08:00:00+00:00")
    gazole = next(p for p in parse_record(summer).prices if p.fuel is Fuel.GAZOLE)
    assert gazole.updated_at == datetime(2026, 7, 1, 6, 0, 0, tzinfo=UTC)
