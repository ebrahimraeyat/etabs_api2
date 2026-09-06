from __future__ import annotations

from dataclasses import replace
from time import perf_counter
from typing import Any, Callable, Mapping, Optional, Sequence

from .contracts import (
    ControlResult,
    ControlSpec,
    EvaluatedControl,
    EvaluationContext,
    OptimizationCancelled,
    QuantityCollector,
    QuantityResult,
)
from .objective import ConcreteEvaluation


ApplyDesign = Callable[[Any, Mapping[str, Any]], None]
CollectEvaluation = Callable[[Any, Mapping[str, Any]], ConcreteEvaluation]
CancellationPredicate = Callable[[], bool]
ProgressCallback = Callable[[Mapping[str, Any], ConcreteEvaluation], None]
AnalysisHook = Callable[[EvaluationContext], None]


class ETABSConcreteEvaluator:
    """Evaluate decoded concrete designs with fresh ETABS results.

    Applying sections and collecting project-specific quantities are injected
    because section naming, grouping, and code controls vary by model. This
    adapter owns the invariant ETABS lifecycle between those two operations.
    """

    def __init__(
        self,
        etabs: Any,
        apply_design: ApplyDesign,
        collect_evaluation: Optional[CollectEvaluation] = None,
        *,
        quantity_collector: Optional[QuantityCollector] = None,
        controls: Sequence[ControlSpec] = (),
        fail_fast_hard_controls: bool = False,
        cancel_requested: Optional[CancellationPredicate] = None,
        progress_callback: Optional[ProgressCallback] = None,
        model_units: Optional[tuple[str, str]] = ("N", "mm"),
        prepare_analysis: Optional[AnalysisHook] = None,
        after_analysis: Optional[AnalysisHook] = None,
    ) -> None:
        if (collect_evaluation is None) == (quantity_collector is None):
            raise ValueError(
                "Provide either collect_evaluation or quantity_collector, but not both"
            )
        control_names = [control.name for control in controls]
        if len(control_names) != len(set(control_names)):
            raise ValueError("Control names must be unique")
        if not isinstance(fail_fast_hard_controls, bool):
            raise TypeError("fail_fast_hard_controls must be a boolean")
        self.etabs = etabs
        self.apply_design = apply_design
        self.collect_evaluation = collect_evaluation
        self.quantity_collector = quantity_collector
        self.controls = tuple(controls)
        self.fail_fast_hard_controls = fail_fast_hard_controls
        self.cancel_requested = cancel_requested
        self.progress_callback = progress_callback
        self.model_units = model_units
        self.prepare_analysis = prepare_analysis
        self.after_analysis = after_analysis

    def __call__(self, design: Mapping[str, Any]) -> ConcreteEvaluation:
        return self._evaluate(design, apply_sections=True)

    def evaluate_current_model(self, design: Mapping[str, Any]) -> ConcreteEvaluation:
        """Score the model exactly as it is now, without assigning candidate sections."""
        return self._evaluate(design, apply_sections=False)

    def _evaluate(
        self,
        design: Mapping[str, Any],
        *,
        apply_sections: bool,
    ) -> ConcreteEvaluation:
        if self.cancel_requested is not None and self.cancel_requested():
            raise OptimizationCancelled("Optimization cancelled before ETABS evaluation")
        if self.model_units is not None:
            self.etabs.set_current_unit(*self.model_units)
        context = EvaluationContext(etabs=self.etabs, design=design)
        timings = {
            "apply_design": 0.0,
            "prepare_analysis": 0.0,
            "static_analysis": 0.0,
            "after_analysis": 0.0,
            "dynamic_analysis": 0.0,
            "concrete_design": 0.0,
            "quantities": 0.0,
            "controls": 0.0,
        }
        context.cache["timings"] = timings
        context.cache["is_baseline"] = not apply_sections
        sap_model = self.etabs.SapModel
        sap_model.SetModelIsLocked(False)
        if apply_sections:
            started = perf_counter()
            self.apply_design(self.etabs, design)
            timings["apply_design"] = perf_counter() - started
        if self.prepare_analysis is not None:
            started = perf_counter()
            self.prepare_analysis(context)
            timings["prepare_analysis"] = perf_counter() - started

        started = perf_counter()
        delete_result = self.etabs.analyze.delete_results()
        if delete_result not in (None, 0):
            raise RuntimeError(f"ETABS failed to delete previous analysis results: {delete_result}")
        analysis_result = self.etabs.analyze.run_analysis()
        if analysis_result not in (None, 0):
            retry_result = self.etabs.analyze.run_analysis()
            if retry_result not in (None, 0):
                raise RuntimeError(f"ETABS analysis failed: {retry_result}")
        timings["static_analysis"] = perf_counter() - started
        if self.after_analysis is not None:
            started = perf_counter()
            self.after_analysis(context)
            timings["after_analysis"] = perf_counter() - started
        started = perf_counter()
        design_result = sap_model.DesignConcrete.StartDesign()
        if design_result not in (None, 0):
            raise RuntimeError(f"ETABS concrete design failed: {design_result}")
        timings["concrete_design"] = perf_counter() - started

        if self.collect_evaluation is not None:
            started = perf_counter()
            evaluation = self.collect_evaluation(self.etabs, design)
            timings["quantities"] = perf_counter() - started
            if not isinstance(evaluation, ConcreteEvaluation):
                raise TypeError("collect_evaluation must return ConcreteEvaluation")
            details = dict(evaluation.details)
            details["timings"] = dict(timings)
            evaluation = replace(evaluation, details=details)
            if self.progress_callback is not None:
                self.progress_callback(design, evaluation)
            return evaluation

        quantity_collector = self.quantity_collector
        if quantity_collector is None:
            raise RuntimeError("quantity_collector is required for control evaluation")
        started = perf_counter()
        quantities = quantity_collector(context)
        timings["quantities"] = perf_counter() - started
        if not isinstance(quantities, QuantityResult):
            raise TypeError("quantity_collector must return QuantityResult")
        evaluated_controls = {}
        control_status = {}
        started = perf_counter()
        for control_index, control in enumerate(self.controls):
            if not control.enabled:
                control_status[control.name] = "disabled"
                continue
            try:
                result = control.callback(context)
            except Exception as error:
                raise RuntimeError(f"Control {control.name!r} failed") from error
            if not isinstance(result, ControlResult):
                raise TypeError(f"Control {control.name!r} must return ControlResult")
            evaluated_controls[control.name] = EvaluatedControl(
                result=result,
                policy=control.policy,
                penalty_weight=control.penalty_weight,
            )
            control_status[control.name] = "passed" if result.passed else "failed"
            if (
                self.fail_fast_hard_controls
                and control.policy == "hard"
                and not result.passed
            ):
                for remaining in self.controls[control_index + 1:]:
                    if remaining.enabled:
                        control_status[remaining.name] = "skipped_after_hard_failure"
                break
        timings["controls"] = perf_counter() - started
        details = dict(quantities.details)
        details["timings"] = dict(timings)
        details["control_status"] = control_status
        evaluation = ConcreteEvaluation(
            rebar_quantity=quantities.rebar_quantity,
            concrete_quantity=quantities.concrete_quantity,
            material_cost=quantities.material_cost,
            design_failures=quantities.design_failures,
            control_ratios={
                name: control.result.ratio for name, control in evaluated_controls.items()
            },
            controls=evaluated_controls,
            details=details,
        )
        if self.progress_callback is not None:
            self.progress_callback(design, evaluation)
        return evaluation