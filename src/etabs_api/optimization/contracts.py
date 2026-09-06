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
class ControlConfiguration:
    """GUI-facing settings for one named control callback."""

    name: str
    enabled: bool = True
    policy: ControlPolicy = "soft"
    penalty_weight: float = 1.0
    order: int = 0
    label: str = ""
    category: str = "structural"
    description: str = ""
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.name:
            raise ValueError("Control configuration name cannot be empty")
        if not isinstance(self.enabled, bool):
            raise TypeError("Control configuration enabled must be a boolean")
        if self.policy not in ("soft", "hard"):
            raise ValueError("Control configuration policy must be 'soft' or 'hard'")
        if not np.isfinite(self.penalty_weight) or self.penalty_weight <= 0:
            raise ValueError("Control configuration penalty_weight must be positive and finite")
        if not isinstance(self.order, Integral) or isinstance(self.order, bool):
            raise TypeError("Control configuration order must be an integer")
        if not self.category:
            raise ValueError("Control configuration category cannot be empty")

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "enabled": self.enabled,
            "policy": self.policy,
            "penalty_weight": self.penalty_weight,
            "order": self.order,
            "label": self.label,
            "category": self.category,
            "description": self.description,
            "parameters": dict(self.parameters),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ControlConfiguration":
        return cls(
            name=str(data["name"]),
            enabled=bool(data.get("enabled", True)),
            policy=data.get("policy", "soft"),
            penalty_weight=float(data.get("penalty_weight", 1.0)),
            order=int(data.get("order", 0)),
            label=str(data.get("label", "")),
            category=str(data.get("category", "structural")),
            description=str(data.get("description", "")),
            parameters=dict(data.get("parameters", {})),
        )

    def bind(self, callback: ControlCallback) -> "ControlSpec":
        return ControlSpec(
            name=self.name,
            callback=callback,
            policy=self.policy,
            penalty_weight=self.penalty_weight,
            enabled=self.enabled,
        )


@dataclass(frozen=True)
class ControlSetup:
    """Validated, serializable control settings ready to bind to callbacks."""

    controls: tuple[ControlConfiguration, ...]
    fail_fast_hard_controls: bool = False

    def __post_init__(self) -> None:
        normalized = tuple(self.controls)
        object.__setattr__(self, "controls", normalized)
        if not isinstance(self.fail_fast_hard_controls, bool):
            raise TypeError("fail_fast_hard_controls must be a boolean")
        names = [control.name for control in normalized]
        if len(names) != len(set(names)):
            raise ValueError("Control configuration names must be unique")
        if not all(isinstance(control, ControlConfiguration) for control in normalized):
            raise TypeError("Control setup entries must be ControlConfiguration instances")

    @property
    def ordered_controls(self) -> tuple[ControlConfiguration, ...]:
        return tuple(sorted(self.controls, key=lambda control: (control.order, control.name)))

    def bind(self, callbacks: Mapping[str, ControlCallback]) -> tuple["ControlSpec", ...]:
        missing = [control.name for control in self.controls if control.name not in callbacks]
        if missing:
            raise KeyError(f"Missing callbacks for controls: {missing}")
        return tuple(
            control.bind(callbacks[control.name])
            for control in self.ordered_controls
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "controls": [control.to_dict() for control in self.controls],
            "fail_fast_hard_controls": self.fail_fast_hard_controls,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ControlSetup":
        return cls(
            controls=tuple(
                ControlConfiguration.from_dict(item)
                for item in data.get("controls", ())
            ),
            fail_fast_hard_controls=bool(data.get("fail_fast_hard_controls", False)),
        )


DEFAULT_CONTROL_CONFIGURATIONS = (
    ControlConfiguration(
        name="design_results",
        policy="hard",
        order=10,
        label="Design Results",
        category="design",
        description="Reject candidates with missing or failed design summaries.",
    ),
    ControlConfiguration(
        name="column_pmm",
        policy="hard",
        order=20,
        label="Column PMM",
        category="design",
        description="Check the maximum column axial-force and moment ratio.",
    ),
    ControlConfiguration(
        name="joint_shear",
        policy="hard",
        order=30,
        label="Joint Shear",
        category="structural",
        description="Check beam-column joint shear ratios.",
    ),
    ControlConfiguration(
        name="drift",
        policy="hard",
        order=40,
        label="Drift",
        category="structural",
        description="Check story drift ratios.",
    ),
    ControlConfiguration(
        name="torsion",
        policy="soft",
        penalty_weight=2.0,
        order=50,
        label="Torsion",
        category="structural",
        description="Penalize torsional irregularity ratios.",
    ),
)


def default_control_setup(*, fail_fast_hard_controls: bool = False) -> ControlSetup:
    return ControlSetup(
        controls=DEFAULT_CONTROL_CONFIGURATIONS,
        fail_fast_hard_controls=fail_fast_hard_controls,
    )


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