from __future__ import annotations

from dataclasses import dataclass
from itertools import product
import math
from typing import Any, Iterable, Optional

import numpy as np

from .concrete import (
    ConditionalParameter,
    ConditionalParameterError,
    GroupedDesignSpace,
    MemberCheckExclusions,
)
from ..prop_frame import CompareTwoColumnsEnum, resolve_corner_bar_size


@dataclass(frozen=True)
class BeamColumnConnection:
    beam_name: str
    column_name: str
    point_name: str
    column_face: str
    face_deviation: float
    fixed_column_t2: float
    fixed_column_t3: float


class BeamColumnGeometryError(ConditionalParameterError):
    """Raised when the beam-column width rule cannot be prepared or satisfied."""


def _connection_records(geometry: dict[str, Any], beam_name: str) -> list[BeamColumnConnection]:
    column = geometry["column"]
    skipped = {item["name"]: item["reason"] for item in geometry.get("skipped", ())}
    if beam_name in skipped:
        raise BeamColumnGeometryError(
            f"Beam {beam_name!r} cannot be checked at column {column['name']!r}: "
            f"{skipped[beam_name]}"
        )

    records = []
    for joint in geometry["joints"].values():
        for face_name, face in joint["faces"].items():
            for beam in face["beams"]:
                if beam["name"] == beam_name:
                    records.append(
                        BeamColumnConnection(
                            beam_name=beam_name,
                            column_name=str(column["name"]),
                            point_name=str(joint["point"]),
                            column_face=face_name,
                            face_deviation=float(beam["face_deviation"]),
                            fixed_column_t2=float(column["t2"]),
                            fixed_column_t3=float(column["t3"]),
                        )
                    )
    return records


def _discover_connections(etabs: Any, beam_names: tuple[str, ...]) -> tuple[BeamColumnConnection, ...]:
    frame_obj = etabs.frame_obj
    geometry_by_column: dict[str, dict[str, Any]] = {}
    connections: dict[tuple[str, str, str], BeamColumnConnection] = {}

    for beam_name in beam_names:
        if not frame_obj.is_beam(beam_name):
            raise BeamColumnGeometryError(f"Frame {beam_name!r} is not a beam")
        point_i, point_j = etabs.SapModel.FrameObj.GetPoints(beam_name)[:2]
        for point_name in (point_i, point_j):
            connectivity = etabs.SapModel.PointObj.GetConnectivity(point_name)
            object_types = connectivity[1] or ()
            object_names = connectivity[2] or ()
            for object_type, frame_name in zip(object_types, object_names):
                if object_type != 2 or frame_name == beam_name:
                    continue
                if not frame_obj.is_column(frame_name):
                    continue
                column_name = str(frame_name)
                if column_name not in geometry_by_column:
                    try:
                        geometry_by_column[column_name] = (
                            frame_obj.get_width_of_beams_connected_to_column_in_2_3_axis_direction(
                                column_name
                            )
                        )
                    except Exception as error:
                        raise BeamColumnGeometryError(
                            f"Could not inspect column {column_name!r}"
                        ) from error
                records = _connection_records(geometry_by_column[column_name], beam_name)
                matching = [record for record in records if record.point_name == str(point_name)]
                if not matching:
                    raise BeamColumnGeometryError(
                        f"Beam {beam_name!r} was not found in the usable geometry for "
                        f"column {column_name!r} at point {point_name!r}"
                    )
                for record in matching:
                    connections[(beam_name, column_name, str(point_name))] = record
    return tuple(connections.values())


def _column_face_width(
    connection: BeamColumnConnection,
    design: dict[str, dict[str, Any]],
) -> float:
    properties = design.get(connection.column_name)
    if properties is None:
        t2 = connection.fixed_column_t2
        t3 = connection.fixed_column_t3
    else:
        if properties.get("member_type") != "column":
            raise BeamColumnGeometryError(
                f"Connected frame {connection.column_name!r} is not configured as a column"
            )
        try:
            t2 = float(properties["width"])
            t3 = float(properties["height"])
        except (KeyError, TypeError, ValueError) as error:
            raise BeamColumnGeometryError(
                f"Column {connection.column_name!r} requires numeric width and height"
            ) from error
    return t3 if connection.column_face in ("+2", "-2") else t2


