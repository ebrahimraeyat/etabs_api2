from types import SimpleNamespace
from typing import Any

import pandas as pd
import pytest

from etabs_api.optimization import (
    DriftAnalysisLifecycle,
    DriftColumns,
    DriftEvaluationSession,
    EvaluationContext,
    collect_drift_results,
    collect_static_torsion_results,
    make_drift_control,
    make_joint_shear_control,
    make_torsion_control,
)


def _context(etabs):
    return EvaluationContext(etabs=etabs, design={})


@pytest.mark.unit
def test_drift_control_uses_maximum_for_all_rows_when_global_static_torsion_is_above_limit():
    frame = pd.DataFrame({
        "Story": ["S1", "S2"],
        "OutputCase": ["EX", "EY"],
        "Max Drift": [0.020, 0.018],
        "Avg Drift": [0.009, 0.010],
        "Ratio": [1.2, 1.21],
        "Allowable Drift": [0.010, 0.012],
    })
    etabs = SimpleNamespace(get_settings_from_model=lambda: {"no_of_story_x": 5})

    result = make_drift_control(
        result_provider=lambda model, settings: frame,
        torsion_result_provider=lambda model, settings: frame,
    )(_context(etabs))

    assert result.value == pytest.approx(2.0)
    assert result.details["story"] == "S1"
    assert result.details["selected_drift_type"] == "Max Drift"
    assert result.details["torsion_ratio"] == pytest.approx(1.21)


@pytest.mark.unit
def test_drift_control_uses_average_at_exact_torsion_limit():
    torsion_frame = pd.DataFrame({"Ratio": [1.2]})
    drift_frame = pd.DataFrame({
        "Max Drift": [0.02],
        "Avg Drift": [0.008],
        "Ratio": [1.5],
        "Allowable Drift": [0.01],
    })
    etabs = SimpleNamespace(get_settings_from_model=lambda: {})

    result = make_drift_control(
        result_provider=lambda model, settings: drift_frame,
        torsion_result_provider=lambda model, settings: torsion_frame,
    )(_context(etabs))

    assert result.value == pytest.approx(0.8)
    assert result.details["torsion_ratio"] == pytest.approx(1.2)
    assert result.details["selected_drift_type"] == "Avg Drift"


@pytest.mark.unit
def test_dynamic_drift_results_cannot_reclassify_static_torsion():
    calls = []
    torsion_frame = pd.DataFrame({"Ratio": [1.3]})

    def drift_provider(model, settings):
        calls.append(dict(settings))
        return pd.DataFrame({
            "Max Drift": [0.02],
            "Avg Drift": [0.008],
            "Ratio": [1.1 if settings.get("dynamic_analysis_groupbox") else 1.3],
            "Allowable Drift": [0.01],
        })

    etabs = SimpleNamespace(get_settings_from_model=lambda: {"no_of_story_x": 5})
    result = make_drift_control(
        result_provider=drift_provider,
        torsion_result_provider=lambda model, settings: torsion_frame,
    )(_context(etabs))

    assert len(calls) == 2
    assert result.value == pytest.approx(2.0)
    assert result.details["torsion_ratio"] == pytest.approx(1.3)
    assert result.details["selected_drift_type"] == "Max Drift"


@pytest.mark.unit
def test_drift_and_torsion_controls_read_configured_table_columns():
    torsion_frame = pd.DataFrame({"Story": ["S1"], "TorsionRatio": [1.3]})
    drift_frame = pd.DataFrame({
        "Story": ["S1"],
        "MeanDrift": [0.008],
        "PeakDrift": [0.02],
        "DriftLimit": [0.01],
    })
    etabs = SimpleNamespace(get_settings_from_model=lambda: {})
    columns = DriftColumns(average="MeanDrift", maximum="PeakDrift", allowable="DriftLimit")
    context = _context(etabs)

    torsion = make_torsion_control(
        result_provider=lambda model, settings: torsion_frame,
        ratio_column="TorsionRatio",
    )(context)
    drift = make_drift_control(
        result_provider=lambda model, settings: drift_frame,
        drift_columns=columns,
        torsion_ratio_column="TorsionRatio",
    )(context)

    assert torsion.value == pytest.approx(1.3)
    assert drift.details["selected_drift_type"] == "PeakDrift"
    assert drift.value == pytest.approx(2.0)


