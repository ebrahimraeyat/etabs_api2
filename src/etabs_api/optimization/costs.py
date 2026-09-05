from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping

import numpy as np

from .column_reinforcement import (
    ColumnReinforcementInputs,
    calculate_column_longitudinal_reinforcement,
)
from .contracts import ControlResult, EvaluationContext, QuantityResult


@dataclass(frozen=True)
class MaterialCostConfig:
    """Unit prices and densities used by the ETABS material-cost collector.

    Concrete prices are per cubic metre and reinforcement prices are per
    kilogram. Currency is intentionally project-defined but must be consistent.
    """

    concrete_prices: Mapping[float, float]
    default_rebar_price: float
    rebar_prices: Mapping[Any, float] = field(default_factory=dict)
    concrete_density: float = 2400.0
    steel_density: float = 7850.0
    corner_bar_size_catalog: tuple[float, ...] = ()
    use_next_corner_bar_size: bool = False

    def __post_init__(self) -> None:
        if not self.concrete_prices:
            raise ValueError("concrete_prices must define at least one concrete grade")
        for strength, price in self.concrete_prices.items():
            if not _positive_finite(strength) or not _non_negative_finite(price):
                raise ValueError("Concrete strengths must be positive and prices non-negative")
        if not _non_negative_finite(self.default_rebar_price):
            raise ValueError("default_rebar_price must be finite and non-negative")
        for price in self.rebar_prices.values():
            if not _non_negative_finite(price):
                raise ValueError("Rebar prices must be finite and non-negative")
        if not _positive_finite(self.concrete_density):
            raise ValueError("concrete_density must be positive and finite")
        if not _positive_finite(self.steel_density):
            raise ValueError("steel_density must be positive and finite")
        if self.use_next_corner_bar_size and not self.corner_bar_size_catalog:
            raise ValueError(
                "corner_bar_size_catalog is required when use_next_corner_bar_size is enabled"
            )

    def concrete_price(self, strength: float) -> float:
        try:
            return float(self.concrete_prices[strength])
        except KeyError as error:
            raise KeyError(f"No concrete price is defined for strength {strength!r}") from error

    def rebar_price(self, size: Any = None) -> float:
        return float(self.rebar_prices.get(size, self.default_rebar_price))


def _positive_finite(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and np.isfinite(value)
        and value > 0
    )


def _non_negative_finite(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and np.isfinite(value)
        and value >= 0
    )


def _has_design_error(summary: Any, required_columns: tuple[str, ...]) -> bool:
    if summary is None or summary.empty:
        return True
    if any(column not in summary for column in required_columns):
        return True
    if "ErrorSummary" not in summary:
        return False
    errors = summary["ErrorSummary"].fillna("").astype(str).str.strip()
    return bool(errors.ne("").any())


