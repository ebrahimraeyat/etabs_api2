import pytest

from etabs_api.optimization import (
    ConcreteEvaluation,
    ConcreteMemberGroup,
    ConcreteObjective,
    ConcreteOptimizationConfig,
    DGBMSettings,
    OptimizationSettings,
    run_concrete_optimization,
)


def _config():
    return ConcreteOptimizationConfig(
        member_groups=(
            ConcreteMemberGroup(
                "B1",
                "beam",
                ((500, 300), (550, 350), (600, 400)),
                longitudinal_diameters=(16, 20),
            ),
        ),
        penalty_multiplier=10000,
    )


@pytest.mark.unit
def test_concrete_objective_penalizes_failed_controls():
    config = _config()
    feasible = ConcreteObjective(
        config,
        lambda design: ConcreteEvaluation(rebar_quantity=120, control_ratios={"drift": 0.9}),
    )
    failed = ConcreteObjective(
        config,
        lambda design: ConcreteEvaluation(rebar_quantity=80, control_ratios={"drift": 1.2}),
    )

    assert feasible([0, 0]) == 120
    assert failed([0, 0]) > feasible([0, 0])


@pytest.mark.unit
def test_concrete_optimization_selects_lowest_rebar_feasible_design():
    config = _config()
    evaluator_calls = 0

    def evaluator(design):
        nonlocal evaluator_calls
        evaluator_calls += 1
        section = design["B1.section"]
        diameter = design["B1.longitudinal_diameter"]
        rebar = {16: 100, 20: 115}[diameter] + (section[0] - 500) / 10
        drift = {(500, 300): 1.2, (550, 350): 0.95, (600, 400): 0.75}[section]
        return ConcreteEvaluation(rebar_quantity=rebar, control_ratios={"drift": drift})

    result = run_concrete_optimization(
        config,
        evaluator,
        settings=OptimizationSettings(population_size=8, max_iterations=8, seed=5),
    )

    assert result.best_design == {
        "B1.section": (550, 350),
        "B1.longitudinal_diameter": 16,
    }
    assert result.best_evaluation.rebar_quantity == 105
    assert result.optimization.evaluations <= 6
    assert evaluator_calls == result.optimization.evaluations


@pytest.mark.unit
def test_concrete_objective_requires_structured_evaluation():
    objective = ConcreteObjective(_config(), lambda design: 10)

    with pytest.raises(TypeError, match="ConcreteEvaluation"):
        objective([0, 0])


@pytest.mark.unit
def test_concrete_optimization_supports_internal_dgbm():
    config = _config()

    def evaluator(design):
        section = design["B1.section"]
        diameter = design["B1.longitudinal_diameter"]
        return ConcreteEvaluation(
            rebar_quantity=section[0] + diameter,
            control_ratios={"drift": 0.9},
        )

    result = run_concrete_optimization(
        config,
        evaluator,
        algorithm="DGBM",
        dgbm_settings=DGBMSettings(
            optimization=OptimizationSettings(population_size=6, max_iterations=3, seed=2),
            warmup_iterations=0,
            minimum_samples=4,
            retrain_interval=2,
            n_estimators=10,
        ),
    )

    assert result.optimization.metadata["algorithm"] == "DGBM"
    assert result.best_design["B1.section"] == (500, 300)
    assert result.best_design["B1.longitudinal_diameter"] == 16