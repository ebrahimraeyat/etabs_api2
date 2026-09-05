import pytest

from etabs_api.optimization import objective as objective_module
from etabs_api.optimization import (
    ConditionalParameter,
    ConcreteEvaluation,
    ConcreteMember,
    ConcreteMemberGroup,
    ConcreteObjective,
    ConcreteOptimizationConfig,
    ControlResult,
    DGBMSettings,
    EvaluatedControl,
    FitnessValue,
    GroupedConcreteOptimizationConfig,
    OptimizationSettings,
    PropertyGroup,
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
def test_concrete_objective_scores_unknown_structured_control():
    objective = ConcreteObjective(
        _config(),
        lambda design: ConcreteEvaluation(
            rebar_quantity=100,
            controls={
                "user_defined_check": EvaluatedControl(
                    result=ControlResult(value=3, limit=2),
                    policy="soft",
                    penalty_weight=4,
                ),
            },
        ),
    )

    assert objective([0, 0]) == 20100


@pytest.mark.unit
def test_control_preference_penalty_affects_score_without_failing_hard_control():
    objective = ConcreteObjective(
        _config(),
        lambda design: ConcreteEvaluation(
            rebar_quantity=100,
            controls={
                "preferred_shape": EvaluatedControl(
                    result=ControlResult(
                        value=1.0,
                        limit=1.2,
                        preference_penalty=0.15,
                    ),
                    policy="hard",
                    penalty_weight=2,
                ),
            },
        ),
    )

    fitness = objective([0, 0])

    assert isinstance(fitness, FitnessValue)
    assert fitness.feasible is True
    assert fitness.soft_penalty == pytest.approx(3000)
    assert fitness.value == pytest.approx(3100)


@pytest.mark.unit
def test_concrete_objective_uses_explicit_material_cost_when_available():
    objective = ConcreteObjective(
        _config(),
        lambda design: ConcreteEvaluation(
            rebar_quantity=100,
            concrete_quantity=20,
            material_cost=345.5,
        ),
    )

    assert objective([0, 0]) == 345.5
    snapshot = objective.records[0].as_dict()
    assert snapshot["material_cost"] == 345.5
    assert snapshot["score"] == snapshot["Price"] == 345.5


@pytest.mark.unit
def test_concrete_objective_separates_hard_violation_from_material_score():
    objective = ConcreteObjective(
        _config(),
        lambda design: ConcreteEvaluation(
            rebar_quantity=80,
            controls={
                "user_hard_check": EvaluatedControl(
                    result=ControlResult(value=1.5, limit=1),
                    policy="hard",
                    penalty_weight=2,
                ),
            },
        ),
    )

    fitness = objective([0, 0])

    assert isinstance(fitness, FitnessValue)
    assert fitness.value == 80
    assert fitness.hard_violation == 1
    assert fitness.feasible is False

    record = objective.records[0]
    assert record.design["B1.section"] == (500, 300)
    assert record.feasible is False
    assert record.score == 80
    assert record.control_results["user_hard_check"] == {
        "value": 1.5,
        "limit": 1,
        "ratio": 1.5,
        "passed": False,
        "policy": "hard",
        "penalty_weight": 2,
        "preference_penalty": 0.0,
        "weighted_preference_penalty": 0.0,
        "violation": 0.5,
        "weighted_violation": 1.0,
        "details": {},
    }
    assert record.as_dict()["hard_violation"] == 1
    assert record.as_dict()["controls"]["user_hard_check"]["passed"] is False


@pytest.mark.unit
def test_concrete_optimization_selects_lowest_rebar_feasible_design():
    config = _config()
    evaluator_calls = 0
    progress_records = []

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
        evaluation_callback=progress_records.append,
    )

    assert result.best_design == {
        "B1.section": (550, 350),
        "B1.longitudinal_diameter": 16,
    }
    assert result.best_evaluation.rebar_quantity == 105
    assert result.optimization.evaluations <= 6
    assert evaluator_calls == result.optimization.evaluations
    assert len(result.evaluation_records) == result.optimization.evaluations
    assert progress_records == result.evaluation_records
    assert result.best_record.design == result.best_design
    assert result.best_record.evaluation is result.best_evaluation