@pytest.mark.unit
def test_drift_control_reports_missing_results_for_unknown_columns():
    frame = pd.DataFrame({
        "Story": ["S1"],
        "Avg Drift": [0.008],
        "Max Drift": [0.02],
        "Ratio": [1.1],
        "Allowable Drift": [0.01],
    })
    etabs = SimpleNamespace(get_settings_from_model=lambda: {})

    result = make_drift_control(
        result_provider=lambda model, settings: frame,
        torsion_result_provider=lambda model, settings: frame,
        drift_columns=DriftColumns(average="Missing"),
    )(_context(etabs))

    assert result.details["status"] == "missing_drift_results"

    with pytest.raises(ValueError, match="unique"):
        DriftColumns(average="Same", maximum="Same")
    with pytest.raises(ValueError, match="empty"):
        DriftColumns(allowable="")


@pytest.mark.unit
@pytest.mark.parametrize(
    ("analysis_mode", "model_dynamic", "expected_dynamic"),
    (
        ("static", True, False),
        ("static", False, False),
        ("dynamic", False, True),
        ("model", True, True),
    ),
)
def test_drift_control_analysis_mode_overrides_saved_model_setting(
    analysis_mode,
    model_dynamic,
    expected_dynamic,
):
    seen = []
    frame = pd.DataFrame({
        "Story": ["S1"],
        "Avg Drift": [0.008],
        "Max Drift": [0.02],
        "Ratio": [1.1],
        "Allowable Drift": [0.01],
    })

    def provider(model, settings):
        seen.append(bool(settings.get("dynamic_analysis_groupbox", False)))
        return frame

    etabs = SimpleNamespace(
        get_settings_from_model=lambda: {
            "no_of_story_x": 5,
            "dynamic_analysis_groupbox": model_dynamic,
        },
    )

    make_drift_control(
        result_provider=provider,
        torsion_result_provider=lambda model, settings: frame,
        analysis_mode=analysis_mode,
    )(_context(etabs))

    assert seen == [expected_dynamic]


@pytest.mark.unit
def test_drift_control_static_mode_never_escalates_to_dynamic_results():
    seen = []
    torsion_frame = pd.DataFrame({"Story": ["S1"], "Ratio": [1.35]})

    def provider(model, settings):
        seen.append(bool(settings.get("dynamic_analysis_groupbox", False)))
        return pd.DataFrame({
            "Story": ["S1"],
            "Avg Drift": [0.008],
            "Max Drift": [0.02],
            "Ratio": [1.35],
            "Allowable Drift": [0.01],
        })

    etabs = SimpleNamespace(get_settings_from_model=lambda: {"no_of_story_x": 8})

    result = make_drift_control(
        result_provider=provider,
        torsion_result_provider=lambda model, settings: torsion_frame,
        analysis_mode="static",
    )(_context(etabs))

    assert seen == [False]
    assert result.details["selected_drift_type"] == "Max Drift"

    invalid_mode: Any = "auto"
    with pytest.raises(ValueError, match="analysis_mode"):
        make_drift_control(analysis_mode=invalid_mode)


@pytest.mark.unit
def test_drift_control_prefers_explicit_settings_and_falls_back_to_model_settings():
    calls = []
    frame = pd.DataFrame({
        "Max Drift": [0.01],
        "Avg Drift": [0.008],
        "Ratio": [1.1],
        "Allowable Drift": [0.01],
    })
    etabs = SimpleNamespace(get_settings_from_model=lambda: {"source": "model"})

    provider = lambda model, settings: calls.append(settings) or frame
    torsion_provider = lambda model, settings: frame
    make_drift_control(
        {"source": "explicit"},
        result_provider=provider,
        torsion_result_provider=torsion_provider,
    )(_context(etabs))
    make_drift_control(
        result_provider=provider,
        torsion_result_provider=torsion_provider,
    )(_context(etabs))

    assert calls == [{"source": "explicit"}, {"source": "model"}]


