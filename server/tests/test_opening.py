from datetime import datetime, time
from zoneinfo import ZoneInfo

from rodlesans.models import DayHours, OpeningHours
from rodlesans.opening import is_open_at

PARIS = ZoneInfo("Europe/Paris")
WEEK = OpeningHours(
    always_open=False,
    days={
        4: DayHours(closed=False, slots=[(time(6, 0), time(22, 0))]),  # jeudi
        5: DayHours(closed=False, slots=[(time(20, 0), time(2, 0))]),  # vendredi, passe minuit
        7: DayHours(closed=True, slots=[]),
    },
)


def at(day, h, m=0):
    return datetime(2026, 12, day, h, m, tzinfo=PARIS)  # 31 déc. 2026 = jeudi


def test_open_inside_slot_closed_outside():
    assert is_open_at(WEEK, at(31, 12)) is True
    assert is_open_at(WEEK, at(31, 23)) is False


def test_always_open_wins():
    assert is_open_at(OpeningHours(always_open=True, days={}), at(31, 3)) is True


def test_closed_day():
    assert is_open_at(WEEK, at(27, 12)) is False  # dimanche


def test_slot_crossing_midnight():
    assert is_open_at(WEEK, datetime(2027, 1, 2, 1, 0, tzinfo=PARIS)) is True  # samedi 1 h
    assert is_open_at(WEEK, datetime(2027, 1, 1, 21, 0, tzinfo=PARIS)) is True  # vendredi 21 h
    assert is_open_at(WEEK, datetime(2027, 1, 1, 12, 0, tzinfo=PARIS)) is False  # vendredi midi


def test_unknown_hours_return_none():
    assert is_open_at(None, at(31, 12)) is None
    assert is_open_at(WEEK, at(30, 12)) is None  # mercredi absent


def test_utc_input_is_converted_to_paris():
    assert is_open_at(WEEK, datetime(2026, 12, 31, 21, 30, tzinfo=ZoneInfo("UTC"))) is False


def test_naive_datetime_is_read_as_paris_time():
    assert is_open_at(WEEK, datetime(2026, 12, 31, 21, 30)) is True


def test_open_day_without_slots_is_unknown():
    hours = OpeningHours(always_open=False, days={4: DayHours(closed=False, slots=[])})
    assert is_open_at(hours, at(31, 12)) is None


def test_same_opening_and_closing_time_means_all_day():
    hours = OpeningHours(
        always_open=False, days={4: DayHours(closed=False, slots=[(time(0, 0), time(0, 0))])}
    )
    assert is_open_at(hours, at(31, 3)) is True
