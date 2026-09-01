from __future__ import annotations

from typing import Any, Iterable, Iterator, List, Sequence, Tuple

Point2D = Tuple[float, float]
Polygon2D = Sequence[Sequence[float]]


def detect_enclosed_voids(
    occupied_polygons: Iterable[Polygon2D],
    *,
    gap_tolerance: float = 0.0,
    min_area: float = 1e-6,
) -> List[List[Point2D]]:
    """Detect empty regions fully enclosed by occupied floor-system polygons.

    The input polygons should describe structural occupied footprints such as
    slab areas, beam footprints, and wall footprints. Exterior concavities are
    not returned because they remain connected to the outside of the union.
    """
    try:
        from shapely.geometry import Polygon
        from shapely.ops import unary_union
    except ImportError as exc:
        raise ImportError(
            "Install shapely to detect enclosed floor voids "
            "(pip install etabs-api[rebars] or pip install shapely)."
        ) from exc

    shapes = _make_polygons(occupied_polygons, Polygon, min_area=min_area)
    if not shapes:
        return []

    occupied = unary_union(shapes)
    if gap_tolerance > 0.0:
        occupied = occupied.buffer(gap_tolerance, join_style='mitre').buffer(-gap_tolerance, join_style='mitre')

    voids = []
    for polygon in _iter_polygons(occupied):
        for interior in polygon.interiors:
            void = Polygon(interior)
            if void.area < min_area or len(interior.coords) < 4:
                continue
            voids.append([(float(x), float(y)) for x, y in interior.coords[:-1]])
    return sorted(voids, key=_polygon_sort_key)


def _make_polygons(polygons, polygon_class, *, min_area: float) -> List[Any]:
    shapes = []
    if polygons is None:
        return shapes
    for points in polygons:
        coords = [(float(x), float(y)) for x, y in points]
        if len(coords) < 3:
            continue
        shape = polygon_class(coords)
        if not shape.is_valid:
            shape = shape.buffer(0)
        shapes.extend(_iter_polygons(shape))
    return [shape for shape in shapes if not shape.is_empty and shape.area >= min_area]


def _iter_polygons(geometry: Any) -> Iterator[Any]:
    if geometry.is_empty:
        return
    if geometry.geom_type == 'Polygon':
        yield geometry
    elif hasattr(geometry, 'geoms'):
        for item in geometry.geoms:
            yield from _iter_polygons(item)


def _polygon_sort_key(polygon: List[Point2D]) -> Tuple[float, float, float]:
    xs = [point[0] for point in polygon]
    ys = [point[1] for point in polygon]
    return (min(xs), min(ys), -_signed_area(polygon))


def _signed_area(polygon: List[Point2D]) -> float:
    area = 0.0
    for (x1, y1), (x2, y2) in zip(polygon, polygon[1:] + polygon[:1]):
        area += x1 * y2 - x2 * y1
    return area / 2.0