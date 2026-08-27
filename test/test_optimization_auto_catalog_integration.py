import tempfile
from pathlib import Path

import pytest

from etabs_api.optimization import (
    GroupedConcreteOptimizationConfig,
    build_property_groups_from_catalog_file,
    generate_editable_catalog,
    read_current_member_properties,
)
from shayesteh import etabs, open_etabs_file


@pytest.mark.integration
@open_etabs_file("shayesteh.EDB")
def test_read_current_member_properties_against_real_model():
    current = read_current_member_properties(etabs)

    assert current["beams"] or current["columns"]
    for properties in current["columns"].values():
        assert properties["width"] > 0
        assert properties["height"] > 0
        assert properties["concrete_fc"] > 0
        assert properties["rebar_fy"] > 0
        assert properties["bars_2dir"] >= 2
        assert properties["bars_3dir"] >= 2
        assert isinstance(properties["longitudinal_bar_size"], int)
    for properties in current["beams"].values():
        assert properties["width"] > 0
        assert properties["height"] > 0
        assert properties["concrete_fc"] > 0
        assert properties["rebar_fy"] > 0


@pytest.mark.integration
@open_etabs_file("shayesteh.EDB")
def test_generate_editable_catalog_round_trip_builds_valid_config():
    with tempfile.TemporaryDirectory() as temp_dir:
        json_path = Path(temp_dir) / "auto_catalog.json"

        generate_editable_catalog(etabs, json_path=json_path)
        members, property_groups = build_property_groups_from_catalog_file(json_path)

    assert members
    assert property_groups

    config = GroupedConcreteOptimizationConfig(members=members, property_groups=property_groups)
    design_space = config.design_space()
    decoded = design_space.decode(design_space.lower_bound)

    assert set(decoded) == {member.name for member in members}
    for member_design in decoded.values():
        assert member_design["member_type"] in ("beam", "column")
        assert member_design["width"] > 0
        assert member_design["height"] > 0
