from __future__ import annotations

import math
from typing import Any, Callable, Mapping

import pandas as pd

from .contracts import ControlResult, EvaluationContext


DriftResultProvider = Callable[[Any, Mapping[str, Any]], Any]


def _model_settings(etabs: Any, settings: Mapping[str, Any] | None) -> dict[str, Any]:
    if settings is not None:
        return dict(settings)
    return dict(etabs.get_settings_from_model())


def _drift_parameters(settings: Mapping[str, Any]) -> tuple[int, float, float]:
    no_story = int(settings.get("no_of_story_x", 1))
    cdx = float(settings.get("cdx", 1.0))
    cdy = float(settings.get("cdy", 1.0))
    return no_story, cdx, cdy


def _static_drift_loadcases(etabs: Any, settings: Mapping[str, Any]) -> tuple[list[str], list[str]]:
    first = etabs.get_first_system_seismic_drift(settings)
    x_loadcases = [first[0], first[1], first[2]]
    y_loadcases = [first[3], first[4], first[5]]
    if settings.get("activate_second_system", False):
        second = etabs.get_second_system_seismic_drift(settings)
        x_loadcases.extend((second[0], second[1], second[2]))
        y_loadcases.extend((second[3], second[4], second[5]))
    return [name for name in x_loadcases if name], [name for name in y_loadcases if name]


def _dynamic_drift_loadcases(etabs: Any, settings: Mapping[str, Any]) -> tuple[list[str], list[str], list[str]]:
    if settings.get("angular_response_spectrum_checkbox", False):
        angular = etabs.get_angular_dynamic_loadcases(settings)
        return [], [], [value[1] for value in angular.values() if value and value[1]]
    sx, sxe, sy, sye = etabs.get_dynamic_drift_loadcases(settings)
    return [name for name in (sx, sxe) if name], [name for name in (sy, sye) if name], []


def collect_drift_results(etabs: Any, settings: Mapping[str, Any]) -> pd.DataFrame:
    """Run the same drift workflow used by the GUI and return its result table."""
    no_story, cdx, cdy = _drift_parameters(settings)
    dynamic = bool(settings.get("dynamic_analysis_groupbox", False))
    if dynamic:
        x_loadcases, y_loadcases, loadcases = _dynamic_drift_loadcases(etabs, settings)
        if loadcases and not x_loadcases and not y_loadcases:
            raise ValueError(
                "Angular drift load cases require explicit X/Y direction mapping from the GUI"
            )
    else:
        x_loadcases, y_loadcases = _static_drift_loadcases(etabs, settings)
        loadcases = []
    if not loadcases:
        loadcases = x_loadcases + y_loadcases
    if not loadcases:
        raise ValueError("No drift load cases are defined in the ETABS model settings")

    structure_type = "steel" if settings.get("steel_radiobutton", False) else "concrete"
    etabs.unlock_model()
    etabs.get_drift_periods(structure_type=structure_type)
    if dynamic and x_loadcases and y_loadcases:
        ex_name = settings.get("ex_drift_combobox", "")
        ey_name = settings.get("ey_drift_combobox", "")
        x_scale = float(settings.get("x_scalefactor_combobox", 1.0))
        y_scale = float(settings.get("y_scalefactor_combobox", 1.0))
        etabs.scale_response_spectrums(
            ex_name,
            ey_name,
            x_loadcases,
            y_loadcases,
            x_scale,
            y_scale,
        )

    result = etabs.get_drifts(
        no_story,
        cdx,
        cdy,
        loadcases,
        x_loadcases,
        y_loadcases,
    )
    if result is None or result[0] is None or result[1] is None:
        return pd.DataFrame()
    return pd.DataFrame(result[0], columns=result[1])


def _drift_frame(result: Any) -> pd.DataFrame:
    if isinstance(result, pd.DataFrame):
        return result.copy()
    if result is None or result[0] is None or result[1] is None:
        return pd.DataFrame()
    return pd.DataFrame(result[0], columns=result[1])


def _valid_drift_data(frame: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame] | None:
    required = {"Max Drift", "Avg Drift", "Ratio", "Allowable Drift"}
    if frame.empty or not required.issubset(frame.columns):
        return None
    numeric = frame.loc[:, list(required)].apply(pd.to_numeric, errors="coerce")
    valid = numeric.notna().all(axis=1) & numeric["Allowable Drift"].gt(0)
    if not valid.any():
        return None
    return frame.loc[valid].reset_index(drop=True), numeric.loc[valid].reset_index(drop=True)


