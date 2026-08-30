from __future__ import annotations

from dataclasses import dataclass, field
from itertools import product
from typing import Any, Callable, Iterable, Mapping, Optional, Sequence, Union

import numpy as np


CandidateValues = Union[Sequence[float], np.ndarray]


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

    def repair(self, candidate: CandidateValues) -> np.ndarray:
        values = np.asarray(candidate, dtype=float)
        if values.shape != (len(self.variables),):
            raise ValueError("Candidate size does not match the design space")
        return np.clip(np.rint(values), self.lower_bound, self.upper_bound)

    def decode(self, candidate: CandidateValues) -> dict[str, Any]:
        repaired = self.repair(candidate).astype(int)
        return {
            variable.name: variable.choices[index]
            for variable, index in zip(self.variables, repaired)
        }


COMMON_CONCRETE_PROPERTIES = frozenset({
    "width",
    "height",
    "concrete_fc",
    "rebar_fy",
})
COLUMN_ONLY_PROPERTIES = frozenset({
    "longitudinal_bar_size",
    "bars_2dir",
    "bars_3dir",
})
CONCRETE_PROPERTIES = COMMON_CONCRETE_PROPERTIES | COLUMN_ONLY_PROPERTIES


class ConditionalParameterError(ValueError):
    """Raised when a conditional design repair cannot produce a valid candidate."""


ConditionalRepair = Callable[["GroupedDesignSpace", np.ndarray], CandidateValues]


@dataclass(frozen=True)
class ConditionalParameter:
    name: str
    repair: ConditionalRepair

    def __post_init__(self) -> None:
        if not self.name:
            raise ValueError("Conditional parameter name cannot be empty")
        if not callable(self.repair):
            raise TypeError("Conditional parameter repair must be callable")


@dataclass(frozen=True)
class MemberCheckExclusions:
    """Skip a subject member from a whole conditional rule or from named checks."""

    members: Iterable[str] = frozenset()
    by_check: Mapping[str, Iterable[str]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "members", frozenset(str(member) for member in self.members))
        normalized = {
            str(check_name): frozenset(str(member) for member in members)
            for check_name, members in self.by_check.items()
        }
        object.__setattr__(self, "by_check", normalized)

    def is_excluded(self, member_name: str, check_name: str) -> bool:
        member_name = str(member_name)
        if member_name in self.members:
            return True
        return member_name in self.by_check.get(str(check_name), frozenset())


def _validate_property_name(property_name: str) -> None:
    if property_name not in CONCRETE_PROPERTIES:
        raise ValueError(f"Unsupported concrete property {property_name!r}")


def _validate_property_value(property_name: str, value: Any) -> None:
    if property_name in COMMON_CONCRETE_PROPERTIES:
        if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
            raise ValueError(f"{property_name} choices must be positive numbers")
    elif property_name in ("bars_2dir", "bars_3dir"):
        if not isinstance(value, int) or isinstance(value, bool) or value < 2:
            raise ValueError(f"{property_name} choices must be integers greater than or equal to 2")
    elif property_name == "longitudinal_bar_size":
        if not isinstance(value, (str, int, float)) or isinstance(value, bool):
            raise ValueError("longitudinal_bar_size choices must be bar names or positive sizes")
        if isinstance(value, (int, float)) and value <= 0:
            raise ValueError("longitudinal_bar_size choices must be bar names or positive sizes")


@dataclass(frozen=True)
class ConcreteMember:
    name: str
    member_type: str
    defaults: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.name:
            raise ValueError("Concrete member name cannot be empty")
        if self.member_type not in ("beam", "column"):
            raise ValueError("member_type must be 'beam' or 'column'")
        for property_name, value in self.defaults.items():
            _validate_property_name(property_name)
            if self.member_type == "beam" and property_name in COLUMN_ONLY_PROPERTIES:
                raise ValueError(f"Property {property_name!r} is only valid for columns")
            _validate_property_value(property_name, value)