@pytest.mark.unit
def test_joint_shear_control_uses_maximum_major_or_minor_ratio():
    frame = pd.DataFrame({
        "Story": ["S1", "S2"],
        "Label": ["J1", "J2"],
        "UniqueName": ["10", "20"],
        "JSMajRatio": [0.8, 0.9],
        "JSMinRatio": [1.05, 0.7],
        "BCMajRatio": [1.5, 1.4],
        "BCMinRatio": [1.3, 1.2],
    })
    calls = []
    etabs = SimpleNamespace(
        get_settings_from_model=lambda: {"x_system": [2, 1]},
        get_x_and_y_system_ductility=lambda d: ["M", "H"],
        create_joint_shear_bcc_file=lambda **kwargs: calls.append(kwargs) or frame,
    )

    result = make_joint_shear_control(source="etabs")(_context(etabs))

    assert calls == [{
        "structure_type": "Sway Intermediate",
        "open_main_file": True,
        "create_file": True,
    }]
    assert result.value == pytest.approx(1.05)
    assert result.limit == pytest.approx(1.0)
    assert result.details == {
        "source": "etabs",
        "story": "S1",
        "joint": "10",
        "label": "J1",
        "ratio_type": "JSMinRatio",
    }


@pytest.mark.unit
def test_joint_shear_control_uses_sway_special_when_no_direction_is_intermediate():
    calls = []
    etabs = SimpleNamespace(
        get_settings_from_model=lambda: {},
        get_x_and_y_system_ductility=lambda d: ["H", "L"],
        create_joint_shear_bcc_file=lambda **kwargs: calls.append(kwargs) or pd.DataFrame(),
    )

    make_joint_shear_control(source="etabs")(_context(etabs))

    assert calls[0]["structure_type"] == "Sway Special"


@pytest.mark.unit
def test_bcc_table_supports_a_separate_strong_column_weak_beam_control():
    frame = pd.DataFrame({
        "Story": ["S1", "S2"],
        "Label": ["J1", "J2"],
        "UniqueName": ["10", "20"],
        "JSMajRatio": [0.8, 0.9],
        "JSMinRatio": [1.05, 0.7],
        "BCMajRatio": [1.5, 1.4],
        "BCMinRatio": [1.3, 1.2],
    })
    calls = []
    etabs = SimpleNamespace(
        get_settings_from_model=lambda: {},
        get_x_and_y_system_ductility=lambda d: ["H", "H"],
        create_joint_shear_bcc_file=lambda **kwargs: calls.append(kwargs) or frame,
    )
    context = _context(etabs)

    joint_shear = make_joint_shear_control(source="etabs")(context)
    strong_column = make_joint_shear_control(
        source="etabs",
        ratio_columns=("BCMajRatio", "BCMinRatio"),
    )(context)

    assert len(calls) == 1
    assert joint_shear.value == pytest.approx(1.05)
    assert joint_shear.details["ratio_type"] == "JSMinRatio"
    assert strong_column.value == pytest.approx(1.5)
    assert strong_column.details["ratio_type"] == "BCMajRatio"
    assert strong_column.details["story"] == "S1"


@pytest.mark.unit
def test_joint_shear_control_reports_missing_configured_columns():
    frame = pd.DataFrame({"JSMajRatio": [0.8], "JSMinRatio": [0.7]})
    etabs = SimpleNamespace(
        get_settings_from_model=lambda: {},
        get_x_and_y_system_ductility=lambda d: ["H", "H"],
        create_joint_shear_bcc_file=lambda **kwargs: frame,
    )

    result = make_joint_shear_control(source="etabs", ratio_columns=("BCMajRatio",))(_context(etabs))

    assert result.passed is False
    assert result.details["status"] == "missing_joint_shear_results"

    with pytest.raises(ValueError, match="ratio_columns"):
        make_joint_shear_control(ratio_columns=())


