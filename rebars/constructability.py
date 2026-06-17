"""Market-practice based constructability scoring for slab rebar layouts.

Implements rules R1..R7 from the multi-objective detailing framework:
- R1: bar size standardization
- R2: length standardization (multiples of length_round_base)
- R3: minimum piece count
- R4: minimum waste
- R5: shape complexity (straight/L/U hooks)
- R6: section congestion (bars at any cross-section)
- R7: diameter preference for slabs

The raw score (sum of R1..R7) is unbounded and negative-leaning. A bounded
[0, 1] score is also provided via a logistic normalization, so it can be used
directly as a maximization objective.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from math import exp
from typing import Dict, List, Tuple


BarSelection = List[Tuple[str, int]]


@dataclass
class ConstructabilityWeights:
    """Tunable weights and tables for the R1..R7 rules."""

    w_bar_size: float = 5.0
    w_length_std: float = 2.0
    w_piece_count: float = 3.0
    w_waste: float = 10.0
    w_congestion: float = 20.0
    preferred_diameter_count: int = 2
    length_round_base: float = 250.0
    waste_ratio_limit: float = 0.10
    max_bars_per_point: int = 4
    shape_penalty: Dict[str, float] = field(
        default_factory=lambda: {
            "Straight": 0.0,
            "L-shape": -1.0,
            "U-shape": -2.0,
        }
    )
    diameter_score: Dict[int, float] = field(
        default_factory=lambda: {
            8: 0.0,
            10: 2.0,
            12: 2.0,
            14: 1.0,
            16: 1.0,
            18: -2.0,
            20: -3.0,
            22: -5.0,
            25: -5.0,
        }
    )
    logistic_scale: float = 25.0


class ConstructabilityScorer:
    """Compute market-practice constructability score for rebar pieces."""

    def __init__(self, weights: ConstructabilityWeights | None = None):
        """Initialize scorer.

        Args:
            weights: Optional weight configuration. Defaults to standard values.
        """
        self.w = weights or ConstructabilityWeights()

    def score(self, pieces: List[dict]) -> float:
        """Return raw constructability score (sum of R1..R7).

        Args:
            pieces: List of piece dicts. Each piece should provide:
                - "bars": list of (bar_name, count)
                - "length": piece length
                - "shape": optional shape label
                - "peak_value" or "required_area": required area
                - "provided_area": optional provided area
                - "start", "end": optional bounds for congestion

        Returns:
            Raw score (higher is better, typically negative).
        """
        r1 = self._r1_bar_size_standardization(pieces)
        r2 = self._r2_length_standardization(pieces)
        r3 = self._r3_min_piece_count(pieces)
        r4 = self._r4_min_waste(pieces)
        r5 = self._r5_shape_complexity(pieces)
        r6 = self._r6_section_congestion(pieces)
        r7 = self._r7_diameter_preference(pieces)
        return r1 + r2 + r3 + r4 + r5 + r6 + r7

    def normalized_score(self, pieces: List[dict]) -> float:
        """Return constructability score mapped to [0, 1] via logistic function.

        Args:
            pieces: Same structure as ``score``.

        Returns:
            Bounded score in [0, 1], higher is better.
        """
        raw = self.score(pieces)
        scale = max(self.w.logistic_scale, 1e-9)
        return 1.0 / (1.0 + exp(-raw / scale))

    def breakdown(self, pieces: List[dict]) -> Dict[str, float]:
        """Return per-rule contributions for inspection and reporting.

        Args:
            pieces: Same structure as ``score``.

        Returns:
            Dict with keys R1..R7, total, and normalized.
        """
        r = {
            "R1": self._r1_bar_size_standardization(pieces),
            "R2": self._r2_length_standardization(pieces),
            "R3": self._r3_min_piece_count(pieces),
            "R4": self._r4_min_waste(pieces),
            "R5": self._r5_shape_complexity(pieces),
            "R6": self._r6_section_congestion(pieces),
            "R7": self._r7_diameter_preference(pieces),
        }
        r["total"] = sum(r.values())
        r["normalized"] = self.normalized_score(pieces)
        return r

    # ------------------------------------------------------------------ #
    #  Individual rules                                                    #
    # ------------------------------------------------------------------ #

    def _r1_bar_size_standardization(self, pieces: List[dict]) -> float:
        """R1: penalize unique diameters beyond the preferred count."""
        diameters = {self._diameter(name) for p in pieces for name, _ in p.get("bars", [])}
        excess = max(0, len(diameters) - self.w.preferred_diameter_count)
        return -self.w.w_bar_size * (excess**2)

    def _r2_length_standardization(self, pieces: List[dict]) -> float:
        """R2: penalize lengths not divisible by length_round_base."""
        base = max(self.w.length_round_base, 1e-9)
        count = sum(1 for p in pieces if abs((p.get("length", 0.0) / base) - round(p.get("length", 0.0) / base)) > 1e-6)
        return -self.w.w_length_std * count

    def _r3_min_piece_count(self, pieces: List[dict]) -> float:
        """R3: fewer pieces is better."""
        return -self.w.w_piece_count * len(pieces)

    def _r4_min_waste(self, pieces: List[dict]) -> float:
        """R4: penalize waste ratio above the configured limit."""
        total = 0.0
        for p in pieces:
            required = self._required_area(p)
            provided = self._provided_area(p)
            if required <= 1e-9:
                continue
            ratio = (provided - required) / required
            total += max(0.0, ratio - self.w.waste_ratio_limit)
        return -self.w.w_waste * total

    def _r5_shape_complexity(self, pieces: List[dict]) -> float:
        """R5: penalize hooked shapes by total bar count."""
        total = 0.0
        for p in pieces:
            penalty = self.w.shape_penalty.get(p.get("shape", "Straight"), 0.0)
            n_bars = sum(c for _, c in p.get("bars", []))
            total += penalty * n_bars
        return total

    def _r6_section_congestion(self, pieces: List[dict]) -> float:
        """R6: penalize sections where overlapping pieces exceed the limit."""
        max_bars = self._max_bars_at_any_section(pieces)
        return -self.w.w_congestion * max(0, max_bars - self.w.max_bars_per_point)

    def _r7_diameter_preference(self, pieces: List[dict]) -> float:
        """R7: reward preferred slab diameters, penalize large bars."""
        total = 0.0
        for p in pieces:
            for name, count in p.get("bars", []):
                d = self._diameter(name)
                total += self.w.diameter_score.get(d, -5.0) * count
        return total

    # ------------------------------------------------------------------ #
    #  Helpers                                                             #
    # ------------------------------------------------------------------ #

    def _max_bars_at_any_section(self, pieces: List[dict]) -> int:
        """Return the maximum number of overlapping bars at any station.

        Args:
            pieces: Pieces with "start"/"end" bounds and "bars".

        Returns:
            Maximum simultaneous bar count across all stations. Falls back to
            the single busiest piece when no bounds are available.
        """
        events: List[Tuple[float, int]] = []
        have_bounds = False
        for p in pieces:
            n_bars = sum(c for _, c in p.get("bars", []))
            start = p.get("start")
            end = p.get("end")
            if start is None or end is None:
                continue
            have_bounds = True
            events.append((float(start), n_bars))
            events.append((float(end), -n_bars))

        if not have_bounds:
            return max((sum(c for _, c in p.get("bars", [])) for p in pieces), default=0)

        # Sweep line: process exits before entries at equal coordinate.
        events.sort(key=lambda e: (e[0], e[1]))
        current = 0
        peak = 0
        for _, delta in events:
            current += delta
            peak = max(peak, current)
        return peak

    def _required_area(self, piece: dict) -> float:
        """Resolve required area from a piece dict."""
        if "required_area" in piece:
            return float(piece["required_area"])
        return float(piece.get("peak_value", 0.0))

    def _provided_area(self, piece: dict) -> float:
        """Resolve provided area from a piece dict or its bars."""
        if "provided_area" in piece and piece["provided_area"]:
            return float(piece["provided_area"])
        return 0.0

    def _diameter(self, bar_name: str) -> int:
        """Extract integer diameter from a bar token like ``phi16``."""
        return int(str(bar_name).lower().replace("phi", "").replace("φ", ""))