def _shared_drift_dataset(
    context: EvaluationContext,
    settings: Mapping[str, Any],
    provider: DriftResultProvider,
    *,
    torsion_limit: float,
    dynamic_story_threshold: int,
    force_dynamic_for_torsion: bool,
) -> tuple[pd.DataFrame, pd.DataFrame | None, bool]:
    """Fetch (and cache) the drift/torsion table both controls share.

    Torsion governs whether a tall, torsionally irregular building must be
    rerun with dynamic analysis, so this is computed once and reused by
    ``make_drift_control`` regardless of which control runs first.
    """
    if "drift_dataset" in context.cache:
        cached_frame, cached_numeric, cached_dynamic = context.cache["drift_dataset"]
        return cached_frame, cached_numeric, cached_dynamic

    frame = _drift_frame(provider(context.etabs, settings))
    validated = _valid_drift_data(frame)
    dynamic_required = bool(settings.get("dynamic_analysis_groupbox", False))
    if validated is not None and force_dynamic_for_torsion and not dynamic_required:
        _, numeric = validated
        no_story, _, _ = _drift_parameters(settings)
        if no_story > dynamic_story_threshold and float(numeric["Ratio"].max()) >= torsion_limit:
            dynamic_settings = dict(settings)
            dynamic_settings["dynamic_analysis_groupbox"] = True
            frame = _drift_frame(provider(context.etabs, dynamic_settings))
            validated = _valid_drift_data(frame)
            dynamic_required = True

    result_frame, result_numeric = validated or (frame, None)
    context.cache["drift_dataset"] = (result_frame, result_numeric, dynamic_required)
    return result_frame, result_numeric, dynamic_required


def make_drift_control(
    settings: Mapping[str, Any] | None = None,
    *,
    torsion_limit: float = 1.2,
    dynamic_story_threshold: int = 3,
    force_dynamic_for_torsion: bool = True,
    result_provider: DriftResultProvider | None = None,
):
    """Create a drift control using explicit settings or ETABS model settings.

    ``result_provider`` lets a GUI own period-file creation and dynamic scaling.
    It must return either a DataFrame or the ``(rows, fields)`` result returned by
    :meth:`EtabsModel.get_drifts`.

    Reuses the dataset ``make_torsion_control`` already fetched for this
    candidate (see ``EvaluationContext.cache``) so a tall, torsionally
    irregular building that required a dynamic rerun is scored consistently.
    Evaluate the torsion control before this one.
    """
    if not math.isfinite(torsion_limit) or torsion_limit <= 0:
        raise ValueError("torsion_limit must be positive")
    if dynamic_story_threshold < 1:
        raise ValueError("dynamic_story_threshold must be at least 1")

    def drift_control(context: EvaluationContext) -> ControlResult:
        resolved_settings = _model_settings(context.etabs, settings)
        provider = result_provider or collect_drift_results
        frame, numeric, _ = _shared_drift_dataset(
            context,
            resolved_settings,
            provider,
            torsion_limit=torsion_limit,
            dynamic_story_threshold=dynamic_story_threshold,
            force_dynamic_for_torsion=force_dynamic_for_torsion,
        )
        if numeric is None:
            return ControlResult(
                value=2.0,
                limit=1.0,
                details={"status": "missing_drift_results"},
            )

        use_maximum = numeric["Ratio"].gt(float(torsion_limit))
        selected = numeric["Avg Drift"].where(~use_maximum, numeric["Max Drift"])
        utilization = selected / numeric["Allowable Drift"]
        critical_position = int(utilization.to_numpy(dtype=float).argmax())
        details = {
            "story": frame.iloc[critical_position]["Story"] if "Story" in frame else None,
            "output_case": (
                frame.iloc[critical_position]["OutputCase"] if "OutputCase" in frame else None
            ),
            "torsion_ratio": float(numeric["Ratio"].to_numpy(dtype=float)[critical_position]),
            "selected_drift": float(selected.to_numpy(dtype=float)[critical_position]),
            "selected_drift_type": (
                "Max Drift" if use_maximum.to_numpy(dtype=bool)[critical_position] else "Avg Drift"
            ),
            "allowable_drift": float(
                numeric["Allowable Drift"].to_numpy(dtype=float)[critical_position]
            ),
        }
        return ControlResult(
            value=float(utilization.to_numpy(dtype=float)[critical_position]),
            limit=1.0,
            details=details,
        )

    return drift_control