@pytest.mark.unit
def test_missing_drift_and_joint_shear_results_are_hard_violations():
    etabs = SimpleNamespace(
        get_settings_from_model=lambda: {},
        get_x_and_y_system_ductility=lambda d: ["H", "H"],
        create_joint_shear_bcc_file=lambda **kwargs: pd.DataFrame(),
    )

    drift = make_drift_control(
        result_provider=lambda model, settings: pd.DataFrame(),
        torsion_result_provider=lambda model, settings: pd.DataFrame({"Ratio": [1.0]}),
    )(_context(etabs))
    joint = make_joint_shear_control(source="etabs")(_context(etabs))

    assert drift.passed is False
    assert joint.passed is False


class _StubJointShearChecker:
    """Stands in for etabs_api.joint_shear.JointShearChecker."""

    def __init__(self, frame):
        self.frame = frame
        self.ductility = "intermediate"
        self.calls = []

    def run(self, stories=None, columns=None):
        self.calls.append({"stories": stories, "columns": columns})
        return self.frame


def _api_joint_frame():
    return pd.DataFrame({
        "Story": ["S1", "S1", "S2"],
        "Column": ["C1", "C1", "C2"],
        "UniqueName": ["11", "11", "22"],
        "Direction": ["Major", "Minor", "Major"],
        "Ratio": [0.90, 1.12, 0.80],
        "Status": ["OK", "NG", "OK"],
    })


@pytest.mark.unit
def test_joint_shear_control_defaults_to_the_api_checker():
    checker = _StubJointShearChecker(_api_joint_frame())
    bcc_calls = []
    etabs = SimpleNamespace(
        get_settings_from_model=lambda: {"x_system": [2, 1]},
        get_x_and_y_system_ductility=lambda d: ["M", "H"],
        joint_shear=checker,
        create_joint_shear_bcc_file=lambda **kwargs: bcc_calls.append(kwargs),
    )

    result = make_joint_shear_control()(_context(etabs))

    assert bcc_calls == []                                   # no ETABS table run
    assert checker.calls == [{"stories": None, "columns": None}]
    assert checker.ductility == "intermediate"               # 'M' governs
    assert result.value == pytest.approx(1.12)
    assert result.limit == pytest.approx(1.0)
    assert result.details == {
        "source": "api",
        "story": "S1",
        "joint": "11",
        "label": "C1",
        "ratio_type": "Ratio",
        "direction": "Minor",
    }


@pytest.mark.unit
def test_joint_shear_control_passes_filters_and_ductility_to_the_checker():
    checker = _StubJointShearChecker(_api_joint_frame())
    etabs = SimpleNamespace(
        get_settings_from_model=lambda: {},
        get_x_and_y_system_ductility=lambda d: ["H", "H"],
        joint_shear=checker,
    )

    make_joint_shear_control(
        stories=["S1"], columns=["C1"], ductility="high"
    )(_context(etabs))

    assert checker.ductility == "high"
    assert checker.calls == [{"stories": ("S1",), "columns": ("C1",)}]


@pytest.mark.unit
def test_joint_shear_control_reuses_the_cached_api_result():
    checker = _StubJointShearChecker(_api_joint_frame())
    etabs = SimpleNamespace(
        get_settings_from_model=lambda: {},
        get_x_and_y_system_ductility=lambda d: ["H", "H"],
        joint_shear=checker,
    )
    context = _context(etabs)
    control = make_joint_shear_control()

    control(context)
    control(context)

    assert len(checker.calls) == 1


@pytest.mark.unit
def test_joint_shear_control_reports_missing_api_results():
    checker = _StubJointShearChecker(pd.DataFrame())
    etabs = SimpleNamespace(
        get_settings_from_model=lambda: {},
        get_x_and_y_system_ductility=lambda d: ["H", "H"],
        joint_shear=checker,
    )

    result = make_joint_shear_control()(_context(etabs))

    assert result.passed is False
    assert result.details == {
        "status": "missing_joint_shear_results",
        "source": "api",
    }


