from types import SimpleNamespace

import pytest

from etabs_api.optimization import (
    ConcreteEvaluation,
    ControlResult,
    ControlSpec,
    ETABSConcreteEvaluator,
    OptimizationCancelled,
    QuantityResult,
)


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


class FakeEtabs:
    def __init__(self, calls):
        self.SapModel = FakeSapModel(calls)
        self.analyze = FakeAnalyze(calls)
        self.calls = calls

    def set_current_unit(self, force, length):
        self.calls.append(("units", force, length))


@pytest.mark.unit
def test_etabs_evaluator_forces_fresh_results_before_collection():
    calls = []
    etabs = FakeEtabs(calls)

    def apply_design(model, design):
        calls.append(("apply", design["B1.section"]))

    def collect(model, design):
        calls.append("collect")
        return ConcreteEvaluation(rebar_quantity=125, control_ratios={"drift": 0.9})

    evaluator = ETABSConcreteEvaluator(etabs, apply_design, collect)
    result = evaluator({"B1.section": (550, 350)})

    assert result.rebar_quantity == 125
    assert calls == [
        ("units", "N", "mm"),
        ("locked", False),
        ("apply", (550, 350)),
        "delete_results",
        "run_analysis",
        "start_design",
        "collect",
    ]


@pytest.mark.unit
def test_etabs_evaluator_scores_current_model_without_applying_design():
    calls = []
    etabs = FakeEtabs(calls)

    def collect_quantities(context):
        assert context.cache["is_baseline"] is True
        calls.append("quantities")
        return QuantityResult(rebar_quantity=125)

    evaluator = ETABSConcreteEvaluator(
        etabs,
        lambda model, design: calls.append("apply"),
        quantity_collector=collect_quantities,
    )

    result = evaluator.evaluate_current_model({"B1.section": (550, 350)})

    assert result.details["timings"]["apply_design"] == 0.0
    assert calls == [
        ("units", "N", "mm"),
        ("locked", False),
        "delete_results",
        "run_analysis",
        "start_design",
        "quantities",
    ]


@pytest.mark.unit
def test_etabs_evaluator_runs_structured_controls_with_shared_context():
    calls = []
    etabs = FakeEtabs(calls)

    def apply_design(model, design):
        calls.append(("apply", design["B1.section"]))

    def collect_quantities(context):
        calls.append("quantities")
        context.cache["summary"] = {"drift": 0.012, "pmm": 0.85}
        return QuantityResult(rebar_quantity=125, concrete_quantity=30)

    def drift_control(context):
        calls.append("drift")
        return ControlResult(value=context.cache["summary"]["drift"], limit=0.01)

    def pmm_control(context):
        calls.append("pmm")
        return ControlResult(value=context.cache["summary"]["pmm"], limit=1.0)

    evaluator = ETABSConcreteEvaluator(
        etabs,
        apply_design,
        quantity_collector=collect_quantities,
        controls=(
            ControlSpec("custom_drift", drift_control, penalty_weight=2),
            ControlSpec("custom_pmm", pmm_control, policy="hard"),
        ),
    )
    result = evaluator({"B1.section": (550, 350)})

    assert result.control_ratios == {"custom_drift": 1.2, "custom_pmm": 0.85}
    assert result.controls["custom_drift"].weighted_violation == pytest.approx(0.4)
    assert result.controls["custom_pmm"].policy == "hard"
    assert calls == [
        ("units", "N", "mm"),
        ("locked", False),
        ("apply", (550, 350)),
        "delete_results",
        "run_analysis",
        "start_design",
        "quantities",
        "drift",
        "pmm",
    ]


@pytest.mark.unit
def test_etabs_evaluator_skips_disabled_controls():
    calls = []
    etabs = FakeEtabs(calls)

    def enabled_control(context):
        calls.append("enabled")
        return ControlResult(value=0.5, limit=1.0)

    def disabled_control(context):
        calls.append("disabled")
        return ControlResult(value=2.0, limit=1.0)

    evaluator = ETABSConcreteEvaluator(
        etabs,
        lambda model, design: None,
        quantity_collector=lambda context: QuantityResult(rebar_quantity=10),
        controls=(
            ControlSpec("kept", enabled_control, policy="hard"),
            ControlSpec("skipped", disabled_control, policy="hard", enabled=False),
        ),
    )
    result = evaluator({"B1.section": (500, 300)})

    assert "disabled" not in calls
    assert set(result.controls) == {"kept"}
    assert set(result.control_ratios) == {"kept"}


