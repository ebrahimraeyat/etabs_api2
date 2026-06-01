"""Utilities for Iranian seismic rehabilitation load factors and combinations.

This module is intentionally independent from the ETABS COM wrappers so it can
be used as a pure calculation helper without affecting existing APIs.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Dict, List, Mapping, Optional


def _clamp(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, value))


def calculate_c1(t: float, t_s: float) -> float:
    """Calculate coefficient C1 using Eq. 5-3.

    The result is clamped to the range [1.0, 1.5].
    """

    denominator = 2.0 * t_s - 0.2
    if denominator == 0:
        raise ValueError("C1 denominator is zero; check T_s.")
    c1 = 1.0 + (t_s - t) / denominator
    return _clamp(c1, 1.0, 1.5)


def calculate_c2() -> float:
    """Coefficient C2 for linear analysis.

    Chapter 3 section 3-4-3 sets C2 = 1.0 for linear analysis.
    """

    return 1.0


def calculate_c3(t: float, theta_max: float) -> float:
    """Calculate coefficient C3 using Eq. 7-3."""

    if theta_max <= 0.1:
        return 1.0
    if t == 0:
        raise ValueError("C3 requires a non-zero fundamental period T.")
    return 1.0 + 5.0 * (theta_max - 0.1) / t


def calculate_cm(
    frame_type: str,
    num_stories: int,
    *,
    cm_override: Optional[float] = None,
    cm_rules: Optional[Mapping[str, float]] = None,
) -> float:
    """Return Cm from the selected lateral system.

    The default implementation covers the moment-frame rule from the prompt.
    For other systems, callers can pass ``cm_override`` or ``cm_rules``.
    """

    if cm_override is not None:
        return float(cm_override)

    normalized_frame_type = frame_type.strip().lower()
    default_rules: Dict[str, float] = {
        "moment_frame": 0.9 if num_stories >= 3 else 1.0,
    }
    rules = dict(default_rules)
    if cm_rules:
        rules.update({key.strip().lower(): value for key, value in cm_rules.items()})

    if normalized_frame_type in rules:
        return float(rules[normalized_frame_type])

    raise NotImplementedError(
        "Cm is only defined here for moment_frame by default. "
        "Provide cm_override or cm_rules for other frame types."
    )


def calculate_sa(a: float, b: float) -> float:
    """Return the spectral acceleration Sa = A * B."""

    return a * b


def calculate_v_over_w(c1: float, c2: float, c3: float, cm: float, sa: float) -> float:
    """Return the earthquake force coefficient V/W."""

    return c1 * c2 * c3 * cm * sa


@dataclass(frozen=True)
class SeismicFactors:
    """Computed seismic coefficients for the rehabilitation check."""

    c1: float
    c2: float
    c3: float
    cm: float
    sa: float
    v_over_w: float

    def as_dict(self) -> Dict[str, float]:
        return asdict(self)


def calculate_seismic_factors(
    *,
    t: float,
    t_s: float,
    a: float,
    b: float,
    theta_max: float,
    frame_type: str,
    num_stories: int,
    cm_override: Optional[float] = None,
    cm_rules: Optional[Mapping[str, float]] = None,
) -> SeismicFactors:
    """Calculate and package the seismic coefficients."""

    c1 = calculate_c1(t, t_s)
    c2 = calculate_c2()
    c3 = calculate_c3(t, theta_max)
    cm = calculate_cm(
        frame_type,
        num_stories,
        cm_override=cm_override,
        cm_rules=cm_rules,
    )
    sa = calculate_sa(a, b)
    v_over_w = calculate_v_over_w(c1, c2, c3, cm, sa)
    return SeismicFactors(c1=c1, c2=c2, c3=c3, cm=cm, sa=sa, v_over_w=v_over_w)


@dataclass(frozen=True)
class LoadCombinationFormula:
    """One symbolic load combination."""

    name: str
    expression: str
    load_comb_type: str


def _scaled_earthquake_term(symbol: str, scale_factor: Optional[str]) -> str:
    if scale_factor is None:
        return symbol
    return f"({symbol})/({scale_factor})"


def _build_combo_expression(
    gravity_coeff: float,
    gravity_dead_symbol: str,
    gravity_live_symbol: Optional[str],
    primary_symbol: str,
    secondary_symbol: str,
    primary_sign: int,
    secondary_sign: int,
    orthogonal_factor: float,
    scale_factor: Optional[str],
) -> str:
    if gravity_live_symbol is not None:
        base_term = f"{gravity_coeff}*({gravity_dead_symbol} + {gravity_live_symbol})"
    else:
        base_term = f"{gravity_coeff}*{gravity_dead_symbol}"

    primary_term = _scaled_earthquake_term(primary_symbol, scale_factor)
    secondary_term = _scaled_earthquake_term(secondary_symbol, scale_factor)

    terms = [base_term]
    terms.append(("+" if primary_sign > 0 else "-") + f" {primary_term}")
    terms.append(("+" if secondary_sign > 0 else "-") + f" {orthogonal_factor}*{secondary_term}")
    return " ".join(terms)


def generate_iranian_seismic_load_combinations(
    *,
    load_comb_type: str,
    qd_symbol: str = "QD",
    ql_symbol: str = "QL",
    ex_symbol: str = "EX",
    ey_symbol: str = "EY",
    orthogonal_factor: float = 0.3,
    scale_factor: Optional[str] = None,
) -> List[LoadCombinationFormula]:
    """Generate the symbolic load combinations used in the prompt.

    Parameters
    ----------
    load_comb_type:
        Either ``deformation_controlled`` or ``force_controlled``.
    scale_factor:
        Symbolic divisor for force-controlled cases, e.g. ``C1*C2*C3*J``.
    """

    normalized_type = load_comb_type.strip().lower()
    if normalized_type not in {"deformation_controlled", "force_controlled"}:
        raise ValueError(
            "load_comb_type must be 'deformation_controlled' or 'force_controlled'."
        )

    if normalized_type == "force_controlled" and not scale_factor:
        raise ValueError("force_controlled combinations require scale_factor.")

    combos: List[LoadCombinationFormula] = []
    name_prefix = "COMBD" if normalized_type == "deformation_controlled" else "COMBF"
    scale = scale_factor if normalized_type == "force_controlled" else None

    combos.append(
        LoadCombinationFormula(
            name=f"{name_prefix}01",
            expression=f"1.1*({qd_symbol} + {ql_symbol})",
            load_comb_type=normalized_type,
        )
    )

    gravity_cases = [(1.1, qd_symbol, ql_symbol), (0.9, qd_symbol, None)]
    primary_pairs = [
        (ex_symbol, ey_symbol, 1, 1),
        (ex_symbol, ey_symbol, 1, -1),
        (ex_symbol, ey_symbol, -1, 1),
        (ex_symbol, ey_symbol, -1, -1),
        (ey_symbol, ex_symbol, 1, 1),
        (ey_symbol, ex_symbol, 1, -1),
        (ey_symbol, ex_symbol, -1, 1),
        (ey_symbol, ex_symbol, -1, -1),
    ]

    combo_index = 2
    for gravity_coeff, dead_symbol, live_symbol in gravity_cases:
        for primary_symbol, secondary_symbol, primary_sign, secondary_sign in primary_pairs:
            expr = _build_combo_expression(
                gravity_coeff=gravity_coeff,
                gravity_dead_symbol=dead_symbol,
                gravity_live_symbol=live_symbol,
                primary_symbol=primary_symbol,
                secondary_symbol=secondary_symbol,
                primary_sign=primary_sign,
                secondary_sign=secondary_sign,
                orthogonal_factor=orthogonal_factor,
                scale_factor=scale,
            )
            combos.append(
                LoadCombinationFormula(
                    name=f"{name_prefix}{combo_index:02d}",
                    expression=expr,
                    load_comb_type=normalized_type,
                )
            )
            combo_index += 1

    return combos


def print_seismic_factors(factors: SeismicFactors) -> None:
    """Print the calculated coefficients in a compact format."""

    print(f"C1 = {factors.c1:.6g}")
    print(f"C2 = {factors.c2:.6g}")
    print(f"C3 = {factors.c3:.6g}")
    print(f"Cm = {factors.cm:.6g}")
    print(f"Sa = {factors.sa:.6g}")
    print(f"V/W = {factors.v_over_w:.6g}")


__all__ = [
    "LoadCombinationFormula",
    "SeismicFactors",
    "calculate_c1",
    "calculate_c2",
    "calculate_c3",
    "calculate_cm",
    "calculate_sa",
    "calculate_seismic_factors",
    "calculate_v_over_w",
    "generate_iranian_seismic_load_combinations",
    "print_seismic_factors",
]