@pytest.mark.unit
def test_joint_shear_control_rejects_unknown_source():
    with pytest.raises(ValueError, match="source"):
        make_joint_shear_control(source="ides")


@pytest.mark.unit
@pytest.mark.parametrize(
    ("ratio", "expected_severity", "expected_passed"),
    (
        (1.0, "regular", True),
        (1.2, "regular", True),
        (1.3, "torsional", False),
        (1.4, "torsional", False),
        (1.5, "severe", False),
    ),
)
def test_torsion_control_scores_regular_torsional_and_severe_tiers(
    ratio,
    expected_severity,
    expected_passed,
):
    frame = pd.DataFrame({
        "Story": ["S1"],
        "Max Drift": [0.01],
        "Avg Drift": [0.008],
        "Ratio": [ratio],
        "Allowable Drift": [0.01],
    })
    etabs = SimpleNamespace(get_settings_from_model=lambda: {})

    result = make_torsion_control(result_provider=lambda model, settings: frame)(_context(etabs))

    assert result.details["severity"] == expected_severity
    assert result.details["torsion_ratio"] == pytest.approx(ratio)
    assert result.value == pytest.approx(ratio)
    assert result.passed is expected_passed
    assert result.details["analysis_type"] == "static"


@pytest.mark.unit
def test_torsion_control_preference_is_normalized_and_grows_by_tier():
    def penalty_for(ratio):
        frame = pd.DataFrame({
            "Max Drift": [0.01], "Avg Drift": [0.008],
            "Ratio": [ratio], "Allowable Drift": [0.01],
        })
        etabs = SimpleNamespace(get_settings_from_model=lambda: {})
        return make_torsion_control(result_provider=lambda model, settings: frame)(
            _context(etabs)
        ).preference_penalty

    assert penalty_for(1.0) == pytest.approx(0.0)
    assert penalty_for(1.1) == pytest.approx(0.5)
    assert penalty_for(1.2) == pytest.approx(1.0)
    assert penalty_for(1.3) == pytest.approx(2.5)
    assert penalty_for(1.4) == pytest.approx(4.0)
    assert penalty_for(1.5) == pytest.approx(9.0)


@pytest.mark.unit
def test_torsion_control_always_requests_static_results():
    calls = []

    def provider(model, settings):
        calls.append(dict(settings))
        return pd.DataFrame({
            "Story": ["S1"], "Max Drift": [0.01], "Avg Drift": [0.008],
            "Ratio": [1.3], "Allowable Drift": [0.01],
        })

    etabs = SimpleNamespace(
        get_settings_from_model=lambda: {
            "no_of_story_x": 5,
            "dynamic_analysis_groupbox": False,
        },
    )

    result = make_torsion_control(
        {"no_of_story_x": 5, "dynamic_analysis_groupbox": True},
        result_provider=provider,
    )(_context(etabs))

    assert len(calls) == 1
    assert calls[0]["dynamic_analysis_groupbox"] is False
    assert result.details["torsion_ratio"] == pytest.approx(1.3)
    assert result.details["severity"] == "torsional"


@pytest.mark.unit
def test_static_torsion_collector_uses_only_static_drift_cases():
    calls = []
    frame = pd.DataFrame({"Ratio": [1.1]})
    etabs = SimpleNamespace(
        get_first_system_seismic_drift=lambda settings: (
            "EX", "EXN", "EXP", "EY", "EYN", "EYP"
        ),
        get_second_system_seismic_drift=lambda settings: (
            "EX2", "EXN2", "EXP2", "EY2", "EYN2", "EYP2"
        ),
        get_diaphragm_max_over_avg_drifts=lambda **kwargs: calls.append(kwargs) or frame,
    )

    result = collect_static_torsion_results(
        etabs,
        {"dynamic_analysis_groupbox": True, "activate_second_system": True},
    )

    assert result.equals(frame)
    assert calls == [{
        "loadcases": [
            "EX", "EXN", "EXP", "EX2", "EXN2", "EXP2",
            "EY", "EYN", "EYP", "EY2", "EYN2", "EYP2",
        ],
        "only_ecc": False,
        "run_analysis": True,
    }]


