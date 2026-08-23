import numpy as np
import pytest

from etabs_api.optimization import DGBMSettings, OptimizationSettings, dgbm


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