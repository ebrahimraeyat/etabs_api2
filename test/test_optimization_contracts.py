import pytest
from typing import Any

from etabs_api.optimization import ControlResult, ControlSpec, EvaluatedControl, QuantityResult


@pytest.mark.unit
def test_control_result_reports_ratio_violation_and_status():
    failed = ControlResult(value=1.2, limit=1.0)
    passed = ControlResult(value=0.8, limit=1.0, preference_penalty=0.25)

    assert failed.ratio == 1.2
    assert failed.violation == pytest.approx(0.2)
    assert failed.passed is False
    assert passed.violation == 0
    assert passed.passed is True
    assert passed.preference_penalty == pytest.approx(0.25)


@pytest.mark.unit
def test_callback_contracts_reject_invalid_configuration():
    with pytest.raises(ValueError, match="finite"):
        QuantityResult(rebar_quantity=float("nan"))
    with pytest.raises(ValueError, match="positive"):
        ControlResult(value=1, limit=0)
    with pytest.raises(ValueError, match="preference_penalty"):
        ControlResult(value=1, limit=1, preference_penalty=-1)
    with pytest.raises(ValueError, match="policy"):
        ControlSpec("check", lambda context: ControlResult(1, 1), policy="advisory")
    with pytest.raises(TypeError, match="integer"):
        QuantityResult(rebar_quantity=1, design_failures=0.5)
    with pytest.raises(TypeError, match="callable"):
        ControlSpec("check", None)
    with pytest.raises(ValueError, match="penalty_weight"):
        EvaluatedControl(ControlResult(1, 1), policy="soft", penalty_weight=0)


@pytest.mark.unit
def test_control_spec_is_enabled_by_default_and_can_be_disabled():
    enabled = ControlSpec("check", lambda context: ControlResult(1, 1))
    disabled = ControlSpec("check", lambda context: ControlResult(1, 1), enabled=False)

    assert enabled.enabled is True
    assert disabled.enabled is False

    invalid_flag: Any = "yes"
    with pytest.raises(TypeError, match="enabled"):
        ControlSpec("check", lambda context: ControlResult(1, 1), enabled=invalid_flag)