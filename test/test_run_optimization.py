from types import SimpleNamespace

import pytest

from etabs_api import run_optimization


@pytest.mark.unit
def test_validate_run_config_rejects_invalid_dgbm_rounds():
    with pytest.raises(ValueError, match="rounds must satisfy"):
        run_optimization._validate_run_config("DGBM", popsize=20, maxiter=10, rounds=10)


@pytest.mark.unit
def test_validate_bounds_rejects_empty_and_reversed_bounds():
    with pytest.raises(ValueError, match="empty"):
        run_optimization._validate_bounds([], [])

    with pytest.raises(ValueError, match="indices: \\[1\\]"):
        run_optimization._validate_bounds([10, 4], [5, 6])


@pytest.mark.unit
def test_main_delegates_to_programmatic_runner_with_dgbm_defaults(monkeypatch):
    captured = SimpleNamespace(kwargs=None)

    def fake_run_from_python(**kwargs):
        captured.kwargs = kwargs
        return 0

    monkeypatch.setattr(run_optimization, "run_from_python", fake_run_from_python)

    result = run_optimization.main(["--dgbm", "DGBM.py"], in_command=True)

    assert result == 0
    assert captured.kwargs["objective_name"] == "objFunc_plus"
    assert captured.kwargs["algo"] == "DGBM"
    assert captured.kwargs["rounds"] == 10
    assert captured.kwargs["attach"] is True


@pytest.mark.unit
def test_invalid_config_fails_before_etabs_connection(monkeypatch, tmp_path):
    dgbm_path = tmp_path / "DGBM.py"
    dgbm_path.write_text("", encoding="ascii")

    def fail_if_called(*args, **kwargs):
        pytest.fail("ETABS connection should not be attempted")

    monkeypatch.setattr(run_optimization, "_build_etabs_object", fail_if_called)

    with pytest.raises(ValueError, match="popsize"):
        run_optimization.run_from_python(dgbm_path=str(dgbm_path), popsize=1)


@pytest.mark.unit
def test_run_from_python_uses_one_etabs_object_through_setup(monkeypatch, tmp_path):
    dgbm_path = tmp_path / "DGBM.py"
    dgbm_path.write_text("", encoding="ascii")
    etabs = SimpleNamespace(success=True, SapModel=object())
    calls = []

    class Objective:
        def __init__(self, etabs):
            self.etabs = etabs
            calls.append(("objective", etabs))

        def try_design(self, candidate):
            calls.append(("try_design", candidate))

    module = SimpleNamespace(ETABSObjectiveFunction=Objective)

    def auto_config_from_etabs_model(etabs_obj):
        calls.append(("auto_config", etabs_obj))

    def setup_optimization_globals(etabs_obj):
        calls.append(("setup", etabs_obj))
        module.upper_bound = [10, 20]
        module.lower_bound = [5, 15]

    def objective(candidate):
        return 0, []

    def dgbm(popsize, maxiter, ub, lb, objective_function, rounds, boolParasite):
        calls.append(("DGBM", popsize, maxiter, rounds, boolParasite))
        assert objective_function is objective
        assert ub == [10, 20]
        assert lb == [5, 15]
        return [7, 18], [1.0], [4]

    def modify_input(candidate):
        calls.append(("modify_input", candidate))
        return [8, 18]

    module.auto_config_from_etabs_model = auto_config_from_etabs_model
    module.setup_optimization_globals = setup_optimization_globals
    module.objFunc_plus = objective
    module.DGBM = dgbm
    module.modify_input = modify_input

    monkeypatch.setattr(run_optimization, "_build_etabs_object", lambda **kwargs: etabs)
    monkeypatch.setattr(run_optimization, "_import_module_from_path", lambda path: module)

    result = run_optimization.run_from_python(
        dgbm_path=str(dgbm_path),
        popsize=4,
        maxiter=3,
        rounds=1,
        parasite=True,
    )

    objective_instance = module.etabsClass
    assert result == 0
    assert objective_instance.etabs is etabs
    assert calls == [
        ("objective", etabs),
        ("auto_config", objective_instance),
        ("setup", objective_instance),
        ("DGBM", 4, 3, 1, True),
        ("modify_input", [7, 18]),
        ("try_design", [8, 18]),
    ]
