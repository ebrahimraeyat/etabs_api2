import numpy as np
import pytest

from etabs_api.optimization import DGBMSettings, FitnessValue, OptimizationSettings, dgbm


@pytest.mark.unit
def test_dgbm_trains_lightgbm_and_improves_objective():
    result = dgbm(
        lambda candidate: float(np.sum(candidate**2)),
        [-5, -5],
        [5, 5],
        settings=DGBMSettings(
            optimization=OptimizationSettings(population_size=10, max_iterations=10, seed=42),
            warmup_iterations=0,
            minimum_samples=8,
            retrain_interval=5,
            exploration_rate=0.2,
            n_estimators=30,
        ),
    )

    assert result.best_fitness < result.fitness_history[0]
    assert result.metadata["surrogate_fits"] > 0
    assert result.metadata["screened_candidates"] > 0
    assert result.metadata["training_samples"] == result.evaluations


class RejectAllModel:
    def fit(self, candidates, fitness):
        return self

    def predict(self, candidates):
        return np.full(len(candidates), 1e12)


@pytest.mark.unit
def test_dgbm_cannot_stall_when_surrogate_rejects_every_candidate():
    result = dgbm(
        lambda candidate: float(np.sum(candidate**2)),
        [-2, -2],
        [2, 2],
        settings=DGBMSettings(
            optimization=OptimizationSettings(population_size=6, max_iterations=4, seed=3),
            warmup_iterations=0,
            minimum_samples=4,
            retrain_interval=1,
            exploration_rate=0,
            promising_margin=0,
            minimum_real_evaluations_per_iteration=2,
        ),
        model_factory=lambda n_estimators: RejectAllModel(),
    )

    assert result.iterations == 4
    assert result.metadata["forced_candidates"] >= 8
    assert result.metadata["screened_candidates"] > 0


@pytest.mark.unit
def test_dgbm_settings_reject_invalid_screening_configuration():
    with pytest.raises(ValueError, match="exploration_rate"):
        DGBMSettings(exploration_rate=1.1).validate()


@pytest.mark.unit
def test_dgbm_prefers_feasible_candidate_over_cheaper_infeasible_candidate():
    def objective(candidate):
        if candidate[0] < 0.5:
            return FitnessValue(objective=1, hard_violation=0.5)
        return FitnessValue(objective=100)

    result = dgbm(
        objective,
        [0],
        [1],
        settings=DGBMSettings(
            optimization=OptimizationSettings(population_size=8, max_iterations=3, seed=4),
            warmup_iterations=10,
        ),
    )

    assert result.best_candidate[0] >= 0.5
    assert result.best_fitness == 100
    assert result.metadata["best_feasible"] is True


@pytest.mark.unit
def test_dgbm_does_not_screen_before_observing_feasible_sample():
    result = dgbm(
        lambda candidate: FitnessValue(
            objective=float(np.sum(candidate**2)),
            hard_violation=0.1,
        ),
        [-1],
        [1],
        settings=DGBMSettings(
            optimization=OptimizationSettings(population_size=6, max_iterations=3, seed=8),
            warmup_iterations=0,
            minimum_samples=4,
            retrain_interval=1,
        ),
    )

    assert result.metadata["best_feasible"] is False
    assert result.metadata["surrogate_fits"] == 0
    assert result.metadata["screened_candidates"] == 0


@pytest.mark.unit
def test_dgbm_rank_target_screens_while_every_sample_is_infeasible():
    result = dgbm(
        lambda candidate: FitnessValue(
            objective=float(np.sum(candidate**2)),
            hard_violation=0.1 + float(np.sum(candidate**2)),
        ),
        [-1, -1],
        [1, 1],
        settings=DGBMSettings(
            optimization=OptimizationSettings(population_size=8, max_iterations=4, seed=8),
            warmup_iterations=0,
            minimum_samples=6,
            retrain_interval=1,
            exploration_rate=0,
            n_estimators=20,
            surrogate_target="rank",
        ),
    )

    assert result.metadata["best_feasible"] is False
    assert result.metadata["surrogate_target"] == "rank"
    assert result.metadata["surrogate_fits"] > 0
    assert result.metadata["screened_candidates"] > 0


@pytest.mark.unit
def test_dgbm_rank_target_trains_on_normalized_rank_positions():
    recorded_targets = []

    class RecordingModel:
        def fit(self, candidates, target):
            recorded_targets.append(np.asarray(target, dtype=float))
            return self

        def predict(self, candidates):
            return np.zeros(len(candidates))

    dgbm(
        lambda candidate: FitnessValue(
            objective=float(candidate[0]) + 1,
            hard_violation=float(candidate[0]),
        ),
        [0],
        [1],
        settings=DGBMSettings(
            optimization=OptimizationSettings(population_size=4, max_iterations=1, seed=2),
            warmup_iterations=0,
            minimum_samples=4,
            retrain_interval=1,
            surrogate_target="rank",
        ),
        model_factory=lambda n_estimators: RecordingModel(),
    )

    target = recorded_targets[0]
    assert sorted(target.tolist()) == pytest.approx(
        np.linspace(0, 1, target.size).tolist()
    )


@pytest.mark.unit
def test_dgbm_settings_reject_unknown_surrogate_target():
    with pytest.raises(ValueError, match="surrogate_target"):
        DGBMSettings(surrogate_target="price").validate()
