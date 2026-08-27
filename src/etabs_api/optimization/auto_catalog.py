"""Derive optimization ``ConcreteMember``/``PropertyGroup`` catalogs from an
already-modeled ETABS file, expanding each current section/rebar/material
value by a configurable tolerance instead of requiring hand-authored
``PropertyGroup`` literals.

Workflow: :func:`read_current_member_properties` (ETABS reads) ->
:func:`expand_property_catalogs` (pure, produces an editable dict) -> hand
edit if desired -> :func:`build_property_groups_from_catalog` (pure). The
``generate_editable_catalog``/``build_property_groups_from_catalog_file``
helpers persist the editable dict as JSON between the two stages.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence, Union, cast

from .concrete import ConcreteMember, PropertyGroup
from .rebar_sizes import STANDARD_BAR_SIZES_MM, bar_size_from_area

Number = Union[int, float]

DEFAULT_BAR_SIZE_CATALOG: tuple[int, ...] = STANDARD_BAR_SIZES_MM
DEFAULT_CONCRETE_FC_CATALOG: tuple[int, ...] = (20, 25, 30, 35, 40, 45, 50)
DEFAULT_REBAR_FY_CATALOG: tuple[int, ...] = (300, 340, 400, 500)

_DIMENSION_PROPERTIES = ("width", "height")
_CATALOG_PROPERTIES = ("longitudinal_bar_size", "concrete_fc", "rebar_fy")
_FIXED_PROPERTIES = ("bars_2dir", "bars_3dir")

_TOLERANCE_NAME_BY_MEMBER_PROPERTY = {
    ("beam", "width"): "beam_width",
    ("beam", "height"): "beam_height",
    ("column", "width"): "column_width",
    ("column", "height"): "column_height",
}


@dataclass(frozen=True)
class StepTolerance:
    """± ``levels`` neighbors spaced by ``step`` around the current value."""

    step: float = 50.0
    levels: int = 1
    enabled: bool = True

    def __post_init__(self) -> None:
        if self.step <= 0:
            raise ValueError("step must be positive")
        if self.levels < 1:
            raise ValueError("levels must be at least 1")


@dataclass(frozen=True)
class CatalogTolerance:
    """± ``levels`` catalog neighbors around the entry nearest the current value."""

    catalog: tuple[Number, ...] = ()
    levels: int = 1
    enabled: bool = True

    def __post_init__(self) -> None:
        if self.enabled and not self.catalog:
            raise ValueError("catalog must be non-empty when enabled")
        if self.catalog:
            if len(self.catalog) != len(set(self.catalog)):
                raise ValueError("catalog values must be unique")
            if list(self.catalog) != sorted(self.catalog):
                raise ValueError("catalog must be sorted ascending")
        if self.levels < 1:
            raise ValueError("levels must be at least 1")


@dataclass(frozen=True)
class AutoCatalogConfig:
    column_width: StepTolerance = field(default_factory=StepTolerance)
    column_height: StepTolerance = field(default_factory=StepTolerance)
    beam_width: StepTolerance = field(default_factory=StepTolerance)
    beam_height: StepTolerance = field(default_factory=StepTolerance)
    longitudinal_bar_size: CatalogTolerance = field(
        default_factory=lambda: CatalogTolerance(catalog=DEFAULT_BAR_SIZE_CATALOG)
    )
    concrete_fc: CatalogTolerance = field(
        default_factory=lambda: CatalogTolerance(catalog=DEFAULT_CONCRETE_FC_CATALOG)
    )
    # Steel (rebar) yield strength is read as-is by default; opt in to vary it.
    rebar_fy: CatalogTolerance = field(
        default_factory=lambda: CatalogTolerance(catalog=DEFAULT_REBAR_FY_CATALOG, enabled=False)
    )


# ---------------------------------------------------------------------------
# Phase A: read current model state
# ---------------------------------------------------------------------------

def read_current_member_properties(
    etabs: Any,
    beam_names: Sequence[str] | None = None,
    column_names: Sequence[str] | None = None,
) -> dict[str, dict[str, dict[str, Any]]]:
    """Read current section/rebar/material values for beams and columns.

    ``beam_names``/``column_names`` default to every concrete beam/column in
    the model (via ``FrameObj.get_beams_columns``) when omitted.
    """
    if beam_names is None or column_names is None:
        auto_beams, auto_columns = etabs.frame_obj.get_beams_columns(type_=2)
        if beam_names is None:
            beam_names = auto_beams
        if column_names is None:
            column_names = auto_columns
    resolved_beam_names = cast(Sequence[str], beam_names)
    resolved_column_names = cast(Sequence[str], column_names)
    etabs.set_current_unit('N', 'mm')
    sap_model = etabs.SapModel
    return {
        "beams": {
            name: _read_beam_properties(etabs, sap_model, name) for name in resolved_beam_names
        },
        "columns": {
            name: _read_column_properties(etabs, sap_model, name) for name in resolved_column_names
        },
    }


def _section_name(sap_model: Any, member_name: str) -> str:
    return sap_model.FrameObj.GetSection(member_name)[0]


def _resolve_bar_size(etabs: Any, rebar_name: str) -> int:
    # Bar names ("#8", "8M", "8d", ...) are unreliable; derive size from area.
    if etabs.software == "SAP2000":
        area = etabs.SapModel.PropRebar.GetProp(rebar_name)[2]
    else:
        area = etabs.SapModel.PropRebar.GetRebarProps(rebar_name)[0]
    return bar_size_from_area(float(area))


def _read_beam_properties(etabs: Any, sap_model: Any, member_name: str) -> dict[str, Any]:
    section = _section_name(sap_model, member_name)
    _, material, height, width, *_ = etabs.prop_frame.get_rectangle(section)
    rebar_material = etabs.prop_frame.get_rebar_beam(section)[0]
    fy, _ = etabs.material.get_rebar_fy_fu(rebar_material)
    return {
        "section": section,
        "width": float(width),
        "height": float(height),
        "concrete_fc": float(etabs.material.get_fc(material)),
        "rebar_fy": float(fy),
    }


def _read_column_properties(etabs: Any, sap_model: Any, member_name: str) -> dict[str, Any]:
    section = _section_name(sap_model, member_name)
    _, material, height, width, *_ = etabs.prop_frame.get_rectangle(section)
    rebar = etabs.prop_frame.get_rebar_column(section)
    fy, _ = etabs.material.get_rebar_fy_fu(rebar[0])
    return {
        "section": section,
        "width": float(width),
        "height": float(height),
        "concrete_fc": float(etabs.material.get_fc(material)),
        "rebar_fy": float(fy),
        "longitudinal_bar_size": _resolve_bar_size(etabs, rebar[8]),
        "bars_3dir": int(rebar[6]),
        "bars_2dir": int(rebar[7]),
    }


# ---------------------------------------------------------------------------
# Phase B: tolerance expansion (pure, no ETABS calls)
# ---------------------------------------------------------------------------

def _expand_step(current: float, tolerance: StepTolerance) -> tuple[float, ...]:
    step = tolerance.step
    baseline = round(current / step) * step
    choices = {baseline + k * step for k in range(-tolerance.levels, tolerance.levels + 1)}
    choices.add(current)
    return tuple(sorted(value for value in choices if value > 0))


def _expand_catalog(current: Number, tolerance: CatalogTolerance) -> tuple[Number, ...]:
    catalog = tolerance.catalog
    nearest_index = min(range(len(catalog)), key=lambda i: abs(catalog[i] - current))
    low = max(0, nearest_index - tolerance.levels)
    high = min(len(catalog), nearest_index + tolerance.levels + 1)
    return tuple(catalog[low:high])


def _expand_member(
    values: Mapping[str, Any],
    config: AutoCatalogConfig,
    member_type: str,
) -> dict[str, dict[str, Any]]:
    expanded: dict[str, dict[str, Any]] = {}
    for property_name, current in values.items():
        if property_name == "section":
            continue
        if property_name in _FIXED_PROPERTIES:
            expanded[property_name] = {"enabled": False, "choices": [current]}
            continue
        if property_name in _DIMENSION_PROPERTIES:
            tolerance_name = _TOLERANCE_NAME_BY_MEMBER_PROPERTY[(member_type, property_name)]
            step_tolerance: StepTolerance = getattr(config, tolerance_name)
            if step_tolerance.enabled:
                expanded[property_name] = {
                    "enabled": True,
                    "choices": list(_expand_step(current, step_tolerance)),
                }
            else:
                expanded[property_name] = {"enabled": False, "choices": [current]}
        elif property_name in _CATALOG_PROPERTIES:
            catalog_tolerance: CatalogTolerance = getattr(config, property_name)
            if catalog_tolerance.enabled:
                expanded[property_name] = {
                    "enabled": True,
                    "choices": list(_expand_catalog(current, catalog_tolerance)),
                }
            else:
                expanded[property_name] = {"enabled": False, "choices": [current]}
        else:
            expanded[property_name] = {"enabled": False, "choices": [current]}
    return expanded


def expand_property_catalogs(
    current_properties: Mapping[str, Mapping[str, Mapping[str, Any]]],
    config: AutoCatalogConfig = AutoCatalogConfig(),
) -> dict[str, dict[str, dict[str, dict[str, Any]]]]:
    """Expand each property's current value into an editable choice list.

    Output shape (JSON-serializable, meant to be hand-edited):
    ``{"beams": {name: {property: {"enabled": bool, "choices": [...]}}}, "columns": {...}}``.
    """
    return {
        "beams": {
            name: _expand_member(values, config, member_type="beam")
            for name, values in current_properties.get("beams", {}).items()
        },
        "columns": {
            name: _expand_member(values, config, member_type="column")
            for name, values in current_properties.get("columns", {}).items()
        },
    }


# ---------------------------------------------------------------------------
# Phase C: build ConcreteMember/PropertyGroup objects (pure, no ETABS calls)
# ---------------------------------------------------------------------------

def build_property_groups_from_catalog(
    expanded: Mapping[str, Mapping[str, Mapping[str, Mapping[str, Any]]]],
) -> tuple[tuple[ConcreteMember, ...], tuple[PropertyGroup, ...]]:
    """Convert an (optionally hand-edited) expanded catalog into optimization objects.

    Members sharing an identical set of enabled property choices are merged
    into one ``PropertyGroup`` to keep the discrete design space small.
    """
    members: list[ConcreteMember] = []
    groups: list[PropertyGroup] = []
    empty_section: Mapping[str, Mapping[str, Mapping[str, Any]]] = {}
    for member_type, section_key in (("beam", "beams"), ("column", "columns")):
        buckets: dict[tuple[tuple[str, tuple[Any, ...]], ...], list[str]] = {}
        for name, properties in expanded.get(section_key, empty_section).items():
            defaults: dict[str, Any] = {}
            variable: dict[str, tuple[Any, ...]] = {}
            for property_name, spec in properties.items():
                choices: tuple[Any, ...] = tuple(spec["choices"])
                if not choices:
                    raise ValueError(
                        f"Property {property_name!r} for member {name!r} has no choices"
                    )
                is_variable = bool(spec.get("enabled", False)) and len(choices) > 1
                if is_variable:
                    variable[property_name] = choices
                else:
                    # Pyright over-narrows `choices` via the len() check above.
                    defaults[property_name] = cast(tuple[Any, ...], choices)[0]
            members.append(ConcreteMember(name=name, member_type=member_type, defaults=defaults))
            key = tuple(sorted(variable.items()))
            buckets.setdefault(key, []).append(name)
        for index, (key, member_names) in enumerate(buckets.items()):
            if not key:
                continue
            groups.append(
                PropertyGroup(
                    name=f"auto_{member_type}_{index}",
                    members=tuple(member_names),
                    properties=dict(key),
                )
            )
    return tuple(members), tuple(groups)


# ---------------------------------------------------------------------------
# Phase D: persistence helpers
# ---------------------------------------------------------------------------

def generate_editable_catalog(
    etabs: Any,
    beam_names: Sequence[str] | None = None,
    column_names: Sequence[str] | None = None,
    config: AutoCatalogConfig = AutoCatalogConfig(),
    json_path: Union[str, Path, None] = None,
) -> Path:
    """Read the model, expand tolerances, and save the editable catalog as JSON."""
    current = read_current_member_properties(etabs, beam_names, column_names)
    expanded = expand_property_catalogs(current, config)
    resolved_path = Path(json_path) if json_path is not None else Path(
        etabs.get_json_file_path_for_table_results('auto_catalog.json')
    )
    with open(resolved_path, 'w', encoding='utf-8') as handle:
        json.dump(expanded, handle, indent=2, ensure_ascii=False)
    return resolved_path


def build_property_groups_from_catalog_file(
    json_path: Union[str, Path],
) -> tuple[tuple[ConcreteMember, ...], tuple[PropertyGroup, ...]]:
    """Load a (possibly hand-edited) catalog JSON and build optimization objects."""
    with open(json_path, 'r', encoding='utf-8') as handle:
        expanded = json.load(handle)
    return build_property_groups_from_catalog(expanded)
