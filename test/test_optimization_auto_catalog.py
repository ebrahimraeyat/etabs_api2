import json
import math
from types import SimpleNamespace

import pytest

from etabs_api.optimization import (
    AutoCatalogConfig,
    CatalogTolerance,
    ConcreteMember,
    PropertyGroup,
    StepTolerance,
    UnsupportedMemberSection,
    build_property_groups_from_catalog,
    build_property_groups_from_catalog_file,
    expand_property_catalogs,
    generate_editable_catalog,
    read_current_concrete_design,
    read_current_member_properties,
)
from etabs_api.optimization import auto_catalog


def _rectangle(material, height, width):
    return (0, material, height, width, 0, "", "")


def _area_for_diameter(diameter_mm):
    return math.pi * diameter_mm ** 2 / 4.0


def _rebar_column(rebar_material, n3, n2, bar_name, corner_name=None, tie_material="Tie"):
    if corner_name is None:
        corner_name = bar_name
    # MatPropLong, MatPropConfine, Pattern, ConfineType, Cover, NumberCBars,
    # NumberR3Bars, NumberR2Bars, RebarSize, TieSize, TieSpacingLongit,
    # Number2DirTieBars, Number3DirTieBars, ToBeDesigned, LongitCornerRebarSize,
    # LongitRebarArea, LongitCornerRebarArea
    return (
        rebar_material, tie_material, 0, 0, 40.0, 4,
        n3, n2, bar_name, 10, 100.0,
        2, 2, False, corner_name, 0.0, 0.0,
    )


def _make_etabs(beams=(), columns=(), auto_beams=None, auto_columns=None):
    sections = {}
    rectangles = {}
    rebar_beams = {}
    rebar_columns = {}
    fc_by_material = {}
    fy_fu_by_rebar = {}
    for name, section in beams:
        sections[name] = section
    for name, section in columns:
        sections[name] = section

    def get_section(name):
        return (sections[name], 0)

    def get_beams_columns(type_=2):
        if auto_beams is None or auto_columns is None:
            raise AssertionError("get_beams_columns should not be called")
        return list(auto_beams), list(auto_columns)

    rebar_areas = {}

    def get_rebar_props(name):
        # (Area, Diameter) per the real GetRebarProps signature; only Area is used.
        return (rebar_areas[name], 0.0)

    frame_obj = SimpleNamespace(get_beams_columns=get_beams_columns)
    prop_frame = SimpleNamespace(
        get_rectangle=lambda section: rectangles[section],
        get_rebar_beam=lambda section: rebar_beams[section],
        get_rebar_column=lambda section: rebar_columns[section],
    )
    material = SimpleNamespace(
        get_fc=lambda mat: fc_by_material[mat],
        get_rebar_fy_fu=lambda rebar: fy_fu_by_rebar[rebar],
    )
    sap_model = SimpleNamespace(
        FrameObj=SimpleNamespace(GetSection=get_section),
        PropRebar=SimpleNamespace(GetRebarProps=get_rebar_props),
    )
    etabs = SimpleNamespace(
        software="ETABS",
        SapModel=sap_model,
        frame_obj=frame_obj,
        prop_frame=prop_frame,
        material=material,
        set_current_unit=lambda force, length: None,
        get_json_file_path_for_table_results=lambda name: name,
    )
    return (
        etabs, rectangles, rebar_beams, rebar_columns, fc_by_material, fy_fu_by_rebar, rebar_areas,
    )


@pytest.mark.unit
def test_read_current_member_properties_reads_beam_and_column_values():
    etabs, rectangles, rebar_beams, rebar_columns, fc_by_material, fy_fu_by_rebar, rebar_areas = (
        _make_etabs(
            beams=[("B1", "SecB1")],
            columns=[("C1", "SecC1")],
        )
    )
    rectangles["SecB1"] = _rectangle("Conc30", 500.0, 300.0)
    rectangles["SecC1"] = _rectangle("Conc35", 600.0, 500.0)
    rebar_beams["SecB1"] = ("A400",)
    rebar_areas["#8"] = _area_for_diameter(20)
    rebar_columns["SecC1"] = _rebar_column("A400", n3=3, n2=4, bar_name="#8")
    fc_by_material["Conc30"] = 30.0
    fc_by_material["Conc35"] = 35.0
    fy_fu_by_rebar["A400"] = (400.0, 600.0)

    current = read_current_member_properties(etabs, beam_names=["B1"], column_names=["C1"])

    assert current["beams"]["B1"] == {
        "section": "SecB1",
        "width": 300.0,
        "height": 500.0,
        "concrete_fc": 30.0,
        "rebar_fy": 400.0,
    }
    assert current["columns"]["C1"] == {
        "section": "SecC1",
        "width": 500.0,
        "height": 600.0,
        "concrete_fc": 35.0,
        "rebar_fy": 400.0,
        "longitudinal_bar_size": 20,
        "bars_3dir": 3,
        "bars_2dir": 4,
    }


