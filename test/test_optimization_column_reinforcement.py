import math
from typing import Any

import pytest

from etabs_api.optimization import (
    ColumnReinforcementInputs,
    calculate_column_longitudinal_reinforcement,
)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("bars_2dir", "bars_3dir", "expected_non_corner", "expected_total"),
    ((2, 2, 0, 4), (3, 3, 4, 8), (5, 3, 8, 12)),
)
def test_column_reinforcement_counts_perimeter_bars(
    bars_2dir,
    bars_3dir,
    expected_non_corner,
    expected_total,
):
    result = calculate_column_longitudinal_reinforcement(
        ColumnReinforcementInputs(
            length_mm=3000,
            bars_2dir=bars_2dir,
            bars_3dir=bars_3dir,
            longitudinal_bar_diameter_mm=20,
        )
    )

    area = math.pi * 20 ** 2 / 4
    assert result.corner_bar_count == 4
    assert result.non_corner_bar_count == expected_non_corner
    assert result.total_bar_count == expected_total
    assert result.total_area_mm2 == pytest.approx(expected_total * area)
    assert result.mass_kg == pytest.approx(expected_total * area * 3000 * 1e-9 * 7850)


@pytest.mark.unit
def test_column_reinforcement_supports_larger_corner_bars():
    result = calculate_column_longitudinal_reinforcement(
        ColumnReinforcementInputs(
            length_mm=3200,
            bars_2dir=4,
            bars_3dir=3,
            longitudinal_bar_diameter_mm=20,
            corner_bar_diameter_mm=25,
        )
    )

    expected_area = 4 * math.pi * 25 ** 2 / 4 + 6 * math.pi * 20 ** 2 / 4
    assert result.non_corner_bar_count == 6
    assert result.corner_bar_diameter_mm == 25
    assert result.total_area_mm2 == pytest.approx(expected_area)
    assert result.volume_m3 == pytest.approx(expected_area * 3200 * 1e-9)


@pytest.mark.unit
def test_column_reinforcement_resolves_and_clamps_next_corner_size():
    next_size = calculate_column_longitudinal_reinforcement(
        ColumnReinforcementInputs(
            length_mm=3000,
            bars_2dir=3,
            bars_3dir=3,
            longitudinal_bar_diameter_mm=20,
            bar_size_catalog=(16, 20, 25),
            use_next_corner_bar_size=True,
        )
    )
    maximum_size = calculate_column_longitudinal_reinforcement(
        ColumnReinforcementInputs(
            length_mm=3000,
            bars_2dir=3,
            bars_3dir=3,
            longitudinal_bar_diameter_mm=25,
            bar_size_catalog=(16, 20, 25),
            use_next_corner_bar_size=True,
        )
    )

    assert next_size.corner_bar_diameter_mm == 25
    assert maximum_size.corner_bar_diameter_mm == 25


@pytest.mark.unit
@pytest.mark.parametrize(
    "changes",
    (
        {"length_mm": 0},
        {"bars_2dir": 1},
        {"bars_3dir": 2.5},
        {"longitudinal_bar_diameter_mm": float("nan")},
        {"corner_bar_diameter_mm": -1},
        {"use_next_corner_bar_size": True},
        {"corner_bar_diameter_mm": 25, "use_next_corner_bar_size": True},
    ),
)
def test_column_reinforcement_rejects_invalid_inputs(changes):
    values: dict[str, Any] = {
        "length_mm": 3000,
        "bars_2dir": 3,
        "bars_3dir": 3,
        "longitudinal_bar_diameter_mm": 20,
    }
    values.update(changes)

    with pytest.raises((TypeError, ValueError)):
        ColumnReinforcementInputs(**values)