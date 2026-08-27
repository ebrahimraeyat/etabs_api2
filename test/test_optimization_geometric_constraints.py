import math

import numpy as np
import pytest

from etabs_api.optimization import (
    BeamColumnGeometryError,
    ColumnHierarchyError,
    ConcreteMember,
    GroupedConcreteOptimizationConfig,
    MemberCheckExclusions,
    PropertyGroup,
    make_beam_within_column_constraint,
    make_stacked_column_constraint,
)
from etabs_api.prop_frame import CompareTwoColumnsEnum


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


@pytest.mark.unit
def test_beam_within_column_exclusions_skip_named_beam():
    exclusions = MemberCheckExclusions(members={"B1"})
    etabs = _Etabs({"C1": _geometry(face="+3")})

    constraint = make_beam_within_column_constraint(etabs, ("B1",), exclusions=exclusions)
    config = GroupedConcreteOptimizationConfig(
        members=(ConcreteMember("B1", "beam", defaults={"height": 500}),),
        property_groups=(PropertyGroup("beam_width", ("B1",), {"width": (400, 500)}),),
        conditional_parameters=(constraint,),
    )

    # width index 1 (500) would normally violate the +3 face (t2=400); excluded beam is untouched.
    assert np.array_equal(config.design_space().repair([1]), [1])


class _StackedFrameObj:
    def __init__(self, chains, sections):
        self.chains = chains
        self.sections = sections

    def is_column(self, name):
        return True

    def group_stacked_columns_by_points(self):
        return [list(chain) for chain in self.chains]

    def get_section_name(self, name):
        return self.sections[name]


class _StackedPropFrame:
    def __init__(self, rotation_map, section_data):
        self.rotation_map = rotation_map
        self.section_data = section_data

    def check_if_rotation_of_two_columns_is_ok_and_need_to_convert_dimention(self, below, above):
        return self.rotation_map.get((below, above), (True, False))

    def get_number_of_rebars_and_areas_of_column_section(self, section_name):
        data = self.section_data[section_name]
        return data["n3"], data["n2"], data["area"], data["corner_area"]

    def get_fc(self, sec_name=None):
        return self.section_data[sec_name]["fc"]


class _StackedSapModelPropFrame:
    def __init__(self, section_data):
        self.section_data = section_data

    def GetRectangle(self, section_name):
        data = self.section_data[section_name]
        return (None, None, data["height"], data["width"])


class _StackedEtabs:
    def __init__(self, chains, sections=None, rotation_map=None, section_data=None):
        self.frame_obj = _StackedFrameObj(chains, sections or {})
        self.prop_frame = _StackedPropFrame(rotation_map or {}, section_data or {})
        self.SapModel = type(
            "SapModel", (), {"PropFrame": _StackedSapModelPropFrame(section_data or {})}
        )()
        self._unit = ("kgf", "cm")

    def get_current_unit(self):
        return self._unit

    def set_current_unit(self, force, length):
        self._unit = (force, length)


def _bar_area(diameter):
    return math.pi / 4 * diameter ** 2


def _fixed_section(height, width, diameter, corner_diameter, n2=4, n3=4, fc=30):
    return {
        "height": height,
        "width": width,
        "area": _bar_area(diameter),
        "corner_area": _bar_area(corner_diameter),
        "n2": n2,
        "n3": n3,
        "fc": fc,
    }


@pytest.mark.unit
def test_stacked_columns_repairs_above_against_fixed_below():
    etabs = _StackedEtabs(
        chains=[["CB", "CA"]],
        sections={"CB": "SEC_CB"},
        rotation_map={("CB", "CA"): (True, False)},
        section_data={"SEC_CB": _fixed_section(500, 500, 20, 20)},
    )
    config = GroupedConcreteOptimizationConfig(
        members=(
            ConcreteMember(
                "CA", "column",
                defaults={"bars_2dir": 4, "bars_3dir": 4, "concrete_fc": 30},
            ),
        ),
        property_groups=(
            PropertyGroup("above_width", ("CA",), {"width": (400, 500, 600)}),
            PropertyGroup("above_height", ("CA",), {"height": (400, 500, 600)}),
            PropertyGroup("above_bar", ("CA",), {"longitudinal_bar_size": (16, 20, 25)}),
        ),
        conditional_parameters=(make_stacked_column_constraint(etabs, ("CA",)),),
    )

    repaired = config.design_space().repair([2, 2, 1])

    assert np.array_equal(repaired, [1, 1, 1])


