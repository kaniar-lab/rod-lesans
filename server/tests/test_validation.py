from rodlesans.validation import check_listed, check_proposals


def proposal(**changes):
    base = {
        "station": {"id": 7, "position": {"lat": 48.9, "lon": 2.3}},
        "price": 1.800,
        "distance_km": 20.0,
        "detour_km": 8.0,
        "real_cost": 72.86,
    }
    return {**base, **changes}


def body(*proposals, safe_range_km=74.2, liters_to_fill=40.0):
    return {
        "proposals": list(proposals),
        "autonomy": {"safe_range_km": safe_range_km, "liters_to_fill": liters_to_fill},
    }


def test_good_answer_has_no_failure():
    assert check_proposals(body(proposal()), consumption_l_100km=6.0) == []


def test_no_proposal_is_a_failure():
    [failure] = check_proposals(body(), consumption_l_100km=6.0)
    assert "aucune proposition" in failure


def test_station_out_of_range_is_a_failure():
    [failure] = check_proposals(body(proposal(distance_km=80.0)), consumption_l_100km=6.0)
    assert "hors de portée" in failure and "7" in failure


def test_real_cost_more_than_10_cents_off_is_a_failure():
    assert check_proposals(body(proposal(real_cost=72.95)), 6.0) == []  # 9 centimes
    [failure] = check_proposals(body(proposal(real_cost=73.00)), 6.0)  # 14 centimes
    assert "coût réel" in failure


def test_listed_station_passes_and_missing_one_fails():
    nearby = {"stations": [{"id": 7}, {"id": 9}]}
    assert check_listed(proposal(), nearby) is None
    assert "rupture" in check_listed(proposal(station={"id": 8}), nearby)
