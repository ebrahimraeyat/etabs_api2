from __future__ import annotations

from dataclasses import dataclass, field
from numbers import Integral
from typing import Any, Callable, Literal, Mapping

import numpy as np


ControlPolicy = Literal["soft", "hard"]


class OptimizationCancelled(RuntimeError):
    pass


@dataclass(frozen=True)
class EvaluationContext:
    etabs: Any
    design: Mapping[str, Any]
    cache: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class QuantityResult:
    rebar_quantity: float
    concrete_quantity: float = 0.0
    design_failures: int = 0
    material_cost: float | None = None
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


@dataclass(frozen=True)
class ControlResult:
    value: float
    limit: float
    details: Mapping[str, Any] = field(default_factory=dict)
    preference_penalty: float = 0.0

    def __post_init__(self) -> None:
        if not np.isfinite(self.value) or not np.isfinite(self.limit):
            raise ValueError("Control value and limit must be finite")
        if self.limit <= 0:
            raise ValueError("Control limit must be positive")
        if not np.isfinite(self.preference_penalty) or self.preference_penalty < 0:
            raise ValueError("Control preference_penalty must be finite and non-negative")

    @property
    def ratio(self) -> float:
        return self.value / self.limit

    @property
    def violation(self) -> float:
        return max(0.0, self.ratio - 1.0)

    @property
    def passed(self) -> bool:
        return self.value <= self.limit


ControlCallback = Callable[[EvaluationContext], ControlResult]
QuantityCollector = Callable[[EvaluationContext], QuantityResult]


@dataclass(frozen=True)
class ControlSpec:
    name: str
    callback: ControlCallback = field(repr=False)
    policy: ControlPolicy = "soft"
    penalty_weight: float = 1.0
    enabled: bool = True

    def __post_init__(self) -> None:
        if not self.name:
            raise ValueError("Control name cannot be empty")
        if not callable(self.callback):
            raise TypeError("Control callback must be callable")
        if self.policy not in ("soft", "hard"):
            raise ValueError("Control policy must be 'soft' or 'hard'")
        if not np.isfinite(self.penalty_weight) or self.penalty_weight <= 0:
            raise ValueError("Control penalty_weight must be positive and finite")
        if not isinstance(self.enabled, bool):
            raise TypeError("Control enabled must be a boolean")


@dataclass(frozen=True)
class EvaluatedControl:
    result: ControlResult
    policy: ControlPolicy
    penalty_weight: float

    def __post_init__(self) -> None:
        if not isinstance(self.result, ControlResult):
            raise TypeError("Evaluated control result must be ControlResult")
        if self.policy not in ("soft", "hard"):
            raise ValueError("Control policy must be 'soft' or 'hard'")
        if not np.isfinite(self.penalty_weight) or self.penalty_weight <= 0:
            raise ValueError("Control penalty_weight must be positive and finite")

    @property
    def weighted_violation(self) -> float:
        return self.penalty_weight * self.result.violation

    @property
    def weighted_preference_penalty(self) -> float:
        return self.penalty_weight * self.result.preference_penalty