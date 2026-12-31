import pytest

from rodlesans.geo import (
    cumulative_km,
    decode_polyline6,
    haversine_km,
    point_at,
    project_on_line,
    truncate_line,
)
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


LINE = [LatLon(lat=48.0, lon=2.0), LatLon(lat=48.0, lon=3.0), LatLon(lat=48.0, lon=4.0)]


def test_cumulative_km_starts_at_zero_and_grows():
    cum = cumulative_km(LINE)
    assert cum[0] == 0 and len(cum) == 3
    assert cum[1] == pytest.approx(74.4, abs=0.2) and cum[2] == pytest.approx(148.8, abs=0.4)
    assert cumulative_km([]) == [] and cumulative_km(LINE[:1]) == [0.0]


def test_point_at_interpolates_and_clamps():
    cum = cumulative_km(LINE)
    middle = point_at(LINE, cum, cum[1] / 2)
    assert middle.lat == pytest.approx(48.0) and middle.lon == pytest.approx(2.5, abs=0.001)
    assert point_at(LINE, cum, -5) == LINE[0]
    assert point_at(LINE, cum, 10_000) == LINE[-1]
    assert point_at(LINE, cum, cum[1]) == LINE[1]


def test_project_on_line_gives_distance_along_and_aside():
    cum = cumulative_km(LINE)
    along, aside = project_on_line(LatLon(lat=48.09, lon=3.5), LINE, cum)  # 10 km au nord
    assert along == pytest.approx(cum[1] + (cum[2] - cum[1]) / 2, abs=0.5)
    assert aside == pytest.approx(10.0, abs=0.2)
    along, aside = project_on_line(LatLon(lat=48.0, lon=1.0), LINE, cum)  # avant le début
    assert along == 0 and aside == pytest.approx(74.4, abs=0.3)
