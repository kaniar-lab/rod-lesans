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


def test_savings_are_relative_to_smallest_detour():
    ref = cand(1, 1.900, 0, 0)
    best = cand(2, 1.750, 3, 4)
    props = {p.station_id: p for p in rank([ref, best], CAR, 40, NOW)}
    assert props[1].savings == 0
    assert props[2].savings == pytest.approx(5.69, abs=0.01)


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


def test_savings_reference_is_kept_even_when_it_is_cut_from_the_top_three():
    ref = cand(9, 2.000, 0, 0)  # la plus chère, mais sans détour : c'est la référence
    others = [cand(i, 1.700, 1, i) for i in range(1, 4)]
    props = rank([ref, *others], CAR, 40, NOW)
    assert 9 not in [p.station_id for p in props]
    assert all(p.savings == pytest.approx(11.90, abs=0.01) for p in props)


def test_amounts_are_rounded_to_cents_in_output():
    [p] = rank([cand(1, 1.799, 3.3, 4)], CAR, 40, NOW)
    for amount in (p.fill_cost, p.detour_cost, p.real_cost, p.savings):
        assert amount == round(amount, 2)
