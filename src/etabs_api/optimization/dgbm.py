from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Literal, Optional

import numpy as np

from .core import (
    BoundValues,
    Candidate,
    FitnessValue,
    Objective,
    OptimizationResult,
    OptimizationSettings,
    Repair,
    _best_fitness_index,
    _coerce_fitness,
    _validated_bounds,
    _validated_seed_candidate,
)


ModelFactory = Callable[[int], Any]


@dataclass(frozen=True)
class DGBMSettings:
    optimization: OptimizationSettings = field(default_factory=OptimizationSettings)
    warmup_iterations: int = 3
    minimum_samples: int = 20
    retrain_interval: int = 10
    exploration_rate: float = 0.15
    promising_margin: float = 0.25
    minimum_real_evaluations_per_iteration: int = 1
    n_estimators: int = 100
    surrogate_target: Literal["value", "rank"] = "value"

    def validate(self) -> None:
        self.optimization.validate()
        if self.warmup_iterations < 0:
            raise ValueError("warmup_iterations cannot be negative")
        if self.minimum_samples < 2:
            raise ValueError("minimum_samples must be at least 2")
        if self.retrain_interval < 1:
            raise ValueError("retrain_interval must be at least 1")
        if not 0 <= self.exploration_rate <= 1:
            raise ValueError("exploration_rate must be between 0 and 1")
        if self.promising_margin < 0:
            raise ValueError("promising_margin cannot be negative")
        if self.minimum_real_evaluations_per_iteration < 1:
            raise ValueError("minimum_real_evaluations_per_iteration must be at least 1")
        if self.n_estimators < 1:
            raise ValueError("n_estimators must be at least 1")
        if self.surrogate_target not in ("value", "rank"):
            raise ValueError("surrogate_target must be 'value' or 'rank'")


def _lightgbm_factory(n_estimators: int) -> Any:
    try:
        import lightgbm as lgb
    except ImportError as error:
        raise ImportError(
            "DGBM requires LightGBM. Install etabs_api[optimization] or lightgbm."
        ) from error

    class NativeLightGBMRegressor:
        def __init__(self) -> None:
            self.booster = None

        def fit(self, candidates: Candidate, fitness: Candidate) -> "NativeLightGBMRegressor":
            dataset = lgb.Dataset(candidates, label=fitness, free_raw_data=False)
            self.booster = lgb.train(
                {
                    "objective": "regression",
                    "learning_rate": 0.05,
                    "num_leaves": 15,
                    "verbosity": -1,
                    "seed": 0,
                    "num_threads": 1,
                },
                dataset,
                num_boost_round=n_estimators,
            )
            return self

        def predict(self, candidates: Candidate) -> Candidate:
            if self.booster is None:
                raise RuntimeError("LightGBM model has not been fitted")
            return np.asarray(self.booster.predict(candidates), dtype=float)

    return NativeLightGBMRegressor()


