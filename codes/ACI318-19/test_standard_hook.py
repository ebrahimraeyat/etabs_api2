from dataclasses import replace
import math

import pytest

from standard_hook import (
    StandardHookDevelopmentInputs,
    calculate_standard_hook_development_length,
)


def _favorable_inputs(**changes):
    inputs = StandardHookDevelopmentInputs(
        bar_diameter_mm=20.0,
        yield_strength_mpa=420.0,
        concrete_strength_mpa=28.0,
        hook_spacing_mm=120.0,
        side_cover_mm=120.0,
    )
    return replace(inputs, **changes)


@pytest.mark.unit
def test_representative_hand_calculation():
    inputs = _favorable_inputs()
    result = calculate_standard_hook_development_length(inputs)

    expected_psi_c = 28.0 / 105.0 + 0.6
    expected_equation = (
        420.0 * expected_psi_c / (23.0 * math.sqrt(28.0)) * 20.0 ** 1.5
    )

    assert result.equation_length_mm == pytest.approx(expected_equation)
    assert result.required_length_mm == pytest.approx(expected_equation)
    assert result.governing_requirements == ("equation_25_4_3_1a",)
    assert (result.psi_e, result.psi_r, result.psi_o) == (1.0, 1.0, 1.0)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("diameter", "expected_length", "governing"),
    [
        (10.0, 150.0, "150_mm_minimum"),
        (20.0, 160.0, "eight_bar_diameters"),
    ],
)
def test_minimum_length_can_govern(diameter, expected_length, governing):
    result = calculate_standard_hook_development_length(
        StandardHookDevelopmentInputs(
            bar_diameter_mm=diameter,
            yield_strength_mpa=280.0,
            concrete_strength_mpa=70.0,
            hook_spacing_mm=6.0 * diameter,
            side_cover_mm=6.0 * diameter,
        )
    )

    assert result.required_length_mm == pytest.approx(expected_length)
    assert result.governing_requirements == (governing,)


@pytest.mark.unit
def test_adverse_factors_and_lightweight_concrete_compose():
    result = calculate_standard_hook_development_length(
        StandardHookDevelopmentInputs(
            bar_diameter_mm=20.0,
            yield_strength_mpa=420.0,
            concrete_strength_mpa=28.0,
            coating="epoxy",
            concrete_type="lightweight",
        )
    )

    assert result.psi_e == 1.2
    assert result.psi_r == 1.6
    assert result.psi_o == 1.25
    assert result.psi_c == pytest.approx(28.0 / 105.0 + 0.6)
    assert result.lambda_factor == 0.75


@pytest.mark.unit
def test_confinement_factor_boundaries():
    exact_spacing = calculate_standard_hook_development_length(_favorable_inputs())
    short_spacing = calculate_standard_hook_development_length(
        _favorable_inputs(hook_spacing_mm=119.999)
    )
    exact_area = calculate_standard_hook_development_length(
        _favorable_inputs(
            hook_spacing_mm=None,
            confining_reinforcement_area_mm2=400.0,
            hooked_bar_area_mm2=1000.0,
        )
    )
    low_area = calculate_standard_hook_development_length(
        _favorable_inputs(
            hook_spacing_mm=None,
            confining_reinforcement_area_mm2=399.999,
            hooked_bar_area_mm2=1000.0,
        )
    )

    assert exact_spacing.psi_r == 1.0
    assert short_spacing.psi_r == 1.6
    assert exact_area.psi_r == 1.0
    assert low_area.psi_r == 1.6


@pytest.mark.unit
def test_location_factor_boundaries_and_large_bar_rule():
    six_db = calculate_standard_hook_development_length(_favorable_inputs())
    below_six_db = calculate_standard_hook_development_length(
        _favorable_inputs(side_cover_mm=119.999)
    )
    column_core = calculate_standard_hook_development_length(
        _favorable_inputs(
            side_cover_mm=65.0,
            terminates_inside_column_core=True,
        )
    )
    large_bar = calculate_standard_hook_development_length(
        _favorable_inputs(
            bar_diameter_mm=43.0,
            hook_spacing_mm=300.0,
            side_cover_mm=300.0,
            terminates_inside_column_core=True,
        )
    )

    assert six_db.psi_o == 1.0
    assert below_six_db.psi_o == 1.25
    assert column_core.psi_o == 1.0
    assert large_bar.no_36_or_smaller is False
    assert large_bar.psi_r == 1.6
    assert large_bar.psi_o == 1.25


