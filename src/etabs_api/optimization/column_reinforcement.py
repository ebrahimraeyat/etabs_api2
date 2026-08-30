from __future__ import annotations

from dataclasses import dataclass
import math
from numbers import Integral
from typing import Optional

from ..prop_frame import resolve_corner_bar_size


@dataclass(frozen=True)
class ColumnReinforcementInputs:
    length_mm: float
    bars_2dir: int
    bars_3dir: int
    longitudinal_bar_diameter_mm: float
    corner_bar_diameter_mm: Optional[float] = None
    bar_size_catalog: tuple[float, ...] = ()
    use_next_corner_bar_size: bool = False
    steel_density_kg_m3: float = 7850.0

    def __post_init__(self) -> None:
        for name in (
            "length_mm",
            "longitudinal_bar_diameter_mm",
            "steel_density_kg_m3",
        ):
            value = getattr(self, name)
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                raise TypeError(f"{name} must be a number")
            if not math.isfinite(value) or value <= 0:
                raise ValueError(f"{name} must be positive and finite")
        if self.corner_bar_diameter_mm is not None:
            if (
                not isinstance(self.corner_bar_diameter_mm, (int, float))
                or isinstance(self.corner_bar_diameter_mm, bool)
            ):
                raise TypeError("corner_bar_diameter_mm must be a number")
            if not math.isfinite(self.corner_bar_diameter_mm) or self.corner_bar_diameter_mm <= 0:
                raise ValueError("corner_bar_diameter_mm must be positive and finite")
        for name in ("bars_2dir", "bars_3dir"):
            value = getattr(self, name)
            if not isinstance(value, Integral) or isinstance(value, bool):
                raise TypeError(f"{name} must be an integer")
            if value < 2:
                raise ValueError(f"{name} must be at least 2")
        if self.corner_bar_diameter_mm is not None and self.use_next_corner_bar_size:
            raise ValueError(
                "corner_bar_diameter_mm and use_next_corner_bar_size cannot be used together"
            )
        if self.use_next_corner_bar_size and not self.bar_size_catalog:
            raise ValueError(
                "bar_size_catalog is required when use_next_corner_bar_size is enabled"
            )


@dataclass(frozen=True)
class ColumnReinforcementQuantity:
    total_bar_count: int
    corner_bar_count: int
    non_corner_bar_count: int
    longitudinal_bar_diameter_mm: float
    corner_bar_diameter_mm: float
    longitudinal_bar_area_mm2: float
    corner_bar_area_mm2: float
    total_area_mm2: float
    volume_m3: float
    mass_kg: float


def calculate_column_longitudinal_reinforcement(
    inputs: ColumnReinforcementInputs,
) -> ColumnReinforcementQuantity:
    """Calculate specified longitudinal reinforcement for a rectangular column."""
    longitudinal_diameter = float(inputs.longitudinal_bar_diameter_mm)
    if inputs.corner_bar_diameter_mm is not None:
        corner_diameter = float(inputs.corner_bar_diameter_mm)
    else:
        corner_diameter = float(resolve_corner_bar_size(
            longitudinal_diameter,
            inputs.bar_size_catalog,
            use_next_corner_bar_size=inputs.use_next_corner_bar_size,
        ))

    corner_count = 4
    non_corner_count = 2 * (int(inputs.bars_2dir) - 2) + 2 * (int(inputs.bars_3dir) - 2)
    total_count = corner_count + non_corner_count
    longitudinal_area = math.pi * longitudinal_diameter ** 2 / 4
    corner_area = math.pi * corner_diameter ** 2 / 4
    total_area = corner_count * corner_area + non_corner_count * longitudinal_area
    volume = total_area * float(inputs.length_mm) * 1e-9
    mass = volume * float(inputs.steel_density_kg_m3)
    return ColumnReinforcementQuantity(
        total_bar_count=total_count,
        corner_bar_count=corner_count,
        non_corner_bar_count=non_corner_count,
        longitudinal_bar_diameter_mm=longitudinal_diameter,
        corner_bar_diameter_mm=corner_diameter,
        longitudinal_bar_area_mm2=longitudinal_area,
        corner_bar_area_mm2=corner_area,
        total_area_mm2=total_area,
        volume_m3=volume,
        mass_kg=mass,
    )