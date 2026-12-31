import pytest

from rodlesans.autonomy import compute_autonomy
from rodlesans.models import Fuel, Gauge, Remaining, Vehicle

CAR = Vehicle(fuel=Fuel.E10, tank_l=50, consumption_l_100km=6.0)


def test_km_input_keeps_30_km_margin():
    a = compute_autonomy(CAR, Remaining(kind="km", value=150))
    assert a.range_km == 150
    assert a.safe_range_km == 120  # max(22.5, 30) retiré
    assert a.liters_to_fill == pytest.approx(41.0)
    assert a.urgent is False


def test_long_range_uses_15_percent_margin():
    a = compute_autonomy(CAR, Remaining(kind="km", value=600))
    assert a.safe_range_km == pytest.approx(510)


def test_quarter_gauge_uses_low_bound():
    a = compute_autonomy(CAR, Remaining(kind="gauge", value=Gauge.QUARTER))
    assert a.range_km == pytest.approx(104.17, abs=0.01)  # 6.25 L
    assert a.liters_to_fill == pytest.approx(43.75)


def test_minutes_convert_at_60_kmh():
    a = compute_autonomy(CAR, Remaining(kind="minutes", value=90))
    assert a.range_km == 90


def test_reserve_keeps_a_margin_and_empty_tank_is_urgent():
    a = compute_autonomy(CAR, Remaining(kind="gauge", value=Gauge.RESERVE))
    assert a.safe_range_km == pytest.approx(11.67, abs=0.01)
    assert a.urgent is False
    z = compute_autonomy(CAR, Remaining(kind="km", value=0))
    assert z.safe_range_km == 0 and z.urgent is True


def test_rejects_non_positive_consumption():
    with pytest.raises(ValueError):
        Vehicle(fuel=Fuel.E10, tank_l=50, consumption_l_100km=0)


def test_more_km_than_the_tank_holds_never_gives_negative_fill():
    a = compute_autonomy(CAR, Remaining(kind="km", value=2000))
    assert a.liters_to_fill == 0


def test_remaining_value_must_match_its_kind():
    with pytest.raises(ValueError):
        Remaining(kind="gauge", value=120)
    with pytest.raises(ValueError):
        Remaining(kind="km", value=Gauge.HALF)
    with pytest.raises(ValueError):
        Remaining(kind="km", value=-5)


def test_gauge_is_read_from_its_name():
    r = Remaining.model_validate({"kind": "gauge", "value": "HALF"})
    assert r.value is Gauge.HALF