def _connection_passes(
    connection: BeamColumnConnection,
    design: dict[str, dict[str, Any]],
    tolerance: float,
) -> bool:
    try:
        beam_width = float(design[connection.beam_name]["width"])
    except (KeyError, TypeError, ValueError) as error:
        raise BeamColumnGeometryError(
            f"Beam {connection.beam_name!r} requires a numeric width"
        ) from error
    cosine = math.cos(math.radians(connection.face_deviation))
    if cosine <= 0:
        raise BeamColumnGeometryError(
            f"Beam {connection.beam_name!r} has an invalid face deviation"
        )
    projected_width = beam_width / cosine
    return projected_width <= _column_face_width(connection, design) + tolerance


def _repair_connection(
    space: GroupedDesignSpace,
    candidate: np.ndarray,
    connection: BeamColumnConnection,
    tolerance: float,
) -> np.ndarray:
    current_design = space.decode_repaired(candidate)
    if _connection_passes(connection, current_design, tolerance):
        return candidate

    beam_group = space.group_index_for(connection.beam_name, "width")
    column_width_group = space.group_index_for(connection.column_name, "width")
    column_height_group = space.group_index_for(connection.column_name, "height")
    involved_groups = tuple(
        dict.fromkeys(
            index
            for index in (beam_group, column_width_group, column_height_group)
            if index is not None
        )
    )
    if not involved_groups:
        raise BeamColumnGeometryError(
            f"Fixed beam {connection.beam_name!r} is wider than fixed column "
            f"{connection.column_name!r}"
        )

    current_beam_width = float(current_design[connection.beam_name]["width"])
    current_column = current_design.get(connection.column_name)
    index_options = [range(len(space.groups[index].choices)) for index in involved_groups]
    feasible = []
    for indexes in product(*index_options):
        trial = candidate.copy()
        for group_index, choice_index in zip(involved_groups, indexes):
            trial[group_index] = choice_index
        trial_design = space.decode_repaired(trial)
        if float(trial_design[connection.beam_name]["width"]) > current_beam_width:
            continue
        if current_column is not None:
            trial_column = trial_design[connection.column_name]
            if (
                float(trial_column["width"]) < float(current_column["width"])
                or float(trial_column["height"]) < float(current_column["height"])
            ):
                continue
        if not _connection_passes(connection, trial_design, tolerance):
            continue
        changed = sum(
            int(trial[index] != candidate[index]) for index in involved_groups
        )
        movement = sum(
            abs(int(trial[index]) - int(candidate[index])) for index in involved_groups
        )
        stable_indexes = tuple(int(trial[index]) for index in involved_groups)
        feasible.append(((changed, movement, stable_indexes), trial))

    if not feasible:
        raise BeamColumnGeometryError(
            f"No feasible catalog choices fit beam {connection.beam_name!r} within "
            f"column {connection.column_name!r}"
        )
    return min(feasible, key=lambda item: item[0])[1]


def make_beam_within_column_constraint(
    etabs: Any,
    beam_names: Iterable[str],
    *,
    tolerance: float = 1e-6,
    name: str = "beam_within_column",
    exclusions: Optional[MemberCheckExclusions] = None,
) -> ConditionalParameter:
    """Repair candidate dimensions so connected beams fit within column faces."""
    if tolerance < 0:
        raise ValueError("tolerance cannot be negative")
    names = tuple(dict.fromkeys(str(beam_name) for beam_name in beam_names))
    if not names:
        raise ValueError("beam_names must contain at least one frame name")
    exclusions = exclusions or MemberCheckExclusions()
    connections = _discover_connections(etabs, names)
    connections = tuple(
        connection for connection in connections
        if not exclusions.is_excluded(connection.beam_name, name)
    )

    def repair(space: GroupedDesignSpace, candidate: np.ndarray) -> np.ndarray:
        repaired = candidate.copy()
        for connection in connections:
            repaired = _repair_connection(space, repaired, connection, tolerance)
        return repaired

    return ConditionalParameter(name=name, repair=repair)