@pytest.mark.unit
def test_torsion_assessment_is_cached_per_candidate():
    calls = []

    def provider(model, settings):
        calls.append(dict(settings))
        return pd.DataFrame({
            "Story": ["S1"], "Max Drift": [0.02], "Avg Drift": [0.009],
            "Ratio": [1.3], "Allowable Drift": [0.01],
        })

    etabs = SimpleNamespace(get_settings_from_model=lambda: {"no_of_story_x": 5})
    context = _context(etabs)

    control = make_torsion_control(result_provider=provider)
    first = control(context)
    second = control(context)

    assert len(calls) == 1
    assert first == second


@pytest.mark.unit
def test_missing_torsion_results_return_severe_default():
    etabs = SimpleNamespace(get_settings_from_model=lambda: {})

    result = make_torsion_control(result_provider=lambda model, settings: pd.DataFrame())(
        _context(etabs)
    )

    assert result.passed is False
    assert result.details["status"] == "missing_torsion_results"


@pytest.mark.unit
@pytest.mark.parametrize(
    "kwargs",
    (
        {"torsion_limit": 0},
        {"torsion_limit": 1.0},
        {"severe_torsion_limit": 1.2},
        {"torsional_penalty_factor": 0.5},
        {"severe_penalty_factor": 1.0, "torsional_penalty_factor": 3.0},
        {"severe_penalty_factor": float("nan")},
    ),
)
def test_make_torsion_control_validates_arguments(kwargs):
    with pytest.raises(ValueError):
        make_torsion_control(**kwargs)


class FakeDriftEtabs:
    def __init__(self):
        self.calls = []

    def get_first_system_seismic_drift(self, settings):
        return "EX", "EXN", "EXP", "EY", "EYN", "EYP"

    def get_second_system_seismic_drift(self, settings):
        return "EX2", "EXN2", "EXP2", "EY2", "EYN2", "EYP2"

    def get_dynamic_drift_loadcases(self, settings):
        return "SX", "SXE", "SY", "SYE"

    def unlock_model(self):
        self.calls.append("unlock")

    def get_drift_periods(self, structure_type):
        self.calls.append(("periods", structure_type))
        return 1.1, 1.2, None

    def scale_response_spectrums(self, *args):
        self.calls.append(("scale", args))

    def get_drifts(self, no_story, cdx, cdy, loadcases, x_loadcases, y_loadcases):
        self.calls.append(
            ("drifts", no_story, cdx, cdy, loadcases, x_loadcases, y_loadcases)
        )
        return [["S1", "EX", 0.01, 0.008, 1.1, 0.01]], [
            "Story",
            "OutputCase",
            "Max Drift",
            "Avg Drift",
            "Ratio",
            "Allowable Drift",
        ]


class FakeLifecycleAnalyze:
    def __init__(self, calls):
        self.calls = calls

    def change_run_status_of_load_cases(self, loadcases, run_flag):
        self.calls.append(("run_cases", tuple(loadcases), run_flag))

    def run_analysis(self):
        self.calls.append("dynamic_analysis")
        return 0


