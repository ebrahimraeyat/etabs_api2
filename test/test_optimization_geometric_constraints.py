import math

import numpy as np
import pytest

from etabs_api.optimization import (
    BeamColumnGeometryError,
    ConcreteMember,
    GroupedConcreteOptimizationConfig,
    PropertyGroup,
    make_beam_within_column_constraint,
)


class _SapFrameObj:
    def __init__(self, frames):
        self.frames = frames

    def GetPoints(self, name):
        return (*self.frames[name], 0)


class _SapPointObj:
    def __init__(self, connectivity):
        self.connectivity = connectivity

    def GetConnectivity(self, name):
        names = self.connectivity.get(name, ())
        return len(names), [2] * len(names), list(names), 0


class _FrameObj:
    def __init__(self, geometry, frame_types):
        self.geometry = geometry
        self.frame_types = frame_types

    def is_beam(self, name):
        return self.frame_types.get(name) == "beam"

    def is_column(self, name):
        return self.frame_types.get(name) == "column"

    def get_width_of_beams_connected_to_column_in_2_3_axis_direction(self, name):
        return self.geometry[name]


class _Etabs:
    def __init__(self, geometry):
        frames = {"B1": ("P1", "P2"), "C1": ("P0", "P1")}
        connectivity = {"P1": ("B1", "C1"), "P2": ("B1",)}
        self.SapModel = type(
            "SapModel",
            (),
            {
                "FrameObj": _SapFrameObj(frames),
                "PointObj": _SapPointObj(connectivity),
            },
        )()
        self.frame_obj = _FrameObj(geometry, {"B1": "beam", "C1": "column"})


def _geometry(face="+2", deviation=0.0, skipped=()):
    faces = {
        name: {"column_face_width": 600.0 if name in ("+2", "-2") else 400.0, "beams": []}
        for name in ("+2", "-2", "+3", "-3")
    }
    faces[face]["beams"].append(
        {
            "name": "B1",
            "face_deviation": deviation,
            "projected_width": 300.0 / math.cos(math.radians(deviation)),
        }
    )
    return {
        "column": {"name": "C1", "t2": 400.0, "t3": 600.0},
        "joints": {
            "i": {"point": "P0", "faces": {name: {"beams": []} for name in faces}},
            "j": {"point": "P1", "faces": faces},
        },
        "skipped": list(skipped),
    }


def _config(etabs, beam_widths, column_dimensions=None):
    members = [ConcreteMember("B1", "beam", defaults={"height": 500})]
    groups = [PropertyGroup("beam_width", ("B1",), {"width": beam_widths})]
    if column_dimensions is not None:
        members.append(ConcreteMember("C1", "column"))
        groups.append(
            PropertyGroup(
                "column_dimensions",
                ("C1",),
                {"width": tuple(width for width, _ in column_dimensions),
                 "height": tuple(height for _, height in column_dimensions)},
                allowed_combination_parameters=("width", "height"),
                allowed_combinations=tuple(column_dimensions),
            )
        )
    constraint = make_beam_within_column_constraint(etabs, ("B1",))
    return GroupedConcreteOptimizationConfig(
        members=tuple(members),
        property_groups=tuple(groups),
        conditional_parameters=(constraint,),
    )


@pytest.mark.unit
def test_beam_within_column_prefers_nearest_stable_single_group_repair():
    config = _config(
        _Etabs({"C1": _geometry(face="+2")}),
        beam_widths=(300, 500),
        column_dimensions=((400, 400), (600, 600)),
    )

    repaired = config.design_space().repair([1, 0])

    assert np.array_equal(repaired, [0, 0])


@pytest.mark.unit
def test_beam_within_column_uses_rotated_face_and_skew_projection():
    config = _config(
        _Etabs({"C1": _geometry(face="+3", deviation=30.0)}),
        beam_widths=(400,),
        column_dimensions=((450, 600), (500, 600)),
    )

    repaired = config.design_space().repair([0, 0])

    assert np.array_equal(repaired, [0, 1])
    assert 400 / math.cos(math.radians(30)) < 500


@pytest.mark.unit
def test_beam_within_column_repairs_against_fixed_connected_column():
    config = _config(
        _Etabs({"C1": _geometry(face="+3")}),
        beam_widths=(400, 500),
    )

    assert np.array_equal(config.design_space().repair([1]), [0])


@pytest.mark.unit
def test_beam_within_column_fails_when_configured_connection_is_skipped():
    geometry = _geometry(
        skipped=({"name": "B1", "reason": "Section is not rectangular"},)
    )
    geometry["joints"]["j"]["faces"]["+2"]["beams"] = []

    with pytest.raises(BeamColumnGeometryError, match="cannot be checked"):
        make_beam_within_column_constraint(_Etabs({"C1": geometry}), ("B1",))


@pytest.mark.unit
def test_beam_within_column_fails_configuration_when_catalogs_cannot_fit():
    with pytest.raises(BeamColumnGeometryError, match="No feasible catalog choices"):
        _config(
            _Etabs({"C1": _geometry(face="+3")}),
            beam_widths=(500,),
            column_dimensions=((400, 600), (450, 600)),
        )