def make_torsion_control(
    settings: Mapping[str, Any] | None = None,
    *,
    torsion_limit: float = 1.2,
    severe_torsion_limit: float = 1.4,
    torsional_penalty_factor: float = 3.0,
    severe_penalty_factor: float = 10.0,
    dynamic_story_threshold: int = 3,
    force_dynamic_for_torsion: bool = True,
    result_provider: DriftResultProvider | None = None,
):
    """Create a torsional-irregularity control from the maximum torsion ratio.

    Evaluate this control *before* ``make_drift_control`` in the ``controls``
    tuple: drift depends on torsion because a tall (>``dynamic_story_threshold``
    stories), torsionally irregular building must be rerun with dynamic
    analysis, and that rerun result is what the drift control must score too
    (shared through ``EvaluationContext.cache``).

    Below ``torsion_limit`` (1.2 by default) the structure is regular and the
    control has no violation; the closer the ratio is to 1, the better. From
    ``torsion_limit`` to ``severe_torsion_limit`` (1.4 by default) the
    structure is torsionally irregular and the violation grows
    ``torsional_penalty_factor`` times faster than the ratio itself; above
    ``severe_torsion_limit`` it grows ``severe_penalty_factor`` times faster
    still.
    """
    if not math.isfinite(torsion_limit) or torsion_limit <= 0:
        raise ValueError("torsion_limit must be positive")
    if not math.isfinite(severe_torsion_limit) or severe_torsion_limit <= torsion_limit:
        raise ValueError("severe_torsion_limit must be greater than torsion_limit")
    if torsional_penalty_factor < 1:
        raise ValueError("torsional_penalty_factor must be at least 1")
    if severe_penalty_factor < torsional_penalty_factor:
        raise ValueError("severe_penalty_factor must be at least torsional_penalty_factor")
    if dynamic_story_threshold < 1:
        raise ValueError("dynamic_story_threshold must be at least 1")

    def torsion_control(context: EvaluationContext) -> ControlResult:
        resolved_settings = _model_settings(context.etabs, settings)
        provider = result_provider or collect_drift_results
        frame, numeric, dynamic_required = _shared_drift_dataset(
            context,
            resolved_settings,
            provider,
            torsion_limit=torsion_limit,
            dynamic_story_threshold=dynamic_story_threshold,
            force_dynamic_for_torsion=force_dynamic_for_torsion,
        )
        if numeric is None:
            return ControlResult(
                value=severe_torsion_limit + 1.0,
                limit=torsion_limit,
                details={"status": "missing_torsion_results"},
            )

        critical_position = int(numeric["Ratio"].to_numpy(dtype=float).argmax())
        ratio = float(numeric["Ratio"].iloc[critical_position])
        if ratio < torsion_limit:
            effective_value = ratio
            severity = "regular"
        elif ratio < severe_torsion_limit:
            effective_value = torsion_limit + torsional_penalty_factor * (ratio - torsion_limit)
            severity = "torsional"
        else:
            plateau = torsion_limit + torsional_penalty_factor * (severe_torsion_limit - torsion_limit)
            effective_value = plateau + severe_penalty_factor * (ratio - severe_torsion_limit)
            severity = "severe"

        return ControlResult(
            value=effective_value,
            limit=torsion_limit,
            details={
                "story": frame.iloc[critical_position]["Story"] if "Story" in frame else None,
                "torsion_ratio": ratio,
                "severity": severity,
                "dynamic_analysis_required": dynamic_required,
            },
        )

    return torsion_control


def _joint_shear_structure_type(etabs: Any, settings: Mapping[str, Any]) -> str:
    # ACI 318 joint-shear phi is 0.75 for Intermediate systems and 0.85 otherwise;
    # 'M' in either direction governs with the stricter (Intermediate) phi.
    ductilities = etabs.get_x_and_y_system_ductility(d=settings)
    return "Sway Intermediate" if "M" in ductilities else "Sway Special"


def make_joint_shear_control(
    limit: float = 1.0,
    settings: Mapping[str, Any] | None = None,
):
    """Create a control for the maximum ETABS major/minor joint-shear ratio."""
    if not math.isfinite(limit) or limit <= 0:
        raise ValueError("Joint-shear limit must be positive")

    def joint_shear_control(context: EvaluationContext) -> ControlResult:
        resolved_settings = _model_settings(context.etabs, settings)
        structure_type = _joint_shear_structure_type(context.etabs, resolved_settings)
        frame = context.etabs.create_joint_shear_bcc_file(
            structure_type=structure_type,
            open_main_file=True,
            create_file=True,
        )
        ratio_columns = ("JSMajRatio", "JSMinRatio")
        if frame is None or frame.empty or not set(ratio_columns).issubset(frame.columns):
            return ControlResult(
                value=float(limit) + 1.0,
                limit=float(limit),
                details={"status": "missing_joint_shear_results"},
            )
        ratios = frame.loc[:, ratio_columns].apply(pd.to_numeric, errors="coerce")
        if not ratios.notna().any().any():
            return ControlResult(
                value=float(limit) + 1.0,
                limit=float(limit),
                details={"status": "invalid_joint_shear_results"},
            )
        stacked = ratios.stack()
        critical_index, ratio_type = stacked.idxmax()
        details = {
            "story": frame.loc[critical_index, "Story"] if "Story" in frame else None,
            "joint": frame.loc[critical_index, "UniqueName"] if "UniqueName" in frame else None,
            "label": frame.loc[critical_index, "Label"] if "Label" in frame else None,
            "ratio_type": ratio_type,
        }
        context.cache["joint_shear_results"] = frame
        return ControlResult(
            value=float(stacked.loc[(critical_index, ratio_type)]),
            limit=float(limit),
            details=details,
        )

    return joint_shear_control