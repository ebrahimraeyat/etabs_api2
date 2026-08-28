from types import SimpleNamespace

import pandas as pd
import pytest

from etabs_api.optimization import (
    EvaluationContext,
    collect_drift_results,
    make_drift_control,
    make_joint_shear_control,
    make_torsion_control,
)


def _context(etabs):
    return EvaluationContext(etabs=etabs, design={})


@pytest.mark.unit
def test_drift_control_uses_average_at_threshold_and_maximum_above_it():
    frame = pd.DataFrame({
        "Story": ["S1", "S2"],
        "OutputCase": ["EX", "EY"],
        "Max Drift": [0.020, 0.018],
        "Avg Drift": [0.009, 0.010],
        "Ratio": [1.2, 1.21],
        "Allowable Drift": [0.010, 0.012],
    })
    etabs = SimpleNamespace(get_settings_from_model=lambda: {"no_of_story_x": 5})

    result = make_drift_control(result_provider=lambda model, settings: frame)(
        _context(etabs)
    )

    assert result.value == pytest.approx(1.5)
    assert result.details["story"] == "S2"
    assert result.details["selected_drift_type"] == "Max Drift"
    assert result.details["torsion_ratio"] == pytest.approx(1.21)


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
    make_drift_control({"source": "explicit"}, result_provider=provider)(_context(etabs))
    make_drift_control(result_provider=provider)(_context(etabs))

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

    result = make_joint_shear_control()(_context(etabs))

    assert calls == [{
        "structure_type": "Sway Intermediate",
        "open_main_file": True,
        "create_file": True,
    }]
    assert result.value == pytest.approx(1.05)
    assert result.limit == pytest.approx(1.0)
    assert result.details == {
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

    make_joint_shear_control()(_context(etabs))

    assert calls[0]["structure_type"] == "Sway Special"


@pytest.mark.unit
def test_missing_drift_and_joint_shear_results_are_hard_violations():
    etabs = SimpleNamespace(
        get_settings_from_model=lambda: {},
        get_x_and_y_system_ductility=lambda d: ["H", "H"],
        create_joint_shear_bcc_file=lambda **kwargs: pd.DataFrame(),
    )

    drift = make_drift_control(result_provider=lambda model, settings: pd.DataFrame())(
        _context(etabs)
    )
    joint = make_joint_shear_control()(_context(etabs))

    assert drift.passed is False
    assert joint.passed is False


@pytest.mark.unit
@pytest.mark.parametrize(
    ("ratio", "expected_severity"),
    ((1.05, "regular"), (1.3, "torsional"), (1.5, "severe")),
)
def test_torsion_control_scores_regular_torsional_and_severe_tiers(ratio, expected_severity):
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
    assert result.passed == (expected_severity == "regular")


@pytest.mark.unit
def test_torsion_control_penalty_grows_faster_beyond_each_tier():
    def value_for(ratio):
        frame = pd.DataFrame({
            "Max Drift": [0.01], "Avg Drift": [0.008],
            "Ratio": [ratio], "Allowable Drift": [0.01],
        })
        etabs = SimpleNamespace(get_settings_from_model=lambda: {})
        return make_torsion_control(result_provider=lambda model, settings: frame)(
            _context(etabs)
        ).value

    assert value_for(1.2) == pytest.approx(1.2)
    assert value_for(1.3) > value_for(1.2) + (1.3 - 1.2)
    assert value_for(1.5) - value_for(1.4) > value_for(1.4) - value_for(1.3)


@pytest.mark.unit
def test_torsion_control_requests_dynamic_results_for_tall_torsional_building():
    calls = []

    def provider(model, settings):
        calls.append(dict(settings))
        ratio = 1.15 if settings.get("dynamic_analysis_groupbox") else 1.3
        return pd.DataFrame({
            "Story": ["S1"], "Max Drift": [0.01], "Avg Drift": [0.008],
            "Ratio": [ratio], "Allowable Drift": [0.01],
        })

    etabs = SimpleNamespace(
        get_settings_from_model=lambda: {
            "no_of_story_x": 5,
            "dynamic_analysis_groupbox": False,
        },
    )

    result = make_torsion_control(result_provider=provider)(_context(etabs))

    assert len(calls) == 2
    assert calls[0]["dynamic_analysis_groupbox"] is False
    assert calls[1]["dynamic_analysis_groupbox"] is True
    assert result.details["torsion_ratio"] == pytest.approx(1.15)
    assert result.details["severity"] == "regular"
    assert result.details["dynamic_analysis_required"] is True


@pytest.mark.unit
def test_torsion_control_does_not_force_dynamic_analysis_for_short_buildings():
    calls = []

    def provider(model, settings):
        calls.append(dict(settings))
        return pd.DataFrame({
            "Max Drift": [0.01], "Avg Drift": [0.008],
            "Ratio": [1.3], "Allowable Drift": [0.01],
        })

    etabs = SimpleNamespace(get_settings_from_model=lambda: {"no_of_story_x": 3})

    result = make_torsion_control(result_provider=provider)(_context(etabs))

    assert len(calls) == 1
    assert result.details["dynamic_analysis_required"] is False


@pytest.mark.unit
def test_torsion_control_evaluated_before_drift_shares_the_dynamic_rerun():
    calls = []

    def provider(model, settings):
        calls.append(dict(settings))
        ratio = 1.1 if settings.get("dynamic_analysis_groupbox") else 1.3
        return pd.DataFrame({
            "Story": ["S1"], "Max Drift": [0.02], "Avg Drift": [0.009],
            "Ratio": [ratio], "Allowable Drift": [0.01],
        })

    etabs = SimpleNamespace(get_settings_from_model=lambda: {"no_of_story_x": 5})
    context = _context(etabs)

    torsion = make_torsion_control(result_provider=provider)(context)
    drift = make_drift_control(result_provider=provider)(context)

    # only the torsion control's fetch (plus its forced dynamic rerun) hit the provider
    assert len(calls) == 2
    assert torsion.details["torsion_ratio"] == pytest.approx(1.1)
    assert drift.details["torsion_ratio"] == pytest.approx(1.1)
    assert drift.details["selected_drift_type"] == "Avg Drift"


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
        {"severe_torsion_limit": 1.2},
        {"torsional_penalty_factor": 0.5},
        {"severe_penalty_factor": 1.0, "torsional_penalty_factor": 3.0},
        {"dynamic_story_threshold": 0},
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