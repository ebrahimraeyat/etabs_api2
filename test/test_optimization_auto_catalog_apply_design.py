from types import SimpleNamespace

import pytest

from etabs_api.optimization import (
    AutoCatalogApplyDesignConfig,
    make_auto_catalog_apply_design,
)


def _make_etabs(
    materials=(),
    sections=(),
    bar_size_names=None,
    create_beam_result=True,
    create_column_result=True,
    set_section_result=0,
):
    if bar_size_names is None:
        bar_size_names = {"10": "T10", "20": "#8", "25": "#10"}
    existing_materials = list(materials)
    existing_sections = list(sections)
    created_beams = []
    created_columns = []
    assigned_sections = []
    added_rebars = []

    def add_concrete(name, fc):
        existing_materials.append(name)

    def add_rebar(name, fy, fu):
        existing_materials.append(name)
        added_rebars.append((name, fy, fu))

    def create_concrete_beam(name, concrete, height, width, rebar_mat, tie_mat, cover):
        created_beams.append(
            {
                "name": name, "concrete": concrete, "height": height, "width": width,
                "rebar_mat": rebar_mat, "tie_mat": tie_mat, "cover": cover,
            }
        )
        existing_sections.append(name)
        return create_beam_result

    def create_concrete_column(
        name, concrete, height, width, rebar_mat, tie_mat, cover,
        n3, n2, main_bar_name, tie_bar_name, tie_space=100, corner_bar_size=None,
    ):
        created_columns.append(
            {
                "name": name, "concrete": concrete, "height": height, "width": width,
                "rebar_mat": rebar_mat, "tie_mat": tie_mat, "cover": cover,
                "n3": n3, "n2": n2, "main_bar_name": main_bar_name, "tie_bar_name": tie_bar_name,
                "tie_space": tie_space, "corner_bar_size": corner_bar_size,
            }
        )
        existing_sections.append(name)
        return create_column_result

    def set_section(frame_name, section_name):
        assigned_sections.append((frame_name, section_name))
        return set_section_result

    material = SimpleNamespace(
        get_name_list=lambda: list(existing_materials),
        add_concrete=add_concrete,
        add_rebar=add_rebar,
        get_tie_main_rebar_all_sizes=lambda: (set(), set(), dict(bar_size_names)),
    )
    prop_frame = SimpleNamespace(
        get_name_list=lambda: list(existing_sections),
        create_concrete_beam=create_concrete_beam,
        create_concrete_column=create_concrete_column,
    )
    sap_model = SimpleNamespace(FrameObj=SimpleNamespace(SetSection=set_section))
    etabs = SimpleNamespace(
        material=material,
        prop_frame=prop_frame,
        SapModel=sap_model,
        added_rebars=added_rebars,
    )
    return etabs, created_beams, created_columns, assigned_sections


@pytest.mark.unit
def test_apply_design_creates_beam_and_column_sections_once_and_assigns_them():
    etabs, created_beams, created_columns, assigned_sections = _make_etabs()
    config = AutoCatalogApplyDesignConfig(
        tie_material="Tie", tie_size=10, tie_space=100.0, cover=40.0,
        rebar_fu_by_fy={400: 600},
    )
    apply_design = make_auto_catalog_apply_design(config)

    design = {
        "B1": {"member_type": "beam", "width": 300.0, "height": 500.0, "concrete_fc": 30.0, "rebar_fy": 400.0},
        "C1": {
            "member_type": "column", "width": 500.0, "height": 600.0, "concrete_fc": 30.0,
            "rebar_fy": 400.0, "longitudinal_bar_size": 20, "bars_2dir": 3, "bars_3dir": 3,
        },
    }

    apply_design(etabs, design)

    assert len(created_beams) == 1
    assert created_beams[0]["concrete"] == "AUTO_C30"
    assert created_beams[0]["rebar_mat"] == "AUTO_FY400"
    assert len(created_columns) == 1
    assert created_columns[0]["main_bar_name"] == "#8"
    assert created_columns[0]["tie_bar_name"] == "T10"
    assert created_columns[0]["corner_bar_size"] == "#8"
    assert set(assigned_sections) == {
        ("B1", created_beams[0]["name"]),
        ("C1", created_columns[0]["name"]),
    }


@pytest.mark.unit
def test_apply_design_reuses_existing_section_and_material_for_repeated_candidates():
    etabs, created_beams, created_columns, assigned_sections = _make_etabs()
    config = AutoCatalogApplyDesignConfig(
        tie_material="Tie", tie_size=10, tie_space=100.0, cover=40.0,
        rebar_fu_by_fy={400: 600},
    )
    apply_design = make_auto_catalog_apply_design(config)
    design = {
        "B1": {"member_type": "beam", "width": 300.0, "height": 500.0, "concrete_fc": 30.0, "rebar_fy": 400.0},
        "B2": {"member_type": "beam", "width": 300.0, "height": 500.0, "concrete_fc": 30.0, "rebar_fy": 400.0},
    }

    apply_design(etabs, design)

    assert len(created_beams) == 1
    assert {frame for frame, _ in assigned_sections} == {"B1", "B2"}


