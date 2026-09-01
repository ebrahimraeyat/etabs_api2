"""Rebar envelope to executable bar pieces optimizer.

Algorithm phases implemented in this module:
1. Extra rebar calculation:
    Extra = max(0, Required - Continuous)
2. Interpolation:
    Linear interpolation on a dense station grid (1000+ points).
3. Region detection:
    Detect contiguous regions where extra demand is above threshold.
4. Region extension:
    Extend each region on both sides, round length, enforce minimum length.
5. Bar selection:
    Select bar combinations minimizing waste, then bar count, then diameter index.
6. Region merging:
    Merge neighboring regions when distance is below merge threshold.
7. Iterative optimization:
    Re-evaluate actual active bounds, re-extend, and re-select bars as needed.
8. Filtering:
    Remove short regions or low-demand regions.
9. Shape assignment:
    Assign Straight / L-shape / U-shape + hook tag by simple geometry rules.
10. Output generation:
    Build schedule table and optional plots/DXF export.

Notes:
- This module is intentionally independent of ETABS table readers.
- Current workflow assumes array inputs (stations and required areas).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations_with_replacement
from typing import Dict, List, Optional, Sequence, Tuple, Union

import math
from pathlib import Path

import numpy as np
import pandas as pd

from .constructability import ConstructabilityScorer, ConstructabilityWeights


BarSelection = List[Tuple[str, int]]


def _get_plt():
    """Lazily import matplotlib.pyplot (optional dependency).

    Returns:
        The ``matplotlib.pyplot`` module.

    Raises:
        ImportError: If matplotlib is not installed.
    """
    try:
        import matplotlib.pyplot as plt
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise ImportError(
            "Install matplotlib to enable plotting/image export "
            "(pip install etabs-api[plot] or pip install matplotlib)."
        ) from exc
    return plt



@dataclass
class OptimizerParams:
    """Configuration parameters for slab strip extra rebar optimization.

    Units are assumed consistent across all inputs. Defaults are tuned for
    millimeter-based workflows where area is in mm2 and length is in mm.
    """

    continuous_rebar_top: Union[str, float] = 157.0
    continuous_rebar_bot: Union[str, float] = 157.0
    extend_length: float = 1000.0
    min_bar_length: float = 900.0
    min_area_threshold: float = 30.0
    merge_gap_threshold: float = 500.0
    max_bars_per_point: int = 4
    length_round_base: float = 250.0
    optimization_iterations: int = 4
    interpolation_points: int = 1501
    region_threshold: float = 1.0
    peak_change_ratio_for_reselect: float = 0.05
    support_zone: float = 300.0
    rebar_database: Dict[str, float] = field(
        default_factory=lambda: {
            "phi8": 50.3,
            "phi10": 78.5,
            "phi12": 113.1,
            "phi14": 153.9,
            "phi16": 201.1,
            "phi18": 254.5,
            "phi20": 314.2,
            "phi22": 380.1,
            "phi25": 490.9,
        }
    )
    # User-controllable bar selection:
    #   allowed_bar_sizes: subset of rebar_database keys to actually use.
    #       None => use all. Default workflow prefers phi10/phi12.
    #   bar_priority: preference order (most preferred first). Bars not listed
    #       fall back to the built-in order. None => built-in order.
    #   single_size_only: when True, a region uses a single diameter only
    #       (e.g. 2phi12, 3phi12); mixed-diameter combos (e.g. 2phi8+1phi12)
    #       are disabled.
    allowed_bar_sizes: Optional[Sequence[str]] = None
    bar_priority: Optional[Sequence[str]] = None
    single_size_only: bool = False
    # Structural depth & 90° boundary hook configuration
    d_effective: Optional[float] = None  # mm (e.g. h_slab - 25 mm). If None, calculated or defaulted.
    cover: float = 25.0  # mm concrete cover to tension reinforcement
    hook_length: Optional[float] = None  # mm 90° hook leg length (e.g. 12 * db or d_effective - cover).
    auto_hook_at_boundary: bool = True  # Auto-assign and draw 90° hooks at slab edges or openings.


def point_in_polygon_2d(point: Tuple[float, float], polygon: Sequence[Tuple[float, float]], tolerance: float = 1e-6) -> bool:
    """Determine if 2D point (x, y) is inside a polygon using ray-casting.

    Args:
        point: (x, y) tuple.
        polygon: List of (x, y) vertex tuples.

    Returns:
        True if point is strictly inside or on edge of polygon.
    """
    x, y = point
    n = len(polygon)
    if n < 3:
        return False
    for p1, p2 in zip(polygon, list(polygon[1:]) + [polygon[0]]):
        if _point_on_segment_2d(point, p1, p2, tolerance=tolerance):
            return True
    inside = False
    p1x, p1y = polygon[0]
    for i in range(n + 1):
        p2x, p2y = polygon[i % n]
        if y > min(p1y, p2y):
            if y <= max(p1y, p2y):
                if x <= max(p1x, p2x):
                    if p1y != p2y:
                        xinters = (y - p1y) * (p2x - p1x) / (p2y - p1y) + p1x
                    else:
                        xinters = p1x
                    if p1x == p2x or x <= xinters:
                        inside = not inside
        p1x, p1y = p2x, p2y
    return inside


def _point_on_segment_2d(point, start, end, tolerance: float = 1e-6) -> bool:
    px, py = point
    x1, y1 = start
    x2, y2 = end
    dx = x2 - x1
    dy = y2 - y1
    length_sq = dx * dx + dy * dy
    if length_sq <= tolerance * tolerance:
        return math.hypot(px - x1, py - y1) <= tolerance
    cross = (px - x1) * dy - (py - y1) * dx
    if abs(cross) > tolerance * math.sqrt(length_sq):
        return False
    dot = (px - x1) * dx + (py - y1) * dy
    return -tolerance <= dot <= length_sq + tolerance


def is_point_outside_slab(
    pt_xy: Tuple[float, float],
    slab_polygons: Optional[Sequence[Sequence[Tuple[float, float]]]] = None,
    opening_polygons: Optional[Sequence[Sequence[Tuple[float, float]]]] = None,
    tolerance: float = 1e-3,
) -> bool:
    """Check if a 2D global coordinate point lies outside valid slab solid area.

    A point is considered outside valid slab area if:
    1. It lies outside ALL outer slab boundary polygons (when slab_polygons provided).
    2. It lies inside ANY interior void / opening polygon (when opening_polygons provided).

    Args:
        pt_xy: (x, y) point coordinates.
        slab_polygons: Sequence of polygon vertex lists for outer slab boundaries.
        opening_polygons: Sequence of polygon vertex lists for interior voids/openings.
        tolerance: Distance tolerance for boundary checking.

    Returns:
        True if point is outside valid solid slab, False if inside.
    """
    if slab_polygons:
        inside_any_slab = any(point_in_polygon_2d(pt_xy, poly, tolerance=tolerance) for poly in slab_polygons if len(poly) >= 3)
        if not inside_any_slab:
            return True

    if opening_polygons:
        inside_any_opening = any(point_in_polygon_2d(pt_xy, poly, tolerance=tolerance) for poly in opening_polygons if len(poly) >= 3)
        if inside_any_opening:
            return True

    return False


def is_point_inside_any_polygon_2d(
    pt_xy: Tuple[float, float],
    polygons: Optional[Sequence[Sequence[Tuple[float, float]]]] = None,
) -> bool:
    """Check if a 2D point lies inside any polygon in a collection."""
    if not polygons:
        return False
    return any(point_in_polygon_2d(pt_xy, poly) for poly in polygons if len(poly) >= 3)


class RebarOptimizer:
    """Convert required strip reinforcement envelope into executable bar pieces."""

    def __init__(self, params: Optional[dict] = None):
        """Initialize optimizer with optional parameter overrides.

        Args:
            params: Optional dictionary matching OptimizerParams field names.
        """
        self.params = OptimizerParams(**(params or {}))
        all_names = list(self.params.rebar_database.keys())
        # Restrict to user-selected sizes when provided (keep DB order).
        if self.params.allowed_bar_sizes:
            allowed = [n for n in all_names if n in set(self.params.allowed_bar_sizes)]
            self._bar_names = allowed if allowed else all_names
        else:
            self._bar_names = all_names
        # Preference order: user priority first, then built-in defaults for the
        # rest so every bar in the database has a defined penalty index.
        default_order = ["phi12", "phi14", "phi16", "phi10", "phi18", "phi8", "phi20", "phi22", "phi25"]
        if self.params.bar_priority:
            pref = [n for n in self.params.bar_priority if n in self.params.rebar_database]
        else:
            pref = []
        for n in default_order:
            if n not in pref:
                pref.append(n)
        for n in all_names:  # ensure custom DB keys are covered too
            if n not in pref:
                pref.append(n)
        self._preferred_order = pref
        self._diam_order_index = {name: i for i, name in enumerate(self._preferred_order)}
        self.scorer = ConstructabilityScorer(
            ConstructabilityWeights(
                length_round_base=self.params.length_round_base,
                max_bars_per_point=self.params.max_bars_per_point,
            )
        )

    def load_data(self, excel_path: str) -> pd.DataFrame:
        """Compatibility placeholder for future reader integration.

        Args:
            excel_path: Path to an Excel file (unused in current module).

        Returns:
            DataFrame when implemented in the future.
        """
        raise NotImplementedError("Reader is intentionally omitted. Use run_from_arrays(...).")

    def calculate_extra(self, required_area: np.ndarray, layer: str) -> np.ndarray:
        """Phase 1: compute extra area above continuous reinforcement.

        Args:
            required_area: Required reinforcement area array along strip.
            layer: Reinforcement layer, either "top" or "bot".

        Returns:
            Array of non-negative extra reinforcement demand.
        """
        base = self._parse_continuous_area(
            self.params.continuous_rebar_top if layer.lower() == "top" else self.params.continuous_rebar_bot
        )
        required_area = np.asarray(required_area, dtype=float)
        return np.maximum(0.0, required_area - base)

    def interpolate(self, stations: np.ndarray, extra: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        """Phase 2: interpolate extra-demand envelope on a dense linear grid.

        Args:
            stations: Original station coordinates.
            extra: Extra area values at original stations.

        Returns:
            Tuple of dense stations and dense interpolated extra values.
        """
        x = np.asarray(stations, dtype=float)
        y = np.asarray(extra, dtype=float)
        if x.ndim != 1 or y.ndim != 1 or len(x) != len(y):
            raise ValueError("stations and extra must be 1D arrays with equal length")
        if len(x) < 2:
            raise ValueError("at least two station points are required")

        order = np.argsort(x)
        x = x[order]
        y = y[order]

        n_points = max(int(self.params.interpolation_points), 1001)
        x_dense = np.linspace(float(x[0]), float(x[-1]), n_points)
        y_dense = np.interp(x_dense, x, y)
        return x_dense, y_dense

    def find_regions(self, x: np.ndarray, extra: np.ndarray) -> List[dict]:
        """Phase 3: detect contiguous regions above demand threshold.

        Args:
            x: Dense station array.
            extra: Dense extra-demand array.

        Returns:
            List of region dictionaries with start/end/peak metadata.
        """
        threshold = float(self.params.region_threshold)
        active = np.asarray(extra, dtype=float) > threshold
        regions: List[dict] = []
        start_idx: Optional[int] = None

        for i, flag in enumerate(active):
            if flag and start_idx is None:
                start_idx = i
            elif not flag and start_idx is not None:
                regions.append(self._build_region(x, extra, start_idx, i - 1))
                start_idx = None

        if start_idx is not None:
            regions.append(self._build_region(x, extra, start_idx, len(x) - 1))

        return regions

    def extend_regions(self, regions: List[dict], x: np.ndarray, extra: np.ndarray) -> List[dict]:
        """Phase 4 + 5: extend regions, enforce detailing rules, and select bars.

        Args:
            regions: Regions detected by find_regions.
            x: Dense station array.
            extra: Dense extra-demand array.

        Returns:
            Regions with updated geometric limits and selected bar combinations.
        """
        if len(x) == 0:
            return []
        l_min = float(np.min(x))
        l_max = float(np.max(x))
        out: List[dict] = []

        for r in regions:
            start = max(l_min, float(r["start"]) - self.params.extend_length)
            end = min(l_max, float(r["end"]) + self.params.extend_length)
            start = self._round_length(start)
            end = self._round_length(end)

            if end <= start:
                end = min(l_max, start + self.params.length_round_base)

            length = end - start
            if length < self.params.min_bar_length:
                deficit = self.params.min_bar_length - length
                start = max(l_min, start - deficit / 2.0)
                end = min(l_max, end + deficit / 2.0)
                start = self._round_length(start)
                end = self._round_length(end)

            peak = self._max_in_span(x, extra, start, end)
            bars = self.select_bars(peak)
            out.append(
                {
                    **r,
                    "start": start,
                    "end": end,
                    "length": end - start,
                    "peak_value": peak,
                    "bars": bars,
                    "provided_area": self._bars_area(bars),
                    "bar_count": sum(c for _, c in bars),
                }
            )

        return out

    def select_bars(self, required_area: float) -> BarSelection:
        """Phase 5: select optimal bar combination for one required area value.

        Args:
            required_area: Required extra area at controlling region peak.

        Returns:
            List of (bar_name, count) tuples.
        """
        required_area = max(0.0, float(required_area))
        if required_area <= self.params.min_area_threshold:
            return []

        # اول ترکیب های بدون قطرهای بزرگ بررسی می شوند تا ساخت پذیری بهتر شود
        small_bars = [n for n in self._bar_names if self._diameter(n) < 20]
        best = self._search_bar_combo(required_area, small_bars)
        if best is None:
            best = self._search_bar_combo(required_area, self._bar_names)
        if best is None:
            return []

        counts: Dict[str, int] = {}
        for name in best:
            counts[name] = counts.get(name, 0) + 1
        return sorted(counts.items(), key=lambda x: self._diameter(x[0]))

    def select_bars_pareto(self, required_area: float) -> List[dict]:
        """Deterministic multi-objective bar selection (replaces NSGA-II).

        Enumerate all feasible combinations up to ``max_bars_per_point`` and
        return the non-dominated (Pareto) set over three objectives:
            - waste area (minimize)
            - bar count (minimize)
            - diameter penalty (minimize, larger/unpreferred bars cost more)

        This is exact and reproducible because the search space is small.

        Args:
            required_area: Required extra area to satisfy at region peak.

        Returns:
            List of candidate dicts sorted by waste, each with keys:
            "bars", "provided_area", "waste", "bar_count", "diameter_penalty".
        """
        required_area = max(0.0, float(required_area))
        if required_area <= self.params.min_area_threshold:
            return []

        candidates: List[dict] = []
        for n in range(1, self.params.max_bars_per_point + 1):
            for combo in combinations_with_replacement(self._bar_names, n):
                if self.params.single_size_only and len(set(combo)) > 1:
                    continue
                area = float(sum(self.params.rebar_database[c] for c in combo))
                if area < required_area:
                    continue
                waste = area - required_area
                diam_penalty = float(sum(self._diam_order_index[c] for c in combo))
                candidates.append(
                    {
                        "objectives": (waste, n, diam_penalty),
                        "bars": self._combo_to_bars(combo),
                        "provided_area": area,
                        "waste": waste,
                        "bar_count": n,
                        "diameter_penalty": diam_penalty,
                    }
                )

        pareto = self._non_dominated(candidates)
        for c in pareto:
            c.pop("objectives", None)
        return sorted(pareto, key=lambda c: (c["waste"], c["bar_count"], c["diameter_penalty"]))

    def merge_regions(self, regions: List[dict]) -> List[dict]:
        """Phase 6: merge adjacent regions by configured gap threshold.

        Args:
            regions: Regions already extended and bar-assigned.

        Returns:
            Merged list of regions.
        """
        if not regions:
            return []
        ordered = sorted(regions, key=lambda r: r["start"])
        merged = [ordered[0].copy()]

        for nxt in ordered[1:]:
            cur = merged[-1]
            gap = nxt["start"] - cur["end"]
            if gap <= self.params.merge_gap_threshold:
                cur["end"] = max(cur["end"], nxt["end"])
                cur["length"] = cur["end"] - cur["start"]
                if nxt["peak_value"] > cur["peak_value"]:
                    cur["peak_value"] = nxt["peak_value"]
                    cur["peak_position"] = nxt.get("peak_position", cur.get("peak_position"))
                bars = self.select_bars(cur["peak_value"])
                cur["bars"] = bars
                cur["provided_area"] = self._bars_area(bars)
                cur["bar_count"] = sum(c for _, c in bars)
            else:
                merged.append(nxt.copy())

        return merged

    def optimize(self, regions: List[dict], x: np.ndarray, extra: np.ndarray, iterations: int) -> List[dict]:
        """Phase 7: iterative refinement of region bounds and bar selection.

        Args:
            regions: Input regions after extension/merge.
            x: Dense station array.
            extra: Dense extra-demand array.
            iterations: Number of optimization passes.

        Returns:
            Refined regions after iterative optimization.
        """
        cur = [r.copy() for r in regions]
        if len(x) == 0:
            return cur
        l_min = float(np.min(x))
        l_max = float(np.max(x))

        for _ in range(int(max(0, iterations))):
            refined: List[dict] = []
            for r in cur:
                actual_start, actual_end = self._actual_positive_bounds(x, extra, r["start"], r["end"])
                start = max(l_min, actual_start - self.params.extend_length)
                end = min(l_max, actual_end + self.params.extend_length)
                start = self._round_length(start)
                end = self._round_length(end)

                if end - start < self.params.min_bar_length:
                    need = self.params.min_bar_length - (end - start)
                    start = max(l_min, start - need / 2.0)
                    end = min(l_max, end + need / 2.0)
                    start = self._round_length(start)
                    end = self._round_length(end)

                new_peak = self._max_in_span(x, extra, start, end)
                old_peak = max(1e-9, float(r.get("peak_value", 0.0)))
                update_bars = abs(new_peak - old_peak) / old_peak > self.params.peak_change_ratio_for_reselect
                bars = self.select_bars(new_peak) if update_bars else r.get("bars", [])

                refined.append(
                    {
                        **r,
                        "start": start,
                        "end": end,
                        "length": end - start,
                        "peak_value": new_peak,
                        "bars": bars,
                        "provided_area": self._bars_area(bars),
                        "bar_count": sum(c for _, c in bars),
                    }
                )

            cur = self.merge_regions(refined)

        return cur

    def filter_regions(self, regions: List[dict]) -> List[dict]:
        """Phase 8: remove regions that do not satisfy minimum requirements.

        Args:
            regions: Regions after optimization.

        Returns:
            Filtered list of valid rebar regions.
        """
        out = []
        for r in regions:
            if r["length"] < self.params.min_bar_length:
                continue
            if r["peak_value"] < self.params.min_area_threshold:
                continue
            out.append(r)
        return out

    def assign_shapes(self, regions: List[dict], strip_geometry: Optional[dict]) -> List[dict]:
        """Phase 9: assign piece shape labels using simplified geometry rules or 2D boundary checks.

        Args:
            regions: Final regions before reporting.
            strip_geometry: Optional geometry dict. Supported keys:
                - length: total strip length
                - openings: list of (start, end) opening spans
                - slab_polygons: list of 2D polygon vertex lists for outer slab boundaries
                - opening_polygons: list of 2D polygon vertex lists for openings/voids
                - beam_polygons: list of 2D beam footprint polygon vertex lists
                - keepout_polygons: list of additional no-go polygon vertex lists
                - xy_func: callable function mapping station -> (X, Y) global coordinate

        Returns:
            Regions with shape, hook, and hook_start/hook_end metadata.
        """
        strip_geometry = strip_geometry or {}
        l_total = float(strip_geometry.get("length", 0.0))
        openings = strip_geometry.get("openings", [])
        slab_polys = strip_geometry.get("slab_polygons")
        opening_polys = strip_geometry.get("opening_polygons")
        beam_polys = strip_geometry.get("beam_polygons") or []
        keepout_polys = list(strip_geometry.get("keepout_polygons") or []) + list(beam_polys)
        xy_func = strip_geometry.get("xy_func")

        has_2d_polys = bool(slab_polys or opening_polys or keepout_polys) and callable(xy_func)
        if has_2d_polys and self.params.auto_hook_at_boundary:
            regions = self._split_regions_at_geometry(
                regions,
                slab_polys=slab_polys,
                opening_polys=opening_polys,
                xy_func=xy_func,
            )

        for r in regions:
            shape = "Straight"
            length = r["end"] - r["start"]
            hook_start = bool(r.pop("_geometry_hook_start", False))
            hook_end = bool(r.pop("_geometry_hook_end", False))

            if has_2d_polys and self.params.auto_hook_at_boundary:
                start_station = float(r["start"])
                end_station = float(r["end"])
                boundary_hook_start, adjusted_start = self._boundary_hook_station(
                    station=start_station,
                    direction=-1.0,
                    slab_polys=slab_polys,
                    opening_polys=opening_polys,
                    keepout_polys=keepout_polys,
                    xy_func=xy_func,
                )
                boundary_hook_end, adjusted_end = self._boundary_hook_station(
                    station=end_station,
                    direction=1.0,
                    slab_polys=slab_polys,
                    opening_polys=opening_polys,
                    keepout_polys=keepout_polys,
                    xy_func=xy_func,
                )
                hook_start = hook_start or boundary_hook_start
                hook_end = hook_end or boundary_hook_end

                if adjusted_start is not None and adjusted_start < float(r["end"]):
                    r["start"] = adjusted_start
                if adjusted_end is not None and adjusted_end > float(r["start"]):
                    r["end"] = adjusted_end
                r["length"] = float(r["end"] - r["start"])

                if hook_start and hook_end:
                    shape = "U-shape"
                elif hook_start or hook_end:
                    shape = "L-shape"
                else:
                    shape = "Straight"
            else:
                # Fallback to station / support zone / 1D opening span rules
                at_start = r["start"] <= self.params.support_zone
                at_end = l_total > 0 and r["end"] >= max(0.0, l_total - self.params.support_zone)

                if (at_start or at_end) and length < 2000:
                    shape = "L-shape"
                    hook_start = at_start
                    hook_end = at_end

                for op in openings:
                    op_start, op_end = float(op[0]), float(op[1])
                    if r["start"] < op_end and r["end"] > op_start:
                        shape = "U-shape"
                        hook_start = True
                        hook_end = True
                        break

            r["shape"] = shape
            r["hook"] = "90" if shape in ("L-shape", "U-shape") else "None"
            r["hook_start"] = hook_start
            r["hook_end"] = hook_end

        return regions

    def _split_regions_at_geometry(
        self,
        regions: List[dict],
        slab_polys,
        opening_polys,
        xy_func,
    ) -> List[dict]:
        """Remove portions of regions that pass outside slabs or through openings."""
        split_regions: List[dict] = []
        cover = max(0.0, float(self.params.cover))
        for region in regions:
            start = float(region["start"])
            end = float(region["end"])
            if end <= start:
                continue
            sample_count = max(1, int(math.ceil((end - start) / 25.0)))
            stations = np.linspace(start, end, sample_count + 1)
            blocked = [
                self._violates_rebar_geometry(
                    xy_func(float(station)), slab_polys, opening_polys, []
                )
                for station in stations
            ]

            interval_start = start if not blocked[0] else None
            blocked_before = bool(blocked[0])
            for index in range(1, len(stations)):
                previous_station = float(stations[index - 1])
                current_station = float(stations[index])
                if blocked[index] == blocked[index - 1]:
                    continue

                if blocked[index]:
                    boundary = self._bisect_geometry_violation(
                        valid_station=previous_station,
                        invalid_station=current_station,
                        slab_polys=slab_polys,
                        opening_polys=opening_polys,
                        keepout_polys=[],
                        xy_func=xy_func,
                    )
                    if interval_start is not None:
                        self._append_geometry_interval(
                            split_regions,
                            region,
                            interval_start + (cover if blocked_before else 0.0),
                            boundary - cover,
                            hook_start=blocked_before,
                            hook_end=True,
                        )
                    interval_start = None
                else:
                    boundary = self._bisect_geometry_violation(
                        valid_station=current_station,
                        invalid_station=previous_station,
                        slab_polys=slab_polys,
                        opening_polys=opening_polys,
                        keepout_polys=[],
                        xy_func=xy_func,
                    )
                    interval_start = boundary
                    blocked_before = True

            if interval_start is not None:
                self._append_geometry_interval(
                    split_regions,
                    region,
                    interval_start + (cover if blocked_before else 0.0),
                    end - (cover if blocked[-1] else 0.0),
                    hook_start=blocked_before,
                    hook_end=bool(blocked[-1]),
                )
        return split_regions

    @staticmethod
    def _append_geometry_interval(
        output: List[dict],
        region: dict,
        start: float,
        end: float,
        hook_start: bool,
        hook_end: bool,
    ) -> None:
        if end <= start:
            return
        output.append(
            {
                **region,
                "start": float(start),
                "end": float(end),
                "length": float(end - start),
                "_geometry_hook_start": hook_start,
                "_geometry_hook_end": hook_end,
            }
        )

    def _boundary_hook_station(
        self,
        station: float,
        direction: float,
        slab_polys,
        opening_polys,
        keepout_polys,
        xy_func,
    ) -> Tuple[bool, Optional[float]]:
        """Find whether development beyond a station violates slab/beam geometry."""
        pt = xy_func(float(station))
        if self._violates_rebar_geometry(pt, slab_polys, opening_polys, keepout_polys):
            return True, None

        development = float(self.params.d_effective or 0.0)
        if development <= 0.0:
            return False, None

        sign = 1.0 if direction >= 0.0 else -1.0
        previous_station = float(station)
        step_count = max(4, min(80, int(math.ceil(development / 50.0))))
        blocked_station = None
        for i in range(1, step_count + 1):
            current_station = float(station) + sign * development * i / step_count
            current_pt = xy_func(current_station)
            if self._violates_rebar_geometry(current_pt, slab_polys, opening_polys, keepout_polys):
                blocked_station = self._bisect_geometry_violation(
                    valid_station=previous_station,
                    invalid_station=current_station,
                    slab_polys=slab_polys,
                    opening_polys=opening_polys,
                    keepout_polys=keepout_polys,
                    xy_func=xy_func,
                )
                break
            previous_station = current_station

        if blocked_station is None:
            return False, None

        cover = max(0.0, float(self.params.cover))
        adjusted_station = blocked_station - sign * cover
        return True, adjusted_station

    def _bisect_geometry_violation(
        self,
        valid_station: float,
        invalid_station: float,
        slab_polys,
        opening_polys,
        keepout_polys,
        xy_func,
    ) -> float:
        """Approximate the first station where geometry becomes invalid."""
        low = float(valid_station)
        high = float(invalid_station)
        for _ in range(24):
            mid = (low + high) / 2.0
            pt = xy_func(mid)
            if self._violates_rebar_geometry(pt, slab_polys, opening_polys, keepout_polys):
                high = mid
            else:
                low = mid
        return high

    @staticmethod
    def _violates_rebar_geometry(pt_xy, slab_polys, opening_polys, keepout_polys) -> bool:
        return is_point_outside_slab(pt_xy, slab_polys, opening_polys) or is_point_inside_any_polygon_2d(pt_xy, keepout_polys)

    def score_constructability(self, designs: List[dict]) -> Dict[str, float]:
        """Return market-practice constructability breakdown for a layout.

        Args:
            designs: List of piece dicts (regions) with bars/length/shape and
                provided/required area info.

        Returns:
            Dict with per-rule values R1..R7, total, and normalized score.
        """
        return self.scorer.breakdown(designs)

    def generate_schedule(self, designs: List[dict]) -> pd.DataFrame:
        """Phase 10A/B: convert region designs into a schedule DataFrame.

        Args:
            designs: Combined top/bottom piece dictionaries.

        Returns:
            Schedule DataFrame for execution and reporting.
        """
        rows = []
        for d in designs:
            bars = d.get("bars", [])
            rows.append(
                {
                    "Strip": d.get("strip", "Strip-1"),
                    "Layer": d.get("layer", "TOP"),
                    "Piece_ID": d.get("mark", ""),
                    "Bars": self._bars_text(bars),
                    "Length_mm": d["length"],
                    "Start_mm": d["start"],
                    "End_mm": d["end"],
                    "Peak_Area_mm2": d["peak_value"],
                    "Provided_Area_mm2": d.get("provided_area", self._bars_area(bars)),
                    "Shape": d.get("shape", "Straight"),
                    "Weight_kg": self._piece_weight_kg(bars, d["length"]),
                }
            )
        return pd.DataFrame(rows)

    def plot_envelope(
        self,
        stations: np.ndarray,
        required: np.ndarray,
        designs: List[dict],
        layer: str,
        save_path: Optional[str] = None,
        dpi: int = 150,
    ):
        """Phase 10C Plot 1: plot required, continuous, and extra envelopes.

        Args:
            stations: Station coordinates used for plotting.
            required: Required area values at stations.
            designs: Piece regions to overlay as spans.
            layer: "top" or "bot" layer label.
            save_path: Optional image path (e.g. PNG/SVG). When given, the
                figure is saved and closed.
            dpi: Resolution used when saving to a raster image.

        Returns:
            The matplotlib Figure (also when saved).
        """
        plt = _get_plt()
        cont = self._parse_continuous_area(
            self.params.continuous_rebar_top if layer.lower() == "top" else self.params.continuous_rebar_bot
        )
        extra = np.maximum(0.0, np.asarray(required) - cont)

        fig, ax = plt.subplots(figsize=(10, 4))
        ax.plot(stations, required, label="Required", lw=2)
        ax.plot(stations, np.full_like(stations, cont, dtype=float), label="Continuous", lw=2)
        ax.plot(stations, extra, label="Extra", lw=2)

        for d in designs:
            ax.axvspan(d["start"], d["end"], alpha=0.12)

        ax.set_xlabel("Station (mm)")
        ax.set_ylabel("Area (mm2)")
        ax.set_title(f"{layer.upper()} Envelope")
        ax.legend()
        fig.tight_layout()
        if save_path:
            fig.savefig(save_path, dpi=dpi)
            plt.close(fig)
        return fig

    def plot_placement(
        self,
        designs: List[dict],
        strip_width: float = 1000.0,
        save_path: Optional[str] = None,
        dpi: int = 150,
    ):
        """Phase 10C Plot 2: plot longitudinal placement of selected pieces.

        Args:
            designs: Piece regions containing start/end/mark info.
            strip_width: Visual width scale for plotting only.
            save_path: Optional image path. When given, the figure is saved
                and closed.
            dpi: Resolution used when saving to a raster image.

        Returns:
            The matplotlib Figure, or None if there is nothing to draw.
        """
        if not designs:
            return None

        plt = _get_plt()
        fig, ax = plt.subplots(figsize=(10, 4))
        ys = np.linspace(0.15 * strip_width, 0.85 * strip_width, len(designs))

        for y, d in zip(ys, designs):
            ax.plot([d["start"], d["end"]], [y, y], lw=3)
            ax.text((d["start"] + d["end"]) / 2.0, y + 0.03 * strip_width, d.get("mark", ""), ha="center")

        ax.set_xlabel("Station (mm)")
        ax.set_ylabel("Strip width projection")
        ax.set_title("Rebar Placement")
        fig.tight_layout()
        if save_path:
            fig.savefig(save_path, dpi=dpi)
            plt.close(fig)
        return fig

    def export_dxf(self, designs: List[dict], output_path: str) -> None:
        """Phase 10D: export simplified piece lines to DXF.

        Each piece is drawn as a polyline on its layer (top/bottom) with a
        text label showing the bar selection above the line.

        Args:
            designs: Piece list containing geometry and layer tags.
            output_path: Target DXF file path.
        """
        try:
            import ezdxf
        except ImportError as exc:
            raise ImportError(
                "Install ezdxf to enable DXF export "
                "(pip install etabs-api[dxf] or pip install ezdxf)."
            ) from exc

        doc = ezdxf.new("R2010")  # type: ignore[attr-defined]
        msp = doc.modelspace()

        if "REBAR_TOP" not in doc.layers:
            doc.layers.add("REBAR_TOP", color=1)
        if "REBAR_BOT" not in doc.layers:
            doc.layers.add("REBAR_BOT", color=5)

        for d in designs:
            is_top = d.get("layer", "TOP").upper() == "TOP"
            layer = "REBAR_TOP" if is_top else "REBAR_BOT"
            y = 100.0 if is_top else 0.0

            hook_len = float(self.params.hook_length) if self.params.hook_length is not None else 12.0 * self._get_max_bar_diameter(d.get("bars", []))
            pts = []
            if d.get("hook_start", False) or d.get("shape") in ("L-shape", "U-shape"):
                pts.append((d["start"], y + hook_len))
            pts.append((d["start"], y))
            pts.append((d["end"], y))
            if d.get("hook_end", False) or d.get("shape") == "U-shape":
                pts.append((d["end"], y + hook_len))

            msp.add_lwpolyline(pts, dxfattribs={"layer": layer})
            label = self._bars_text(d.get("bars", []))
            mark = d.get("mark", "")
            text = f"{mark} {label} L={int(round(d['length']))}".strip()
            msp.add_text(
                text,
                dxfattribs={"layer": layer, "height": 25.0},
            ).set_placement(((d["start"] + d["end"]) / 2.0, y + 15.0))

        doc.saveas(output_path)

    def export_solution(
        self,
        layout: dict,
        basename: str,
        formats: Sequence[str] = ("png", "dxf"),
        strip_width: float = 1000.0,
        dpi: int = 150,
    ) -> Dict[str, str]:
        """Export one solution layout to image and/or DXF files.

        Args:
            layout: A solution dict from ``generate_solutions`` (e.g.
                ``solutions["knee_point"]``), containing "designs".
            basename: Output path without extension; extensions are appended
                per requested format (e.g. ``out/strip1_knee``).
            formats: Any of "png"/"svg"/"pdf" (image via matplotlib) and "dxf".
            strip_width: Visual width scale for the placement image.
            dpi: Image resolution for raster formats.

        Returns:
            Mapping of format -> written file path.
        """
        designs = layout.get("designs") if isinstance(layout, dict) else None
        if not designs:
            raise ValueError("layout must contain a non-empty 'designs' list.")

        written: Dict[str, str] = {}
        for fmt in formats:
            fmt_l = fmt.lower().lstrip(".")
            path = f"{basename}.{fmt_l}"
            if fmt_l == "dxf":
                self.export_dxf(designs, path)
            elif fmt_l in ("png", "svg", "pdf"):
                self.plot_placement(designs, strip_width=strip_width, save_path=path, dpi=dpi)
            else:
                raise ValueError(f"Unsupported format: {fmt}")
            written[fmt_l] = path
        return written

    def run_from_etabs_slab(
        self,
        database,
        stories: Optional[Sequence[str]] = None,
        strip_objects: Optional[Sequence[str]] = None,
        layers: Optional[Sequence[str]] = None,
        top_bottom: str = "both",
        statuses: Optional[Sequence[str]] = None,
        strip_geometry: Optional[dict] = None,
    ) -> dict:
        """Bridge ETABS slab table output to optimizer runs per strip.

        Args:
            database: ETABS database interface (expects
                ``get_slab_rebars_for_drawing`` method).
            stories: Optional story filter.
            strip_objects: Optional strip name filter.
            layers: Optional layer filter (e.g. A/B/Other).
            top_bottom: One of ``top``, ``bot``, ``both``.
            statuses: Optional status filter.
            strip_geometry: Optional geometry passed to ``run_from_arrays``.

        Returns:
            Dict with ``input`` DataFrame and ``strips`` results keyed by
            ``(Story, StripObject, Layer)``.
        """
        df = database.get_slab_rebars_for_drawing(
            stories=stories,
            strip_objects=strip_objects,
            layers=layers,
            top_bottom=top_bottom,
            statuses=statuses,
        )
        if df is None or len(df) == 0:
            return {"input": df, "strips": {}}

        strip_results: Dict[Tuple[str, str, str], dict] = {}
        group_cols = ["Story", "StripObject", "Layer"]
        for (story, strip_obj, layer), grp in df.groupby(group_cols):
            top_grp = grp[grp["Face"] == "TOP"][["Station", "Area"]]
            bot_grp = grp[grp["Face"] == "BOT"][["Station", "Area"]]

            top_map = top_grp.groupby("Station")["Area"].max().to_dict()
            bot_map = bot_grp.groupby("Station")["Area"].max().to_dict()
            stations = sorted(set(top_map.keys()) | set(bot_map.keys()))
            if len(stations) < 2:
                continue

            required_top = [float(top_map.get(s, 0.0)) for s in stations]
            required_bot = [float(bot_map.get(s, 0.0)) for s in stations]
            strip_name = f"{story}|{strip_obj}|{layer}"
            group_strip_geometry = self._strip_geometry_for_group(strip_geometry, story, strip_obj, layer, grp)
            strip_results[(story, strip_obj, layer)] = self.run_from_arrays(
                stations=stations,
                required_top=required_top,
                required_bot=required_bot,
                strip_name=strip_name,
                strip_geometry=group_strip_geometry,
            )

        return {"input": df, "strips": strip_results}

    def _strip_geometry_for_group(self, strip_geometry, story, strip_obj, layer, grp) -> Optional[dict]:
        if strip_geometry is None:
            geometry = {}
        elif callable(strip_geometry):
            resolved_geometry = strip_geometry(story, strip_obj, layer, grp.copy()) or {}
            geometry = dict(resolved_geometry) if isinstance(resolved_geometry, dict) else {}
        elif isinstance(strip_geometry, dict):
            geometry = dict(strip_geometry)
            by_story = geometry.pop("by_story", None) or {}
            if story in by_story:
                geometry.update(by_story[story])
            by_strip = geometry.pop("by_strip", None) or {}
            for key in ((story, strip_obj, layer), (story, strip_obj), strip_obj):
                if key in by_strip:
                    geometry.update(by_strip[key])
                    break
        else:
            return None

        if "xy_func" not in geometry:
            xy_func = self._xy_func_from_group(grp)
            if xy_func is not None:
                geometry["xy_func"] = xy_func
        return geometry or None

    @staticmethod
    def _xy_func_from_group(grp):
        required_cols = {"Station", "GlobalX", "GlobalY"}
        if not required_cols.issubset(set(getattr(grp, "columns", []))):
            return None
        coords = grp[["Station", "GlobalX", "GlobalY"]].dropna()
        if len(coords) < 2:
            return None
        coords = coords.groupby("Station", as_index=False)[["GlobalX", "GlobalY"]].first().sort_values("Station")
        stations = coords["Station"].to_numpy(dtype=float)
        xs = coords["GlobalX"].to_numpy(dtype=float)
        ys = coords["GlobalY"].to_numpy(dtype=float)
        if len(stations) < 2 or np.any(np.diff(stations) <= 0.0):
            return None

        def _interp_with_extrapolation(values: np.ndarray, station: float) -> float:
            station = float(station)
            if station < stations[0]:
                slope = (values[1] - values[0]) / (stations[1] - stations[0])
                return float(values[0] + slope * (station - stations[0]))
            if station > stations[-1]:
                slope = (values[-1] - values[-2]) / (stations[-1] - stations[-2])
                return float(values[-1] + slope * (station - stations[-1]))
            return float(np.interp(station, stations, values))

        def _xy_func(station: float):
            return (_interp_with_extrapolation(xs, station), _interp_with_extrapolation(ys, station))

        return _xy_func

    def generate_etabs_slab_summary_table(
        self,
        bridge_result: dict,
        solution_key: str = "knee_point",
    ) -> pd.DataFrame:
        """Generate a station-by-station summary table comparing ETABS demand,
        1.33x demand factor (where applicable), baseline continuous rebar, extra demand,
        and provided rebar area for TOP and BOT faces.

        Columns:
            Story, StripObject, Layer, Station, GlobalX, GlobalY,
            As_req_TOP, As_1.33_TOP, As_continuous_TOP, As_drawn_TOP,
            As_req_BOT, As_1.33_BOT, As_continuous_BOT, As_drawn_BOT

        Args:
            bridge_result: Output dictionary from ``run_from_etabs_slab``.
            solution_key: Which layout solution to pick per strip (default: "knee_point").

        Returns:
            pandas DataFrame containing the full station-by-station summary.
        """
        input_df = bridge_result.get("input")
        strips = bridge_result.get("strips", {})
        if input_df is None or len(input_df) == 0:
            return pd.DataFrame()

        cont_top = float(self.params.continuous_rebar_top)
        cont_bot = float(self.params.continuous_rebar_bot)

        def _pick_layout(run_result: dict) -> dict:
            solutions = run_result.get("solutions", {})
            layout = solutions.get(solution_key)
            if layout is None:
                layout = solutions.get("min_weight")
            if layout is None:
                pareto = solutions.get("pareto", [])
                if pareto:
                    layout = pareto[0]
            if layout is None:
                designs = run_result.get("top", {}).get("regions", []) + run_result.get("bottom", {}).get("regions", [])
                layout = {"designs": designs}
            return layout

        rows = []
        group_cols = ["Story", "StripObject", "Layer"]

        for (story, strip_obj, layer), grp in input_df.groupby(group_cols):
            run_result = strips.get((story, strip_obj, layer))
            if not run_result:
                continue

            layout = _pick_layout(run_result)
            designs = layout.get("designs", [])
            top_designs = [d for d in designs if d.get("layer", "TOP").upper() == "TOP"]
            bot_designs = [d for d in designs if d.get("layer", "TOP").upper() == "BOT"]

            top_grp = grp[grp["Face"] == "TOP"]
            bot_grp = grp[grp["Face"] == "BOT"]

            station_points = grp.groupby("Station", as_index=False)[["GlobalX", "GlobalY"]].mean()
            station_map = {row["Station"]: (row["GlobalX"], row["GlobalY"]) for _, row in station_points.iterrows()}
            stations = sorted(station_map.keys())

            top_req_map = top_grp.groupby("Station")["Area"].max().to_dict()
            bot_req_map = bot_grp.groupby("Station")["Area"].max().to_dict()

            for st in stations:
                gx, gy = station_map[st]
                as_req_top = float(top_req_map.get(st, 0.0))
                as_req_bot = float(bot_req_map.get(st, 0.0))

                as_133_top = round(as_req_top * 1.33, 2)
                as_133_bot = round(as_req_bot * 1.33, 2)

                # Calculate provided rebar area drawn at station 'st'
                extra_drawn_top = 0.0
                for d in top_designs:
                    if float(d["start"]) <= st <= float(d["end"]):
                        extra_drawn_top += float(d.get("provided_area", self._bars_area(d.get("bars", []))))

                extra_drawn_bot = 0.0
                for d in bot_designs:
                    if float(d["start"]) <= st <= float(d["end"]):
                        extra_drawn_bot += float(d.get("provided_area", self._bars_area(d.get("bars", []))))

                as_total_top = round(cont_top + extra_drawn_top, 2)
                as_total_bot = round(cont_bot + extra_drawn_bot, 2)

                rows.append({
                    "Story": story,
                    "StripObject": strip_obj,
                    "Layer": layer,
                    "Station": st,
                    "GlobalX": gx,
                    "GlobalY": gy,
                    "As_req_TOP": as_req_top,
                    "As_1.33_TOP": as_133_top,
                    "As_cont_TOP": cont_top,
                    "As_drawn_TOP": as_total_top,
                    "As_req_BOT": as_req_bot,
                    "As_1.33_BOT": as_133_bot,
                    "As_cont_BOT": cont_bot,
                    "As_drawn_BOT": as_total_bot,
                })

        return pd.DataFrame(rows)

    def export_etabs_slab_to_dxf(
        self,
        etabs,
        bridge_result: dict,
        output_path: str,
        solution_key: str = "knee_point",
        top_color: int = 5,
        bot_color: int = 3,
        story_note_label: str = "Slab reinforcement",
        draw_floor_plan: bool = True,
    ) -> int:
        """Export slab-strip optimizer layouts (from ETABS bridge) to one DXF.

        Args:
            etabs: Active ETABS model object (for story order/boundboxes).
            bridge_result: Output of ``run_from_etabs_slab``.
            output_path: Target DXF path.
            solution_key: Preferred solution key, e.g. ``knee_point``.

        Returns:
            Number of slab rebar polylines written to the DXF modelspace.
        """
        try:
            import ezdxf
            from ezdxf.enums import TextEntityAlignment
        except ImportError as exc:
            raise ImportError(
                "Install ezdxf to enable DXF export "
                "(pip install etabs-api[dxf] or pip install ezdxf)."
            ) from exc

        strips = (bridge_result or {}).get("strips", {})
        source_df = (bridge_result or {}).get("input", None)
        if not strips:
            raise ValueError("bridge_result contains no strip optimization results.")
        if source_df is None or len(source_df) == 0:
            raise ValueError("bridge_result input data is required for GlobalX/GlobalY based DXF export.")
        if "GlobalX" not in source_df.columns or "GlobalY" not in source_df.columns:
            raise ValueError("bridge_result input data must include GlobalX and GlobalY columns.")

        doc = ezdxf.new("R2010")  # type: ignore[attr-defined]
        msp = doc.modelspace()

        for layer_name, color in (
            ("REBAR_TOP", int(top_color)),
            ("REBAR_BOT", int(bot_color)),
            ("FLOOR_NOTE", 3),
        ):
            if layer_name not in doc.layers:
                doc.layers.add(layer_name, color=color)
            else:
                doc.layers.get(layer_name).dxf.color = color

        stories_in_data = sorted({k[0] for k in strips.keys()})
        try:
            story_order = [s for s in etabs.story.storyname_and_levels().keys() if s in stories_in_data]
        except Exception:
            story_order = list(stories_in_data)
        for s in stories_in_data:
            if s not in story_order:
                story_order.append(s)

        create_floor_plan_block_fn = None
        if draw_floor_plan:
            try:
                from etabs_api.etabs_api_export.export_plans_to_dxf import create_floor_plan_block as _cfpb
                create_floor_plan_block_fn = _cfpb
            except Exception as exc:
                raise RuntimeError(
                    "draw_floor_plan=True but create_floor_plan_block import failed; "
                    "cannot draw beams/columns in slab DXF export."
                ) from exc

        story_x_offset: Dict[str, float] = {}
        dx = 0.0
        min_story_gap = 1500.0
        for story in story_order:
            story_x_offset[story] = dx
            df_story = source_df[source_df["Story"] == story]
            if len(df_story):
                width = float(df_story["GlobalX"].max() - df_story["GlobalX"].min())
            else:
                width = 0.0
            if width <= 0:
                try:
                    xmin, ymin, xmax, ymax = etabs.story.get_story_boundbox(story, len_unit='m')
                    width = (float(xmax) - float(xmin)) * 1000.0
                except Exception:
                    width = 0.0
            if width <= 0:
                width = 10000.0
            dx += (width * 1.3) + min_story_gap

        y_span = float(source_df["GlobalY"].max() - source_df["GlobalY"].min()) if len(source_df) else 0.0
        if y_span <= 0:
            y_span = 4000.0
        face_y_offset = {
            "TOP": 0.0,
            "BOT": -(y_span * 1.4),
        }

        if create_floor_plan_block_fn is not None:
            try:
                etabs.set_current_unit('N', 'mm')
            except Exception:
                pass
            for story in story_order:
                x_off = float(story_x_offset.get(story, 0.0))
                block_name = create_floor_plan_block_fn(doc, etabs, story)
                msp.add_blockref(block_name, insert=(x_off, face_y_offset["TOP"]), dxfattribs={"layer": "0"})
                msp.add_blockref(block_name, insert=(x_off, face_y_offset["BOT"]), dxfattribs={"layer": "0"})

        story_levels = {}
        try:
            story_levels = dict(etabs.story.storyname_and_levels())
        except Exception:
            story_levels = {}
        for story in story_order:
            df_story = source_df[source_df["Story"] == story]
            if len(df_story) == 0:
                continue
            level = float(story_levels.get(story, 0.0))
            x_off = float(story_x_offset.get(story, 0.0))
            note_x = float(df_story["GlobalX"].min()) + x_off
            note_y = float(df_story["GlobalY"].min()) + face_y_offset["BOT"] - (0.10 * y_span)
            note = msp.add_text(
                f"{story} | {int(round(level * 100))} | {story_note_label}",
                dxfattribs={"layer": "FLOOR_NOTE", "height": 220.0, "style": "Standard"},
            )
            note.set_placement((note_x, note_y))

        def _pick_layout(run_result: dict) -> dict:
            solutions = run_result.get("solutions", {})
            layout = solutions.get(solution_key)
            if layout is None:
                layout = solutions.get("min_weight")
            if layout is None:
                pareto = solutions.get("pareto", [])
                if pareto:
                    layout = pareto[0]
            if layout is None:
                designs = run_result.get("top", {}).get("regions", []) + run_result.get("bottom", {}).get("regions", [])
                layout = {"designs": designs}
            return layout

        ordered_items = sorted(
            strips.items(),
            key=lambda kv: (
                story_order.index(kv[0][0]) if kv[0][0] in story_order else len(story_order),
                kv[0][1],
                kv[0][2],
            ),
        )

        drawn_region_count = 0
        for (story, strip_obj, layer), run_result in ordered_items:
            x_offset = float(story_x_offset.get(story, 0.0))
            strip_df = source_df[
                (source_df["Story"] == story)
                & (source_df["StripObject"] == strip_obj)
                & (source_df["Layer"] == layer)
            ].copy()
            if len(strip_df) == 0:
                continue

            strip_points = (
                strip_df.groupby("Station", as_index=False)[["GlobalX", "GlobalY"]]
                .mean()
                .sort_values("Station")
            )
            if len(strip_points) < 2:
                continue

            s_vals = strip_points["Station"].to_numpy(dtype=float)
            x_vals = strip_points["GlobalX"].to_numpy(dtype=float)
            y_vals = strip_points["GlobalY"].to_numpy(dtype=float)

            def _xy_at_station(station: float) -> Tuple[float, float]:
                st = float(np.clip(station, s_vals[0], s_vals[-1]))
                x = float(np.interp(st, s_vals, x_vals))
                y = float(np.interp(st, s_vals, y_vals))
                return x, y

            layout = _pick_layout(run_result)
            designs = layout.get("designs", [])
            if not designs:
                continue

            for d in designs:
                is_top = d.get("layer", "TOP").upper() == "TOP"
                layer_name = "REBAR_TOP" if is_top else "REBAR_BOT"
                face_key = "TOP" if is_top else "BOT"
                x1, y1 = _xy_at_station(float(d["start"]))
                x2, y2 = _xy_at_station(float(d["end"]))
                x1 += x_offset
                x2 += x_offset
                y1 += face_y_offset[face_key]
                y2 += face_y_offset[face_key]

                geom_len = math.hypot(x2 - x1, y2 - y1)
                if geom_len <= 1e-6:
                    continue

                # Calculate normal vector for 90° hooks (perpendicular to bar line)
                dx_bar = x2 - x1
                dy_bar = y2 - y1
                # Perpendicular direction
                n1x, n1y = -dy_bar / geom_len, dx_bar / geom_len
                # For 2D drawing, choose hook direction into slab interior or standard offset
                hook_dir_x, hook_dir_y = (n1x, n1y) if is_top else (-n1x, -n1y)

                # Determine 90° hook length based on max bar diameter (12 * max_db) unless overridden
                if self.params.hook_length is not None:
                    hook_len = float(self.params.hook_length)
                else:
                    max_db = self._get_max_bar_diameter(d.get("bars", []))
                    hook_len = 12.0 * max_db

                # Determine 90° hook vertices
                hook_start = d.get("hook_start", False) or (d.get("shape") in ("L-shape", "U-shape") and d.get("start") <= self.params.support_zone)
                hook_end = d.get("hook_end", False) or (d.get("shape") in ("L-shape", "U-shape") and d.get("end") >= s_vals[-1] - self.params.support_zone)

                if d.get("shape") == "U-shape":
                    hook_start = True
                    hook_end = True

                polyline_pts = []
                if hook_start:
                    hx1 = x1 + hook_dir_x * hook_len
                    hy1 = y1 + hook_dir_y * hook_len
                    polyline_pts.append((hx1, hy1))
                
                polyline_pts.append((x1, y1))
                polyline_pts.append((x2, y2))

                if hook_end:
                    hx2 = x2 + hook_dir_x * hook_len
                    hy2 = y2 + hook_dir_y * hook_len
                    polyline_pts.append((hx2, hy2))

                msp.add_lwpolyline(polyline_pts, dxfattribs={"layer": layer_name})
                drawn_region_count += 1

                label = self._bars_text(d.get("bars", []))
                length_mm = float(d.get("length", abs(float(d["end"]) - float(d["start"]))))
                length_cm = int(round(length_mm / 10.0))
                txt = f"{label} L={length_cm}".strip()
                if txt and length_cm > 0:
                    angle = math.degrees(math.atan2(y2 - y1, x2 - x1))
                    tx = (x1 + x2) / 2.0
                    ty = (y1 + y2) / 2.0
                    # Keep horizontal centering at midpoint, then move labels
                    # off the bar by a normal offset and slightly upward in
                    # global +Y for better readability.
                    dx_bar = x2 - x1
                    dy_bar = y2 - y1
                    bar_len = math.hypot(dx_bar, dy_bar)
                    if bar_len > 1e-9:
                        n1x, n1y = -dy_bar / bar_len, dx_bar / bar_len
                        n2x, n2y = -n1x, -n1y
                        nx, ny = (n1x, n1y) if n1y >= n2y else (n2x, n2y)
                    else:
                        nx, ny = 0.0, 1.0

                    label_offset_normal = 180.0
                    label_offset_up = 80.0
                    tx += nx * label_offset_normal
                    ty += ny * label_offset_normal + label_offset_up

                    text = msp.add_text(
                        txt,
                        dxfattribs={"layer": layer_name, "height": 180.0, "style": "Standard"},
                    )
                    text.dxf.rotation = angle
                    text.set_placement((tx, ty), align=TextEntityAlignment.MIDDLE_CENTER)

        if drawn_region_count == 0:
            raise ValueError(
                "No drawable slab rebar regions were generated. "
                "Run slab design in ETABS and verify the table 'Concrete Slab Design - Flexure and Shear Data' "
                "contains valid stations/areas for the selected filters."
            )

        auditor = doc.audit()
        if auditor.errors:
            preview = "; ".join(str(e) for e in auditor.errors[:5])
            raise ValueError(f"DXF audit reported errors before save: {preview}")
        if auditor.fixes:
            preview = "; ".join(getattr(f, "message", str(f)) for f in auditor.fixes[:5])
            raise ValueError(f"DXF audit required fixes before save: {preview}")

        doc.saveas(output_path)
        out_path = Path(output_path)
        tail = out_path.read_bytes()[-2048:]
        if b"ENDSEC" not in tail or b"EOF" not in tail:
            raise IOError(f"DXF save verification failed: ENDSEC/EOF missing in {out_path}")
        return drawn_region_count

    def run(self, excel_path: str) -> dict:
        """Compatibility placeholder for original API shape.

        Args:
            excel_path: Path to external source file (unused currently).

        Returns:
            Dictionary result structure when implemented in future.
        """
        raise NotImplementedError("Reader is intentionally omitted. Use run_from_arrays(...).")

    def run_from_arrays(
        self,
        stations: Sequence[float],
        required_top: Sequence[float],
        required_bot: Sequence[float],
        strip_name: str = "Strip-1",
        strip_geometry: Optional[dict] = None,
    ) -> dict:
        """Run full optimizer pipeline for one strip from raw arrays.

        Args:
            stations: Station coordinates array.
            required_top: Required top reinforcement area array.
            required_bot: Required bottom reinforcement area array.
            strip_name: Strip identifier for output schedule.
            strip_geometry: Optional geometry info for shape assignment.

        Returns:
            Dictionary containing per-layer regions and combined schedule.
        """
        stations_arr = np.asarray(stations, dtype=float)
        top_arr = np.asarray(required_top, dtype=float)
        bot_arr = np.asarray(required_bot, dtype=float)

        if len(stations_arr) < 2:
            raise ValueError("At least 2 station points are required.")
        if len(stations_arr) != len(top_arr) or len(stations_arr) != len(bot_arr):
            raise ValueError("stations, required_top and required_bot must have equal length.")

        results = {
            "strip": strip_name,
            "top": self._run_layer(stations_arr, top_arr, "TOP", strip_name, strip_geometry),
            "bottom": self._run_layer(stations_arr, bot_arr, "BOT", strip_name, strip_geometry),
        }

        all_designs = results["top"]["regions"] + results["bottom"]["regions"]
        results["schedule"] = self.generate_schedule(all_designs)
        results["solutions"] = self.generate_solutions(results)
        return results

    def generate_solutions(self, run_result: dict, max_combinations: int = 20000) -> dict:
        """Build deterministic multi-objective strip solutions and pick specials.

        For each region a deterministic Pareto front of bar options is computed
        (``select_bars_pareto``). Strip-level layouts are then formed and scored
        on three objectives:
            - total weight (minimize)
            - total waste area (minimize)
            - constructability (maximize)

        From the non-dominated strip-level set, four special solutions are
        selected: min-weight, min-waste, max-constructability, and the
        knee-point (closest to the ideal point in normalized objective space).

        Args:
            run_result: Output dict of ``run_from_arrays`` (uses top/bottom regions).
            max_combinations: Cap on full Cartesian enumeration of region fronts.
                Above this, greedy per-strategy candidates are used instead.

        Returns:
            Dict with keys "pareto", "min_weight", "min_waste",
            "max_constructability", and "knee_point".
        """
        regions = run_result["top"]["regions"] + run_result["bottom"]["regions"]
        if not regions:
            return {"pareto": [], "min_weight": None, "min_waste": None,
                    "max_constructability": None, "knee_point": None}

        fronts: List[List[dict]] = []
        for r in regions:
            front = self.select_bars_pareto(r["peak_value"])
            if not front:
                bars = r.get("bars", [])
                front = [
                    {
                        "bars": bars,
                        "provided_area": r.get("provided_area", self._bars_area(bars)),
                        "waste": 0.0,
                        "bar_count": sum(c for _, c in bars),
                        "diameter_penalty": 0.0,
                    }
                ]
            fronts.append(front)

        layouts = self._enumerate_layouts(regions, fronts, max_combinations)
        pareto = self._non_dominated(layouts)

        min_weight = min(pareto, key=lambda l: (l["weight"], l["waste"]))
        min_waste = min(pareto, key=lambda l: (l["waste"], l["weight"]))
        max_const = max(pareto, key=lambda l: (l["constructability"], -l["weight"]))
        knee = self._knee_point(pareto)

        # Objectives tuple is an internal scoring artifact; drop after selection.
        for lay in layouts:
            lay.pop("objectives", None)

        return {
            "pareto": pareto,
            "min_weight": min_weight,
            "min_waste": min_waste,
            "max_constructability": max_const,
            "knee_point": knee,
        }

    def compare_solutions(self, solutions: dict) -> pd.DataFrame:
        """Summarize the special solutions side by side for review.

        Builds one row per strategy (min_weight, min_waste,
        max_constructability, knee_point) with the headline metrics so a
        reviewer can pick a layout at a glance.

        Args:
            solutions: Output dict of ``generate_solutions``.

        Returns:
            DataFrame with columns: Strategy, Weight_kg, Waste_mm2,
            Constructability, Norm_Constructability, Piece_Count, Diameters.
            Empty if no solutions are available.
        """
        order = [
            ("min_weight", "Min-Weight"),
            ("min_waste", "Min-Waste"),
            ("max_constructability", "Max-Constructability"),
            ("knee_point", "Knee-Point"),
        ]
        rows = []
        for key, label in order:
            layout = solutions.get(key)
            if not layout:
                continue
            designs = layout["designs"]
            diameters = sorted(
                {self._diameter(name) for d in designs for name, _ in d.get("bars", [])}
            )
            rows.append(
                {
                    "Strategy": label,
                    "Weight_kg": round(layout["weight"], 2),
                    "Waste_mm2": round(layout["waste"], 1),
                    "Constructability": round(layout["constructability"], 2),
                    "Norm_Constructability": round(self.scorer.normalized_score(designs), 4),
                    "Piece_Count": len(designs),
                    "Diameters": ", ".join(f"phi{d}" for d in diameters),
                }
            )
        return pd.DataFrame(rows)

    def _enumerate_layouts(
        self,
        regions: List[dict],
        fronts: List[List[dict]],
        max_combinations: int,
    ) -> List[dict]:
        """Create strip-level layouts from per-region Pareto fronts.

        Uses full Cartesian enumeration when the number of combinations is
        within ``max_combinations``; otherwise falls back to greedy per-strategy
        index selections to keep the result bounded and deterministic.

        Args:
            regions: Region geometry list (fixed bounds, shapes, marks).
            fronts: Per-region list of candidate bar options.
            max_combinations: Cap for full enumeration.

        Returns:
            List of layout dicts each with "designs", objectives, and "schedule".
        """
        total = 1
        for f in fronts:
            total *= len(f)

        if total <= max_combinations:
            from itertools import product

            index_sets = product(*[range(len(f)) for f in fronts])
        else:
            index_sets = self._greedy_index_sets(fronts)

        layouts: List[dict] = []
        for indices in index_sets:
            layouts.append(self._layout_from_choices(regions, fronts, list(indices)))
        return layouts

    def _greedy_index_sets(self, fronts: List[List[dict]]) -> List[Tuple[int, ...]]:
        """Build a small deterministic candidate set when enumeration is large.

        Args:
            fronts: Per-region candidate options.

        Returns:
            List of index tuples for min-waste, min-bars, and best-diameter picks.
        """
        min_waste = tuple(min(range(len(f)), key=lambda i: f[i]["waste"]) for f in fronts)
        min_bars = tuple(min(range(len(f)), key=lambda i: (f[i]["bar_count"], f[i]["waste"])) for f in fronts)
        best_diam = tuple(min(range(len(f)), key=lambda i: (f[i]["diameter_penalty"], f[i]["waste"])) for f in fronts)
        return list({min_waste, min_bars, best_diam})

    def _layout_from_choices(
        self,
        regions: List[dict],
        fronts: List[List[dict]],
        indices: List[int],
    ) -> dict:
        """Assemble one strip layout from per-region bar choices and score it.

        Args:
            regions: Region geometry list.
            fronts: Per-region candidate options.
            indices: Selected option index per region.

        Returns:
            Layout dict with "designs", "weight", "waste", "constructability",
            "objectives", and "schedule".
        """
        designs: List[dict] = []
        for r, front, idx in zip(regions, fronts, indices):
            choice = front[idx]
            d = r.copy()
            d["bars"] = choice["bars"]
            d["provided_area"] = choice["provided_area"]
            d["bar_count"] = choice["bar_count"]
            d["required_area"] = r["peak_value"]
            designs.append(d)

        weight = sum(self._piece_weight_kg(d["bars"], d["length"]) for d in designs)
        waste = sum(max(0.0, d["provided_area"] - d["peak_value"]) for d in designs)
        constructability = self.scorer.score(designs)

        return {
            "designs": designs,
            "weight": weight,
            "waste": waste,
            "constructability": constructability,
            # Objectives are minimized, so constructability is negated.
            "objectives": (weight, waste, -constructability),
            "schedule": self.generate_schedule(designs),
        }

    def _knee_point(self, pareto: List[dict]) -> Optional[dict]:
        """Select the knee solution closest to the ideal point.

        Objectives (weight, waste, -constructability) are min-max normalized to
        [0, 1] across the Pareto set; the ideal point is the origin. The knee is
        the solution with minimum Euclidean distance to the ideal point.

        Args:
            pareto: Non-dominated strip layouts.

        Returns:
            The knee-point layout, or None if the set is empty.
        """
        if not pareto:
            return None
        if len(pareto) == 1:
            return pareto[0]

        objs = np.array([lay["objectives"] for lay in pareto], dtype=float)
        mins = objs.min(axis=0)
        spans = np.where(objs.max(axis=0) - mins > 1e-12, objs.max(axis=0) - mins, 1.0)
        norm = (objs - mins) / spans
        distances = np.sqrt((norm**2).sum(axis=1))
        return pareto[int(np.argmin(distances))]

    def _run_layer(
        self,
        stations: np.ndarray,
        required: np.ndarray,
        layer: str,
        strip_name: str,
        strip_geometry: Optional[dict],
    ) -> dict:
        """Execute full phase sequence for one layer.

        Args:
            stations: Station coordinates.
            required: Required area curve for layer.
            layer: "TOP" or "BOT".
            strip_name: Strip identifier.
            strip_geometry: Geometry dictionary for shape assignment.

        Returns:
            Layer result dict with dense curve, regions, and waste ratio.
        """
        extra = self.calculate_extra(required, "top" if layer == "TOP" else "bot")
        x, y = self.interpolate(stations, extra)

        regions = self.find_regions(x, y)
        regions = self.extend_regions(regions, x, y)
        regions = self.merge_regions(regions)
        regions = self.optimize(regions, x, y, self.params.optimization_iterations)
        regions = self.filter_regions(regions)
        regions = self.assign_shapes(regions, strip_geometry or {"length": float(np.max(stations))})

        prefix = "T" if layer == "TOP" else "B"
        for i, r in enumerate(regions, start=1):
            r["mark"] = f"{prefix}{i}"
            r["strip"] = strip_name
            r["layer"] = layer

        return {
            "stations": x,
            "extra": y,
            "regions": regions,
            "waste_ratio": self._waste_ratio(regions),
        }

    def _search_bar_combo(self, required_area: float, names: Sequence[str]) -> Optional[Tuple[str, ...]]:
        """Search combinations with replacement for best score.

        Args:
            required_area: Required area that must be satisfied.
            names: Candidate bar names.

        Returns:
            Best combo tuple or None.
        """
        if not names:
            return None

        best_combo: Optional[Tuple[str, ...]] = None
        best_score: Optional[Tuple[float, int, float]] = None

        for n in range(1, self.params.max_bars_per_point + 1):
            for combo in combinations_with_replacement(names, n):
                if self.params.single_size_only and len(set(combo)) > 1:
                    continue
                area = float(sum(self.params.rebar_database[c] for c in combo))
                if area < required_area:
                    continue

                waste = area - required_area
                avg_diam_index = float(np.mean([self._diam_order_index[c] for c in combo]))
                score = (waste, n, avg_diam_index)

                if best_score is None or score < best_score:
                    best_score = score
                    best_combo = combo

        return best_combo

    def _combo_to_bars(self, combo: Sequence[str]) -> BarSelection:
        """Aggregate a flat combo tuple into sorted (bar_name, count) pairs.

        Args:
            combo: Sequence of bar names (with repetition).

        Returns:
            List of (bar_name, count) tuples sorted by diameter.
        """
        counts: Dict[str, int] = {}
        for name in combo:
            counts[name] = counts.get(name, 0) + 1
        return sorted(counts.items(), key=lambda x: self._diameter(x[0]))

    @staticmethod
    def _non_dominated(candidates: List[dict]) -> List[dict]:
        """Filter a candidate list to its non-dominated (Pareto) subset.

        A candidate dominates another when it is not worse in every objective
        and strictly better in at least one. Objectives are minimized.

        Args:
            candidates: List of dicts each containing an "objectives" tuple.

        Returns:
            List of non-dominated candidate dicts.
        """
        pareto: List[dict] = []
        for cand in candidates:
            co = cand["objectives"]
            dominated = False
            for other in candidates:
                if other is cand:
                    continue
                oo = other["objectives"]
                if all(o <= c for o, c in zip(oo, co)) and any(o < c for o, c in zip(oo, co)):
                    dominated = True
                    break
            if not dominated:
                pareto.append(cand)
        return pareto

    def _actual_positive_bounds(self, x: np.ndarray, extra: np.ndarray, start: float, end: float) -> Tuple[float, float]:
        """Find actual nonzero-demand bounds inside an existing region window.

        Args:
            x: Dense station array.
            extra: Dense extra-demand array.
            start: Current region start.
            end: Current region end.

        Returns:
            Tuple of adjusted (start, end).
        """
        mask = (x >= start) & (x <= end) & (extra > 0.0)
        if not np.any(mask):
            return start, end
        xs = x[mask]
        return float(np.min(xs)), float(np.max(xs))

    def _build_region(self, x: np.ndarray, extra: np.ndarray, start_idx: int, end_idx: int) -> dict:
        """Build one region dictionary from start/end indices.

        Args:
            x: Dense station array.
            extra: Dense extra-demand array.
            start_idx: Start index of active segment.
            end_idx: End index of active segment.

        Returns:
            Region metadata dictionary.
        """
        xs = x[start_idx : end_idx + 1]
        ys = extra[start_idx : end_idx + 1]
        peak_idx_local = int(np.argmax(ys))
        return {
            "start": float(xs[0]),
            "end": float(xs[-1]),
            "length": float(xs[-1] - xs[0]),
            "peak_value": float(ys[peak_idx_local]),
            "peak_position": float(xs[peak_idx_local]),
            "bars": [],
            "provided_area": 0.0,
            "bar_count": 0,
        }

    def _max_in_span(self, x: np.ndarray, extra: np.ndarray, start: float, end: float) -> float:
        """Get maximum demand value in a station span.

        Args:
            x: Dense station array.
            extra: Dense extra-demand array.
            start: Span start station.
            end: Span end station.

        Returns:
            Maximum extra demand in span.
        """
        mask = (x >= start) & (x <= end)
        if not np.any(mask):
            return 0.0
        return float(np.max(extra[mask]))

    def _round_length(self, value: float) -> float:
        """Round a coordinate/length value to the configured base.

        Args:
            value: Raw value to round.

        Returns:
            Rounded value.
        """
        base = max(1.0, float(self.params.length_round_base))
        return float(base * round(value / base))

    def _parse_continuous_area(self, value: Union[str, float]) -> float:
        """Parse continuous reinforcement definition to equivalent area.

        Args:
            value: Numeric area or text like phi10@250.

        Returns:
            Equivalent continuous area in current area unit.
        """
        if isinstance(value, (float, int)):
            return float(value)

        s = str(value).strip().lower().replace(" ", "")
        s = s.replace("φ", "phi")

        if "@" not in s or not s.startswith("phi"):
            return float(value)

        left, right = s.split("@", 1)
        d = float(left.replace("phi", ""))
        spacing = float(right)
        area_single = math.pi * (d**2) / 4.0
        return area_single * (1000.0 / spacing)

    def _bars_area(self, bars: BarSelection) -> float:
        """Compute total provided area for a bar selection.

        Args:
            bars: List of (bar_name, count).

        Returns:
            Total provided area.
        """
        return float(sum(self.params.rebar_database[name] * count for name, count in bars))

    def _bars_text(self, bars: BarSelection) -> str:
        """Convert bar list to compact schedule text.

        Args:
            bars: List of (bar_name, count).

        Returns:
            Text like 2phi12+1phi10.
        """
        return "+".join(f"{count}T{int(self._diameter(name))}" for name, count in bars)

    def _diameter(self, bar_name: str) -> float:
        """Extract diameter number from a bar token.

        Args:
            bar_name: Bar name like phi16.

        Returns:
            Diameter as float.
        """
        cleaned = str(bar_name).lower().replace("phi", "").replace("φ", "").replace("#", "").strip()
        try:
            return float(cleaned)
        except ValueError:
            return 12.0

    def _get_max_bar_diameter(self, bars: List[Tuple[str, int]]) -> float:
        """Find the maximum bar diameter in mm among selected bar combinations.

        If multiple bar sizes are used in a region (e.g. 2phi16 + 1phi12), returns
        the largest diameter (16.0 mm).

        Args:
            bars: List of (bar_name, count) tuples.

        Returns:
            Maximum diameter in mm (defaults to 12.0 mm if bars is empty).
        """
        if not bars:
            return 12.0
        return max(self._diameter(b[0]) for b in bars)

    def _piece_weight_kg(self, bars: BarSelection, length_mm: float) -> float:
        """Estimate piece weight from area, length, and steel density.

        Args:
            bars: List of (bar_name, count).
            length_mm: Piece length.

        Returns:
            Estimated weight in kg.
        """
        area = self._bars_area(bars)
        return area * float(length_mm) * 7.85e-6

    def _waste_ratio(self, regions: List[dict]) -> float:
        """Compute waste ratio based on regional peak demands.

        Args:
            regions: Final region list containing required/provided metadata.

        Returns:
            Non-negative waste ratio.
        """
        req = sum(max(0.0, float(r.get("peak_value", 0.0))) for r in regions)
        prov = sum(max(0.0, float(r.get("provided_area", 0.0))) for r in regions)
        if req <= 1e-9:
            return 0.0
        return max(0.0, (prov - req) / req)
