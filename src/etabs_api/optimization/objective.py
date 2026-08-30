from __future__ import annotations

from dataclasses import dataclass, field
from numbers import Integral
from typing import Any, Callable, Mapping, Optional

import numpy as np

from .concrete import ConcreteDesignSpace, ConcreteOptimizationConfiguration
from .contracts import EvaluatedControl
from .core import FitnessValue, ObjectiveResult, OptimizationResult, OptimizationSettings, sos
from .dgbm import DGBMSettings, dgbm


@dataclass(frozen=True)
class ConcreteEvaluation:
    rebar_quantity: float
    concrete_quantity: float = 0.0
    design_failures: int = 0
    material_cost: Optional[float] = None
    control_ratios: Mapping[str, float] = field(default_factory=dict)
    controls: Mapping[str, EvaluatedControl] = field(default_factory=dict)
    details: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not np.isfinite(self.rebar_quantity) or not np.isfinite(self.concrete_quantity):
            raise ValueError("Material quantities must be finite")
        if self.rebar_quantity < 0 or self.concrete_quantity < 0:
            raise ValueError("Material quantities cannot be negative")
        if self.material_cost is not None:
            if not np.isfinite(self.material_cost) or self.material_cost < 0:
                raise ValueError("Material cost must be finite and non-negative")
        if not isinstance(self.design_failures, Integral) or isinstance(self.design_failures, bool):
            raise TypeError("design_failures must be an integer")
        if self.design_failures < 0:
            raise ValueError("design_failures cannot be negative")


ConcreteEvaluator = Callable[[Mapping[str, Any]], ConcreteEvaluation]


@dataclass(frozen=True)
class EvaluationRecord:
    design: Mapping[str, Any]
    evaluation: ConcreteEvaluation
    fitness: FitnessValue

    @property
    def feasible(self) -> bool:
        return self.fitness.feasible

    @property
    def score(self) -> float:
        return self.fitness.value

    @property
    def control_results(self) -> dict[str, dict[str, Any]]:
        return {
            name: {
                "value": control.result.value,
                "limit": control.result.limit,
                "ratio": control.result.ratio,
                "passed": control.result.passed,
                "policy": control.policy,
                "penalty_weight": control.penalty_weight,
                "preference_penalty": control.result.preference_penalty,
                "weighted_preference_penalty": control.weighted_preference_penalty,
                "violation": control.result.violation,
                "weighted_violation": control.weighted_violation,
                "details": dict(control.result.details),
            }
            for name, control in self.evaluation.controls.items()
        }

    def as_dict(self) -> dict[str, Any]:
        return {
            "design": dict(self.design),
            "rebar_quantity": self.evaluation.rebar_quantity,
            "concrete_quantity": self.evaluation.concrete_quantity,
            "material_cost": self.evaluation.material_cost,
            "design_failures": self.evaluation.design_failures,
            "objective": self.fitness.objective,
            "soft_penalty": self.fitness.soft_penalty,
            "hard_violation": self.fitness.hard_violation,
            "Price": self.score,
            "feasible": self.feasible,
            "controls": self.control_results,
            "control_ratios": dict(self.evaluation.control_ratios),
            "details": dict(self.evaluation.details),
        }


EvaluationCallback = Callable[[EvaluationRecord], None]


