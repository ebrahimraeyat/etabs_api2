from __future__ import annotations

from dataclasses import dataclass, field
import math
from pathlib import Path
from time import perf_counter
from typing import Any, Callable, Literal, Mapping, Sequence

import numpy as np
import pandas as pd

from .contracts import ControlResult, EvaluationContext


DriftResultProvider = Callable[[Any, Mapping[str, Any]], Any]
TorsionResultProvider = Callable[[Any, Mapping[str, Any]], Any]
DriftPeriodMode = Literal["reuse_initial", "per_candidate"]
DriftAnalysisMode = Literal["model", "static", "dynamic"]


def _resolve_analysis_mode(
    settings: Mapping[str, Any],
    analysis_mode: DriftAnalysisMode,
) -> dict[str, Any]:
    resolved = dict(settings)
    if analysis_mode == "static":
        resolved["dynamic_analysis_groupbox"] = False
    elif analysis_mode == "dynamic":
        resolved["dynamic_analysis_groupbox"] = True
    return resolved


def _validated_analysis_mode(analysis_mode: DriftAnalysisMode) -> DriftAnalysisMode:
    if analysis_mode not in ("model", "static", "dynamic"):
        raise ValueError("analysis_mode must be 'model', 'static', or 'dynamic'")
    return analysis_mode


@dataclass(frozen=True)
class DriftColumns:
    """Names of the drift-table columns the drift control reads."""

    average: str = "Avg Drift"
    maximum: str = "Max Drift"
    allowable: str = "Allowable Drift"

    def __post_init__(self) -> None:
        names = (self.average, self.maximum, self.allowable)
        if not all(names):
            raise ValueError("Drift column names cannot be empty")
        if len(set(names)) != len(names):
            raise ValueError("Drift column names must be unique")


@dataclass(frozen=True)
class TorsionAssessment:
    ratio: float
    severity: str
    preference_penalty: float
    story: Any = None
    output_case: Any = None
    direction: Any = None


@dataclass(frozen=True)
class DriftReference:
    tx: float
    ty: float
    no_story: int
    cdx: float
    cdy: float
    structure_type: str
    static_x_loadcases: tuple[str, ...]
    static_y_loadcases: tuple[str, ...]
    dynamic_x_loadcases: tuple[str, ...]
    dynamic_y_loadcases: tuple[str, ...]
    angular_loadcases: tuple[str, ...]
    ex_name: str
    ey_name: str
    x_scale: float
    y_scale: float
    source_model_path: str
    settings_fingerprint: tuple[Any, ...]


@dataclass
class DriftEvaluationSession:
    period_mode: DriftPeriodMode = "reuse_initial"
    _reference: DriftReference | None = None

    def __post_init__(self) -> None:
        if self.period_mode not in ("reuse_initial", "per_candidate"):
            raise ValueError("period_mode must be 'reuse_initial' or 'per_candidate'")

    @property
    def reference(self) -> DriftReference | None:
        return self._reference

    def prepare(self, etabs: Any, settings: Mapping[str, Any]) -> DriftReference:
        reference = _prepare_drift_reference(etabs, settings)
        if self.period_mode == "reuse_initial":
            self._reference = reference
        return reference

    def collect(
        self,
        context: EvaluationContext,
        settings: Mapping[str, Any],
    ) -> pd.DataFrame:
        reference = self.reference_for(context, settings)
        return _collect_drift_results_from_reference(context.etabs, settings, reference)

    def reference_for(
        self,
        context: EvaluationContext,
        settings: Mapping[str, Any],
    ) -> DriftReference:
        if self.period_mode == "reuse_initial":
            reference = self._reference
            if reference is None:
                raise RuntimeError(
                    "DriftEvaluationSession.prepare must be called on the baseline model "
                    "before optimization when period_mode='reuse_initial'"
                )
            _validate_drift_reference(context.etabs, settings, reference)
        else:
            cache_key = f"drift_reference:{id(self)}"
            reference = context.cache.get(cache_key)
            if not isinstance(reference, DriftReference):
                reference = self.prepare(context.etabs, settings)
                context.cache[cache_key] = reference
        return reference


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