@pytest.mark.unit
def test_concrete_optimization_evaluates_validated_seed_first():
    evaluated = []

    def evaluator(design):
        evaluated.append(design)
        return ConcreteEvaluation(rebar_quantity=design["B1.section"][0])

    run_concrete_optimization(
        _config(),
        evaluator,
        settings=OptimizationSettings(population_size=2, max_iterations=1, seed=4),
        seed_design={"B1.section": 2, "B1.longitudinal_diameter": 1},
    )

    assert evaluated[0] == {
        "B1.section": (600, 400),
        "B1.longitudinal_diameter": 20,
    }


@pytest.mark.unit
def test_concrete_optimization_scores_current_model_as_first_baseline():
    class Evaluator:
        def __init__(self):
            self.current_designs = []
            self.candidate_designs = []

        def __call__(self, design):
            self.candidate_designs.append(design)
            return ConcreteEvaluation(rebar_quantity=100)

        def evaluate_current_model(self, design):
            self.current_designs.append(design)
            return ConcreteEvaluation(rebar_quantity=90)

    evaluator = Evaluator()
    progress_records = []
    current_design = {
        "B1.section": (600, 400),
        "B1.longitudinal_diameter": 20,
    }

    result = run_concrete_optimization(
        _config(),
        evaluator,
        settings=OptimizationSettings(population_size=2, max_iterations=1, seed=4),
        evaluation_callback=progress_records.append,
        evaluate_current_model=True,
        current_design=current_design,
    )

    assert evaluator.current_designs == [current_design]
    assert evaluator.candidate_designs
    assert result.baseline_record is result.evaluation_records[0]
    assert result.baseline_record.is_baseline is True
    assert result.baseline_record.design == current_design
    assert result.best_record.is_baseline is False
    assert result.best_overall_record is result.baseline_record
    assert progress_records == result.evaluation_records


@pytest.mark.unit
def test_concrete_optimization_reads_grouped_current_model_design(monkeypatch):
    config = GroupedConcreteOptimizationConfig(
        members=(ConcreteMember("B1", "beam", defaults={"height": 500}),),
        property_groups=(PropertyGroup("width", ("B1",), {"width": (300, 350)}),),
    )
    etabs = object()
    current_design = {"B1": {"member_type": "beam", "width": 300, "height": 500}}
    read_calls = []

    def read_current_design(model, members):
        read_calls.append((model, members))
        return current_design

    monkeypatch.setattr(objective_module, "read_current_concrete_design", read_current_design)

    class Evaluator:
        def __init__(self):
            self.etabs = etabs

        def __call__(self, design):
            return ConcreteEvaluation(rebar_quantity=100)

        def evaluate_current_model(self, design):
            return ConcreteEvaluation(rebar_quantity=90)

    result = run_concrete_optimization(
        config,
        Evaluator(),
        settings=OptimizationSettings(population_size=2, max_iterations=1, seed=4),
        evaluate_current_model=True,
    )

    assert read_calls == [(etabs, config.members)]
    assert result.baseline_record.design == current_design


@pytest.mark.unit
def test_current_model_baseline_requires_current_model_evaluator():
    with pytest.raises(TypeError, match="evaluate_current_model"):
        run_concrete_optimization(
            _config(),
            lambda design: ConcreteEvaluation(rebar_quantity=1),
            settings=OptimizationSettings(population_size=2, max_iterations=1),
            evaluate_current_model=True,
            current_design={"B1.section": (500, 300), "B1.longitudinal_diameter": 16},
        )


@pytest.mark.unit
def test_current_model_baseline_requires_design_for_non_grouped_config():
    class Evaluator:
        def __call__(self, design):
            return ConcreteEvaluation(rebar_quantity=1)

        def evaluate_current_model(self, design):
            return ConcreteEvaluation(rebar_quantity=1)

    with pytest.raises(ValueError, match="current_design is required"):
        run_concrete_optimization(
            _config(),
            Evaluator(),
            settings=OptimizationSettings(population_size=2, max_iterations=1),
            evaluate_current_model=True,
        )


