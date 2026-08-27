from types import SimpleNamespace

import pandas as pd
import pytest

from etabs_api.optimization import (
    EvaluationContext,
    collect_drift_results,
    make_drift_control,
    make_joint_shear_control,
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