@pytest.mark.unit
def test_etabs_evaluator_stops_after_failed_hard_control_when_requested():
    calls = []
    etabs = FakeEtabs(calls)

    def first_control(context):
        calls.append("first")
        return ControlResult(value=2.0, limit=1.0)

    def second_control(context):
        calls.append("second")
        return ControlResult(value=0.5, limit=1.0)

    evaluator = ETABSConcreteEvaluator(
        etabs,
        lambda model, design: None,
        quantity_collector=lambda context: QuantityResult(rebar_quantity=10),
        controls=(
            ControlSpec("first", first_control, policy="hard"),
            ControlSpec("second", second_control, policy="hard"),
        ),
        fail_fast_hard_controls=True,
    )

    result = evaluator({"B1.section": (500, 300)})

    assert calls[-1] == "first"
    assert set(result.controls) == {"first"}
    assert result.details["control_status"] == {
        "first": "failed",
        "second": "skipped_after_hard_failure",
    }


@pytest.mark.unit
def test_etabs_evaluator_keeps_full_control_evaluation_by_default():
    calls = []
    etabs = FakeEtabs(calls)

    def first_control(context):
        calls.append("first")
        return ControlResult(value=2.0, limit=1.0)

    def second_control(context):
        calls.append("second")
        return ControlResult(value=0.5, limit=1.0)

    evaluator = ETABSConcreteEvaluator(
        etabs,
        lambda model, design: None,
        quantity_collector=lambda context: QuantityResult(rebar_quantity=10),
        controls=(
            ControlSpec("first", first_control, policy="hard"),
            ControlSpec("second", second_control, policy="hard"),
        ),
    )

    result = evaluator({"B1.section": (500, 300)})

    assert calls[-2:] == ["first", "second"]
    assert result.details["control_status"] == {
        "first": "failed",
        "second": "passed",
    }


@pytest.mark.unit
def test_etabs_evaluator_runs_analysis_hooks_with_shared_context():
    calls = []
    etabs = FakeEtabs(calls)

    def prepare_analysis(context):
        context.cache["prepared"] = True
        calls.append("prepare_analysis")

    def after_analysis(context):
        assert context.cache["prepared"] is True
        context.cache["current_results"] = True
        calls.append("after_analysis")

    def collect_quantities(context):
        assert context.cache["current_results"] is True
        calls.append("quantities")
        return QuantityResult(rebar_quantity=10)

    evaluator = ETABSConcreteEvaluator(
        etabs,
        lambda model, design: calls.append("apply"),
        quantity_collector=collect_quantities,
        prepare_analysis=prepare_analysis,
        after_analysis=after_analysis,
    )

    result = evaluator({"B1.section": (500, 300)})

    assert calls == [
        ("units", "N", "mm"),
        ("locked", False),
        "apply",
        "prepare_analysis",
        "delete_results",
        "run_analysis",
        "after_analysis",
        "start_design",
        "quantities",
    ]
    assert set(result.details["timings"]) == {
        "apply_design",
        "prepare_analysis",
        "static_analysis",
        "after_analysis",
        "dynamic_analysis",
        "concrete_design",
        "quantities",
        "controls",
    }
    assert all(duration >= 0 for duration in result.details["timings"].values())


@pytest.mark.unit
def test_etabs_evaluator_rejects_duplicate_control_names():
    etabs = FakeEtabs([])
    control = ControlSpec("duplicate", lambda context: ControlResult(1, 1))

    with pytest.raises(ValueError, match="unique"):
        ETABSConcreteEvaluator(
            etabs,
            lambda model, design: None,
            quantity_collector=lambda context: QuantityResult(0),
            controls=(control, control),
        )


@pytest.mark.unit
def test_etabs_evaluator_attributes_control_callback_errors():
    etabs = FakeEtabs([])

    def failing_control(context):
        raise LookupError("missing table")

    evaluator = ETABSConcreteEvaluator(
        etabs,
        lambda model, design: None,
        quantity_collector=lambda context: QuantityResult(0),
        controls=(ControlSpec("project_drift", failing_control),),
    )

    with pytest.raises(RuntimeError, match="project_drift") as error:
        evaluator({"B1.section": (550, 350)})

    assert isinstance(error.value.__cause__, LookupError)


@pytest.mark.unit
def test_etabs_evaluator_supports_progress_and_cancellation_hooks():
    calls = []
    progress = []
    etabs = FakeEtabs(calls)
    cancelled = False
    evaluator = ETABSConcreteEvaluator(
        etabs,
        lambda model, design: calls.append("apply"),
        quantity_collector=lambda context: QuantityResult(25),
        cancel_requested=lambda: cancelled,
        progress_callback=lambda design, evaluation: progress.append(
            (design, evaluation.rebar_quantity)
        ),
    )

    design = {"B1.section": (500, 300)}
    evaluator(design)
    cancelled = True

    with pytest.raises(OptimizationCancelled):
        evaluator(design)

    assert progress == [(design, 25)]
    assert calls.count("run_analysis") == 1