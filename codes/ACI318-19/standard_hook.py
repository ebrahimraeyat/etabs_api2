"""Standard-hook development length in tension per ACI 318M-19.

All lengths are in millimetres and stresses are in MPa. The calculation is
limited to deformed bars terminating in a qualifying 90- or 180-degree
standard hook. Hook fabrication geometry is outside this module's scope.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from numbers import Real
from typing import Literal, Optional, Tuple


Coating = Literal["uncoated", "galvanized", "epoxy", "zinc_epoxy"]
ConcreteType = Literal["normalweight", "lightweight"]
DetailingStatus = Literal[
    "not_applicable",
    "compliant",
    "noncompliant",
    "not_evaluated",
]

_COATINGS = {"uncoated", "galvanized", "epoxy", "zinc_epoxy"}
_CONCRETE_TYPES = {"normalweight", "lightweight"}
_NO_36_DIAMETER_LIMIT_MM = 36.0
_SQRT_FC_LIMIT = 8.3


def _validate_number(name: str, value: Real, *, positive: bool) -> None:
    if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number")
    if positive and value <= 0:
        raise ValueError(f"{name} must be positive")
    if not positive and value < 0:
        raise ValueError(f"{name} cannot be negative")


def _validate_optional_number(
    name: str,
    value: Optional[Real],
    *,
    positive: bool,
) -> None:
    if value is not None:
        _validate_number(name, value, positive=positive)


def _validate_optional_bool(name: str, value: Optional[bool]) -> None:
    if value is not None and not isinstance(value, bool):
        raise ValueError(f"{name} must be a boolean or None")


@dataclass(frozen=True)
class StandardHookDevelopmentInputs:
    """Physical conditions used by ACI 318M-19 Sections 25.4.3.1 through 25.4.3.4."""

    bar_diameter_mm: float
    yield_strength_mpa: float
    concrete_strength_mpa: float
    coating: Coating = "uncoated"
    concrete_type: ConcreteType = "normalweight"

    hook_spacing_mm: Optional[float] = None
    confining_reinforcement_area_mm2: Optional[float] = None
    hooked_bar_area_mm2: Optional[float] = None

    side_cover_mm: Optional[float] = None
    terminates_inside_column_core: bool = False

    at_discontinuous_end: bool = False
    top_or_bottom_cover_mm: Optional[float] = None
    hook_enclosed_by_perpendicular_ties: Optional[bool] = None
    perpendicular_tie_spacing_mm: Optional[float] = None
    first_tie_encloses_bend: Optional[bool] = None
    first_tie_distance_from_bend_mm: Optional[float] = None
    discontinuous_slab_confined_both_sides: bool = False

    def __post_init__(self) -> None:
        _validate_number("bar_diameter_mm", self.bar_diameter_mm, positive=True)
        _validate_number("yield_strength_mpa", self.yield_strength_mpa, positive=True)
        _validate_number("concrete_strength_mpa", self.concrete_strength_mpa, positive=True)

        if self.coating not in _COATINGS:
            raise ValueError(f"Unsupported coating: {self.coating!r}")
        if self.concrete_type not in _CONCRETE_TYPES:
            raise ValueError(f"Unsupported concrete_type: {self.concrete_type!r}")

        for name in (
            "terminates_inside_column_core",
            "at_discontinuous_end",
            "discontinuous_slab_confined_both_sides",
        ):
            if not isinstance(getattr(self, name), bool):
                raise ValueError(f"{name} must be a boolean")

        _validate_optional_number("hook_spacing_mm", self.hook_spacing_mm, positive=True)
        _validate_optional_number(
            "confining_reinforcement_area_mm2",
            self.confining_reinforcement_area_mm2,
            positive=False,
        )
        _validate_optional_number(
            "hooked_bar_area_mm2",
            self.hooked_bar_area_mm2,
            positive=True,
        )
        _validate_optional_number("side_cover_mm", self.side_cover_mm, positive=False)
        _validate_optional_number(
            "top_or_bottom_cover_mm",
            self.top_or_bottom_cover_mm,
            positive=False,
        )
        _validate_optional_number(
            "perpendicular_tie_spacing_mm",
            self.perpendicular_tie_spacing_mm,
            positive=True,
        )
        _validate_optional_number(
            "first_tie_distance_from_bend_mm",
            self.first_tie_distance_from_bend_mm,
            positive=False,
        )
        _validate_optional_bool(
            "hook_enclosed_by_perpendicular_ties",
            self.hook_enclosed_by_perpendicular_ties,
        )
        _validate_optional_bool("first_tie_encloses_bend", self.first_tie_encloses_bend)

        confinement_values = (
            self.confining_reinforcement_area_mm2,
            self.hooked_bar_area_mm2,
        )
        if (confinement_values[0] is None) != (confinement_values[1] is None):
            raise ValueError(
                "confining_reinforcement_area_mm2 and hooked_bar_area_mm2 "
                "must be provided together"
            )
        if self.discontinuous_slab_confined_both_sides and not self.at_discontinuous_end:
            raise ValueError(
                "discontinuous_slab_confined_both_sides requires at_discontinuous_end=True"
            )


@dataclass(frozen=True)
class StandardHookDevelopmentResult:
    """Required length, governing candidates, factors, and detailing status."""

    required_length_mm: float
    equation_length_mm: float
    eight_bar_diameters_mm: float
    absolute_minimum_mm: float
    governing_requirements: Tuple[str, ...]

    psi_e: float
    psi_r: float
    psi_o: float
    psi_c: float
    lambda_factor: float
    psi_r_basis: str
    psi_o_basis: str
    no_36_or_smaller: bool

    sqrt_concrete_strength_used: float
    concrete_strength_cap_applied: bool

    discontinuous_end_status: DetailingStatus
    discontinuous_end_messages: Tuple[str, ...]


def _resolve_psi_r(
    inputs: StandardHookDevelopmentInputs,
    no_36_or_smaller: bool,
) -> Tuple[float, str]:
    if not no_36_or_smaller:
        return 1.6, "bar_larger_than_no_36"

    area_qualifies = False
    if inputs.confining_reinforcement_area_mm2 is not None:
        area_qualifies = (
            inputs.confining_reinforcement_area_mm2
            >= 0.4 * inputs.hooked_bar_area_mm2
        )
    spacing_qualifies = (
        inputs.hook_spacing_mm is not None
        and inputs.hook_spacing_mm >= 6.0 * inputs.bar_diameter_mm
    )

    if area_qualifies and spacing_qualifies:
        return 1.0, "confinement_and_spacing"
    if area_qualifies:
        return 1.0, "confining_area_at_least_0_4_hooked_bar_area"
    if spacing_qualifies:
        return 1.0, "hook_spacing_at_least_6db"
    return 1.6, "confinement_not_demonstrated"


def _resolve_psi_o(
    inputs: StandardHookDevelopmentInputs,
    no_36_or_smaller: bool,
) -> Tuple[float, str]:
    if not no_36_or_smaller:
        return 1.25, "bar_larger_than_no_36"
    if inputs.side_cover_mm is None:
        return 1.25, "side_cover_not_provided"
    if inputs.terminates_inside_column_core and inputs.side_cover_mm >= 65.0:
        return 1.0, "column_core_with_side_cover_at_least_65mm"
    if inputs.side_cover_mm >= 6.0 * inputs.bar_diameter_mm:
        return 1.0, "side_cover_at_least_6db"
    return 1.25, "location_cover_requirement_not_satisfied"


def _evaluate_discontinuous_end(
    inputs: StandardHookDevelopmentInputs,
) -> Tuple[DetailingStatus, Tuple[str, ...]]:
    if not inputs.at_discontinuous_end:
        return "not_applicable", ("The hook is not at a discontinuous member end.",)
    if inputs.discontinuous_slab_confined_both_sides:
        return "not_applicable", (
            "Section 25.4.3.4 does not apply to the identified slab-end condition.",
        )

    missing_covers = []
    if inputs.side_cover_mm is None:
        missing_covers.append("side_cover_mm")
    if inputs.top_or_bottom_cover_mm is None:
        missing_covers.append("top_or_bottom_cover_mm")
    if missing_covers:
        return "not_evaluated", (
            "Required cover input(s) missing: " + ", ".join(missing_covers) + ".",
        )

    if inputs.side_cover_mm >= 65.0 or inputs.top_or_bottom_cover_mm >= 65.0:
        return "not_applicable", (
            "At least one relevant cover is 65 mm or greater.",
        )

    required_values = {
        "hook_enclosed_by_perpendicular_ties": inputs.hook_enclosed_by_perpendicular_ties,
        "perpendicular_tie_spacing_mm": inputs.perpendicular_tie_spacing_mm,
        "first_tie_encloses_bend": inputs.first_tie_encloses_bend,
        "first_tie_distance_from_bend_mm": inputs.first_tie_distance_from_bend_mm,
    }
    missing_details = [name for name, value in required_values.items() if value is None]
    if missing_details:
        return "not_evaluated", (
            "Required discontinuous-end detail(s) missing: "
            + ", ".join(missing_details)
            + ".",
        )

    violations = []
    if not inputs.hook_enclosed_by_perpendicular_ties:
        violations.append("The hook is not enclosed by ties perpendicular to ldh.")
    if inputs.perpendicular_tie_spacing_mm > 3.0 * inputs.bar_diameter_mm:
        violations.append("Perpendicular tie spacing exceeds 3db.")
    if not inputs.first_tie_encloses_bend:
        violations.append("The first tie does not enclose the bent portion of the hook.")
    if inputs.first_tie_distance_from_bend_mm > 2.0 * inputs.bar_diameter_mm:
        violations.append("The first tie is more than 2db from the outside of the bend.")

    if violations:
        return "noncompliant", tuple(violations)
    return "compliant", ("The discontinuous-end detailing satisfies Section 25.4.3.4.",)


def calculate_standard_hook_development_length(
    inputs: StandardHookDevelopmentInputs,
) -> StandardHookDevelopmentResult:
    """Calculate required ``ldh`` for a standard hook in tension.

    ``ldh`` is measured from the critical section to the outside end or edge of
    the hook. No strength-reduction factor or excess-reinforcement reduction is
    applied.
    """

    no_36_or_smaller = inputs.bar_diameter_mm <= _NO_36_DIAMETER_LIMIT_MM
    psi_e = 1.2 if inputs.coating in {"epoxy", "zinc_epoxy"} else 1.0
    lambda_factor = 0.75 if inputs.concrete_type == "lightweight" else 1.0
    psi_r, psi_r_basis = _resolve_psi_r(inputs, no_36_or_smaller)
    psi_o, psi_o_basis = _resolve_psi_o(inputs, no_36_or_smaller)
    psi_c = (
        inputs.concrete_strength_mpa / 105.0 + 0.6
        if inputs.concrete_strength_mpa < 42.0
        else 1.0
    )

    raw_sqrt_fc = math.sqrt(inputs.concrete_strength_mpa)
    sqrt_fc_used = min(raw_sqrt_fc, _SQRT_FC_LIMIT)
    equation_length_mm = (
        inputs.yield_strength_mpa
        * psi_e
        * psi_r
        * psi_o
        * psi_c
        / (23.0 * lambda_factor * sqrt_fc_used)
        * inputs.bar_diameter_mm ** 1.5
    )
    eight_bar_diameters_mm = 8.0 * inputs.bar_diameter_mm
    absolute_minimum_mm = 150.0

    candidates = {
        "equation_25_4_3_1a": equation_length_mm,
        "eight_bar_diameters": eight_bar_diameters_mm,
        "150_mm_minimum": absolute_minimum_mm,
    }
    required_length_mm = max(candidates.values())
    governing_requirements = tuple(
        name
        for name, value in candidates.items()
        if math.isclose(value, required_length_mm, rel_tol=1e-12, abs_tol=1e-9)
    )
    discontinuous_end_status, discontinuous_end_messages = _evaluate_discontinuous_end(
        inputs
    )

    return StandardHookDevelopmentResult(
        required_length_mm=required_length_mm,
        equation_length_mm=equation_length_mm,
        eight_bar_diameters_mm=eight_bar_diameters_mm,
        absolute_minimum_mm=absolute_minimum_mm,
        governing_requirements=governing_requirements,
        psi_e=psi_e,
        psi_r=psi_r,
        psi_o=psi_o,
        psi_c=psi_c,
        lambda_factor=lambda_factor,
        psi_r_basis=psi_r_basis,
        psi_o_basis=psi_o_basis,
        no_36_or_smaller=no_36_or_smaller,
        sqrt_concrete_strength_used=sqrt_fc_used,
        concrete_strength_cap_applied=raw_sqrt_fc > _SQRT_FC_LIMIT,
        discontinuous_end_status=discontinuous_end_status,
        discontinuous_end_messages=discontinuous_end_messages,
    )


__all__ = [
    "StandardHookDevelopmentInputs",
    "StandardHookDevelopmentResult",
    "calculate_standard_hook_development_length",
]