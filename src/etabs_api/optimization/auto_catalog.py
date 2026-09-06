"""Derive optimization ``ConcreteMember``/``PropertyGroup`` catalogs from an
already-modeled ETABS file, expanding each current section/rebar/material
value by a configurable tolerance instead of requiring hand-authored
``PropertyGroup`` literals.

Workflow: :func:`read_current_member_properties` (ETABS reads) ->
:func:`expand_property_catalogs` (pure, produces an editable dict) -> hand
edit if desired -> :func:`build_property_groups_from_catalog` (pure). The
``generate_editable_catalog``/``build_property_groups_from_catalog_file``
helpers persist the editable dict as JSON between the two stages.

Phase E, :func:`make_auto_catalog_apply_design`, closes the loop by building
the ``apply_design`` callable ``ETABSConcreteEvaluator`` needs to turn a
decoded design (same shape as :meth:`GroupedDesignSpace.decode`) back into
real ETABS materials/sections, so a catalog built here can drive an actual
``run_concrete_optimization`` run without hand-written section-naming code.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence, Union, cast

from .concrete import ConcreteMember, PropertyGroup
from .rebar_sizes import STANDARD_BAR_SIZES_MM, bar_size_from_area
from ..prop_frame import resolve_corner_bar_size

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

class UnsupportedMemberSection(ValueError):
    """A member's section cannot be described by the auto-catalog variables."""