class FakeLifecycleEtabs(FakeDriftEtabs):
    def __init__(self, torsion_ratio):
        super().__init__()
        self.torsion_ratio = torsion_ratio
        self.analyze = FakeLifecycleAnalyze(self.calls)

    def get_settings_from_model(self):
        return _reference_settings(no_of_story_x=5)

    def get_diaphragm_max_over_avg_drifts(
        self,
        loadcases,
        only_ecc,
        run_analysis,
    ):
        self.calls.append(("torsion_results", tuple(loadcases), run_analysis))
        return pd.DataFrame({
            "Story": ["S1"],
            "OutputCase": ["EX"],
            "Ratio": [self.torsion_ratio],
            "Dir": ["X"],
        })

    def get_drifts(
        self,
        no_story,
        cdx,
        cdy,
        loadcases,
        x_loadcases,
        y_loadcases,
        run_analysis=True,
    ):
        self.calls.append(("current_drifts", tuple(loadcases), run_analysis))
        return [["S1", "EX", 0.02, 0.008, 1.05, 0.01]], [
            "Story",
            "OutputCase",
            "Max Drift",
            "Avg Drift",
            "Ratio",
            "Allowable Drift",
        ]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("dynamic", "expected_loadcases"),
    ((False, ["EX", "EXN", "EXP", "EY", "EYN", "EYP"]),
     (True, ["SX", "SXE", "SY", "SYE"])),
)
def test_collect_drift_results_uses_saved_analysis_mode(dynamic, expected_loadcases):
    etabs = FakeDriftEtabs()
    settings = {
        "dynamic_analysis_groupbox": dynamic,
        "no_of_story_x": 6,
        "cdx": 4.5,
        "cdy": 5.0,
        "ex_drift_combobox": "EX",
        "ey_drift_combobox": "EY",
        "x_scalefactor_combobox": "0.9",
        "y_scalefactor_combobox": "0.85",
    }

    frame = collect_drift_results(etabs, settings)

    assert not frame.empty
    assert etabs.calls[0:2] == ["unlock", ("periods", "concrete")]
    drift_call = next(call for call in etabs.calls if isinstance(call, tuple) and call[0] == "drifts")
    assert drift_call[1:4] == (6, 4.5, 5.0)
    assert drift_call[4] == expected_loadcases
    assert any(call[0] == "scale" for call in etabs.calls if isinstance(call, tuple)) is dynamic


@pytest.mark.unit
def test_period_file_workflow_keeps_primary_system_cd_values():
    etabs = FakeDriftEtabs()
    settings = {
        "no_of_story_x": 8,
        "cdx": 4.5,
        "cdy": 5.0,
        "activate_second_system": True,
        "Rux": 5.0,
        "Ruy": 5.0,
        "Rux1": 7.0,
        "Ruy1": 7.0,
        "cdx1": 6.5,
        "cdy1": 6.5,
    }

    collect_drift_results(etabs, settings)

    drift_call = next(call for call in etabs.calls if isinstance(call, tuple) and call[0] == "drifts")
    assert drift_call[1:4] == (8, 4.5, 5.0)


def _reference_settings(**changes):
    settings = {
        "dynamic_analysis_groupbox": False,
        "no_of_story_x": 3,
        "cdx": 4.5,
        "cdy": 5.0,
        "ex_drift_combobox": "EX",
        "ey_drift_combobox": "EY",
        "x_scalefactor_combobox": 0.9,
        "y_scalefactor_combobox": 0.85,
    }
    settings.update(changes)
    return settings


@pytest.mark.unit
@pytest.mark.parametrize(
    ("torsion_ratio", "expected_dynamic_runs", "expected_drift_type"),
    ((1.1, 0, "Avg Drift"), (1.2, 0, "Avg Drift"), (1.3, 1, "Max Drift")),
)
def test_drift_lifecycle_uses_current_results_and_only_runs_dynamic_when_required(
    torsion_ratio,
    expected_dynamic_runs,
    expected_drift_type,
):
    etabs = FakeLifecycleEtabs(torsion_ratio)
    settings = _reference_settings(no_of_story_x=5)
    session = DriftEvaluationSession(period_mode="reuse_initial")
    session.prepare(etabs, settings)
    etabs.calls.clear()
    lifecycle = DriftAnalysisLifecycle(session=session, settings=settings)
    context = _context(etabs)

    lifecycle.prepare_analysis(context)
    lifecycle.after_analysis(context)
    torsion = make_torsion_control()(context)
    drift = make_drift_control()(context)

    assert etabs.calls.count("dynamic_analysis") == expected_dynamic_runs
    assert ("torsion_results", ("EX", "EXN", "EXP", "EY", "EYN", "EYP"), False) in etabs.calls
    drift_reads = [call for call in etabs.calls if call[0] == "current_drifts"]
    assert len(drift_reads) == 1
    assert drift_reads[0][2] is False
    assert torsion.details["torsion_ratio"] == pytest.approx(torsion_ratio)
    assert drift.details["selected_drift_type"] == expected_drift_type