class ConcreteObjective:
    def __init__(
        self,
        config: ConcreteOptimizationConfiguration,
        evaluator: ConcreteEvaluator,
        design_space: Optional[ConcreteDesignSpace] = None,
        evaluation_callback: Optional[EvaluationCallback] = None,
    ) -> None:
        self.config = config
        self.evaluator = evaluator
        self.design_space = design_space or config.design_space()
        self.evaluation_callback = evaluation_callback
        self.evaluations: list[tuple[dict[str, Any], ConcreteEvaluation, float]] = []
        self.records: list[EvaluationRecord] = []

    def __call__(self, candidate: np.ndarray) -> ObjectiveResult:
        design = self.design_space.decode(candidate)
        evaluation = self.evaluator(design)
        if not isinstance(evaluation, ConcreteEvaluation):
            raise TypeError("Concrete evaluator must return ConcreteEvaluation")

        weights = self.config.objective_weights
        if evaluation.material_cost is None:
            base_score = (
                weights.rebar * evaluation.rebar_quantity
                + weights.concrete * evaluation.concrete_quantity
            )
        else:
            base_score = evaluation.material_cost
        soft_violation = float(evaluation.design_failures)
        hard_violation = 0.0
        has_hard_controls = False
        if evaluation.controls:
            for control in evaluation.controls.values():
                soft_violation += control.weighted_preference_penalty
                if control.policy == "hard":
                    has_hard_controls = True
                    hard_violation += control.weighted_violation
                else:
                    soft_violation += control.weighted_violation
        else:
            limits = self.config.controls
            known_limits = {
                "drift": limits.drift_ratio,
                "torsion": limits.torsion_ratio,
                "joint_shear": limits.joint_shear_ratio,
                "column_pmm": limits.column_pmm_ratio,
            }
            for name, ratio in evaluation.control_ratios.items():
                limit = known_limits.get(name, 1.0)
                soft_violation += max(0.0, float(ratio) / limit - 1.0)
        soft_penalty = self.config.penalty_multiplier * soft_violation
        score = base_score + soft_penalty
        self.evaluations.append((design, evaluation, score))
        if has_hard_controls:
            fitness = FitnessValue(
                objective=base_score,
                soft_penalty=soft_penalty,
                hard_violation=hard_violation,
            )
        else:
            fitness = FitnessValue(objective=base_score, soft_penalty=soft_penalty)
        record = EvaluationRecord(design, evaluation, fitness)
        self.records.append(record)
        if self.evaluation_callback is not None:
            self.evaluation_callback(record)
        if has_hard_controls:
            return fitness
        return score


@dataclass
class ConcreteOptimizationResult:
    optimization: OptimizationResult
    best_design: dict[str, Any]
    best_evaluation: ConcreteEvaluation
    evaluation_history: list[tuple[dict[str, Any], ConcreteEvaluation, float]]
    evaluation_records: list[EvaluationRecord] = field(default_factory=list)

    @property
    def best_record(self) -> EvaluationRecord:
        return next(
            record
            for record in reversed(self.evaluation_records)
            if record.design == self.best_design
        )


def run_concrete_optimization(
    config: ConcreteOptimizationConfiguration,
    evaluator: ConcreteEvaluator,
    *,
    algorithm: str = "SOS",
    settings: Optional[OptimizationSettings] = None,
    dgbm_settings: Optional[DGBMSettings] = None,
    evaluation_callback: Optional[EvaluationCallback] = None,
    seed_design: Optional[dict[str, int]] = None,
) -> ConcreteOptimizationResult:
    import numpy as np
    
    design_space = config.design_space()
    objective = ConcreteObjective(
        config,
        evaluator,
        design_space,
        evaluation_callback=evaluation_callback,
    )
    
    # Convert seed_design dictionary to candidate vector if provided
    seed_candidate = None
    if seed_design:
        try:
            seed_candidate = np.array(
                [seed_design.get(var.name, 0) for var in design_space.variables],
                dtype=float,
            )
        except Exception:
            seed_candidate = None
    
    algorithm = algorithm.upper()
    if algorithm == "SOS":
        if dgbm_settings is not None:
            raise ValueError("dgbm_settings can only be used with algorithm='DGBM'")
        result = sos(
            objective,
            design_space.lower_bound,
            design_space.upper_bound,
            settings=settings,
            repair=design_space.repair,
            seed_candidate=seed_candidate,
        )
    elif algorithm == "DGBM":
        if settings is not None and dgbm_settings is not None:
            raise ValueError("Pass settings or dgbm_settings for DGBM, not both")
        if dgbm_settings is None:
            dgbm_settings = DGBMSettings(optimization=settings or OptimizationSettings())
        result = dgbm(
            objective,
            design_space.lower_bound,
            design_space.upper_bound,
            settings=dgbm_settings,
            repair=design_space.repair,
            seed_candidate=seed_candidate,
        )
    else:
        raise ValueError("algorithm must be 'SOS' or 'DGBM'")
    best_design = design_space.decode(result.best_candidate)
    best_evaluation = next(
        evaluation
        for design, evaluation, _ in reversed(objective.evaluations)
        if design == best_design
    )
    return ConcreteOptimizationResult(
        optimization=result,
        best_design=best_design,
        best_evaluation=best_evaluation,
        evaluation_history=objective.evaluations,
        evaluation_records=objective.records,
    )