@pytest.mark.unit
def test_concrete_factor_boundary_and_strength_cap():
    below_42 = calculate_standard_hook_development_length(
        _favorable_inputs(concrete_strength_mpa=41.999)
    )
    at_42 = calculate_standard_hook_development_length(
        _favorable_inputs(concrete_strength_mpa=42.0)
    )
    capped = calculate_standard_hook_development_length(
        _favorable_inputs(concrete_strength_mpa=100.0)
    )

    assert below_42.psi_c == pytest.approx(41.999 / 105.0 + 0.6)
    assert at_42.psi_c == 1.0
    assert capped.sqrt_concrete_strength_used == 8.3
    assert capped.concrete_strength_cap_applied is True


@pytest.mark.unit
def test_discontinuous_end_statuses():
    not_applicable = calculate_standard_hook_development_length(_favorable_inputs())
    not_evaluated = calculate_standard_hook_development_length(
        _favorable_inputs(
            at_discontinuous_end=True,
            side_cover_mm=40.0,
            top_or_bottom_cover_mm=40.0,
        )
    )
    compliant = calculate_standard_hook_development_length(
        _favorable_inputs(
            at_discontinuous_end=True,
            side_cover_mm=40.0,
            top_or_bottom_cover_mm=40.0,
            hook_enclosed_by_perpendicular_ties=True,
            perpendicular_tie_spacing_mm=60.0,
            first_tie_encloses_bend=True,
            first_tie_distance_from_bend_mm=40.0,
        )
    )
    noncompliant = calculate_standard_hook_development_length(
        _favorable_inputs(
            at_discontinuous_end=True,
            side_cover_mm=40.0,
            top_or_bottom_cover_mm=40.0,
            hook_enclosed_by_perpendicular_ties=False,
            perpendicular_tie_spacing_mm=60.001,
            first_tie_encloses_bend=False,
            first_tie_distance_from_bend_mm=40.001,
        )
    )

    assert not_applicable.discontinuous_end_status == "not_applicable"
    assert not_evaluated.discontinuous_end_status == "not_evaluated"
    assert compliant.discontinuous_end_status == "compliant"
    assert noncompliant.discontinuous_end_status == "noncompliant"
    assert len(noncompliant.discontinuous_end_messages) == 4


@pytest.mark.unit
def test_discontinuous_end_cover_and_slab_exceptions():
    cover_exception = calculate_standard_hook_development_length(
        _favorable_inputs(
            at_discontinuous_end=True,
            side_cover_mm=65.0,
            top_or_bottom_cover_mm=40.0,
        )
    )
    slab_exception = calculate_standard_hook_development_length(
        _favorable_inputs(
            at_discontinuous_end=True,
            discontinuous_slab_confined_both_sides=True,
        )
    )

    assert cover_exception.discontinuous_end_status == "not_applicable"
    assert slab_exception.discontinuous_end_status == "not_applicable"


@pytest.mark.unit
@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"bar_diameter_mm": 0.0}, "bar_diameter_mm"),
        ({"yield_strength_mpa": float("nan")}, "yield_strength_mpa"),
        ({"concrete_strength_mpa": -1.0}, "concrete_strength_mpa"),
        ({"coating": "painted"}, "coating"),
        ({"concrete_type": "unknown"}, "concrete_type"),
        ({"hook_spacing_mm": 0.0}, "hook_spacing_mm"),
        (
            {"confining_reinforcement_area_mm2": 10.0},
            "must be provided together",
        ),
    ],
)
def test_invalid_inputs_are_rejected(changes, message):
    with pytest.raises(ValueError, match=message):
        _favorable_inputs(**changes)