@pytest.mark.unit
def test_current_model_baseline_requires_structured_evaluation():
    class Evaluator:
        def __call__(self, design):
            return ConcreteEvaluation(rebar_quantity=1)

        def evaluate_current_model(self, design):
            return 1

    with pytest.raises(TypeError, match="evaluate_current_model must return"):
        run_concrete_optimization(
            _config(),
            Evaluator(),
            settings=OptimizationSettings(population_size=2, max_iterations=1),
            evaluate_current_model=True,
            current_design={"B1.section": (500, 300), "B1.longitudinal_diameter": 16},
        )


@pytest.mark.unit
@pytest.mark.parametrize(
    ("seed_design", "error_type", "message"),
    (
        ({"B1.section": 0}, ValueError, "keys must match"),
        (
            {
                "B1.section": 0,
                "B1.longitudinal_diameter": 0,
                "unknown": 0,
            },
            ValueError,
            "keys must match",
        ),
        (
            {"B1.section": 0.5, "B1.longitudinal_diameter": 0},
            TypeError,
            "integer choice index",
        ),
        (
            {"B1.section": 3, "B1.longitudinal_diameter": 0},
            ValueError,
            "outside its choice range",
        ),
    ),
)
def test_concrete_optimization_rejects_invalid_seed_design(seed_design, error_type, message):
    with pytest.raises(error_type, match=message):
        run_concrete_optimization(
            _config(),
            lambda design: ConcreteEvaluation(rebar_quantity=1),
            settings=OptimizationSettings(population_size=2, max_iterations=1),
            seed_design=seed_design,
        )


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


@pytest.mark.unit
def test_concrete_optimization_supports_grouped_member_properties():
    config = GroupedConcreteOptimizationConfig(
        members=(
            ConcreteMember("B1", "beam", defaults={"concrete_fc": 30, "rebar_fy": 400}),
            ConcreteMember("B2", "beam", defaults={"concrete_fc": 30, "rebar_fy": 400}),
        ),
        property_groups=(
            PropertyGroup("shared_width", ("B1", "B2"), {"width": (300, 350)}),
            PropertyGroup("shared_height", ("B1", "B2"), {"height": (500, 550)}),
        ),
    )

    def evaluator(design):
        assert design["B1"]["rebar_fy"] == 400
        assert design["B2"]["concrete_fc"] == 30
        return ConcreteEvaluation(
            rebar_quantity=design["B1"]["width"] + design["B1"]["height"],
        )

    result = run_concrete_optimization(
        config,
        evaluator,
        settings=OptimizationSettings(population_size=6, max_iterations=4, seed=7),
    )

    assert result.best_design["B1"] == {
        "member_type": "beam",
        "concrete_fc": 30,
        "rebar_fy": 400,
        "width": 300,
        "height": 500,
    }
    assert result.best_design["B2"] == result.best_design["B1"]


@pytest.mark.unit
def test_concrete_optimization_repairs_conditions_before_evaluation_and_caching():
    def keep_narrow_beam(space, candidate):
        candidate[space.group_index_for("B1", "width")] = 0
        return candidate

    config = GroupedConcreteOptimizationConfig(
        members=(ConcreteMember("B1", "beam", defaults={"height": 500}),),
        property_groups=(
            PropertyGroup("beam_width", ("B1",), {"width": (300, 400, 500)}),
        ),
        conditional_parameters=(ConditionalParameter("narrow", keep_narrow_beam),),
    )
    evaluated_widths = []

    def evaluator(design):
        evaluated_widths.append(design["B1"]["width"])
        return ConcreteEvaluation(rebar_quantity=design["B1"]["width"])

    result = run_concrete_optimization(
        config,
        evaluator,
        settings=OptimizationSettings(population_size=5, max_iterations=2, seed=4),
    )

    assert evaluated_widths == [300]
    assert result.optimization.evaluations == 1