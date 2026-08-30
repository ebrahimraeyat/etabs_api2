import numpy as np
import pytest

from etabs_api.optimization import FitnessValue, OptimizationSettings, sos


@pytest.mark.unit
def test_sos_improves_sphere_objective_reproducibly():
    settings = OptimizationSettings(population_size=12, max_iterations=20, seed=42)

    first = sos(lambda candidate: np.sum(candidate**2), [-5, -5], [5, 5], settings=settings)
    second = sos(lambda candidate: np.sum(candidate**2), [-5, -5], [5, 5], settings=settings)

    assert first.best_fitness < first.fitness_history[0]
    assert first.best_fitness < 0.01
    assert np.array_equal(first.best_candidate, second.best_candidate)
    assert first.fitness_history == second.fitness_history


@pytest.mark.unit
def test_sos_repairs_discrete_candidates_and_caches_equivalent_designs():
    evaluated = []

    def objective(candidate):
        evaluated.append(tuple(candidate))
        return np.sum(candidate)

    result = sos(
        objective,
        [0, 0],
        [1, 1],
        settings=OptimizationSettings(population_size=6, max_iterations=4, seed=7),
        repair=np.round,
    )

    assert all(value in (0.0, 1.0) for candidate in evaluated for value in candidate)
    assert result.evaluations == len(set(evaluated))
    assert result.evaluations <= 4
    assert result.best_fitness == 0


@pytest.mark.unit
def test_sos_stops_after_patience_without_improvement():
    result = sos(
        lambda candidate: 1.0,
        [0],
        [1],
        settings=OptimizationSettings(population_size=4, max_iterations=20, seed=1, patience=2),
    )

    assert result.stopped_early is True
    assert result.iterations == 2
    assert len(result.fitness_history) == 3


@pytest.mark.unit
def test_sos_prefers_feasible_candidate_over_cheaper_infeasible_candidate():
    def objective(candidate):
        if candidate[0] < 0.5:
            return FitnessValue(objective=1, hard_violation=0.5)
        return FitnessValue(objective=100)

    result = sos(
        objective,
        [0],
        [1],
        settings=OptimizationSettings(population_size=8, max_iterations=3, seed=4),
    )

    assert result.best_candidate[0] >= 0.5
    assert result.best_fitness == 100
    assert result.metadata["best_feasible"] is True


@pytest.mark.unit
def test_sos_rejects_invalid_bounds_and_repair_shape():
    with pytest.raises(ValueError, match="same shape"):
        sos(lambda candidate: 0, [0], [1, 2])

    with pytest.raises(ValueError, match="repair must preserve"):
        sos(
            lambda candidate: 0,
            [0],
            [1],
            settings=OptimizationSettings(population_size=2, max_iterations=1),
            repair=lambda candidate: np.array([0, 1]),
        )

    with pytest.raises(ValueError, match="same shape"):
        sos(
            lambda candidate: 0,
            [0],
            [1],
            settings=OptimizationSettings(population_size=2, max_iterations=1),
            seed_candidate=np.array([0, 1]),
        )

    with pytest.raises(ValueError, match="finite"):
        sos(
            lambda candidate: 0,
            [0],
            [1],
            settings=OptimizationSettings(population_size=2, max_iterations=1),
            seed_candidate=np.array([np.nan]),
        )