@pytest.mark.unit
def test_read_current_member_properties_auto_discovers_when_names_omitted():
    etabs, rectangles, rebar_beams, rebar_columns, fc_by_material, fy_fu_by_rebar, rebar_areas = (
        _make_etabs(
            beams=[("B1", "SecB1")],
            columns=[("C1", "SecC1")],
            auto_beams=["B1"],
            auto_columns=["C1"],
        )
    )
    rectangles["SecB1"] = _rectangle("Conc30", 500.0, 300.0)
    rectangles["SecC1"] = _rectangle("Conc30", 600.0, 500.0)
    rebar_beams["SecB1"] = ("A400",)
    rebar_areas["8M"] = _area_for_diameter(20)
    rebar_columns["SecC1"] = _rebar_column("A400", n3=3, n2=4, bar_name="8M")
    fc_by_material["Conc30"] = 30.0
    fy_fu_by_rebar["A400"] = (400.0, 600.0)

    current = read_current_member_properties(etabs)

    assert set(current["beams"]) == {"B1"}
    assert set(current["columns"]) == {"C1"}


@pytest.mark.unit
def test_read_current_concrete_design_flattens_requested_members():
    etabs, rectangles, rebar_beams, rebar_columns, fc_by_material, fy_fu_by_rebar, rebar_areas = (
        _make_etabs(
            beams=[("B1", "SecB1")],
            columns=[("C1", "SecC1")],
        )
    )
    rectangles["SecB1"] = _rectangle("Conc30", 500.0, 300.0)
    rectangles["SecC1"] = _rectangle("Conc35", 600.0, 500.0)
    rebar_beams["SecB1"] = ("A400",)
    rebar_areas["#8"] = _area_for_diameter(20)
    rebar_columns["SecC1"] = _rebar_column("A400", n3=3, n2=4, bar_name="#8")
    fc_by_material.update({"Conc30": 30.0, "Conc35": 35.0})
    fy_fu_by_rebar["A400"] = (400.0, 600.0)
    members = (ConcreteMember("C1", "column"), ConcreteMember("B1", "beam"))

    design = read_current_concrete_design(etabs, members)

    assert design == {
        "C1": {
            "member_type": "column",
            "width": 500.0,
            "height": 600.0,
            "concrete_fc": 35.0,
            "rebar_fy": 400.0,
            "longitudinal_bar_size": 20,
            "bars_3dir": 3,
            "bars_2dir": 4,
        },
        "B1": {
            "member_type": "beam",
            "width": 300.0,
            "height": 500.0,
            "concrete_fc": 30.0,
            "rebar_fy": 400.0,
        },
    }


@pytest.mark.unit
def test_read_current_member_properties_reports_non_rectangular_section():
    etabs, rectangles, rebar_beams, rebar_columns, fc_by_material, fy_fu_by_rebar, rebar_areas = (
        _make_etabs(beams=[("B1", "SecB1")])
    )
    # ETABS returns a nonzero code for non-rectangular sections, so the wrapper yields None.
    rectangles["SecB1"] = None

    with pytest.raises(UnsupportedMemberSection, match="'B1'.*'SecB1'.*rectangular"):
        read_current_member_properties(etabs, beam_names=["B1"], column_names=[])


@pytest.mark.unit
def test_read_current_member_properties_reports_missing_beam_rebar_data():
    etabs, rectangles, rebar_beams, rebar_columns, fc_by_material, fy_fu_by_rebar, rebar_areas = (
        _make_etabs(beams=[("B1", "SecB1")])
    )
    rectangles["SecB1"] = _rectangle("Conc30", 500.0, 300.0)
    rebar_beams["SecB1"] = None
    fc_by_material["Conc30"] = 30.0

    with pytest.raises(UnsupportedMemberSection, match="no concrete beam rebar"):
        read_current_member_properties(etabs, beam_names=["B1"], column_names=[])


