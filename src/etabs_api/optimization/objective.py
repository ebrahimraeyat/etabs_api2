from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Optional

import numpy as np

from .concrete import ConcreteOptimizationConfig, DesignSpace
from .contracts import EvaluatedControl
from .core import FitnessValue, ObjectiveResult, OptimizationResult, OptimizationSettings, sos
from .dgbm import DGBMSettings, dgbm


@dataclass(frozen=True)
class ConcreteEvaluation:
    rebar_quantity: float
    concrete_quantity: float = 0.0
    design_failures: int = 0
    control_ratios: Mapping[str, float] = field(default_factory=dict)
    controls: Mapping[str, EvaluatedControl] = field(default_factory=dict)
    details: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.rebar_quantity < 0 or self.concrete_quantity < 0:
            raise ValueError("Material quantities cannot be negative")
        if self.design_failures < 0:
            raise ValueError("design_failures cannot be negative")


ConcreteEvaluator = Callable[[Mapping[str, Any]], ConcreteEvaluation]


class ConcreteObjective:
    def __init__(
        self,
        config: ConcreteOptimizationConfig,
        evaluator: ConcreteEvaluator,
        design_space: Optional[DesignSpace] = None,
    ) -> None:
        self.config = config
        self.evaluator = evaluator
        self.design_space = design_space or config.design_space()
        self.evaluations: list[tuple[dict[str, Any], ConcreteEvaluation, float]] = []

    def __call__(self, candidate: np.ndarray) -> ObjectiveResult:
        design = self.design_space.decode(candidate)
        evaluation = self.evaluator(design)
        if not isinstance(evaluation, ConcreteEvaluation):
            raise TypeError("Concrete evaluator must return ConcreteEvaluation")

        weights = self.config.objective_weights
        base_score = (
            weights.rebar * evaluation.rebar_quantity
            + weights.concrete * evaluation.concrete_quantity
        )
        soft_violation = float(evaluation.design_failures)
        hard_violation = 0.0
        has_hard_controls = False
        if evaluation.controls:
            for control in evaluation.controls.values():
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
            return FitnessValue(
                objective=base_score,
                soft_penalty=soft_penalty,
                hard_violation=hard_violation,
            )
        return score


@dataclass
class ConcreteOptimizationResult:
    optimization: OptimizationResult
    best_design: dict[str, Any]
    best_evaluation: ConcreteEvaluation
    evaluation_history: list[tuple[dict[str, Any], ConcreteEvaluation, float]]


def run_concrete_optimization(
    config: ConcreteOptimizationConfig,
    evaluator: ConcreteEvaluator,
    *,
    algorithm: str = "SOS",
    settings: Optional[OptimizationSettings] = None,
    dgbm_settings: Optional[DGBMSettings] = None,
) -> ConcreteOptimizationResult:
    design_space = config.design_space()
    objective = ConcreteObjective(config, evaluator, design_space)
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
    )