@dataclass(frozen=True)
class ColumnCompareProperties:
    width: float
    height: float
    longitudinal_area: float
    corner_area: float
    bars_2dir: int
    bars_3dir: int
    concrete_fc: float


@dataclass(frozen=True)
class ColumnHierarchyLink:
    below_name: str
    above_name: str
    need_to_convert_dimension: bool
    fixed_below: Optional[ColumnCompareProperties]
    fixed_above: Optional[ColumnCompareProperties]


class ColumnHierarchyError(ConditionalParameterError):
    """Raised when the stacked-column hierarchy rule cannot be prepared or satisfied."""


_SELECTABLE_STACKED_COLUMN_CHECKS = (
    CompareTwoColumnsEnum.section_area,
    CompareTwoColumnsEnum.corner_rebar_size,
    CompareTwoColumnsEnum.longitudinal_rebar_size,
    CompareTwoColumnsEnum.total_rebar_area,
    CompareTwoColumnsEnum.section_dimension,
    CompareTwoColumnsEnum.rebar_number,
    CompareTwoColumnsEnum.rebar_slop,
    CompareTwoColumnsEnum.material,
)
DEFAULT_STACKED_COLUMN_CHECKS = tuple(
    check for check in _SELECTABLE_STACKED_COLUMN_CHECKS
    if check is not CompareTwoColumnsEnum.rebar_slop
)
_DIMENSION_CHECKS = frozenset({
    CompareTwoColumnsEnum.section_area,
    CompareTwoColumnsEnum.section_dimension,
    CompareTwoColumnsEnum.rebar_slop,
})
_REBAR_CHECKS = frozenset({
    CompareTwoColumnsEnum.corner_rebar_size,
    CompareTwoColumnsEnum.longitudinal_rebar_size,
    CompareTwoColumnsEnum.total_rebar_area,
    CompareTwoColumnsEnum.rebar_number,
})
_MATERIAL_CHECKS = frozenset({CompareTwoColumnsEnum.material})


def _fixed_column_properties(etabs: Any, column_name: str) -> ColumnCompareProperties:
    frame_obj = etabs.frame_obj
    section_name = frame_obj.get_section_name(column_name)
    if not section_name or section_name == "None":
        raise ColumnHierarchyError(f"Column {column_name!r} has no assigned section.")
    try:
        height, width = etabs.SapModel.PropFrame.GetRectangle(section_name)[2:4]
    except Exception as error:
        raise ColumnHierarchyError(
            f"Section {section_name!r} of column {column_name!r} is not rectangular."
        ) from error
    try:
        n3, n2, area, corner_area = (
            etabs.prop_frame.get_number_of_rebars_and_areas_of_column_section(section_name)
        )
        fc = etabs.prop_frame.get_fc(sec_name=section_name)
    except Exception as error:
        raise ColumnHierarchyError(
            f"Could not read rebar or material data for column {column_name!r}."
        ) from error
    return ColumnCompareProperties(
        width=float(width),
        height=float(height),
        longitudinal_area=float(area),
        corner_area=float(corner_area),
        bars_2dir=int(n2),
        bars_3dir=int(n3),
        concrete_fc=float(fc),
    )