@pytest.mark.unit
def test_apply_design_uses_next_corner_bar_size_when_enabled():
    etabs, _, created_columns, _ = _make_etabs()
    config = AutoCatalogApplyDesignConfig(
        tie_material="Tie", tie_size=10, tie_space=100.0, cover=40.0,
        rebar_fu_by_fy={400: 600},
        corner_bar_size_catalog=(16, 20, 25),
        use_next_corner_bar_size=True,
    )
    apply_design = make_auto_catalog_apply_design(config)
    design = {
        "C1": {
            "member_type": "column", "width": 500.0, "height": 600.0, "concrete_fc": 30.0,
            "rebar_fy": 400.0, "longitudinal_bar_size": 20, "bars_2dir": 3, "bars_3dir": 3,
        },
    }

    apply_design(etabs, design)

    assert created_columns[0]["main_bar_name"] == "#8"
    assert created_columns[0]["corner_bar_size"] == "#10"


@pytest.mark.unit
def test_apply_design_uses_configured_fu_factor_when_mapping_is_missing():
    etabs, *_ = _make_etabs()
    config = AutoCatalogApplyDesignConfig(
        tie_material="Tie", tie_size=10, tie_space=100.0, cover=40.0,
        rebar_fu_by_fy={500: 650},
    )
    apply_design = make_auto_catalog_apply_design(config)
    design = {
        "B1": {"member_type": "beam", "width": 300.0, "height": 500.0, "concrete_fc": 30.0, "rebar_fy": 400.0},
    }

    apply_design(etabs, design)

    assert etabs.added_rebars == [("AUTO_FY400", 400.0, 500.0)]


@pytest.mark.unit
def test_apply_design_raises_when_tie_diameter_missing_from_model():
    etabs, *_ = _make_etabs(bar_size_names={"12": "T12"})
    config = AutoCatalogApplyDesignConfig(
        tie_material="Tie", tie_size=10, tie_space=100.0, cover=40.0,
        rebar_fu_by_fy={400: 600},
    )
    apply_design = make_auto_catalog_apply_design(config)
    design = {
        "B1": {"member_type": "beam", "width": 300.0, "height": 500.0, "concrete_fc": 30.0, "rebar_fy": 400.0},
    }

    with pytest.raises(RuntimeError, match="tie diameter"):
        apply_design(etabs, design)


@pytest.mark.unit
def test_apply_design_raises_when_longitudinal_bar_size_missing_from_model():
    etabs, *_ = _make_etabs(bar_size_names={"10": "T10"})
    config = AutoCatalogApplyDesignConfig(
        tie_material="Tie", tie_size=10, tie_space=100.0, cover=40.0,
        rebar_fu_by_fy={400: 600},
    )
    apply_design = make_auto_catalog_apply_design(config)
    design = {
        "C1": {
            "member_type": "column", "width": 500.0, "height": 600.0, "concrete_fc": 30.0,
            "rebar_fy": 400.0, "longitudinal_bar_size": 20, "bars_2dir": 3, "bars_3dir": 3,
        },
    }

    with pytest.raises(RuntimeError, match="diameter 20"):
        apply_design(etabs, design)


@pytest.mark.unit
def test_apply_design_raises_when_section_creation_fails():
    etabs, *_ = _make_etabs(create_beam_result=False)
    config = AutoCatalogApplyDesignConfig(
        tie_material="Tie", tie_size=10, tie_space=100.0, cover=40.0,
        rebar_fu_by_fy={400: 600},
    )
    apply_design = make_auto_catalog_apply_design(config)
    design = {
        "B1": {"member_type": "beam", "width": 300.0, "height": 500.0, "concrete_fc": 30.0, "rebar_fy": 400.0},
    }

    with pytest.raises(RuntimeError, match="Could not create ETABS section"):
        apply_design(etabs, design)


@pytest.mark.unit
def test_apply_design_raises_when_set_section_fails():
    etabs, *_ = _make_etabs(set_section_result=1)
    config = AutoCatalogApplyDesignConfig(
        tie_material="Tie", tie_size=10, tie_space=100.0, cover=40.0,
        rebar_fu_by_fy={400: 600},
    )
    apply_design = make_auto_catalog_apply_design(config)
    design = {
        "B1": {"member_type": "beam", "width": 300.0, "height": 500.0, "concrete_fc": 30.0, "rebar_fy": 400.0},
    }

    with pytest.raises(RuntimeError, match="Could not assign section"):
        apply_design(etabs, design)


@pytest.mark.unit
@pytest.mark.parametrize(
    "kwargs, message",
    [
        (dict(tie_material=""), "tie_material"),
        (dict(tie_size=0), "tie_size"),
        (dict(tie_space=0), "tie_space"),
        (dict(cover=-1), "cover"),
        (dict(default_fu_factor=1), "default_fu_factor"),
        (dict(default_fu_factor=float("nan")), "default_fu_factor"),
        (dict(rebar_fu_by_fy={400: -1}), "rebar_fu_by_fy"),
        (dict(use_next_corner_bar_size=True), "corner_bar_size_catalog"),
    ],
)
def test_auto_catalog_apply_design_config_validates_inputs(kwargs, message):
    base = dict(
        tie_material="Tie", tie_size=10, tie_space=100.0, cover=40.0,
        rebar_fu_by_fy={400: 600},
    )
    base.update(kwargs)

    with pytest.raises(ValueError, match=message):
        AutoCatalogApplyDesignConfig(**base)
