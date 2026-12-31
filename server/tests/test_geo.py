import pytest

from rodlesans.geo import decode_polyline6, haversine_km, truncate_line
from rodlesans.models import LatLon

PARIS, LYON = LatLon(lat=48.8566, lon=2.3522), LatLon(lat=45.7640, lon=4.8357)


def test_haversine_paris_lyon():
    assert haversine_km(PARIS, LYON) == pytest.approx(392, abs=3)
    assert haversine_km(PARIS, PARIS) == 0


def test_decode_polyline6_known_value():
    assert decode_polyline6("_izlhA~rlgdF") == [LatLon(lat=38.5, lon=-120.2)]


def test_decode_polyline6_several_points_and_empty():
    points = decode_polyline6("_izlhA~rlgdF_c`|@_c`|@")  # +1.0, +1.0
    assert points == [LatLon(lat=38.5, lon=-120.2), LatLon(lat=39.5, lon=-119.2)]
    assert decode_polyline6("") == []


def test_truncate_line_cuts_at_distance():
    line = [LatLon(lat=48.0, lon=2.0), LatLon(lat=48.0, lon=3.0), LatLon(lat=48.0, lon=4.0)]
    cut = truncate_line(line, 100)
    assert cut[0] == line[0] and len(cut) == 3
    length = haversine_km(cut[0], cut[1]) + haversine_km(cut[1], cut[2])
    assert length == pytest.approx(100, abs=0.5)
    assert truncate_line(line, 10_000) == line


def test_truncate_line_edge_cases():
    line = [LatLon(lat=48.0, lon=2.0), LatLon(lat=48.0, lon=3.0)]
    assert truncate_line([], 10) == []
    assert truncate_line(line, 0) == [line[0]]
    assert truncate_line(line[:1], 10) == line[:1]
