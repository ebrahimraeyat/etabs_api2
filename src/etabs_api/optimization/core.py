from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Optional, Sequence

import numpy as np


Candidate = np.ndarray
Objective = Callable[[Candidate], float]
Repair = Callable[[Candidate], Candidate]


@dataclass(frozen=True)
class OptimizationSettings:
    population_size: int = 20
    max_iterations: int = 50
    seed: Optional[int] = None
    patience: Optional[int] = None
    cache_evaluations: bool = True

    def validate(self) -> None:
        if self.population_size < 2:
            raise ValueError("population_size must be at least 2")
        if self.max_iterations < 1:
            raise ValueError("max_iterations must be at least 1")
        if self.patience is not None and self.patience < 1:
            raise ValueError("patience must be at least 1 when provided")


@dataclass
class OptimizationResult:
    best_candidate: Candidate
    best_fitness: float
    fitness_history: list[float]
    evaluations: int
    iterations: int
    stopped_early: bool
    population: Candidate = field(repr=False)
    population_fitness: Candidate = field(repr=False)
    metadata: dict[str, Any] = field(default_factory=dict)


def _validated_bounds(
    lower_bound: Sequence[float],
    upper_bound: Sequence[float],
) -> tuple[Candidate, Candidate]:
    lower = np.asarray(lower_bound, dtype=float)
    upper = np.asarray(upper_bound, dtype=float)
    if lower.ndim != 1 or upper.ndim != 1:
        raise ValueError("Optimization bounds must be one-dimensional")
    if lower.size == 0:
        raise ValueError("Optimization bounds cannot be empty")
    if lower.shape != upper.shape:
        raise ValueError("Lower and upper bounds must have the same shape")
    if np.any(upper < lower):
        raise ValueError("Each upper bound must be greater than or equal to its lower bound")
    return lower, upper


def sos(
    objective: Objective,
    lower_bound: Sequence[float],
    upper_bound: Sequence[float],
    *,
    settings: Optional[OptimizationSettings] = None,
    repair: Optional[Repair] = None,
) -> OptimizationResult:
    """Minimize an objective with Symbiotic Organisms Search.

    The optional repair callable maps generated vectors to valid engineering
    candidates before evaluation. Repaired candidates are also used as cache
    keys, so equivalent discrete designs are evaluated only once.
    """
    settings = settings or OptimizationSettings()
    settings.validate()
    lower, upper = _validated_bounds(lower_bound, upper_bound)
    rng = np.random.default_rng(settings.seed)
    cache: dict[tuple[float, ...], float] = {}
    evaluations = 0

    def prepare(candidate: Candidate) -> Candidate:
        prepared = np.clip(np.asarray(candidate, dtype=float), lower, upper)
        if repair is not None:
            prepared = np.asarray(repair(prepared.copy()), dtype=float)
            if prepared.shape != lower.shape:
                raise ValueError("repair must preserve the candidate shape")
            prepared = np.clip(prepared, lower, upper)
        return prepared

    def evaluate(candidate: Candidate) -> tuple[Candidate, float]:
        nonlocal evaluations
        prepared = prepare(candidate)
        key = tuple(float(value) for value in prepared)
        if settings.cache_evaluations and key in cache:
            return prepared, cache[key]
        fitness = float(objective(prepared.copy()))
        if not np.isfinite(fitness):
            raise ValueError("objective must return a finite fitness value")
        evaluations += 1
        if settings.cache_evaluations:
            cache[key] = fitness
        return prepared, fitness

    population = rng.uniform(lower, upper, size=(settings.population_size, lower.size))
    fitness = np.empty(settings.population_size, dtype=float)
    for index in range(settings.population_size):
        population[index], fitness[index] = evaluate(population[index])

    best_index = int(np.argmin(fitness))
    best_candidate = population[best_index].copy()
    best_fitness = float(fitness[best_index])
    history = [best_fitness]
    iterations_without_improvement = 0
    stopped_early = False
    completed_iterations = 0

    for iteration in range(settings.max_iterations):
        iteration_start_fitness = best_fitness
        for organism_index in range(settings.population_size):
            best_index = int(np.argmin(fitness))
            best_candidate = population[best_index].copy()

            partner_index = organism_index
            while partner_index == organism_index:
                partner_index = int(rng.integers(settings.population_size))
            mutual_vector = (population[organism_index] + population[partner_index]) / 2
            benefit_one = int(rng.integers(1, 3))
            benefit_two = int(rng.integers(1, 3))
            candidate_one = population[organism_index] + rng.random(lower.size) * (
                best_candidate - benefit_one * mutual_vector
            )
            candidate_two = population[partner_index] + rng.random(lower.size) * (
                best_candidate - benefit_two * mutual_vector
            )
            candidate_one, candidate_one_fitness = evaluate(candidate_one)
            candidate_two, candidate_two_fitness = evaluate(candidate_two)
            if candidate_one_fitness < fitness[organism_index]:
                population[organism_index] = candidate_one
                fitness[organism_index] = candidate_one_fitness
            if candidate_two_fitness < fitness[partner_index]:
                population[partner_index] = candidate_two
                fitness[partner_index] = candidate_two_fitness

            partner_index = organism_index
            while partner_index == organism_index:
                partner_index = int(rng.integers(settings.population_size))
            candidate = population[organism_index] + rng.uniform(-1, 1, lower.size) * (
                best_candidate - population[partner_index]
            )
            candidate, candidate_fitness = evaluate(candidate)
            if candidate_fitness < fitness[organism_index]:
                population[organism_index] = candidate
                fitness[organism_index] = candidate_fitness

            host_index = organism_index
            while host_index == organism_index:
                host_index = int(rng.integers(settings.population_size))
            parasite = population[organism_index].copy()
            mutation_count = int(rng.integers(1, lower.size + 1))
            mutation_indices = rng.permutation(lower.size)[:mutation_count]
            parasite[mutation_indices] = rng.uniform(lower[mutation_indices], upper[mutation_indices])
            parasite, parasite_fitness = evaluate(parasite)
            if parasite_fitness < fitness[host_index]:
                population[host_index] = parasite
                fitness[host_index] = parasite_fitness

        best_index = int(np.argmin(fitness))
        best_candidate = population[best_index].copy()
        best_fitness = float(fitness[best_index])
        history.append(best_fitness)
        completed_iterations = iteration + 1
        if best_fitness < iteration_start_fitness:
            iterations_without_improvement = 0
        else:
            iterations_without_improvement += 1
        if settings.patience is not None and iterations_without_improvement >= settings.patience:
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
        population_fitness=fitness.copy(),
    )