@pytest.mark.unit
def test_read_current_member_properties_can_skip_unsupported_members():
    etabs, rectangles, rebar_beams, rebar_columns, fc_by_material, fy_fu_by_rebar, rebar_areas = (
        _make_etabs(beams=[("B1", "SecB1"), ("B2", "SecB2")], columns=[("C1", "SecC1")])
    )
    rectangles["SecB1"] = None
    rectangles["SecB2"] = _rectangle("Conc30", 500.0, 300.0)
    rectangles["SecC1"] = _rectangle("Conc30", 600.0, 500.0)
    rebar_beams["SecB2"] = ("A400",)
    rebar_columns["SecC1"] = None
    fc_by_material["Conc30"] = 30.0
    fy_fu_by_rebar["A400"] = (400.0, 600.0)

    current = read_current_member_properties(
        etabs, beam_names=["B1", "B2"], column_names=["C1"], skip_unsupported=True,
    )

    assert set(current["beams"]) == {"B2"}
    assert current["columns"] == {}


@pytest.mark.unit
def test_expand_step_snaps_to_step_and_always_includes_current_value():
    tolerance = StepTolerance(step=50.0, levels=1)

    choices = auto_catalog._expand_step(517.0, tolerance)

    # baseline snaps 517 -> 500 (nearest multiple of 50), then +/- one step;
    # the exact current value (517) is always preserved too.
    assert choices == (450.0, 500.0, 517.0, 550.0)


@pytest.mark.unit
def test_expand_step_two_levels_produces_five_neighbors():
    tolerance = StepTolerance(step=50.0, levels=2)

    choices = auto_catalog._expand_step(500.0, tolerance)

    assert choices == (400.0, 450.0, 500.0, 550.0, 600.0)


@pytest.mark.unit
def test_expand_catalog_snaps_to_nearest_entry_and_clamps_at_bounds():
    tolerance = CatalogTolerance(catalog=(14, 16, 18, 20, 22, 25), levels=1)

    # 19 is equidistant from 18 and 20; ties resolve to the lower entry (18).
    assert auto_catalog._expand_catalog(19, tolerance) == (16, 18, 20)
    assert auto_catalog._expand_catalog(14, tolerance) == (14, 16)
    assert auto_catalog._expand_catalog(25, tolerance) == (22, 25)


@pytest.mark.unit
def test_expand_property_catalogs_disables_rebar_fy_by_default():
    current = {
        "beams": {"B1": {"section": "S", "width": 300.0, "height": 500.0, "concrete_fc": 30.0, "rebar_fy": 400.0}},
        "columns": {},
    }

    expanded = expand_property_catalogs(current)

    assert expanded["beams"]["B1"]["rebar_fy"] == {"enabled": False, "choices": [400.0]}
    assert expanded["beams"]["B1"]["width"]["enabled"] is True
    assert 300.0 in expanded["beams"]["B1"]["width"]["choices"]


@pytest.mark.unit
def test_expand_property_catalogs_respects_disabled_dimension_tolerance():
    current = {"beams": {}, "columns": {"C1": {
        "section": "S", "width": 500.0, "height": 600.0, "concrete_fc": 30.0,
        "rebar_fy": 400.0, "longitudinal_bar_size": 20, "bars_3dir": 3, "bars_2dir": 4,
    }}}
    config = AutoCatalogConfig(column_width=StepTolerance(enabled=False))

    expanded = expand_property_catalogs(current, config)

    assert expanded["columns"]["C1"]["width"] == {"enabled": False, "choices": [500.0]}
    assert expanded["columns"]["C1"]["bars_3dir"] == {"enabled": False, "choices": [3]}
    assert expanded["columns"]["C1"]["bars_2dir"] == {"enabled": False, "choices": [4]}


@pytest.mark.unit
def test_build_property_groups_from_catalog_groups_identical_choices_together():
    expanded = {
        "beams": {
            "B1": {
                "width": {"enabled": True, "choices": [300.0, 350.0]},
                "height": {"enabled": True, "choices": [500.0]},
                "concrete_fc": {"enabled": False, "choices": [30.0]},
                "rebar_fy": {"enabled": False, "choices": [400.0]},
            },
            "B2": {
                "width": {"enabled": True, "choices": [300.0, 350.0]},
                "height": {"enabled": True, "choices": [500.0]},
                "concrete_fc": {"enabled": False, "choices": [30.0]},
                "rebar_fy": {"enabled": False, "choices": [400.0]},
            },
            "B3": {
                "width": {"enabled": True, "choices": [400.0, 450.0]},
                "height": {"enabled": True, "choices": [500.0]},
                "concrete_fc": {"enabled": False, "choices": [30.0]},
                "rebar_fy": {"enabled": False, "choices": [400.0]},
            },
        },
        "columns": {},
    }

    members, groups = build_property_groups_from_catalog(expanded)

    assert all(isinstance(member, ConcreteMember) for member in members)
    assert {member.name for member in members} == {"B1", "B2", "B3"}
    assert all(member.defaults["concrete_fc"] == 30.0 for member in members)
    assert all(isinstance(group, PropertyGroup) for group in groups)
    groups_by_members = {frozenset(group.members): group for group in groups}
    assert frozenset({"B1", "B2"}) in groups_by_members
    assert frozenset({"B3"}) in groups_by_members
    shared_group = groups_by_members[frozenset({"B1", "B2"})]
    assert shared_group.properties["width"] == (300.0, 350.0)