@pytest.mark.unit
def test_stacked_columns_only_repairs_selected_checks():
    etabs = _StackedEtabs(
        chains=[["CB", "CA"]],
        sections={"CB": "SEC_CB"},
        rotation_map={("CB", "CA"): (True, False)},
        section_data={"SEC_CB": _fixed_section(600, 600, 20, 20)},
    )
    config = GroupedConcreteOptimizationConfig(
        members=(
            ConcreteMember(
                "CA", "column",
                defaults={"bars_2dir": 4, "bars_3dir": 4, "concrete_fc": 30},
            ),
        ),
        property_groups=(
            PropertyGroup("above_width", ("CA",), {"width": (400, 500, 600)}),
            PropertyGroup("above_height", ("CA",), {"height": (400, 500, 600)}),
            PropertyGroup("above_bar", ("CA",), {"longitudinal_bar_size": (16, 20, 25)}),
        ),
        conditional_parameters=(
            make_stacked_column_constraint(
                etabs, ("CA",),
                checks=(CompareTwoColumnsEnum.longitudinal_rebar_size,),
            ),
        ),
    )

    # width/height stay at index 2 (600) because section checks are not selected.
    repaired = config.design_space().repair([2, 2, 2])

    assert np.array_equal(repaired, [2, 2, 1])


@pytest.mark.unit
def test_stacked_columns_per_check_exclusion_allows_roof_override():
    def build(exclusions):
        etabs = _StackedEtabs(
            chains=[["CB", "CA"]],
            sections={"CB": "SEC_CB"},
            rotation_map={("CB", "CA"): (True, False)},
            section_data={"SEC_CB": _fixed_section(500, 500, 20, 20)},
        )
        return GroupedConcreteOptimizationConfig(
            members=(
                ConcreteMember(
                    "CA", "column",
                    defaults={"width": 500, "height": 500, "bars_2dir": 4, "bars_3dir": 4, "concrete_fc": 30},
                ),
            ),
            property_groups=(
                PropertyGroup("above_bar", ("CA",), {"longitudinal_bar_size": (20, 25)}),
            ),
            conditional_parameters=(
                make_stacked_column_constraint(
                    etabs, ("CA",),
                    checks=(CompareTwoColumnsEnum.longitudinal_rebar_size,),
                    exclusions=exclusions,
                ),
            ),
        )

    excluded = build(MemberCheckExclusions(by_check={"longitudinal_rebar_size": {"CA"}}))
    assert np.array_equal(excluded.design_space().repair([1]), [1])

    not_excluded = build(MemberCheckExclusions())
    assert np.array_equal(not_excluded.design_space().repair([1]), [0])


@pytest.mark.unit
def test_stacked_columns_whole_rule_exclusion_skips_pair():
    etabs = _StackedEtabs(
        chains=[["CB", "CA"]],
        sections={"CB": "SEC_CB"},
        rotation_map={("CB", "CA"): (True, False)},
        section_data={"SEC_CB": _fixed_section(500, 500, 20, 20)},
    )
    config = GroupedConcreteOptimizationConfig(
        members=(
            ConcreteMember(
                "CA", "column",
                defaults={"width": 500, "height": 500, "bars_2dir": 4, "bars_3dir": 4, "concrete_fc": 30},
            ),
        ),
        property_groups=(
            PropertyGroup("above_bar", ("CA",), {"longitudinal_bar_size": (20, 25)}),
        ),
        conditional_parameters=(
            make_stacked_column_constraint(
                etabs, ("CA",),
                checks=(CompareTwoColumnsEnum.longitudinal_rebar_size,),
                exclusions=MemberCheckExclusions(members={"CA"}),
            ),
        ),
    )

    assert np.array_equal(config.design_space().repair([1]), [1])


