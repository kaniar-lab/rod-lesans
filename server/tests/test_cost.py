from datetime import UTC, datetime, timedelta

import pytest

from rodlesans.cost import rank
from rodlesans.models import Candidate, Fuel, Vehicle

NOW = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
CAR = Vehicle(fuel=Fuel.E10, tank_l=50, consumption_l_100km=6.0)


def cand(sid, price, detour_km, detour_min, age_h=1, distance_km=10):
    return Candidate(
        station_id=sid,
        price=price,
        price_updated_at=NOW - timedelta(hours=age_h),
        detour_km=detour_km,
        detour_min=detour_min,
        distance_km=distance_km,
    )


def test_real_cost_matches_manual_computation():
    [p] = rank([cand(1, 1.800, 8, 9)], CAR, liters_to_fill=40, now=NOW)
    assert p.fill_cost == pytest.approx(72.00)
    assert p.detour_cost == pytest.approx(0.86, abs=0.01)  # 8 km × 6 L/100 × 1.80
    assert p.real_cost == pytest.approx(72.86, abs=0.01)


def test_far_cheap_station_can_lose_to_near_one():
    near = cand(1, 1.800, 0.5, 1)
    far = cand(2, 1.795, 40, 35)  # 0,5 centime de moins, 40 km de détour
    assert [p.station_id for p in rank([far, near], CAR, 40, NOW)] == [1, 2]


def test_stale_price_is_flagged_and_penalized():
    fresh = cand(1, 1.800, 0, 0)
    old = cand(2, 1.790, 0, 0, age_h=100)  # moins cher mais vieux de 4 jours
    props = rank([old, fresh], CAR, 40, NOW)
    assert [p.station_id for p in props] == [1, 2]
    assert props[1].stale is True and props[0].stale is False


def test_price_exactly_three_days_old_is_not_stale_yet():
    [p] = rank([cand(1, 1.8, 0, 0, age_h=72)], CAR, 40, NOW)
    assert p.stale is False and p.price_age_h == 72


def test_urgent_ranks_by_distance_only():
    props = rank(
        [cand(1, 1.5, 0, 0, distance_km=9), cand(2, 2.2, 0, 0, distance_km=2)],
        CAR,
        40,
        NOW,
        urgent=True,
    )
    assert [p.station_id for p in props] == [2, 1]


def test_limit_and_empty():
    assert rank([], CAR, 40, NOW) == []
    assert len(rank([cand(i, 1.8, i, i) for i in range(1, 8)], CAR, 40, NOW)) == 3


def test_amounts_are_rounded_to_cents_in_output():
    [p] = rank([cand(1, 1.799, 3.3, 4)], CAR, 40, NOW)
    for amount in (p.fill_cost, p.detour_cost, p.real_cost, p.savings):
        assert amount == round(amount, 2)


# --- Économie : par rapport à la première station sur la route ---------------------


def test_savings_compare_with_the_first_station_on_the_way():
    first = cand(1, 1.900, 0.5, 1, distance_km=5)  # la première sur la route : la référence
    cheaper_later = cand(2, 1.750, 1, 1, distance_km=60)
    props = {p.station_id: p for p in rank([first, cheaper_later], CAR, 40, NOW)}
    assert props[1].savings == 0
    assert props[2].savings == pytest.approx(5.95, abs=0.01)  # 76,06 − 70,11


def test_a_station_with_a_real_detour_is_not_the_reference():
    off_road = cand(1, 1.600, 12, 14, distance_km=3)  # la plus proche, mais 12 km de détour
    on_the_way = cand(2, 1.900, 0, 0, distance_km=20)
    props = {p.station_id: p for p in rank([off_road, on_the_way], CAR, 40, NOW)}
    assert props[2].savings == 0
    assert props[1].savings > 0


def test_without_any_station_on_the_way_the_nearest_is_the_reference():
    near = cand(1, 1.900, 10, 12, distance_km=4)
    far = cand(2, 1.700, 15, 18, distance_km=30)
    props = {p.station_id: p for p in rank([near, far], CAR, 40, NOW)}
    assert props[1].savings == 0


def test_reference_does_not_depend_on_the_order_of_candidates():
    a, b = cand(1, 1.900, 0, 0, distance_km=5), cand(2, 1.800, 0, 0, distance_km=5)
    forward = {p.station_id: p.savings for p in rank([a, b], CAR, 40, NOW)}
    backward = {p.station_id: p.savings for p in rank([b, a], CAR, 40, NOW)}
    assert forward == backward


def test_savings_reference_can_be_given_from_a_wider_set_of_stations():
    """La référence peut être une station qui ne fait pas partie des candidates classées."""
    from rodlesans.cost import reference_cost

    first_on_the_way = cand(9, 2.000, 0, 0, distance_km=2)
    others = [cand(i, 1.700, 1, i, distance_km=20 + i) for i in range(1, 4)]
    reference = reference_cost([first_on_the_way, *others], CAR, 40)
    assert reference == pytest.approx(80.00)
    props = rank(others, CAR, 40, NOW, reference=reference)
    assert all(p.savings == pytest.approx(11.90, abs=0.01) for p in props)


# --- Option : compter le temps de détour -------------------------------------------


def two_close_calls():
    cheaper_but_slow = cand(1, 1.835, 4.3, 12.5)  # un centime de moins, 12,5 min de détour
    quick = cand(2, 1.846, 0.0, 5.0)
    return [cheaper_but_slow, quick]


def test_by_default_detour_time_does_not_count():
    props = rank(two_close_calls(), CAR, 43.75, NOW)
    assert [p.station_id for p in props] == [1, 2]
    assert all(p.time_cost == 0 for p in props)


def test_with_a_value_of_time_the_quicker_station_wins():
    props = rank(two_close_calls(), CAR, 43.75, NOW, time_value_eur_per_hour=12)
    assert [p.station_id for p in props] == [2, 1]
    assert props[0].time_cost == 1.00 and props[1].time_cost == 2.50  # 5 min et 12,5 min à 12 €/h


def test_value_of_time_changes_the_order_but_not_the_money_spent():
    plain = {p.station_id: p for p in rank(two_close_calls(), CAR, 43.75, NOW)}
    timed = {p.station_id: p for p in rank(two_close_calls(), CAR, 43.75, NOW,
                                           time_value_eur_per_hour=12)}  # fmt: skip
    for sid in (1, 2):
        assert timed[sid].real_cost == plain[sid].real_cost
        assert timed[sid].savings == plain[sid].savings


def test_value_of_time_is_ignored_when_urgent():
    props = rank(
        [cand(1, 1.8, 0, 30, distance_km=2), cand(2, 1.8, 0, 0, distance_km=9)],
        CAR, 40, NOW, urgent=True, time_value_eur_per_hour=60,
    )  # fmt: skip
    assert [p.station_id for p in props] == [1, 2]