@dataclass(frozen=True)
class PropertyGroup:
    name: str
    members: tuple[str, ...]
    properties: Mapping[str, tuple[Any, ...]]
    allowed_combination_parameters: tuple[str, ...] = ()
    allowed_combinations: tuple[tuple[Any, ...], ...] | None = None
    _choices: tuple[tuple[Any, ...], ...] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if not self.name:
            raise ValueError("Property group name cannot be empty")
        if not self.members:
            raise ValueError(f"Property group {self.name!r} must contain members")
        if len(self.members) != len(set(self.members)):
            raise ValueError(f"Property group {self.name!r} contains duplicate members")
        if not self.properties:
            raise ValueError(f"Property group {self.name!r} must define properties")
        for property_name, choices in self.properties.items():
            _validate_property_name(property_name)
            if not choices:
                raise ValueError(
                    f"Property {property_name!r} in group {self.name!r} must define choices"
                )
            for value in choices:
                _validate_property_value(property_name, value)
        if len(self.allowed_combination_parameters) != len(set(self.allowed_combination_parameters)):
            raise ValueError("allowed_combination_parameters must be unique")
        if self.allowed_combinations and not self.allowed_combination_parameters:
            raise ValueError(
                "allowed_combination_parameters must be defined when allowed_combinations is used"
            )
        if self.allowed_combination_parameters and not self.allowed_combinations:
            raise ValueError(
                "allowed_combinations must be defined when allowed_combination_parameters is used"
            )
        parameter_names = set(self.allowed_combination_parameters)
        property_names = set(self.properties)
        if self.allowed_combination_parameters and parameter_names != property_names:
            missing = sorted(property_names - parameter_names)
            extra = sorted(parameter_names - property_names)
            raise ValueError(
                f"allowed_combination_parameters in {self.name!r} must contain exactly the "
                f"group properties; missing={missing}, extra={extra}"
            )
        for combination in self.allowed_combinations or ():
            if len(combination) != len(self.allowed_combination_parameters):
                raise ValueError(
                    f"Each allowed combination in {self.name!r} must match the number of "
                    "allowed_combination_parameters"
                )
            for property_name, value in zip(self.allowed_combination_parameters, combination):
                choices = self.properties[property_name]
                if value not in choices:
                    raise ValueError(
                        f"Value {value!r} in allowed combinations is not a choice for "
                        f"property {property_name!r}"
                    )
        if self.allowed_combinations:
            parameter_indexes = {
                property_name: index
                for index, property_name in enumerate(self.allowed_combination_parameters)
            }
            choices = tuple(
                tuple(
                    combination[parameter_indexes[property_name]]
                    for property_name in self.properties
                )
                for combination in self.allowed_combinations
            )
        else:
            choices = tuple(product(*self.properties.values()))
        object.__setattr__(self, "_choices", choices)

    @property
    def choices(self) -> tuple[tuple[Any, ...], ...]:
        return self._choices



