from types import SimpleNamespace

import pytest

from etabs_api import run_optimization
from etabs_api.optimization import ConcreteEvaluation, ETABSConcreteEvaluator
from shayesteh import etabs, open_etabs_file


@pytest.mark.integration
@open_etabs_file("shayesteh.EDB")
def test_runner_attaches_to_shayesteh_etabs_session():
    attached = run_optimization._build_etabs_object(
        model_path=None,
        software="ETABS",
        attach=True,
    )

    class Objective:
        def __init__(self, etabs):
            self.etabs = etabs

    objective = run_optimization._instantiate_objective(
        SimpleNamespace(ETABSObjectiveFunction=Objective),
        attached,
    )

    assert attached.success is True
    assert attached.SapModel.GetModelFilename() == etabs.SapModel.GetModelFilename()
    assert objective.etabs is attached
    assert attached.get_etabs_main_version() == etabs.get_etabs_main_version()


@pytest.mark.integration
@open_etabs_file("shayesteh.EDB")
def test_internal_evaluator_runs_fresh_analysis_and_design():
    def apply_design(model, design):
        assert design == {"baseline": True}

    def collect_evaluation(model, design):
        assert model.SapModel.DesignConcrete.GetResultsAvailable() is True
        return ConcreteEvaluation(rebar_quantity=0, details={"model": model.get_filename_with_suffix()})

    evaluator = ETABSConcreteEvaluator(etabs, apply_design, collect_evaluation)
    evaluation = evaluator({"baseline": True})

    assert evaluation.details["model"].startswith("test")