def _drift_reference_inputs(etabs: Any, settings: Mapping[str, Any]) -> dict[str, Any]:
    no_story, cdx, cdy = _drift_parameters(settings)
    static_x, static_y = _static_drift_loadcases(etabs, settings)
    dynamic_x, dynamic_y, angular = _dynamic_drift_loadcases(etabs, settings)
    structure_type = "steel" if settings.get("steel_radiobutton", False) else "concrete"
    return {
        "no_story": no_story,
        "cdx": cdx,
        "cdy": cdy,
        "structure_type": structure_type,
        "static_x_loadcases": tuple(static_x),
        "static_y_loadcases": tuple(static_y),
        "dynamic_x_loadcases": tuple(dynamic_x),
        "dynamic_y_loadcases": tuple(dynamic_y),
        "angular_loadcases": tuple(angular),
        "ex_name": str(settings.get("ex_drift_combobox", "")),
        "ey_name": str(settings.get("ey_drift_combobox", "")),
        "x_scale": float(settings.get("x_scalefactor_combobox", 1.0)),
        "y_scale": float(settings.get("y_scalefactor_combobox", 1.0)),
    }


def _drift_reference_fingerprint(inputs: Mapping[str, Any]) -> tuple[Any, ...]:
    return tuple(inputs[key] for key in (
        "no_story",
        "cdx",
        "cdy",
        "structure_type",
        "static_x_loadcases",
        "static_y_loadcases",
        "dynamic_x_loadcases",
        "dynamic_y_loadcases",
        "angular_loadcases",
        "ex_name",
        "ey_name",
        "x_scale",
        "y_scale",
    ))


def _model_path(etabs: Any) -> str:
    sap_model = getattr(etabs, "SapModel", None)
    getter = getattr(sap_model, "GetModelFilename", None)
    if not callable(getter):
        return ""
    path = Path(str(getter()))
    if path.suffix.lower() != ".edb":
        path = path.with_suffix(".EDB")
    return str(path).casefold()


def _prepare_drift_reference(
    etabs: Any,
    settings: Mapping[str, Any],
) -> DriftReference:
    inputs = _drift_reference_inputs(etabs, settings)
    source_model_path = _model_path(etabs)
    etabs.unlock_model()
    periods = etabs.get_drift_periods(structure_type=inputs["structure_type"])
    if periods is None or len(periods) < 2:
        raise RuntimeError("Could not calculate drift periods for the baseline model")
    return DriftReference(
        tx=float(periods[0]),
        ty=float(periods[1]),
        source_model_path=source_model_path,
        settings_fingerprint=_drift_reference_fingerprint(inputs),
        **inputs,
    )


def _validate_drift_reference(
    etabs: Any,
    settings: Mapping[str, Any],
    reference: DriftReference,
) -> None:
    current_path = _model_path(etabs)
    if reference.source_model_path and current_path != reference.source_model_path:
        raise RuntimeError("The prepared drift reference belongs to a different ETABS model")
    inputs = _drift_reference_inputs(etabs, settings)
    if _drift_reference_fingerprint(inputs) != reference.settings_fingerprint:
        raise RuntimeError("ETABS drift settings changed after the reference was prepared")


def _collect_drift_results_from_reference(
    etabs: Any,
    settings: Mapping[str, Any],
    reference: DriftReference,
    *,
    run_analysis: bool = True,
    scale_response_spectrums: bool = True,
) -> pd.DataFrame:
    dynamic = bool(settings.get("dynamic_analysis_groupbox", False))
    if dynamic:
        x_loadcases = list(reference.dynamic_x_loadcases)
        y_loadcases = list(reference.dynamic_y_loadcases)
        loadcases = list(reference.angular_loadcases)
        if loadcases and not x_loadcases and not y_loadcases:
            raise ValueError(
                "Angular drift load cases require explicit X/Y direction mapping from the GUI"
            )
    else:
        x_loadcases = list(reference.static_x_loadcases)
        y_loadcases = list(reference.static_y_loadcases)
        loadcases = []
    if not loadcases:
        loadcases = x_loadcases + y_loadcases
    if not loadcases:
        raise ValueError("No drift load cases are defined in the ETABS model settings")

    if run_analysis:
        etabs.unlock_model()
    if dynamic and x_loadcases and y_loadcases and scale_response_spectrums:
        etabs.scale_response_spectrums(
            reference.ex_name,
            reference.ey_name,
            x_loadcases,
            y_loadcases,
            reference.x_scale,
            reference.y_scale,
        )
    arguments = (
        reference.no_story,
        reference.cdx,
        reference.cdy,
        loadcases,
        x_loadcases,
        y_loadcases,
    )
    if run_analysis:
        result = etabs.get_drifts(*arguments)
    else:
        result = etabs.get_drifts(*arguments, run_analysis=False)
    if result is None or result[0] is None or result[1] is None:
        return pd.DataFrame()
    return pd.DataFrame(result[0], columns=result[1])