def _discover_stacked_links(
    etabs: Any,
    column_names: tuple[str, ...],
) -> tuple[ColumnHierarchyLink, ...]:
    frame_obj = etabs.frame_obj
    for name in column_names:
        if not frame_obj.is_column(name):
            raise ColumnHierarchyError(f"Frame {name!r} is not a column.")
    try:
        chains = frame_obj.group_stacked_columns_by_points()
    except Exception as error:
        raise ColumnHierarchyError("Could not discover stacked columns.") from error

    configured = set(column_names)
    current_force, current_length = etabs.get_current_unit()
    etabs.set_current_unit("N", "mm")
    try:
        links: dict[tuple[str, str], ColumnHierarchyLink] = {}
        for chain in chains:
            for index in range(len(chain) - 1):
                below_name, above_name = str(chain[index]), str(chain[index + 1])
                if below_name not in configured and above_name not in configured:
                    continue
                key = (below_name, above_name)
                if key in links:
                    continue
                rotation_is_ok, need_to_convert_dimension = (
                    etabs.prop_frame.check_if_rotation_of_two_columns_is_ok_and_need_to_convert_dimention(
                        below_name, above_name
                    )
                )
                if not rotation_is_ok:
                    raise ColumnHierarchyError(
                        f"Columns {below_name!r} and {above_name!r} are not aligned by a "
                        "multiple of 90 degrees; this section relation is unacceptable."
                    )
                fixed_below = (
                    None if below_name in configured
                    else _fixed_column_properties(etabs, below_name)
                )
                fixed_above = (
                    None if above_name in configured
                    else _fixed_column_properties(etabs, above_name)
                )
                links[key] = ColumnHierarchyLink(
                    below_name=below_name,
                    above_name=above_name,
                    need_to_convert_dimension=need_to_convert_dimension,
                    fixed_below=fixed_below,
                    fixed_above=fixed_above,
                )
        return tuple(links.values())
    finally:
        etabs.set_current_unit(current_force, current_length)


def _member_properties(
    member_name: str,
    fixed_properties: Optional[ColumnCompareProperties],
    design: dict[str, dict[str, Any]],
    bar_size_catalog: tuple[float, ...],
    use_next_corner_bar_size: bool,
) -> ColumnCompareProperties:
    if fixed_properties is not None:
        return fixed_properties
    properties = design.get(member_name)
    if properties is None or properties.get("member_type") != "column":
        raise ColumnHierarchyError(f"Column {member_name!r} is not configured in the design.")
    try:
        width = float(properties["width"])
        height = float(properties["height"])
        bars_2dir = int(properties["bars_2dir"])
        bars_3dir = int(properties["bars_3dir"])
        longitudinal_bar_size = properties["longitudinal_bar_size"]
        concrete_fc = float(properties["concrete_fc"])
    except (KeyError, TypeError, ValueError) as error:
        raise ColumnHierarchyError(
            f"Column {member_name!r} requires width, height, bars_2dir, bars_3dir, "
            "longitudinal_bar_size, and concrete_fc."
        ) from error
    if not isinstance(longitudinal_bar_size, (int, float)) or isinstance(longitudinal_bar_size, bool):
        raise ColumnHierarchyError(
            f"Column {member_name!r} longitudinal_bar_size must be numeric for hierarchy checks."
        )
    longitudinal_bar_size = float(longitudinal_bar_size)
    if use_next_corner_bar_size:
        corner_bar_size = float(
            resolve_corner_bar_size(
                longitudinal_bar_size,
                bar_size_catalog,
                use_next_corner_bar_size=True,
            )
        )
    else:
        corner_bar_size = longitudinal_bar_size
    return ColumnCompareProperties(
        width=width,
        height=height,
        longitudinal_area=math.pi / 4 * longitudinal_bar_size ** 2,
        corner_area=math.pi / 4 * corner_bar_size ** 2,
        bars_2dir=bars_2dir,
        bars_3dir=bars_3dir,
        concrete_fc=concrete_fc,
    )