@dataclass(frozen=True)
class GroupedDesignSpace:
    members: tuple[ConcreteMember, ...]
    groups: tuple[PropertyGroup, ...]
    conditional_parameters: tuple[ConditionalParameter, ...] = ()
    _variables: tuple[DiscreteVariable, ...] = field(init=False, repr=False, compare=False)
    _lower_bound: np.ndarray = field(init=False, repr=False, compare=False)
    _upper_bound: np.ndarray = field(init=False, repr=False, compare=False)
    _group_indexes: Mapping[tuple[str, str], int] = field(
        init=False,
        repr=False,
        compare=False,
    )
    _repair_cache: dict[tuple[int, ...], np.ndarray] = field(
        init=False,
        repr=False,
        compare=False,
        default_factory=dict,
    )

    def __post_init__(self) -> None:
        member_names = [member.name for member in self.members]
        if not member_names:
            raise ValueError("Grouped design space must contain members")
        if len(member_names) != len(set(member_names)):
            raise ValueError("Concrete member names must be unique")
        group_names = [group.name for group in self.groups]
        if not group_names:
            raise ValueError("Grouped design space must contain property groups")
        if len(group_names) != len(set(group_names)):
            raise ValueError("Property group names must be unique")
        conditional_names = [parameter.name for parameter in self.conditional_parameters]
        if len(conditional_names) != len(set(conditional_names)):
            raise ValueError("Conditional parameter names must be unique")

        members_by_name = {member.name: member for member in self.members}
        owners = {}
        group_indexes = {}
        for group_index, group in enumerate(self.groups):
            for member_name in group.members:
                if member_name not in members_by_name:
                    raise ValueError(
                        f"Property group {group.name!r} references unknown member {member_name!r}"
                    )
                member = members_by_name[member_name]
                for property_name in group.properties:
                    if member.member_type == "beam" and property_name in COLUMN_ONLY_PROPERTIES:
                        raise ValueError(f"Property {property_name!r} is only valid for columns")
                    ownership_key = (member_name, property_name)
                    if ownership_key in owners:
                        raise ValueError(
                            f"Member {member_name!r} property {property_name!r} is controlled "
                            f"by both {owners[ownership_key]!r} and {group.name!r}"
                        )
                    owners[ownership_key] = group.name
                    group_indexes[ownership_key] = group_index
        variables = tuple(DiscreteVariable(group.name, group.choices) for group in self.groups)
        lower_bound = np.zeros(len(self.groups), dtype=float)
        upper_bound = np.array([len(group.choices) - 1 for group in self.groups], dtype=float)
        lower_bound.setflags(write=False)
        upper_bound.setflags(write=False)
        object.__setattr__(self, "_variables", variables)
        object.__setattr__(self, "_lower_bound", lower_bound)
        object.__setattr__(self, "_upper_bound", upper_bound)
        object.__setattr__(self, "_group_indexes", group_indexes)

    @property
    def variables(self) -> tuple[DiscreteVariable, ...]:
        return self._variables

    @property
    def lower_bound(self) -> np.ndarray:
        return self._lower_bound

    @property
    def upper_bound(self) -> np.ndarray:
        return self._upper_bound

    def group_index_for(self, member_name: str, property_name: str) -> Optional[int]:
        return self._group_indexes.get((member_name, property_name))

    def clear_repair_cache(self) -> None:
        self._repair_cache.clear()

    def decode_repaired(self, candidate: CandidateValues) -> dict[str, dict[str, Any]]:
        indexes = np.asarray(candidate, dtype=int)
        if indexes.shape != (len(self.groups),):
            raise ValueError("Candidate size does not match the grouped design space")
        design = {
            member.name: {
                "member_type": member.member_type,
                **dict(member.defaults),
            }
            for member in self.members
        }
        for group, choice_index in zip(self.groups, indexes):
            choice = group.choices[int(choice_index)]
            assignments = tuple(zip(group.properties, choice))
            for member_name in group.members:
                design[member_name].update(assignments)
        return design

    def repair(self, candidate: CandidateValues) -> np.ndarray:
        values = np.asarray(candidate, dtype=float)
        if values.shape != (len(self.groups),):
            raise ValueError("Candidate size does not match the grouped design space")
        repaired = np.clip(np.rint(values), self.lower_bound, self.upper_bound)
        if not self.conditional_parameters:
            return repaired
        input_key = tuple(int(value) for value in repaired)
        cached = self._repair_cache.get(input_key)
        if cached is not None:
            return cached.copy()

        seen = set()
        max_passes = max(10, len(self.conditional_parameters) * len(self.groups) * 2)
        for _ in range(max_passes):
            key = tuple(int(value) for value in repaired)
            if key in seen:
                raise ConditionalParameterError("Conditional parameter repairs did not converge")
            seen.add(key)
            previous = repaired.copy()
            for parameter in self.conditional_parameters:
                try:
                    result = np.asarray(parameter.repair(self, repaired.copy()), dtype=float)
                except ConditionalParameterError:
                    raise
                except Exception as error:
                    raise ConditionalParameterError(
                        f"Conditional parameter {parameter.name!r} failed"
                    ) from error
                if result.shape != repaired.shape:
                    raise ConditionalParameterError(
                        f"Conditional parameter {parameter.name!r} must preserve candidate shape"
                    )
                if not np.all(np.isfinite(result)):
                    raise ConditionalParameterError(
                        f"Conditional parameter {parameter.name!r} returned non-finite values"
                    )
                rounded = np.rint(result)
                if not np.array_equal(result, rounded):
                    raise ConditionalParameterError(
                        f"Conditional parameter {parameter.name!r} must return discrete indexes"
                    )
                if np.any(rounded < self.lower_bound) or np.any(rounded > self.upper_bound):
                    raise ConditionalParameterError(
                        f"Conditional parameter {parameter.name!r} returned indexes outside bounds"
                    )
                repaired = rounded
            if np.array_equal(repaired, previous):
                cached_repair = repaired.copy()
                cached_repair.setflags(write=False)
                self._repair_cache[input_key] = cached_repair
                return repaired
        raise ConditionalParameterError("Conditional parameter repairs exceeded the pass limit")

    def decode(self, candidate: CandidateValues) -> dict[str, dict[str, Any]]:
        repaired = self.repair(candidate).astype(int)
        return self.decode_repaired(repaired)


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


@dataclass(frozen=True)
class GroupedConcreteOptimizationConfig:
    members: tuple[ConcreteMember, ...]
    property_groups: tuple[PropertyGroup, ...]
    controls: ControlLimits = field(default_factory=ControlLimits)
    objective_weights: ObjectiveWeights = field(default_factory=ObjectiveWeights)
    penalty_multiplier: float = 1000.0
    metadata: Mapping[str, Any] = field(default_factory=dict)
    conditional_parameters: tuple[ConditionalParameter, ...] = ()

    def __post_init__(self) -> None:
        if self.penalty_multiplier <= 0:
            raise ValueError("penalty_multiplier must be positive")
        design_space = GroupedDesignSpace(
            self.members,
            self.property_groups,
            self.conditional_parameters,
        )
        if self.conditional_parameters:
            design_space.repair(design_space.lower_bound)

    def design_space(self) -> GroupedDesignSpace:
        return GroupedDesignSpace(
            self.members,
            self.property_groups,
            self.conditional_parameters,
        )


ConcreteOptimizationConfiguration = Union[
    ConcreteOptimizationConfig,
    GroupedConcreteOptimizationConfig,
]
ConcreteDesignSpace = Union[DesignSpace, GroupedDesignSpace]