def collect_drift_results(etabs: Any, settings: Mapping[str, Any]) -> pd.DataFrame:
    """Run the same drift workflow used by the GUI and return its result table."""
    reference = _prepare_drift_reference(etabs, settings)
    return _collect_drift_results_from_reference(etabs, settings, reference)


def collect_static_torsion_results(
    etabs: Any,
    settings: Mapping[str, Any],
    *,
    run_analysis: bool = True,
) -> pd.DataFrame:
    """Return diaphragm max-over-average drift ratios for static seismic cases."""
    x_loadcases, y_loadcases = _static_drift_loadcases(etabs, settings)
    loadcases = x_loadcases + y_loadcases
    if not loadcases:
        raise ValueError("No static torsion load cases are defined in the ETABS model settings")
    result = etabs.get_diaphragm_max_over_avg_drifts(
        loadcases=loadcases,
        only_ecc=False,
        run_analysis=run_analysis,
    )
    return result.copy() if isinstance(result, pd.DataFrame) else pd.DataFrame()


@dataclass
class DriftAnalysisLifecycle:
    session: DriftEvaluationSession
    settings: Mapping[str, Any] | None = None
    torsion_limit: float = 1.2
    severe_torsion_limit: float = 1.4
    torsional_penalty_factor: float = 3.0
    severe_penalty_factor: float = 10.0
    dynamic_story_threshold: int = 3
    analysis_mode: DriftAnalysisMode = "model"
    drift_columns: DriftColumns = field(default_factory=DriftColumns)
    torsion_ratio_column: str = "Ratio"

    def __post_init__(self) -> None:
        if self.torsion_limit <= 1:
            raise ValueError("torsion_limit must be greater than 1")
        if self.severe_torsion_limit <= self.torsion_limit:
            raise ValueError("severe_torsion_limit must be greater than torsion_limit")
        if self.dynamic_story_threshold < 1:
            raise ValueError("dynamic_story_threshold must be at least 1")
        if not self.torsion_ratio_column:
            raise ValueError("torsion_ratio_column cannot be empty")
        _validated_analysis_mode(self.analysis_mode)

    def prepare_analysis(self, context: EvaluationContext) -> None:
        resolved_settings = _resolve_analysis_mode(
            _model_settings(context.etabs, self.settings),
            self.analysis_mode,
        )
        reference = self.session.reference_for(context, resolved_settings)
        context.cache["drift_lifecycle_settings"] = resolved_settings
        context.cache["drift_reference"] = reference
        loadcases = set(reference.static_x_loadcases + reference.static_y_loadcases)
        if resolved_settings.get("dynamic_analysis_groupbox", False):
            loadcases.update(_reference_dynamic_loadcases(reference))
        context.etabs.analyze.change_run_status_of_load_cases(sorted(loadcases), True)

    def after_analysis(self, context: EvaluationContext) -> None:
        resolved_settings = context.cache.get("drift_lifecycle_settings")
        reference = context.cache.get("drift_reference")
        if not isinstance(resolved_settings, Mapping) or not isinstance(reference, DriftReference):
            raise RuntimeError("prepare_analysis must run before after_analysis")

        static_frame = collect_static_torsion_results(
            context.etabs,
            resolved_settings,
            run_analysis=False,
        )
        assessment = _assess_static_torsion(
            context,
            resolved_settings,
            lambda etabs, settings: static_frame,
            torsion_limit=self.torsion_limit,
            severe_torsion_limit=self.severe_torsion_limit,
            torsional_penalty_factor=self.torsional_penalty_factor,
            severe_penalty_factor=self.severe_penalty_factor,
            ratio_column=self.torsion_ratio_column,
        )
        dynamic_requested = bool(resolved_settings.get("dynamic_analysis_groupbox", False))
        if assessment is not None and self.analysis_mode == "model":
            dynamic_requested = dynamic_requested or (
                reference.no_story > self.dynamic_story_threshold
                and assessment.severity != "regular"
            )

        if dynamic_requested and not resolved_settings.get("dynamic_analysis_groupbox", False):
            context.etabs.unlock_model()
            context.etabs.analyze.change_run_status_of_load_cases(
                list(_reference_dynamic_loadcases(reference)),
                True,
            )
            started = perf_counter()
            analysis_result = context.etabs.analyze.run_analysis()
            if analysis_result not in (None, 0):
                retry_result = context.etabs.analyze.run_analysis()
                if retry_result not in (None, 0):
                    raise RuntimeError(f"ETABS dynamic drift analysis failed: {retry_result}")
            timings = context.cache.get("timings")
            if isinstance(timings, dict):
                timings["dynamic_analysis"] = perf_counter() - started

        drift_settings = dict(resolved_settings)
        drift_settings["dynamic_analysis_groupbox"] = dynamic_requested
        frame = _collect_drift_results_from_reference(
            context.etabs,
            drift_settings,
            reference,
            run_analysis=False,
            scale_response_spectrums=False,
        )
        validated = _valid_drift_data(frame, self.drift_columns)
        result_frame, result_numeric = validated or (frame, None)
        context.cache["drift_dataset"] = (
            result_frame,
            result_numeric,
            dynamic_requested,
        )
        context.cache["dynamic_analysis_required"] = dynamic_requested