def _evaluate_column_pair(
    below: ColumnCompareProperties,
    above: ColumnCompareProperties,
    *,
    checks: frozenset,
    need_to_convert_dimension: bool,
    rebar_slop_limit: float,
) -> tuple:
    violations = []
    if CompareTwoColumnsEnum.section_area in checks:
        if above.width * above.height > below.width * below.height:
            violations.append(CompareTwoColumnsEnum.section_area)
    if CompareTwoColumnsEnum.corner_rebar_size in checks:
        if above.corner_area > below.corner_area:
            violations.append(CompareTwoColumnsEnum.corner_rebar_size)
    if CompareTwoColumnsEnum.longitudinal_rebar_size in checks:
        if above.longitudinal_area > below.longitudinal_area:
            violations.append(CompareTwoColumnsEnum.longitudinal_rebar_size)
    if CompareTwoColumnsEnum.total_rebar_area in checks:
        total_above = (
            4 * above.corner_area
            + ((above.bars_3dir - 2) + (above.bars_2dir - 2)) * 2 * above.longitudinal_area
        )
        total_below = (
            4 * below.corner_area
            + ((below.bars_3dir - 2) + (below.bars_2dir - 2)) * 2 * below.longitudinal_area
        )
        if total_above > total_below:
            violations.append(CompareTwoColumnsEnum.total_rebar_area)

    above_width, above_height = above.width, above.height
    above_bars_3dir, above_bars_2dir = above.bars_3dir, above.bars_2dir
    if need_to_convert_dimension:
        above_width, above_height = above_height, above_width
        above_bars_3dir, above_bars_2dir = above_bars_2dir, above_bars_3dir

    if CompareTwoColumnsEnum.section_dimension in checks:
        width_ratio = above_width / below.width
        height_ratio = above_height / below.height
        if (
            (not math.isclose(width_ratio, 1) and width_ratio > 1)
            or (not math.isclose(height_ratio, 1) and height_ratio > 1)
        ):
            violations.append(CompareTwoColumnsEnum.section_dimension)
    if CompareTwoColumnsEnum.rebar_number in checks:
        if above_bars_3dir > below.bars_3dir or above_bars_2dir > below.bars_2dir:
            violations.append(CompareTwoColumnsEnum.rebar_number)
    if CompareTwoColumnsEnum.rebar_slop in checks:
        if (
            (below.width - above_width) > rebar_slop_limit
            or (below.height - above_height) > rebar_slop_limit
        ):
            violations.append(CompareTwoColumnsEnum.rebar_slop)
    if CompareTwoColumnsEnum.material in checks:
        if above.concrete_fc > below.concrete_fc:
            violations.append(CompareTwoColumnsEnum.material)
    return tuple(violations)


def _link_violations(
    space: GroupedDesignSpace,
    candidate: np.ndarray,
    link: ColumnHierarchyLink,
    checks: frozenset,
    bar_size_catalog: tuple[float, ...],
    use_next_corner_bar_size: bool,
    rebar_slop_limit: float,
) -> tuple:
    design = space.decode_repaired(candidate)
    below = _member_properties(
        link.below_name, link.fixed_below, design, bar_size_catalog, use_next_corner_bar_size
    )
    above = _member_properties(
        link.above_name, link.fixed_above, design, bar_size_catalog, use_next_corner_bar_size
    )
    return _evaluate_column_pair(
        below,
        above,
        checks=checks,
        need_to_convert_dimension=link.need_to_convert_dimension,
        rebar_slop_limit=rebar_slop_limit,
    )


def _repair_category(
    space: GroupedDesignSpace,
    candidate: np.ndarray,
    link: ColumnHierarchyLink,
    category_checks: frozenset,
    category_properties: tuple[str, ...],
    active_checks: frozenset,
    bar_size_catalog: tuple[float, ...],
    use_next_corner_bar_size: bool,
    rebar_slop_limit: float,
) -> np.ndarray:
    if not category_checks:
        return candidate
    old_violations = frozenset(
        _link_violations(
            space, candidate, link, active_checks, bar_size_catalog,
            use_next_corner_bar_size, rebar_slop_limit,
        )
    )
    if not (old_violations & category_checks):
        return candidate

    involved_groups = []
    for member_name, fixed in (
        (link.below_name, link.fixed_below),
        (link.above_name, link.fixed_above),
    ):
        if fixed is not None:
            continue
        for property_name in category_properties:
            group_index = space.group_index_for(member_name, property_name)
            if group_index is not None and group_index not in involved_groups:
                involved_groups.append(group_index)
    if not involved_groups:
        raise ColumnHierarchyError(
            f"Fixed columns {link.below_name!r} and {link.above_name!r} violate the "
            "stacked-column hierarchy and cannot be repaired."
        )

    index_options = [range(len(space.groups[index].choices)) for index in involved_groups]
    feasible = []
    for combination in product(*index_options):
        trial = candidate.copy()
        for group_index, choice_index in zip(involved_groups, combination):
            trial[group_index] = choice_index
        new_violations = frozenset(
            _link_violations(
                space, trial, link, active_checks, bar_size_catalog,
                use_next_corner_bar_size, rebar_slop_limit,
            )
        )
        if new_violations & category_checks:
            continue
        if (new_violations - category_checks) - old_violations:
            continue
        changed = sum(
            int(trial[index] != candidate[index]) for index in involved_groups
        )
        movement = sum(
            abs(int(trial[index]) - int(candidate[index])) for index in involved_groups
        )
        stable_indexes = tuple(int(trial[index]) for index in involved_groups)
        feasible.append(((changed, movement, stable_indexes), trial))

    if not feasible:
        raise ColumnHierarchyError(
            f"No feasible catalog choices satisfy the stacked-column hierarchy between "
            f"{link.below_name!r} and {link.above_name!r}."
        )
    return min(feasible, key=lambda item: item[0])[1]


