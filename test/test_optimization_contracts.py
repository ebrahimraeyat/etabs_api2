import pytest

from etabs_api.optimization import ControlResult, ControlSpec, QuantityResult


@pytest.mark.unit
def test_control_result_reports_ratio_violation_and_status():
    failed = ControlResult(value=1.2, limit=1.0)
    passed = ControlResult(value=0.8, limit=1.0)

    assert failed.ratio == 1.2
    assert failed.violation == pytest.approx(0.2)
    assert failed.passed is False
    assert passed.violation == 0
    assert passed.passed is True


@pytest.mark.unit
def test_callback_contracts_reject_invalid_configuration():
    with pytest.raises(ValueError, match="finite"):
        QuantityResult(rebar_quantity=float("nan"))
    with pytest.raises(ValueError, match="positive"):
        ControlResult(value=1, limit=0)
    with pytest.raises(ValueError, match="policy"):
        ControlSpec("check", lambda context: ControlResult(1, 1), policy="advisory")