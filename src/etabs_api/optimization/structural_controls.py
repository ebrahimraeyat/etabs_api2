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


def make_drift_control(
    settings: Mapping[str, Any] | None = None,
    *,
    torsion_limit: float = 1.2,
    result_provider: DriftResultProvider | None = None,
):
    """Create a drift control using explicit settings or ETABS model settings.

    ``result_provider`` lets a GUI own period-file creation and dynamic scaling.
    It must return either a DataFrame or the ``(rows, fields)`` result returned by
    :meth:`EtabsModel.get_drifts`.
    """
    if not math.isfinite(torsion_limit) or torsion_limit <= 0:
        raise ValueError("torsion_limit must be positive")

    def drift_control(context: EvaluationContext) -> ControlResult:
        resolved_settings = _model_settings(context.etabs, settings)
        provider = result_provider or collect_drift_results
        result = provider(context.etabs, resolved_settings)
        if isinstance(result, pd.DataFrame):
            frame = result.copy()
        elif result is None or result[0] is None or result[1] is None:
            frame = pd.DataFrame()
        else:
            frame = pd.DataFrame(result[0], columns=result[1])

        required = {"Max Drift", "Avg Drift", "Ratio", "Allowable Drift"}
        if frame.empty or not required.issubset(frame.columns):
            return ControlResult(
                value=2.0,
                limit=1.0,
                details={"status": "missing_drift_results"},
            )

        numeric = frame.loc[:, list(required)].apply(pd.to_numeric, errors="coerce")
        valid = numeric.notna().all(axis=1) & numeric["Allowable Drift"].gt(0)
        if not valid.any():
            return ControlResult(
                value=2.0,
                limit=1.0,
                details={"status": "invalid_drift_results"},
            )
        frame = frame.loc[valid].reset_index(drop=True)
        numeric = numeric.loc[valid].reset_index(drop=True)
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
        context.cache["drift_results"] = frame
        return ControlResult(
            value=float(utilization.to_numpy(dtype=float)[critical_position]),
            limit=1.0,
            details=details,
        )

    return drift_control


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