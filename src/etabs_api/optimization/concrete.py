from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

import numpy as np


@dataclass(frozen=True)
class DiscreteVariable:
    name: str
    choices: tuple[Any, ...]

    def __post_init__(self) -> None:
        if not self.name:
            raise ValueError("Variable name cannot be empty")
        if not self.choices:
            raise ValueError(f"Variable {self.name!r} must define at least one choice")


@dataclass(frozen=True)
class DesignSpace:
    variables: tuple[DiscreteVariable, ...]

    def __post_init__(self) -> None:
        names = [variable.name for variable in self.variables]
        if not names:
            raise ValueError("Design space must contain at least one variable")
        if len(names) != len(set(names)):
            raise ValueError("Design variable names must be unique")

    @property
    def lower_bound(self) -> np.ndarray:
        return np.zeros(len(self.variables), dtype=float)

    @property
    def upper_bound(self) -> np.ndarray:
        return np.array([len(variable.choices) - 1 for variable in self.variables], dtype=float)

    def repair(self, candidate: Sequence[float]) -> np.ndarray:
        values = np.asarray(candidate, dtype=float)
        if values.shape != (len(self.variables),):
            raise ValueError("Candidate size does not match the design space")
        return np.clip(np.rint(values), self.lower_bound, self.upper_bound)

    def decode(self, candidate: Sequence[float]) -> dict[str, Any]:
        repaired = self.repair(candidate).astype(int)
        return {
            variable.name: variable.choices[index]
            for variable, index in zip(self.variables, repaired)
        }


@dataclass(frozen=True)
class ConcreteMemberGroup:
    name: str
    member_type: str
    section_sizes: tuple[tuple[float, float], ...]
    longitudinal_diameters: tuple[int, ...] = ()
    tie_diameters: tuple[int, ...] = ()

    def __post_init__(self) -> None:
        if self.member_type not in ("beam", "column"):
            raise ValueError("member_type must be 'beam' or 'column'")
        if not self.section_sizes:
            raise ValueError(f"Member group {self.name!r} must define section sizes")
        if any(depth <= 0 or width <= 0 for depth, width in self.section_sizes):
            raise ValueError("Section dimensions must be positive")


@dataclass(frozen=True)
class ControlLimits:
    drift_ratio: float = 1.0
    torsion_ratio: float = 1.2
    joint_shear_ratio: float = 1.0
    column_pmm_ratio: float = 1.0

    def __post_init__(self) -> None:
        if min(
            self.drift_ratio,
            self.torsion_ratio,
            self.joint_shear_ratio,
            self.column_pmm_ratio,
        ) <= 0:
            raise ValueError("Control limits must be positive")


@dataclass(frozen=True)
class ObjectiveWeights:
    rebar: float = 1.0
    concrete: float = 0.0

    def __post_init__(self) -> None:
        if self.rebar < 0 or self.concrete < 0:
            raise ValueError("Objective weights cannot be negative")
        if self.rebar == 0 and self.concrete == 0:
            raise ValueError("At least one objective weight must be positive")


@dataclass(frozen=True)
class ConcreteOptimizationConfig:
    member_groups: tuple[ConcreteMemberGroup, ...]
    controls: ControlLimits = field(default_factory=ControlLimits)
    objective_weights: ObjectiveWeights = field(default_factory=ObjectiveWeights)
    penalty_multiplier: float = 1000.0
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        names = [group.name for group in self.member_groups]
        if not names:
            raise ValueError("At least one concrete member group is required")
        if len(names) != len(set(names)):
            raise ValueError("Concrete member group names must be unique")
        if self.penalty_multiplier <= 0:
            raise ValueError("penalty_multiplier must be positive")

    def design_space(self) -> DesignSpace:
        variables = []
        for group in self.member_groups:
            variables.append(DiscreteVariable(f"{group.name}.section", group.section_sizes))
            if group.longitudinal_diameters:
                variables.append(
                    DiscreteVariable(f"{group.name}.longitudinal_diameter", group.longitudinal_diameters)
                )
            if group.tie_diameters:
                variables.append(DiscreteVariable(f"{group.name}.tie_diameter", group.tie_diameters))
        return DesignSpace(tuple(variables))