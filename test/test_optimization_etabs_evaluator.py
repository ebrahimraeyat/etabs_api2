from types import SimpleNamespace

import pytest

from etabs_api.optimization import ConcreteEvaluation, ETABSConcreteEvaluator


class FakeAnalyze:
    def __init__(self, calls):
        self.calls = calls

    def delete_results(self):
        self.calls.append("delete_results")
        return 0

    def run_analysis(self):
        self.calls.append("run_analysis")
        return 0


class FakeSapModel:
    def __init__(self, calls):
        self.calls = calls
        self.DesignConcrete = SimpleNamespace(StartDesign=self.start_design)

    def SetModelIsLocked(self, locked):
        self.calls.append(("locked", locked))
        return 0

    def start_design(self):
        self.calls.append("start_design")
        return 0


@pytest.mark.unit
def test_etabs_evaluator_forces_fresh_results_before_collection():
    calls = []
    etabs = SimpleNamespace(SapModel=FakeSapModel(calls), analyze=FakeAnalyze(calls))

    def apply_design(model, design):
        calls.append(("apply", design["B1.section"]))

    def collect(model, design):
        calls.append("collect")
        return ConcreteEvaluation(rebar_quantity=125, control_ratios={"drift": 0.9})

    evaluator = ETABSConcreteEvaluator(etabs, apply_design, collect)
    result = evaluator({"B1.section": (550, 350)})

    assert result.rebar_quantity == 125
    assert calls == [
        ("locked", False),
        ("apply", (550, 350)),
        "delete_results",
        "run_analysis",
        "start_design",
        "collect",
    ]