def read_current_member_properties(
    etabs: Any,
    beam_names: Sequence[str] | None = None,
    column_names: Sequence[str] | None = None,
    *,
    skip_unsupported: bool = False,
) -> dict[str, dict[str, dict[str, Any]]]:
    """Read current section/rebar/material values for beams and columns.

    ``beam_names``/``column_names`` default to every concrete beam/column in
    the model (via ``FrameObj.get_beams_columns``) when omitted.

    Only rectangular concrete sections can be described by the catalog
    variables; set ``skip_unsupported`` to drop other members instead of
    raising :class:`UnsupportedMemberSection`.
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
        "beams": _read_members(
            _read_beam_properties, etabs, sap_model, resolved_beam_names, skip_unsupported,
        ),
        "columns": _read_members(
            _read_column_properties, etabs, sap_model, resolved_column_names, skip_unsupported,
        ),
    }


def _read_members(
    reader: Callable[[Any, Any, str], dict[str, Any]],
    etabs: Any,
    sap_model: Any,
    member_names: Sequence[str],
    skip_unsupported: bool,
) -> dict[str, dict[str, Any]]:
    properties: dict[str, dict[str, Any]] = {}
    for name in member_names:
        try:
            properties[name] = reader(etabs, sap_model, name)
        except UnsupportedMemberSection:
            if not skip_unsupported:
                raise
    return properties


def _section_name(sap_model: Any, member_name: str) -> str:
    return sap_model.FrameObj.GetSection(member_name)[0]


def _read_rectangle(etabs: Any, section: str, member_name: str) -> tuple[str, float, float]:
    rectangle = etabs.prop_frame.get_rectangle(section)
    if rectangle is None:
        raise UnsupportedMemberSection(
            f"Member {member_name!r} uses section {section!r}, which ETABS did not return as a"
            " rectangular section. The auto catalog only supports rectangular concrete sections;"
            " pass skip_unsupported=True to ignore such members."
        )
    _, material, height, width, *_ = rectangle
    return material, float(height), float(width)


def _resolve_bar_size(etabs: Any, rebar_name: str) -> int:
    # Bar names ("#8", "8M", "8d", ...) are unreliable; derive size from area.
    if etabs.software == "SAP2000":
        area = etabs.SapModel.PropRebar.GetProp(rebar_name)[2]
    else:
        area = etabs.SapModel.PropRebar.GetRebarProps(rebar_name)[0]
    return bar_size_from_area(float(area))


def _read_beam_properties(etabs: Any, sap_model: Any, member_name: str) -> dict[str, Any]:
    section = _section_name(sap_model, member_name)
    material, height, width = _read_rectangle(etabs, section, member_name)
    rebar = etabs.prop_frame.get_rebar_beam(section)
    if rebar is None:
        raise UnsupportedMemberSection(
            f"Beam {member_name!r} uses section {section!r}, which has no concrete beam rebar"
            " data. Pass skip_unsupported=True to ignore such members."
        )
    fy, _ = etabs.material.get_rebar_fy_fu(rebar[0])
    return {
        "section": section,
        "width": width,
        "height": height,
        "concrete_fc": float(etabs.material.get_fc(material)),
        "rebar_fy": float(fy),
    }


def _read_column_properties(etabs: Any, sap_model: Any, member_name: str) -> dict[str, Any]:
    section = _section_name(sap_model, member_name)
    material, height, width = _read_rectangle(etabs, section, member_name)
    rebar = etabs.prop_frame.get_rebar_column(section)
    if rebar is None:
        raise UnsupportedMemberSection(
            f"Column {member_name!r} uses section {section!r}, which has no concrete column rebar"
            " data. Pass skip_unsupported=True to ignore such members."
        )
    fy, _ = etabs.material.get_rebar_fy_fu(rebar[0])
    return {
        "section": section,
        "width": width,
        "height": height,
        "concrete_fc": float(etabs.material.get_fc(material)),
        "rebar_fy": float(fy),
        "longitudinal_bar_size": _resolve_bar_size(etabs, rebar[8]),
        "bars_3dir": int(rebar[6]),
        "bars_2dir": int(rebar[7]),
    }


def read_current_concrete_design(
    etabs: Any,
    members: Sequence[ConcreteMember],
) -> dict[str, dict[str, Any]]:
    """Read the open model's current values as a decoded design mapping.

    The result matches :meth:`GroupedDesignSpace.decode` output so the model
    that is already open can be scored as a baseline case.
    """
    beam_names = [member.name for member in members if member.member_type == "beam"]
    column_names = [member.name for member in members if member.member_type == "column"]
    current = read_current_member_properties(etabs, beam_names, column_names)
    design: dict[str, dict[str, Any]] = {}
    for member_type, section_key in (("beam", "beams"), ("column", "columns")):
        for name, properties in current.get(section_key, {}).items():
            design[str(name)] = {
                "member_type": member_type,
                **{key: value for key, value in properties.items() if key != "section"},
            }
    missing = [member.name for member in members if member.name not in design]
    if missing:
        raise ValueError(f"ETABS did not return current properties for members: {missing}")
    return {member.name: design[member.name] for member in members}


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
    skip_unsupported: bool = False,
) -> Path:
    """Read the model, expand tolerances, and save the editable catalog as JSON."""
    current = read_current_member_properties(
        etabs, beam_names, column_names, skip_unsupported=skip_unsupported,
    )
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


# ---------------------------------------------------------------------------
# Phase E: apply a decoded catalog design back onto the ETABS model
# ---------------------------------------------------------------------------

ApplyDesign = Callable[[Any, Mapping[str, Mapping[str, Any]]], None]


@dataclass(frozen=True)
class AutoCatalogApplyDesignConfig:
    """Fixed detailing inputs needed to turn a decoded auto-catalog design into
    ETABS materials/sections.

    Only ``width``/``height``/``concrete_fc``/``rebar_fy`` (and, for columns,
    ``longitudinal_bar_size``/``bars_2dir``/``bars_3dir``) are optimization
    variables read by :func:`read_current_member_properties`. Ties, cover,
    and the corner-bar policy stay fixed project inputs, supplied here once.
    """

    tie_material: str
    tie_size: int
    tie_space: float
    cover: float
    rebar_fu_by_fy: Mapping[int, int] = field(default_factory=dict)
    default_fu_factor: float = 1.25
    concrete_name_prefix: str = "AUTO_C"
    rebar_name_prefix: str = "AUTO_FY"
    section_name_prefix: str = "AUTO"
    corner_bar_size_catalog: tuple[Number, ...] = ()
    use_next_corner_bar_size: bool = False

    def __post_init__(self) -> None:
        if not self.tie_material:
            raise ValueError("tie_material cannot be empty")
        if self.tie_size <= 0:
            raise ValueError("tie_size must be positive")
        if self.tie_space <= 0:
            raise ValueError("tie_space must be positive")
        if self.cover < 0:
            raise ValueError("cover cannot be negative")
        if not math.isfinite(self.default_fu_factor) or self.default_fu_factor <= 1:
            raise ValueError("default_fu_factor must be finite and greater than 1")
        for fy, fu in self.rebar_fu_by_fy.items():
            if not math.isfinite(fy) or fy <= 0 or not math.isfinite(fu) or fu <= 0:
                raise ValueError("rebar_fu_by_fy strengths must be positive and finite")
        if self.use_next_corner_bar_size and not self.corner_bar_size_catalog:
            raise ValueError(
                "corner_bar_size_catalog is required when use_next_corner_bar_size is enabled"
            )


def _ensure_concrete_material(
    etabs: Any,
    properties: Mapping[str, Any],
    config: AutoCatalogApplyDesignConfig,
    existing_materials: set[str],
) -> str:
    fc = properties["concrete_fc"]
    name = f"{config.concrete_name_prefix}{fc:g}"
    if name not in existing_materials:
        etabs.material.add_concrete(name, fc)
        existing_materials.add(name)
    return name


def _ensure_rebar_material(
    etabs: Any,
    properties: Mapping[str, Any],
    config: AutoCatalogApplyDesignConfig,
    existing_materials: set[str],
) -> str:
    fy = properties["rebar_fy"]
    name = f"{config.rebar_name_prefix}{fy:g}"
    if name not in existing_materials:
        fu = config.rebar_fu_by_fy.get(int(fy), fy * config.default_fu_factor)
        etabs.material.add_rebar(name, fy, fu)
        existing_materials.add(name)
    return name


def _beam_section_name(properties: Mapping[str, Any], config: AutoCatalogApplyDesignConfig) -> str:
    return "_".join((
        config.section_name_prefix, "B",
        f"W{properties['width']:g}", f"H{properties['height']:g}",
        f"FC{properties['concrete_fc']:g}", f"FY{properties['rebar_fy']:g}",
    ))


def _column_section_name(properties: Mapping[str, Any], config: AutoCatalogApplyDesignConfig) -> str:
    return "_".join((
        config.section_name_prefix, "C",
        f"W{properties['width']:g}", f"H{properties['height']:g}",
        f"FC{properties['concrete_fc']:g}", f"FY{properties['rebar_fy']:g}",
        f"N2{properties['bars_2dir']}", f"N3{properties['bars_3dir']}",
        f"D{properties['longitudinal_bar_size']:g}",
    ))


def _create_or_reuse_beam_section(
    etabs: Any,
    properties: Mapping[str, Any],
    concrete_name: str,
    rebar_name: str,
    config: AutoCatalogApplyDesignConfig,
    existing_sections: set[str],
) -> str:
    section_name = _beam_section_name(properties, config)
    if section_name not in existing_sections:
        created = etabs.prop_frame.create_concrete_beam(
            section_name, concrete_name, properties["height"], properties["width"],
            rebar_name, config.tie_material, config.cover,
        )
        if not created:
            raise RuntimeError(f"Could not create ETABS section {section_name!r}")
        existing_sections.add(section_name)
    return section_name


def _create_or_reuse_column_section(
    etabs: Any,
    properties: Mapping[str, Any],
    concrete_name: str,
    rebar_name: str,
    tie_bar_name: str,
    bar_size_names: Mapping[str, str],
    config: AutoCatalogApplyDesignConfig,
    existing_sections: set[str],
) -> str:
    section_name = _column_section_name(properties, config)
    if section_name in existing_sections:
        return section_name
    bar_size = properties["longitudinal_bar_size"]
    try:
        main_bar_name = bar_size_names[str(int(bar_size))]
    except KeyError as error:
        raise RuntimeError(
            f"ETABS model has no rebar property for diameter {bar_size}"
        ) from error
    corner_bar_name = main_bar_name
    if config.use_next_corner_bar_size:
        corner_bar_size = resolve_corner_bar_size(
            bar_size, config.corner_bar_size_catalog, use_next_corner_bar_size=True,
        )
        try:
            corner_bar_name = bar_size_names[str(int(corner_bar_size))]
        except KeyError as error:
            raise RuntimeError(
                f"ETABS model has no rebar property for corner diameter {corner_bar_size}"
            ) from error
    created = etabs.prop_frame.create_concrete_column(
        section_name, concrete_name, properties["height"], properties["width"],
        rebar_name, config.tie_material, config.cover,
        properties["bars_3dir"], properties["bars_2dir"], main_bar_name, tie_bar_name,
        tie_space=config.tie_space, corner_bar_size=corner_bar_name,
    )
    if not created:
        raise RuntimeError(f"Could not create ETABS section {section_name!r}")
    existing_sections.add(section_name)
    return section_name


def make_auto_catalog_apply_design(config: AutoCatalogApplyDesignConfig) -> ApplyDesign:
    """Build the ``apply_design`` callable ``ETABSConcreteEvaluator`` needs.

    Every candidate decoded from a catalog built by this module has a fixed,
    known shape (``member_type``, ``width``, ``height``, ``concrete_fc``,
    ``rebar_fy``, plus ``longitudinal_bar_size``/``bars_2dir``/``bars_3dir``
    for columns). This creates the matching concrete/rebar materials and
    beam/column section once per unique candidate value (reusing it on every
    later occurrence) and assigns it to each member.
    """

    def apply_design(etabs: Any, design: Mapping[str, Mapping[str, Any]]) -> None:
        existing_materials = set(etabs.material.get_name_list())
        existing_sections = set(etabs.prop_frame.get_name_list())
        _, _, bar_size_names = etabs.material.get_tie_main_rebar_all_sizes()
        try:
            tie_bar_name = bar_size_names[str(int(config.tie_size))]
        except KeyError as error:
            raise RuntimeError(
                f"ETABS model has no rebar property for tie diameter {config.tie_size}"
            ) from error

        for frame_name, properties in design.items():
            concrete_name = _ensure_concrete_material(etabs, properties, config, existing_materials)
            rebar_name = _ensure_rebar_material(etabs, properties, config, existing_materials)
            if properties["member_type"] == "beam":
                section_name = _create_or_reuse_beam_section(
                    etabs, properties, concrete_name, rebar_name, config, existing_sections,
                )
            else:
                section_name = _create_or_reuse_column_section(
                    etabs, properties, concrete_name, rebar_name, tie_bar_name, bar_size_names,
                    config, existing_sections,
                )
            result = etabs.SapModel.FrameObj.SetSection(frame_name, section_name)
            if result not in (None, 0):
                raise RuntimeError(
                    f"Could not assign section {section_name!r} to {frame_name!r}: {result}"
                )

    return apply_design
