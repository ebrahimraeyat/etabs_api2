from types import SimpleNamespace

import pytest

from etabs_api import run_optimization
from etabs_api.optimization import (
    ControlResult,
    ControlSpec,
    DriftAnalysisLifecycle,
    DriftEvaluationSession,
    ETABSConcreteEvaluator,
    QuantityResult,
    make_drift_control,
    make_torsion_control,
)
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

    def collect_quantities(context):
        assert context.etabs.SapModel.DesignConcrete.GetResultsAvailable() is True
        context.cache["results_available"] = True
        return QuantityResult(
            rebar_quantity=0,
            details={"model": context.etabs.get_filename_with_suffix()},
        )

    def first_control(context):
        assert context.cache["results_available"] is True
        context.cache["first_control_ran"] = True
        return ControlResult(value=0.8, limit=1.0)

    def second_control(context):
        assert context.cache["first_control_ran"] is True
        return ControlResult(value=1.1, limit=1.0)

    evaluator = ETABSConcreteEvaluator(
        etabs,
        apply_design,
        quantity_collector=collect_quantities,
        controls=(
            ControlSpec("first_project_control", first_control),
            ControlSpec("second_project_control", second_control, policy="hard"),
        ),
    )
    evaluation = evaluator({"baseline": True})

    assert evaluation.details["model"].startswith("test")
    assert evaluation.control_ratios == {
        "first_project_control": 0.8,
        "second_project_control": 1.1,
    }


@pytest.mark.integration
@open_etabs_file("shayesteh.EDB")
def test_bulk_concrete_design_summaries_match_individual_results():
    beams, columns = etabs.frame_obj.get_beams_columns(type_=2)
    assert beams and columns
    assert etabs.analyze.run_analysis() in (None, 0)
    assert etabs.SapModel.DesignConcrete.StartDesign() in (None, 0)
    beam_name = str(beams[0])
    column_name = str(columns[0])

    bulk_beams = etabs.design.get_summary_results_beams([beam_name])
    bulk_columns = etabs.design.get_summary_results_columns([column_name])
    individual_beam = etabs.design.get_summary_results_beam(beam_name)
    individual_column = etabs.design.get_summary_results_column(column_name)

    assert bulk_beams is not None and beam_name in bulk_beams
    assert bulk_columns is not None and column_name in bulk_columns
    assert float(bulk_beams[beam_name]["TopArea"].astype(float).max()) == pytest.approx(
        float(individual_beam["TopArea"].astype(float).max()),
        rel=1e-3,
        abs=1e-6,
    )
    assert float(bulk_columns[column_name]["PMMRatio"].astype(float).max()) == pytest.approx(
        float(individual_column["PMMRatio"].astype(float).max()),
        rel=1e-3,
        abs=1e-3,
    )


@pytest.mark.integration
@open_etabs_file("shayesteh.EDB")
def test_two_candidates_run_fresh_analysis_and_reuse_one_t_reference():
    settings = dict(etabs.get_settings_from_model())
    settings["dynamic_analysis_groupbox"] = False
    beams, _ = etabs.frame_obj.get_beams_columns(type_=2)
    frame_name = str(beams[0])
    section_names = tuple(dict.fromkeys(
        etabs.SapModel.FrameObj.GetSection(str(name))[0] for name in beams
    ))
    if len(section_names) < 2:
        pytest.skip("The integration model needs two concrete beam sections")

    period_calls = 0
    analysis_calls = 0
    original_get_drift_periods = etabs.get_drift_periods
    original_run_analysis = etabs.analyze.run_analysis

    def counted_get_drift_periods(*args, **kwargs):
        nonlocal period_calls
        period_calls += 1
        return original_get_drift_periods(*args, **kwargs)

    def counted_run_analysis(*args, **kwargs):
        nonlocal analysis_calls
        analysis_calls += 1
        return original_run_analysis(*args, **kwargs)

    etabs.get_drift_periods = counted_get_drift_periods
    session = DriftEvaluationSession(period_mode="reuse_initial")
    try:
        session.prepare(etabs, settings)
        etabs.analyze.run_analysis = counted_run_analysis
        lifecycle = DriftAnalysisLifecycle(
            session=session,
            settings=settings,
            dynamic_story_threshold=10_000,
        )

        def apply_design(model, design):
            ret = model.SapModel.FrameObj.SetSection(
                design["frame_name"],
                design["section_name"],
            )
            assert ret in (None, 0)

        evaluator = ETABSConcreteEvaluator(
            etabs,
            apply_design,
            quantity_collector=lambda context: QuantityResult(rebar_quantity=0),
            controls=(
                ControlSpec("torsion", make_torsion_control(settings)),
                ControlSpec("drift", make_drift_control(settings), policy="hard"),
            ),
            prepare_analysis=lifecycle.prepare_analysis,
            after_analysis=lifecycle.after_analysis,
        )
        evaluator({"frame_name": frame_name, "section_name": section_names[0]})
        evaluator({"frame_name": frame_name, "section_name": section_names[1]})
    finally:
        etabs.get_drift_periods = original_get_drift_periods
        etabs.analyze.run_analysis = original_run_analysis

    assert period_calls == 1
    assert analysis_calls == 2