@pytest.mark.unit
def test_build_property_groups_skips_members_with_no_variable_property():
    expanded = {
        "beams": {},
        "columns": {
            "C1": {
                "width": {"enabled": False, "choices": [500.0]},
                "height": {"enabled": False, "choices": [600.0]},
                "concrete_fc": {"enabled": False, "choices": [30.0]},
                "rebar_fy": {"enabled": False, "choices": [400.0]},
                "longitudinal_bar_size": {"enabled": False, "choices": [20]},
                "bars_3dir": {"enabled": False, "choices": [3]},
                "bars_2dir": {"enabled": False, "choices": [4]},
            },
        },
    }

    members, groups = build_property_groups_from_catalog(expanded)

    assert len(members) == 1
    assert members[0].defaults["width"] == 500.0
    assert groups == ()


@pytest.mark.unit
def test_generate_and_load_catalog_round_trip(tmp_path):
    etabs, rectangles, rebar_beams, rebar_columns, fc_by_material, fy_fu_by_rebar, rebar_areas = (
        _make_etabs(
            beams=[("B1", "SecB1")],
            columns=[("C1", "SecC1")],
        )
    )
    rectangles["SecB1"] = _rectangle("Conc30", 500.0, 300.0)
    rectangles["SecC1"] = _rectangle("Conc30", 600.0, 500.0)
    rebar_beams["SecB1"] = ("A400",)
    rebar_areas["8d"] = _area_for_diameter(20)
    rebar_columns["SecC1"] = _rebar_column("A400", n3=3, n2=4, bar_name="8d")
    fc_by_material["Conc30"] = 30.0
    fy_fu_by_rebar["A400"] = (400.0, 600.0)
    json_path = tmp_path / "catalog.json"

    result_path = generate_editable_catalog(
        etabs, beam_names=["B1"], column_names=["C1"], json_path=json_path,
    )

    assert result_path == json_path
    saved = json.loads(json_path.read_text(encoding="utf-8"))
    assert saved["beams"]["B1"]["width"]["enabled"] is True
    assert saved["columns"]["C1"]["rebar_fy"] == {"enabled": False, "choices": [400.0]}

    members, groups = build_property_groups_from_catalog_file(json_path)

    assert {member.name for member in members} == {"B1", "C1"}
    assert any("width" in group.properties for group in groups)


@pytest.mark.unit
def test_diameter_from_area_and_nearest_standard_bar_size():
    from etabs_api.optimization.rebar_sizes import (
        STANDARD_BAR_SIZES_MM,
        bar_size_from_area,
        diameter_from_area,
        nearest_standard_bar_size,
    )

    assert diameter_from_area(_area_for_diameter(20)) == pytest.approx(20.0)
    assert nearest_standard_bar_size(19.4, STANDARD_BAR_SIZES_MM) == 20
    assert bar_size_from_area(_area_for_diameter(20.3)) == 20


@pytest.mark.unit
def test_resolve_bar_size_ignores_the_bar_name_and_uses_area():
    etabs, rectangles, rebar_beams, rebar_columns, fc_by_material, fy_fu_by_rebar, rebar_areas = (
        _make_etabs(columns=[("C1", "SecC1")])
    )
    rectangles["SecC1"] = _rectangle("Conc30", 600.0, 500.0)
    rebar_areas["totally-arbitrary-name"] = _area_for_diameter(25)
    rebar_columns["SecC1"] = _rebar_column("A400", n3=3, n2=4, bar_name="totally-arbitrary-name")
    fc_by_material["Conc30"] = 30.0
    fy_fu_by_rebar["A400"] = (400.0, 600.0)

    current = read_current_member_properties(etabs, beam_names=[], column_names=["C1"])

    assert current["columns"]["C1"]["longitudinal_bar_size"] == 25


@pytest.mark.unit
def test_resolve_bar_size_sap2000_reads_area_from_get_prop():
    sap_model = SimpleNamespace(
        PropRebar=SimpleNamespace(GetProp=lambda name: ("Mat", 0, _area_for_diameter(16), 0, "", "")),
    )
    etabs = SimpleNamespace(software="SAP2000", SapModel=sap_model)

    assert auto_catalog._resolve_bar_size(etabs, "any-name") == 16