class ETABSMaterialCostCollector:
    """Calculate concrete volume, reinforcement mass, and material cost.

    ETABS dimensions and design reinforcement areas are expected in millimetres
    and square millimetres. Beam steel currently includes the longitudinal
    TopArea and BotArea envelopes. Column steel uses the PMMArea envelope.
    """

    def __init__(self, cost_config: MaterialCostConfig) -> None:
        self.cost_config = cost_config
        self._member_length_cache: dict[tuple[int, str, str], float] = {}

    def clear_geometry_cache(self) -> None:
        self._member_length_cache.clear()

    def _member_length(self, etabs: Any, frame_name: str) -> float:
        sap_model = getattr(etabs, "SapModel", None)
        model_object = sap_model if sap_model is not None else etabs
        filename_getter = getattr(sap_model, "GetModelFilename", None)
        model_path = str(filename_getter()) if callable(filename_getter) else ""
        cache_key = (id(model_object), model_path, frame_name)
        if cache_key not in self._member_length_cache:
            self._member_length_cache[cache_key] = float(
                etabs.frame_obj.get_length_of_frame(frame_name)
            )
        return self._member_length_cache[cache_key]

    @staticmethod
    def _bulk_summaries(design: Any, method_name: str, frame_names: list[str]):
        if not frame_names:
            return {}
        method = getattr(design, method_name, None)
        if not callable(method):
            return None
        return method(frame_names)

    def __call__(self, context: EvaluationContext) -> QuantityResult:
        beam_names = [
            name for name, properties in context.design.items()
            if properties["member_type"] == "beam"
        ]
        column_names = [
            name for name, properties in context.design.items()
            if properties["member_type"] == "column"
        ]
        bulk_beams = self._bulk_summaries(
            context.etabs.design,
            "get_summary_results_beams",
            beam_names,
        )
        bulk_columns = self._bulk_summaries(
            context.etabs.design,
            "get_summary_results_columns",
            column_names,
        )
        beam_summaries = {}
        column_summaries = {}
        member_costs = {}
        concrete_volume_m3 = 0.0
        concrete_mass_kg = 0.0
        rebar_mass_kg = 0.0
        concrete_cost = 0.0
        rebar_cost = 0.0
        design_failures = 0

        for frame_name, properties in context.design.items():
            member_type = properties["member_type"]
            length_mm = self._member_length(context.etabs, frame_name)
            width_mm = float(properties["width"])
            height_mm = float(properties["height"])
            member_concrete_volume = width_mm * height_mm * length_mm * 1e-9
            member_concrete_mass = member_concrete_volume * self.cost_config.concrete_density
            member_concrete_cost = member_concrete_volume * self.cost_config.concrete_price(
                properties["concrete_fc"]
            )
            reinforcement_details = {}

            if member_type == "beam":
                summary = bulk_beams.get(frame_name) if bulk_beams is not None else None
                if summary is None:
                    summary = context.etabs.design.get_summary_results_beam(frame_name)
                beam_summaries[frame_name] = summary
                required_columns = ("TopArea", "BotArea")
                if _has_design_error(summary, required_columns):
                    design_failures += 1
                    longitudinal_area_mm2 = 0.0
                else:
                    longitudinal_area_mm2 = (
                        float(summary["TopArea"].astype(float).max())
                        + float(summary["BotArea"].astype(float).max())
                    )
                reinforcement_details["quantity_basis"] = "required_design_area"
            elif member_type == "column":
                summary = bulk_columns.get(frame_name) if bulk_columns is not None else None
                if summary is None:
                    summary = context.etabs.design.get_summary_results_column(frame_name)
                column_summaries[frame_name] = summary
                if _has_design_error(summary, ("PMMArea", "PMMRatio")):
                    design_failures += 1
                quantity = calculate_column_longitudinal_reinforcement(
                    ColumnReinforcementInputs(
                        length_mm=length_mm,
                        bars_2dir=properties["bars_2dir"],
                        bars_3dir=properties["bars_3dir"],
                        longitudinal_bar_diameter_mm=properties["longitudinal_bar_size"],
                        corner_bar_diameter_mm=properties.get("corner_bar_size"),
                        bar_size_catalog=self.cost_config.corner_bar_size_catalog,
                        use_next_corner_bar_size=self.cost_config.use_next_corner_bar_size,
                        steel_density_kg_m3=self.cost_config.steel_density,
                    )
                )
                longitudinal_area_mm2 = quantity.total_area_mm2
                reinforcement_details = {
                    "quantity_basis": "specified_column_bars",
                    "total_bar_count": quantity.total_bar_count,
                    "corner_bar_count": quantity.corner_bar_count,
                    "non_corner_bar_count": quantity.non_corner_bar_count,
                    "longitudinal_bar_diameter_mm": quantity.longitudinal_bar_diameter_mm,
                    "corner_bar_diameter_mm": quantity.corner_bar_diameter_mm,
                }
            else:
                raise ValueError(f"Unsupported concrete member type {member_type!r}")

            member_rebar_volume_m3 = longitudinal_area_mm2 * length_mm * 1e-9
            member_rebar_mass = member_rebar_volume_m3 * self.cost_config.steel_density
            rebar_size = properties.get("longitudinal_bar_size")
            member_rebar_cost = member_rebar_mass * self.cost_config.rebar_price(rebar_size)

            concrete_volume_m3 += member_concrete_volume
            concrete_mass_kg += member_concrete_mass
            rebar_mass_kg += member_rebar_mass
            concrete_cost += member_concrete_cost
            rebar_cost += member_rebar_cost
            member_costs[frame_name] = {
                "concrete_volume_m3": member_concrete_volume,
                "concrete_mass_kg": member_concrete_mass,
                "rebar_mass_kg": member_rebar_mass,
                "concrete_cost": member_concrete_cost,
                "rebar_cost": member_rebar_cost,
                "longitudinal_area_mm2": longitudinal_area_mm2,
                **reinforcement_details,
            }

        context.cache["beam_summaries"] = beam_summaries
        context.cache["column_summaries"] = column_summaries
        context.cache["design_failures"] = design_failures
        total_cost = concrete_cost + rebar_cost
        return QuantityResult(
            rebar_quantity=rebar_mass_kg,
            concrete_quantity=concrete_volume_m3,
            material_cost=total_cost,
            design_failures=design_failures,
            details={
                "quantity_units": {"rebar": "kg", "concrete": "m3"},
                "concrete_mass_kg": concrete_mass_kg,
                "concrete_cost": concrete_cost,
                "rebar_cost": rebar_cost,
                "total_cost": total_cost,
                "member_costs": member_costs,
            },
        )


def make_column_pmm_control(limit: float = 1.0, *, ratio_column: str = "PMMRatio"):
    """Create a hard-control callback for the maximum ETABS column design ratio."""
    if not _positive_finite(limit):
        raise ValueError("Column PMM limit must be positive and finite")
    if not ratio_column:
        raise ValueError("ratio_column cannot be empty")

    def column_pmm_control(context: EvaluationContext) -> ControlResult:
        maximum_ratio = 0.0
        critical_column = None
        critical_combo = None
        critical_location = None
        for frame_name, summary in context.cache.get("column_summaries", {}).items():
            if summary is None or summary.empty or ratio_column not in summary:
                continue
            ratios = summary[ratio_column].astype(float)
            if ratios.empty:
                continue
            critical_index = ratios.idxmax()
            frame_maximum = float(ratios.loc[critical_index])
            if frame_maximum > maximum_ratio:
                maximum_ratio = frame_maximum
                critical_column = frame_name
                if "PMMCombo" in summary:
                    critical_combo = summary.loc[critical_index, "PMMCombo"]
                if "Location" in summary:
                    critical_location = summary.loc[critical_index, "Location"]
        return ControlResult(
            value=maximum_ratio,
            limit=float(limit),
            details={
                "critical_column": critical_column,
                "critical_combo": critical_combo,
                "critical_location": critical_location,
                "ratio_column": ratio_column,
            },
        )

    return column_pmm_control


def design_results_control(context: EvaluationContext) -> ControlResult:
    """Reject candidates with missing, incomplete, or failed design summaries."""
    failures = int(context.cache.get("design_failures", 0))
    return ControlResult(
        value=float(failures + 1),
        limit=1.0,
        details={"failed_members": failures},
    )