from __future__ import annotations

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
        self.etabs = etabs
        self.apply_design = apply_design
        self.collect_evaluation = collect_evaluation
        self.quantity_collector = quantity_collector
        self.controls = tuple(controls)
        self.cancel_requested = cancel_requested
        self.progress_callback = progress_callback
        self.model_units = model_units
        self.prepare_analysis = prepare_analysis
        self.after_analysis = after_analysis

    def __call__(self, design: Mapping[str, Any]) -> ConcreteEvaluation:
        if self.cancel_requested is not None and self.cancel_requested():
            raise OptimizationCancelled("Optimization cancelled before ETABS evaluation")
        if self.model_units is not None:
            self.etabs.set_current_unit(*self.model_units)
        context = EvaluationContext(etabs=self.etabs, design=design)
        sap_model = self.etabs.SapModel
        sap_model.SetModelIsLocked(False)
        self.apply_design(self.etabs, design)
        if self.prepare_analysis is not None:
            self.prepare_analysis(context)

        delete_result = self.etabs.analyze.delete_results()
        if delete_result not in (None, 0):
            raise RuntimeError(f"ETABS failed to delete previous analysis results: {delete_result}")
        analysis_result = self.etabs.analyze.run_analysis()
        if analysis_result not in (None, 0):
            retry_result = self.etabs.analyze.run_analysis()
            if retry_result not in (None, 0):
                raise RuntimeError(f"ETABS analysis failed: {retry_result}")
        if self.after_analysis is not None:
            self.after_analysis(context)
        design_result = sap_model.DesignConcrete.StartDesign()
        if design_result not in (None, 0):
            raise RuntimeError(f"ETABS concrete design failed: {design_result}")

        if self.collect_evaluation is not None:
            evaluation = self.collect_evaluation(self.etabs, design)
            if not isinstance(evaluation, ConcreteEvaluation):
                raise TypeError("collect_evaluation must return ConcreteEvaluation")
            if self.progress_callback is not None:
                self.progress_callback(design, evaluation)
            return evaluation

        quantities = self.quantity_collector(context)
        if not isinstance(quantities, QuantityResult):
            raise TypeError("quantity_collector must return QuantityResult")
        evaluated_controls = {}
        for control in self.controls:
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
        evaluation = ConcreteEvaluation(
            rebar_quantity=quantities.rebar_quantity,
            concrete_quantity=quantities.concrete_quantity,
            material_cost=quantities.material_cost,
            design_failures=quantities.design_failures,
            control_ratios={
                name: control.result.ratio for name, control in evaluated_controls.items()
            },
            controls=evaluated_controls,
            details=quantities.details,
        )
        if self.progress_callback is not None:
            self.progress_callback(design, evaluation)
        return evaluation