@pytest.mark.unit
def test_drift_lifecycle_static_mode_skips_the_dynamic_rerun():
    etabs = FakeLifecycleEtabs(1.3)
    settings = _reference_settings(no_of_story_x=5)
    session = DriftEvaluationSession(period_mode="reuse_initial")
    session.prepare(etabs, settings)
    etabs.calls.clear()
    lifecycle = DriftAnalysisLifecycle(
        session=session,
        settings=settings,
        analysis_mode="static",
    )
    context = _context(etabs)

    lifecycle.prepare_analysis(context)
    lifecycle.after_analysis(context)
    drift = make_drift_control(analysis_mode="static")(context)

    assert etabs.calls.count("dynamic_analysis") == 0
    assert context.cache["dynamic_analysis_required"] is False
    assert drift.details["selected_drift_type"] == "Max Drift"


@pytest.mark.unit
def test_reuse_initial_session_builds_t_reference_once_for_multiple_candidates():
    etabs = FakeDriftEtabs()
    settings = _reference_settings()
    session = DriftEvaluationSession(period_mode="reuse_initial")
    reference = session.prepare(etabs, settings)
    control = make_drift_control(
        settings,
        evaluation_session=session,
        torsion_result_provider=lambda model, current: pd.DataFrame({"Ratio": [1.1]}),
    )

    control(_context(etabs))
    control(_context(etabs))

    assert reference.tx == pytest.approx(1.1)
    assert reference.ty == pytest.approx(1.2)
    assert reference.cdx == pytest.approx(4.5)
    assert sum(call[0] == "periods" for call in etabs.calls if isinstance(call, tuple)) == 1
    assert sum(call[0] == "drifts" for call in etabs.calls if isinstance(call, tuple)) == 2


@pytest.mark.unit
def test_per_candidate_session_builds_one_t_reference_per_context():
    etabs = FakeDriftEtabs()
    settings = _reference_settings()
    session = DriftEvaluationSession(period_mode="per_candidate")
    control = make_drift_control(
        settings,
        evaluation_session=session,
        torsion_result_provider=lambda model, current: pd.DataFrame({"Ratio": [1.1]}),
    )

    first_context = _context(etabs)
    control(first_context)
    control(first_context)
    control(_context(etabs))

    assert sum(call[0] == "periods" for call in etabs.calls if isinstance(call, tuple)) == 2
    assert sum(call[0] == "drifts" for call in etabs.calls if isinstance(call, tuple)) == 2


@pytest.mark.unit
def test_reuse_initial_session_requires_prepare_and_matching_settings():
    etabs = FakeDriftEtabs()
    session = DriftEvaluationSession(period_mode="reuse_initial")
    control = make_drift_control(
        _reference_settings(),
        evaluation_session=session,
        torsion_result_provider=lambda model, current: pd.DataFrame({"Ratio": [1.1]}),
    )

    with pytest.raises(RuntimeError, match="prepare"):
        control(_context(etabs))

    session.prepare(etabs, _reference_settings(cdx=4.0))
    with pytest.raises(RuntimeError, match="settings changed"):
        control(_context(etabs))


@pytest.mark.unit
def test_drift_control_rejects_provider_and_session_together():
    with pytest.raises(ValueError, match="not both"):
        make_drift_control(
            result_provider=lambda model, settings: pd.DataFrame(),
            evaluation_session=DriftEvaluationSession(),
        )

    invalid_mode: Any = "persistent"
    with pytest.raises(ValueError, match="period_mode"):
        DriftEvaluationSession(period_mode=invalid_mode)