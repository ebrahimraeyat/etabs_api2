from __future__ import annotations

from typing import Any, Callable, Mapping

from .objective import ConcreteEvaluation


ApplyDesign = Callable[[Any, Mapping[str, Any]], None]
CollectEvaluation = Callable[[Any, Mapping[str, Any]], ConcreteEvaluation]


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
        collect_evaluation: CollectEvaluation,
    ) -> None:
        self.etabs = etabs
        self.apply_design = apply_design
        self.collect_evaluation = collect_evaluation

    def __call__(self, design: Mapping[str, Any]) -> ConcreteEvaluation:
        sap_model = self.etabs.SapModel
        sap_model.SetModelIsLocked(False)
        self.apply_design(self.etabs, design)

        delete_result = self.etabs.analyze.delete_results()
        if delete_result not in (None, 0):
            raise RuntimeError(f"ETABS failed to delete previous analysis results: {delete_result}")
        analysis_result = self.etabs.analyze.run_analysis()
        if analysis_result not in (None, 0):
            raise RuntimeError(f"ETABS analysis failed: {analysis_result}")
        design_result = sap_model.DesignConcrete.StartDesign()
        if design_result not in (None, 0):
            raise RuntimeError(f"ETABS concrete design failed: {design_result}")

        evaluation = self.collect_evaluation(self.etabs, design)
        if not isinstance(evaluation, ConcreteEvaluation):
            raise TypeError("collect_evaluation must return ConcreteEvaluation")
        return evaluation