@pytest.mark.unit
def test_stacked_columns_rejects_unknown_exclusion_check():
    etabs = _StackedEtabs(
        chains=[["CB", "CA"]],
        sections={"CB": "SEC_CB"},
        rotation_map={("CB", "CA"): (True, False)},
        section_data={"SEC_CB": _fixed_section(500, 500, 20, 20)},
    )

    with pytest.raises(ValueError, match="Unsupported exclusion checks"):
        make_stacked_column_constraint(
            etabs, ("CA",),
            exclusions=MemberCheckExclusions(by_check={"not_a_check": {"CA"}}),
        )


@pytest.mark.unit
def test_stacked_columns_fails_setup_on_local_axes_mismatch():
    etabs = _StackedEtabs(
        chains=[["CB", "CA"]],
        sections={"CB": "SEC_CB"},
        rotation_map={("CB", "CA"): (False, False)},
        section_data={"SEC_CB": _fixed_section(500, 500, 20, 20)},
    )

    with pytest.raises(ColumnHierarchyError, match="not aligned"):
        make_stacked_column_constraint(etabs, ("CA",))


@pytest.mark.unit
def test_stacked_columns_fails_configuration_when_catalog_cannot_fit():
    etabs = _StackedEtabs(
        chains=[["CB", "CA"]],
        sections={"CB": "SEC_CB"},
        rotation_map={("CB", "CA"): (True, False)},
        section_data={"SEC_CB": _fixed_section(500, 500, 20, 20)},
    )

    with pytest.raises(ColumnHierarchyError, match="No feasible catalog choices"):
        GroupedConcreteOptimizationConfig(
            members=(
                ConcreteMember(
                    "CA", "column",
                    defaults={"width": 500, "height": 500, "bars_2dir": 4, "bars_3dir": 4, "concrete_fc": 30},
                ),
            ),
            property_groups=(
                PropertyGroup("above_bar", ("CA",), {"longitudinal_bar_size": (30,)}),
            ),
            conditional_parameters=(
                make_stacked_column_constraint(
                    etabs, ("CA",),
                    checks=(CompareTwoColumnsEnum.longitudinal_rebar_size,),
                ),
            ),
        )


@pytest.mark.unit
def test_stacked_columns_use_next_corner_bar_size_is_repaired_through_longitudinal_group():
    etabs = _StackedEtabs(
        chains=[["CB", "CA"]],
        sections={"CB": "SEC_CB"},
        rotation_map={("CB", "CA"): (True, False)},
        section_data={"SEC_CB": _fixed_section(500, 500, 20, 20)},
    )
    config = GroupedConcreteOptimizationConfig(
        members=(
            ConcreteMember(
                "CA", "column",
                defaults={"width": 500, "height": 500, "bars_2dir": 4, "bars_3dir": 4, "concrete_fc": 30},
            ),
        ),
        property_groups=(
            PropertyGroup("above_bar", ("CA",), {"longitudinal_bar_size": (16, 20)}),
        ),
        conditional_parameters=(
            make_stacked_column_constraint(
                etabs, ("CA",),
                checks=(CompareTwoColumnsEnum.corner_rebar_size,),
                bar_size_catalog=(16, 20, 25),
                use_next_corner_bar_size=True,
            ),
        ),
    )

    # longitudinal=20 -> derived corner=25 (490.9) > below's corner=20 (314.2); repair drops to 16.
    repaired = config.design_space().repair([1])

    assert np.array_equal(repaired, [0])


@pytest.mark.unit
def test_stacked_columns_use_next_corner_bar_size_requires_catalog():
    etabs = _StackedEtabs(
        chains=[["CB", "CA"]],
        sections={"CB": "SEC_CB"},
        rotation_map={("CB", "CA"): (True, False)},
        section_data={"SEC_CB": _fixed_section(500, 500, 20, 20)},
    )

    with pytest.raises(ValueError, match="bar_size_catalog is required"):
        make_stacked_column_constraint(etabs, ("CA",), use_next_corner_bar_size=True)

