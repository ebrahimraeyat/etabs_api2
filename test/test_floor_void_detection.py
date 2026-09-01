import pytest

from etabs_api.geometry import detect_enclosed_voids

pytestmark = pytest.mark.unit


def _bounds(polygon):
    return (
        min(x for x, _ in polygon),
        min(y for _, y in polygon),
        max(x for x, _ in polygon),
        max(y for _, y in polygon),
    )


def test_detects_void_enclosed_by_slabs():
    pytest.importorskip("shapely")
    occupied = [
        [(0, 0), (10000, 0), (10000, 4000), (0, 4000)],
        [(0, 6000), (10000, 6000), (10000, 10000), (0, 10000)],
        [(0, 4000), (4000, 4000), (4000, 6000), (0, 6000)],
        [(6000, 4000), (10000, 4000), (10000, 6000), (6000, 6000)],
    ]

    voids = detect_enclosed_voids(occupied)

    assert len(voids) == 1
    assert _bounds(voids[0]) == pytest.approx((4000, 4000, 6000, 6000))


def test_detects_two_voids_when_beam_or_wall_divides_empty_space():
    pytest.importorskip("shapely")
    occupied = [
        [(0, 0), (10000, 0), (10000, 4000), (0, 4000)],
        [(0, 6000), (10000, 6000), (10000, 10000), (0, 10000)],
        [(0, 4000), (4000, 4000), (4000, 6000), (0, 6000)],
        [(6000, 4000), (10000, 4000), (10000, 6000), (6000, 6000)],
        [(4900, 4000), (5100, 4000), (5100, 6000), (4900, 6000)],
    ]

    voids = detect_enclosed_voids(occupied)

    assert len(voids) == 2
    assert [_bounds(void) for void in voids] == pytest.approx([
        (4000, 4000, 4900, 6000),
        (5100, 4000, 6000, 6000),
    ])


def test_does_not_report_concave_exterior_as_void():
    pytest.importorskip("shapely")
    occupied = [
        [(0, 0), (10000, 0), (10000, 4000), (0, 4000)],
        [(4000, 4000), (10000, 4000), (10000, 10000), (4000, 10000)],
    ]

    assert detect_enclosed_voids(occupied) == []


def test_gap_tolerance_closes_small_breaks_in_enclosing_loop():
    pytest.importorskip("shapely")
    occupied = [
        [(0, 0), (10000, 0), (10000, 4000), (0, 4000)],
        [(0, 6020), (10000, 6020), (10000, 10000), (0, 10000)],
        [(0, 4000), (4000, 4000), (4000, 6000), (0, 6000)],
        [(6000, 4000), (10000, 4000), (10000, 6000), (6000, 6000)],
    ]

    assert detect_enclosed_voids(occupied, gap_tolerance=5.0) == []
    voids = detect_enclosed_voids(occupied, gap_tolerance=15.0)

    assert len(voids) == 1
    assert _bounds(voids[0]) == pytest.approx((4000, 4000, 6000, 6020), abs=1e-6)


def test_min_area_filters_small_voids():
    pytest.importorskip("shapely")
    occupied = [
        [(0, 0), (1000, 0), (1000, 400), (0, 400)],
        [(0, 410), (1000, 410), (1000, 1000), (0, 1000)],
        [(0, 400), (400, 400), (400, 410), (0, 410)],
        [(410, 400), (1000, 400), (1000, 410), (410, 410)],
    ]

    assert detect_enclosed_voids(occupied, min_area=50.0) != []
    assert detect_enclosed_voids(occupied, min_area=200.0) == []