def _repair_link(
    space: GroupedDesignSpace,
    candidate: np.ndarray,
    link: ColumnHierarchyLink,
    checks: frozenset,
    exclusions: MemberCheckExclusions,
    bar_size_catalog: tuple[float, ...],
    use_next_corner_bar_size: bool,
    rebar_slop_limit: float,
) -> np.ndarray:
    active_checks = frozenset(
        check for check in checks
        if not exclusions.is_excluded(link.above_name, check.name)
    )
    if not active_checks:
        return candidate
    repaired = candidate
    for category_checks, category_properties in (
        (_DIMENSION_CHECKS & active_checks, ("width", "height")),
        (_REBAR_CHECKS & active_checks, ("longitudinal_bar_size", "bars_2dir", "bars_3dir")),
        (_MATERIAL_CHECKS & active_checks, ("concrete_fc",)),
    ):
        repaired = _repair_category(
            space, repaired, link, category_checks, category_properties,
            active_checks, bar_size_catalog, use_next_corner_bar_size, rebar_slop_limit,
        )
    return repaired


def make_stacked_column_constraint(
    etabs: Any,
    column_names: Iterable[str],
    *,
    checks: Iterable[CompareTwoColumnsEnum] = DEFAULT_STACKED_COLUMN_CHECKS,
    exclusions: Optional[MemberCheckExclusions] = None,
    bar_size_catalog: tuple[float, ...] = (),
    use_next_corner_bar_size: bool = False,
    rebar_slop_limit: float = 10.0,
    name: str = "stacked_columns",
) -> ConditionalParameter:
    """Repair candidate column properties so each column fits its lower support.

    Rotation compatibility (``local_axes`` in ``CompareTwoColumnsEnum``) is
    always enforced at construction time: it is not a selectable check because
    dimension and bar-count comparisons are meaningless without it, and it
    cannot be repaired through section choices.
    """
    checks = frozenset(checks)
    unsupported = checks - frozenset(_SELECTABLE_STACKED_COLUMN_CHECKS)
    if unsupported:
        raise ValueError(
            f"Unsupported stacked-column checks: {sorted(check.name for check in unsupported)}"
        )
    names = tuple(dict.fromkeys(str(column_name) for column_name in column_names))
    if not names:
        raise ValueError("column_names must contain at least one frame name")
    exclusions = exclusions or MemberCheckExclusions()
    supported_check_names = {check.name for check in _SELECTABLE_STACKED_COLUMN_CHECKS}
    unknown_by_check = set(exclusions.by_check) - supported_check_names
    if unknown_by_check:
        raise ValueError(f"Unsupported exclusion checks: {sorted(unknown_by_check)}")
    if use_next_corner_bar_size and not bar_size_catalog:
        raise ValueError(
            "bar_size_catalog is required when use_next_corner_bar_size is enabled"
        )
    if bar_size_catalog:
        sizes = [float(size) for size in bar_size_catalog]
        if sizes != sorted(sizes) or len(sizes) != len(set(sizes)):
            raise ValueError("bar_size_catalog must be strictly increasing")

    links = _discover_stacked_links(etabs, names)

    def repair(space: GroupedDesignSpace, candidate: np.ndarray) -> np.ndarray:
        repaired = candidate.copy()
        for link in links:
            repaired = _repair_link(
                space, repaired, link, checks, exclusions,
                tuple(bar_size_catalog), use_next_corner_bar_size, rebar_slop_limit,
            )
        return repaired

    return ConditionalParameter(name=name, repair=repair)