def _reference_dynamic_loadcases(reference: DriftReference) -> tuple[str, ...]:
    loadcases = (
        reference.dynamic_x_loadcases
        + reference.dynamic_y_loadcases
        + reference.angular_loadcases
    )
    if not loadcases:
        raise ValueError("No dynamic drift load cases are defined in the ETABS model settings")
    return tuple(dict.fromkeys(loadcases))


def _drift_frame(result: Any) -> pd.DataFrame:
    if isinstance(result, pd.DataFrame):
        return result.copy()
    if result is None or result[0] is None or result[1] is None:
        return pd.DataFrame()
    return pd.DataFrame(result[0], columns=result[1])


def _valid_drift_data(
    frame: pd.DataFrame,
    columns: DriftColumns,
) -> tuple[pd.DataFrame, pd.DataFrame] | None:
    required = (columns.maximum, columns.average, columns.allowable)
    if frame.empty or not set(required).issubset(frame.columns):
        return None
    numeric = frame.loc[:, list(required)].apply(pd.to_numeric, errors="coerce")
    valid = numeric.notna().all(axis=1) & numeric[columns.allowable].gt(0)
    if not valid.any():
        return None
    return frame.loc[valid].reset_index(drop=True), numeric.loc[valid].reset_index(drop=True)


def _shared_drift_dataset(
    context: EvaluationContext,
    settings: Mapping[str, Any],
    provider: DriftResultProvider,
    *,
    torsion_assessment: TorsionAssessment,
    dynamic_story_threshold: int,
    force_dynamic_for_torsion: bool,
    drift_columns: DriftColumns,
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
    validated = _valid_drift_data(frame, drift_columns)
    dynamic_required = bool(settings.get("dynamic_analysis_groupbox", False))
    if validated is not None and force_dynamic_for_torsion and not dynamic_required:
        no_story, _, _ = _drift_parameters(settings)
        if no_story > dynamic_story_threshold and torsion_assessment.severity != "regular":
            dynamic_settings = dict(settings)
            dynamic_settings["dynamic_analysis_groupbox"] = True
            frame = _drift_frame(provider(context.etabs, dynamic_settings))
            validated = _valid_drift_data(frame, drift_columns)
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
    torsion_result_provider: TorsionResultProvider | None = None,
    evaluation_session: DriftEvaluationSession | None = None,
    analysis_mode: DriftAnalysisMode = "model",
    drift_columns: DriftColumns = DriftColumns(),
    torsion_ratio_column: str = "Ratio",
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
    if result_provider is not None and evaluation_session is not None:
        raise ValueError("Provide result_provider or evaluation_session, not both")
    if not torsion_ratio_column:
        raise ValueError("torsion_ratio_column cannot be empty")
    _validated_analysis_mode(analysis_mode)
    session = evaluation_session

    def drift_control(context: EvaluationContext) -> ControlResult:
        torsion_assessment = context.cache.get("torsion_assessment")
        if not isinstance(torsion_assessment, TorsionAssessment):
            torsion_assessment = _assess_static_torsion(
                context,
                settings,
                torsion_result_provider,
                torsion_limit=torsion_limit,
                severe_torsion_limit=1.4,
                torsional_penalty_factor=3.0,
                severe_penalty_factor=10.0,
                ratio_column=torsion_ratio_column,
            )
        if torsion_assessment is None:
            return ControlResult(
                value=2.0,
                limit=1.0,
                details={"status": "missing_torsion_results"},
            )
        resolved_settings = _resolve_analysis_mode(
            _model_settings(context.etabs, settings),
            analysis_mode,
        )
        if session is None:
            provider = result_provider or collect_drift_results
        else:
            active_session: DriftEvaluationSession = session

            def session_provider(etabs: Any, current_settings: Mapping[str, Any]) -> pd.DataFrame:
                return active_session.collect(context, current_settings)

            provider = session_provider
        frame, numeric, _ = _shared_drift_dataset(
            context,
            resolved_settings,
            provider,
            torsion_assessment=torsion_assessment,
            dynamic_story_threshold=dynamic_story_threshold,
            force_dynamic_for_torsion=force_dynamic_for_torsion and analysis_mode == "model",
            drift_columns=drift_columns,
        )
        if numeric is None:
            return ControlResult(
                value=2.0,
                limit=1.0,
                details={"status": "missing_drift_results"},
            )

        use_maximum = torsion_assessment.ratio > torsion_limit
        selected_column = drift_columns.maximum if use_maximum else drift_columns.average
        selected = numeric[selected_column]
        utilization = selected / numeric[drift_columns.allowable]
        critical_position = int(utilization.to_numpy(dtype=float).argmax())
        details = {
            "story": frame.iloc[critical_position]["Story"] if "Story" in frame else None,
            "output_case": (
                frame.iloc[critical_position]["OutputCase"] if "OutputCase" in frame else None
            ),
            "torsion_ratio": torsion_assessment.ratio,
            "torsion_severity": torsion_assessment.severity,
            "selected_drift": float(selected.to_numpy(dtype=float)[critical_position]),
            "selected_drift_type": selected_column,
            "allowable_drift": float(
                numeric[drift_columns.allowable].to_numpy(dtype=float)[critical_position]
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
    result_provider: TorsionResultProvider | None = None,
    ratio_column: str = "Ratio",
):
    """Create a tiered preference control from the maximum static torsion ratio."""
    if not math.isfinite(torsion_limit) or torsion_limit <= 1:
        raise ValueError("torsion_limit must be finite and greater than 1")
    if not math.isfinite(severe_torsion_limit) or severe_torsion_limit <= torsion_limit:
        raise ValueError("severe_torsion_limit must be greater than torsion_limit")
    if not math.isfinite(torsional_penalty_factor) or torsional_penalty_factor < 1:
        raise ValueError("torsional_penalty_factor must be finite and at least 1")
    if (
        not math.isfinite(severe_penalty_factor)
        or severe_penalty_factor < torsional_penalty_factor
    ):
        raise ValueError(
            "severe_penalty_factor must be finite and at least torsional_penalty_factor"
        )
    if not ratio_column:
        raise ValueError("ratio_column cannot be empty")

    def torsion_control(context: EvaluationContext) -> ControlResult:
        assessment = context.cache.get("torsion_assessment")
        if not isinstance(assessment, TorsionAssessment):
            assessment = _assess_static_torsion(
                context,
                settings,
                result_provider,
                torsion_limit=torsion_limit,
                severe_torsion_limit=severe_torsion_limit,
                torsional_penalty_factor=torsional_penalty_factor,
                severe_penalty_factor=severe_penalty_factor,
                ratio_column=ratio_column,
            )
        if assessment is None:
            return ControlResult(
                value=severe_torsion_limit + 1.0,
                limit=torsion_limit,
                preference_penalty=severe_penalty_factor,
                details={"status": "missing_torsion_results"},
            )
        return ControlResult(
            value=assessment.ratio,
            limit=torsion_limit,
            preference_penalty=assessment.preference_penalty,
            details={
                "story": assessment.story,
                "output_case": assessment.output_case,
                "direction": assessment.direction,
                "torsion_ratio": assessment.ratio,
                "severity": assessment.severity,
                "analysis_type": "static",
            },
        )

    return torsion_control


def _assess_static_torsion(
    context: EvaluationContext,
    settings: Mapping[str, Any] | None,
    result_provider: TorsionResultProvider | None,
    *,
    torsion_limit: float,
    severe_torsion_limit: float,
    torsional_penalty_factor: float,
    severe_penalty_factor: float,
    ratio_column: str = "Ratio",
) -> TorsionAssessment | None:
    resolved_settings = _model_settings(context.etabs, settings)
    static_settings = dict(resolved_settings)
    static_settings["dynamic_analysis_groupbox"] = False
    provider = result_provider or collect_static_torsion_results
    frame = _drift_frame(provider(context.etabs, static_settings))
    if frame.empty or ratio_column not in frame.columns:
        return None
    ratios = pd.to_numeric(frame[ratio_column], errors="coerce")
    if not ratios.notna().any():
        return None
    critical_index = ratios.idxmax()
    ratio = float(ratios.loc[critical_index])
    regular_span = torsion_limit - 1.0
    tier_span = severe_torsion_limit - torsion_limit
    if ratio <= torsion_limit:
        severity = "regular"
        preference_penalty = max(0.0, ratio - 1.0) / regular_span
    elif ratio <= severe_torsion_limit:
        severity = "torsional"
        preference_penalty = 1.0 + torsional_penalty_factor * (
            (ratio - torsion_limit) / tier_span
        )
    else:
        severity = "severe"
        preference_penalty = 1.0 + torsional_penalty_factor + severe_penalty_factor * (
            (ratio - severe_torsion_limit) / tier_span
        )
    direction = frame.loc[critical_index, "Dir"] if "Dir" in frame else None
    if direction is None and "Item" in frame:
        item = str(frame.loc[critical_index, "Item"])
        direction = item[-1:] or None
    assessment = TorsionAssessment(
        ratio=ratio,
        severity=severity,
        preference_penalty=float(preference_penalty),
        story=frame.loc[critical_index, "Story"] if "Story" in frame else None,
        output_case=(
            frame.loc[critical_index, "OutputCase"] if "OutputCase" in frame else None
        ),
        direction=direction,
    )
    context.cache["static_torsion_results"] = frame
    context.cache["torsion_assessment"] = assessment
    return assessment


def _joint_shear_system_ductility(etabs: Any, settings: Mapping[str, Any]) -> str:
    """Return the ductility level the joint check must use.

    ACI 318-19 joint-shear phi is 0.75 for Intermediate frames and 0.85 for
    Special frames; when either direction is Intermediate the stricter level
    governs (the same rule the ETABS structure type used).
    """
    ductilities = etabs.get_x_and_y_system_ductility(d=settings)
    return "intermediate" if "M" in ductilities else "high"


def make_joint_shear_control(
    limit: float = 1.0,
    settings: Mapping[str, Any] | None = None,
    *,
    source: str = "api",
    ratio_columns: Sequence[str] | None = None,
    ductility: str | None = None,
    stories: Sequence[str] | None = None,
    columns: Sequence[str] | None = None,
):
    """Create a control on the maximum beam-column joint-shear ratio.

    ``source="api"`` (default) computes the ratios in-process with
    :class:`~etabs_api.joint_shear.JointShearChecker` (ACI 318-19 §18.8 from
    the model data).  It is much cheaper than the ETABS path, which saves a
    copy of the model, runs a design and reads the BCC table back.

    ``source="etabs"`` keeps the ETABS built-in behaviour: maximum ratio across
    the ``Concrete Joint Design Summary`` columns, which also holds the
    beam-column capacity columns — a separate strong-column/weak-beam control
    is created by passing its own ``ratio_columns`` and ``limit``.

    ductility : str, optional
        ``"intermediate"`` or ``"high"``; read from the model settings when
        ``None``.  Only the ``"api"`` source uses it.
    stories, columns : sequence of str, optional
        Restrict the ``"api"`` check to these stories / column unique names.
    """
    if not math.isfinite(limit) or limit <= 0:
        raise ValueError("Joint-shear limit must be positive")
    source = str(source).lower()
    if source not in ("api", "etabs"):
        raise ValueError("source must be 'api' or 'etabs'")
    if ductility is not None:
        ductility = str(ductility).lower()
        if ductility not in ("intermediate", "high"):
            raise ValueError("ductility must be 'intermediate' or 'high'")
    story_filter = tuple(stories) if stories else None
    column_filter = tuple(columns) if columns else None

    default_columns = ("Ratio",) if source == "api" else ("JSMajRatio", "JSMinRatio")
    ratio_names = tuple(
        dict.fromkeys(
            str(column)
            for column in (default_columns if ratio_columns is None else ratio_columns)
        )
    )
    if not ratio_names:
        raise ValueError("ratio_columns must contain at least one column name")

    def _run_checker(context: EvaluationContext) -> pd.DataFrame | None:
        checker = getattr(context.etabs, "joint_shear", None)
        if checker is None:
            return None
        resolved_settings = _model_settings(context.etabs, settings)
        level = ductility or _joint_shear_system_ductility(
            context.etabs, resolved_settings
        )
        key = ("joint_shear_results", level, story_filter, column_filter)
        frame = context.cache.get(key)
        if isinstance(frame, pd.DataFrame):
            return frame
        checker.ductility = level
        frame = checker.run(stories=story_filter, columns=column_filter)
        context.cache[key] = frame
        return frame

    def _run_etabs_table(context: EvaluationContext) -> pd.DataFrame | None:
        resolved_settings = _model_settings(context.etabs, settings)
        structure_type = (
            "Sway Intermediate"
            if _joint_shear_system_ductility(context.etabs, resolved_settings)
            == "intermediate"
            else "Sway Special"
        )
        frame = context.cache.get("joint_shear_results")
        if (
            not isinstance(frame, pd.DataFrame)
            or context.cache.get("joint_shear_structure_type") != structure_type
        ):
            frame = context.etabs.create_joint_shear_bcc_file(
                structure_type=structure_type,
                open_main_file=True,
                create_file=True,
            )
            if isinstance(frame, pd.DataFrame):
                context.cache["joint_shear_results"] = frame
                context.cache["joint_shear_structure_type"] = structure_type
        return frame

    def joint_shear_control(context: EvaluationContext) -> ControlResult:
        frame = _run_checker(context) if source == "api" else None
        if not isinstance(frame, pd.DataFrame) and source == "etabs":
            frame = _run_etabs_table(context)
        if frame is None or frame.empty or not set(ratio_names).issubset(frame.columns):
            return ControlResult(
                value=float(limit) + 1.0,
                limit=float(limit),
                details={"status": "missing_joint_shear_results", "source": source},
            )
        ratios = frame.loc[:, list(ratio_names)].apply(pd.to_numeric, errors="coerce")
        if not ratios.notna().any().any():
            return ControlResult(
                value=float(limit) + 1.0,
                limit=float(limit),
                details={"status": "invalid_joint_shear_results", "source": source},
            )
        values = ratios.to_numpy(dtype=float)
        row_position, column_position = divmod(int(np.nanargmax(values)), values.shape[1])
        ratio_type = ratio_names[column_position]
        critical_index = ratios.index[row_position]
        # The ETABS table labels joints with "Label", the API check with "Column"
        label_column = next(
            (name for name in ("Label", "Column") if name in frame), None
        )
        details = {
            "source": source,
            "story": frame.loc[critical_index, "Story"] if "Story" in frame else None,
            "joint": frame.loc[critical_index, "UniqueName"] if "UniqueName" in frame else None,
            "label": (
                frame.loc[critical_index, label_column] if label_column else None
            ),
            "ratio_type": ratio_type,
        }
        if "Direction" in frame:
            details["direction"] = frame.loc[critical_index, "Direction"]
        return ControlResult(
            value=float(values[row_position, column_position]),
            limit=float(limit),
            details=details,
        )

    return joint_shear_control