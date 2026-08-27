"""Standard reinforcing bar sizes and area-based diameter resolution.

Rebar material *names* in ETABS/SAFE/SAP2000 are not a reliable diameter
source: a project may name a 20 mm bar ``"#8"``, ``"8M"``, ``"8d"``, ``"8"``,
or any other custom string. The bar's cross-sectional area is always
meaningful, so the diameter is derived from area and snapped to the nearest
entry in a standard size catalog instead of parsing the name.

Other national standards define different bar size sets; replace
``STANDARD_BAR_SIZES_MM`` (or pass a custom ``catalog``) if this default list
does not match your project.
"""

from __future__ import annotations

import math

STANDARD_BAR_SIZES_MM: tuple[int, ...] = (6, 8, 10, 12, 14, 16, 18, 20, 22, 25, 28, 30, 32)


def diameter_from_area(area_mm2: float) -> float:
    """Return the bar diameter (mm) implied by a cross-sectional area (mm^2)."""
    if area_mm2 <= 0:
        raise ValueError("area_mm2 must be positive")
    return math.sqrt(4.0 * area_mm2 / math.pi)


def nearest_standard_bar_size(
    diameter_mm: float,
    catalog: tuple[int, ...] = STANDARD_BAR_SIZES_MM,
) -> int:
    """Snap a diameter (mm) to the nearest entry in ``catalog``."""
    if not catalog:
        raise ValueError("catalog must be non-empty")
    return min(catalog, key=lambda size: abs(size - diameter_mm))


def bar_size_from_area(
    area_mm2: float,
    catalog: tuple[int, ...] = STANDARD_BAR_SIZES_MM,
) -> int:
    """Resolve a standard bar size (mm) directly from a cross-sectional area (mm^2)."""
    return nearest_standard_bar_size(diameter_from_area(area_mm2), catalog)