def dgbm(
    objective: Objective,
    lower_bound: BoundValues,
    upper_bound: BoundValues,
    *,
    settings: Optional[DGBMSettings] = None,
    repair: Optional[Repair] = None,
    model_factory: Optional[ModelFactory] = None,
    seed_candidate: Optional[Candidate] = None,
) -> OptimizationResult:
    """Minimize an expensive objective with LightGBM-assisted SOS.

    LightGBM screens proposals after a real-evaluation warm-up. Screening can
    never stall the optimizer: exploration and a per-iteration minimum force
    real evaluations, and the outer loop always has a fixed upper bound.
    """
    settings = settings or DGBMSettings()
    settings.validate()
    optimization = settings.optimization
    lower, upper = _validated_bounds(lower_bound, upper_bound)
    rng = np.random.default_rng(optimization.seed)
    cache: dict[tuple[float, ...], FitnessValue] = {}
    samples: list[Candidate] = []
    sample_fitness: list[float] = []
    sample_feasibility: list[bool] = []
    sample_ranks: list[tuple[float, float, float]] = []
    evaluations = 0
    surrogate_fits = 0
    screened_candidates = 0
    explored_candidates = 0
    forced_candidates = 0
    last_fit_evaluation_count = 0
    surrogate = None
    make_model = model_factory or _lightgbm_factory

    def prepare(candidate: Candidate) -> Candidate:
        prepared = np.clip(np.asarray(candidate, dtype=float), lower, upper)
        if repair is not None:
            prepared = np.asarray(repair(prepared.copy()), dtype=float)
            if prepared.shape != lower.shape:
                raise ValueError("repair must preserve the candidate shape")
            prepared = np.clip(prepared, lower, upper)
        return prepared

    def cache_key(candidate: Candidate) -> tuple[float, ...]:
        return tuple(float(value) for value in candidate)

    def evaluate(candidate: Candidate) -> tuple[Candidate, FitnessValue, bool]:
        nonlocal evaluations
        prepared = prepare(candidate)
        key = cache_key(prepared)
        if optimization.cache_evaluations and key in cache:
            return prepared, cache[key], False
        fitness = _coerce_fitness(objective(prepared.copy()))
        evaluations += 1
        samples.append(prepared.copy())
        sample_fitness.append(fitness.value)
        sample_feasibility.append(fitness.feasible)
        sample_ranks.append(fitness.rank)
        if optimization.cache_evaluations:
            cache[key] = fitness
        return prepared, fitness, True

    def training_target() -> Optional[Candidate]:
        if settings.surrogate_target == "rank":
            # Normalized rank positions keep screening usable while every sample is infeasible.
            if len(set(sample_ranks)) < 2:
                return None
            order = sorted(range(len(sample_ranks)), key=lambda index: sample_ranks[index])
            positions = np.empty(len(order), dtype=float)
            positions[order] = np.arange(len(order), dtype=float) / (len(order) - 1)
            return positions
        if not any(sample_feasibility):
            return None
        if np.unique(sample_fitness).size < 2:
            return None
        return np.asarray(sample_fitness, dtype=float)

    def fit_surrogate() -> Any:
        nonlocal surrogate_fits, last_fit_evaluation_count
        if len(samples) < settings.minimum_samples:
            return None
        target = training_target()
        if target is None:
            return None
        model = make_model(settings.n_estimators)
        model.fit(np.asarray(samples), target)
        surrogate_fits += 1
        last_fit_evaluation_count = evaluations
        return model

    population = rng.uniform(lower, upper, size=(optimization.population_size, lower.size))
    if seed_candidate is not None:
        population[0] = _validated_seed_candidate(seed_candidate, lower.shape)

    fitness: list[FitnessValue] = [FitnessValue(0.0)] * optimization.population_size
    for index in range(optimization.population_size):
        population[index], fitness[index], _ = evaluate(population[index])

    best_index = _best_fitness_index(fitness)
    best_candidate = population[best_index].copy()
    best_value = fitness[best_index]
    best_fitness = best_value.value
    history = [best_fitness]
    iterations_without_improvement = 0
    stopped_early = False
    completed_iterations = 0

    for iteration in range(optimization.max_iterations):
        iteration_start_rank = best_value.rank
        if (
            iteration >= settings.warmup_iterations
            and evaluations - last_fit_evaluation_count >= settings.retrain_interval
        ):
            fitted = fit_surrogate()
            if fitted is not None:
                surrogate = fitted

        proposals: list[tuple[int, Candidate]] = []
        current_best = population[_best_fitness_index(fitness)].copy()
        for organism_index in range(optimization.population_size):
            partner_index = organism_index
            while partner_index == organism_index:
                partner_index = int(rng.integers(optimization.population_size))
            mutual_vector = (population[organism_index] + population[partner_index]) / 2
            proposals.append((
                organism_index,
                population[organism_index]
                + rng.random(lower.size)
                * (current_best - int(rng.integers(1, 3)) * mutual_vector),
            ))
            proposals.append((
                partner_index,
                population[partner_index]
                + rng.random(lower.size)
                * (current_best - int(rng.integers(1, 3)) * mutual_vector),
            ))
            proposals.append((
                organism_index,
                population[organism_index]
                + rng.uniform(-1, 1, lower.size) * (current_best - population[partner_index]),
            ))
            parasite = population[organism_index].copy()
            mutation_count = int(rng.integers(1, lower.size + 1))
            mutation_indices = rng.permutation(lower.size)[:mutation_count]
            parasite[mutation_indices] = rng.uniform(lower[mutation_indices], upper[mutation_indices])
            proposals.append((partner_index, parasite))

        prepared = [(target, prepare(candidate)) for target, candidate in proposals]
        if surrogate is None:
            selected_indices = set(range(len(prepared)))
            predictions = np.full(len(prepared), np.nan)
        else:
            predictions = np.asarray(
                surrogate.predict(np.asarray([candidate for _, candidate in prepared])),
                dtype=float,
            )
            tolerance = max(abs(best_fitness), 1.0) * settings.promising_margin
            threshold = (
                settings.promising_margin
                if settings.surrogate_target == "rank"
                else best_fitness + tolerance
            )
            selected_indices = set()
            for proposal_index, prediction in enumerate(predictions):
                if prediction <= threshold:
                    selected_indices.add(proposal_index)
                elif rng.random() < settings.exploration_rate:
                    selected_indices.add(proposal_index)
                    explored_candidates += 1
                else:
                    screened_candidates += 1
            selected_new_keys = {
                cache_key(prepared[index][1])
                for index in selected_indices
                if cache_key(prepared[index][1]) not in cache
            }
            required = settings.minimum_real_evaluations_per_iteration - len(selected_new_keys)
            if required > 0:
                rejected = []
                rejected_keys = set()
                for index in np.argsort(predictions):
                    proposal_index = int(index)
                    key = cache_key(prepared[proposal_index][1])
                    if (
                        proposal_index not in selected_indices
                        and key not in cache
                        and key not in selected_new_keys
                        and key not in rejected_keys
                    ):
                        rejected.append(proposal_index)
                        rejected_keys.add(key)
                for proposal_index in rejected[:required]:
                    selected_indices.add(int(proposal_index))
                    forced_candidates += 1

        for proposal_index in sorted(selected_indices):
            target_index, candidate = prepared[proposal_index]
            candidate, candidate_fitness, _ = evaluate(candidate)
            if candidate_fitness.rank < fitness[target_index].rank:
                population[target_index] = candidate
                fitness[target_index] = candidate_fitness

        best_index = _best_fitness_index(fitness)
        best_candidate = population[best_index].copy()
        best_value = fitness[best_index]
        best_fitness = best_value.value
        history.append(best_fitness)
        completed_iterations = iteration + 1
        if best_value.rank < iteration_start_rank:
            iterations_without_improvement = 0
        else:
            iterations_without_improvement += 1
        if optimization.patience is not None and iterations_without_improvement >= optimization.patience:
            stopped_early = True
            break

    return OptimizationResult(
        best_candidate=best_candidate,
        best_fitness=best_fitness,
        fitness_history=history,
        evaluations=evaluations,
        iterations=completed_iterations,
        stopped_early=stopped_early,
        population=population.copy(),
        population_fitness=np.asarray([value.value for value in fitness]),
        metadata={
            "algorithm": "DGBM",
            "best_feasible": best_value.feasible,
            "best_hard_violation": best_value.hard_violation,
            "surrogate_fits": surrogate_fits,
            "surrogate_target": settings.surrogate_target,
            "screened_candidates": screened_candidates,
            "explored_candidates": explored_candidates,
            "forced_candidates": forced_candidates,
            "training_samples": len(samples),
        },
    )