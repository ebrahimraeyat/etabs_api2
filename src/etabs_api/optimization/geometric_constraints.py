from __future__ import annotations

from dataclasses import dataclass
from itertools import product
import math
from typing import Any, Iterable

import numpy as np

from .concrete import ConditionalParameter, ConditionalParameterError, GroupedDesignSpace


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
) -> ConditionalParameter:
    """Repair candidate dimensions so connected beams fit within column faces."""
    if tolerance < 0:
        raise ValueError("tolerance cannot be negative")
    names = tuple(dict.fromkeys(str(beam_name) for beam_name in beam_names))
    if not names:
        raise ValueError("beam_names must contain at least one frame name")
    connections = _discover_connections(etabs, names)

    def repair(space: GroupedDesignSpace, candidate: np.ndarray) -> np.ndarray:
        repaired = candidate.copy()
        for connection in connections:
            repaired = _repair_connection(space, repaired, connection, tolerance)
        return repaired

    return ConditionalParameter(name=name, repair=repair)
