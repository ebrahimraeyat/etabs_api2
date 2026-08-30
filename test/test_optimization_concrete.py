import numpy as np
import pytest

from etabs_api.optimization import (
    ConditionalParameter,
    ConditionalParameterError,
    ConcreteMember,
    ConcreteMemberGroup,
    ConcreteOptimizationConfig,
    GroupedConcreteOptimizationConfig,
    MemberCheckExclusions,
    ObjectiveWeights,
    PropertyGroup,
)


@pytest.mark.unit
def test_concrete_config_builds_and_decodes_discrete_design_space():
    config = ConcreteOptimizationConfig(
        member_groups=(
            ConcreteMemberGroup(
                name="B1",
                member_type="beam",
                section_sizes=((500, 300), (550, 350), (600, 350)),
                longitudinal_diameters=(16, 18, 20),
                tie_diameters=(10, 12),
            ),
            ConcreteMemberGroup(
                name="C1",
                member_type="column",
                section_sizes=((500, 500), (550, 550)),
                longitudinal_diameters=(20, 25),
            ),
        )
    )

    space = config.design_space()
    repaired = space.repair([1.7, 0.2, 1.8, -1, 0.6])
    decoded = space.decode(repaired)

    assert np.array_equal(space.lower_bound, [0, 0, 0, 0, 0])
    assert np.array_equal(space.upper_bound, [2, 2, 1, 1, 1])
    assert decoded == {
        "B1.section": (600, 350),
        "B1.longitudinal_diameter": 16,
        "B1.tie_diameter": 12,
        "C1.section": (500, 500),
        "C1.longitudinal_diameter": 25,
    }


@pytest.mark.unit
def test_concrete_config_defaults_to_rebar_only_objective():
    config = ConcreteOptimizationConfig(
        member_groups=(ConcreteMemberGroup("B1", "beam", ((500, 300),)),)
    )

    assert config.objective_weights == ObjectiveWeights(rebar=1.0, concrete=0.0)


@pytest.mark.unit
def test_concrete_config_rejects_invalid_groups_and_weights():
    with pytest.raises(ValueError, match="member_type"):
        ConcreteMemberGroup("W1", "wall", ((300, 300),))

    with pytest.raises(ValueError, match="At least one objective"):
        ObjectiveWeights(rebar=0, concrete=0)


@pytest.mark.unit
def test_grouped_config_decodes_independent_and_coupled_properties():
    config = GroupedConcreteOptimizationConfig(
        members=(
            ConcreteMember("B1", "beam", defaults={"concrete_fc": 30, "rebar_fy": 400}),
            ConcreteMember("B2", "beam", defaults={"concrete_fc": 40, "rebar_fy": 400}),
            ConcreteMember(
                "C1",
                "column",
                defaults={"concrete_fc": 30, "rebar_fy": 400, "longitudinal_bar_size": 20},
            ),
        ),
        property_groups=(
            PropertyGroup("beam_width", ("B1", "B2"), {"width": (300, 350, 400)}),
            PropertyGroup("beam_height", ("B1", "B2"), {"height": (500, 550, 600)}),
            PropertyGroup("b1_concrete", ("B1",), {"concrete_fc": (30, 40)}),
            PropertyGroup(
                "column_dimensions",
                ("C1",),
                {"width": (450, 500), "height": (500, 550)},
                allowed_combination_parameters=("height", "width"),
                allowed_combinations=(
                    (500, 450),
                    (550, 500),
                ),
            ),
            PropertyGroup("column_bars_2", ("C1",), {"bars_2dir": (3, 4)}),
            PropertyGroup("column_bars_3", ("C1",), {"bars_3dir": (4, 5)}),
        ),
    )

    space = config.design_space()
    decoded = space.decode([1, 2, 1, 0, 1, 0])

    assert np.array_equal(space.upper_bound, [2, 2, 1, 1, 1, 1])
    assert decoded == {
        "B1": {
            "member_type": "beam",
            "concrete_fc": 40,
            "rebar_fy": 400,
            "width": 350,
            "height": 600,
        },
        "B2": {
            "member_type": "beam",
            "concrete_fc": 40,
            "rebar_fy": 400,
            "width": 350,
            "height": 600,
        },
        "C1": {
            "member_type": "column",
            "concrete_fc": 30,
            "rebar_fy": 400,
            "longitudinal_bar_size": 20,
            "width": 450,
            "height": 500,
            "bars_2dir": 4,
            "bars_3dir": 4,
        },
    }


@pytest.mark.unit
def test_grouped_config_rejects_duplicate_property_ownership():
    members = (ConcreteMember("B1", "beam", defaults={"height": 500}),)

    with pytest.raises(ValueError, match="controlled by both"):
        GroupedConcreteOptimizationConfig(
            members=members,
            property_groups=(
                PropertyGroup("width_one", ("B1",), {"width": (300, 350)}),
                PropertyGroup("width_two", ("B1",), {"width": (400, 450)}),
            ),
        )


@pytest.mark.unit
def test_grouped_config_rejects_column_rebar_properties_for_beams():
    with pytest.raises(ValueError, match="only valid for columns"):
        GroupedConcreteOptimizationConfig(
            members=(ConcreteMember("B1", "beam", defaults={"height": 500}),),
            property_groups=(
                PropertyGroup("beam_bars", ("B1",), {"bars_2dir": (3, 4)}),
            ),
        )


@pytest.mark.unit
def test_property_group_uses_cartesian_product_without_allowed_combinations():
    group = PropertyGroup(
        "beam_dimensions",
        ("B1",),
        {"width": (300, 350), "height": (500, 550)},
        allowed_combinations=(),
    )

    assert group.choices == (
        (300, 500),
        (300, 550),
        (350, 500),
        (350, 550),
    )
    assert group.choices is group.choices


@pytest.mark.unit
def test_grouped_design_space_reuses_read_only_cached_metadata():
    config = GroupedConcreteOptimizationConfig(
        members=(ConcreteMember("B1", "beam"),),
        property_groups=(
            PropertyGroup("beam_width", ("B1",), {"width": (300, 350)}),
        ),
    )
    space = config.design_space()

    assert space.variables is space.variables
    assert space.lower_bound is space.lower_bound
    assert space.upper_bound is space.upper_bound
    assert space.group_index_for("B1", "width") == 0
    assert space.group_index_for("B1", "height") is None
    with pytest.raises(ValueError):
        space.lower_bound[0] = 1


@pytest.mark.unit
def test_property_group_rejects_unknown_values_in_allowed_combinations():
    with pytest.raises(ValueError, match="not a choice for property 'height'"):
        PropertyGroup(
            "beam_dimensions",
            ("B1",),
            {"width": (300, 350), "height": (500, 550)},
            allowed_combination_parameters=("width", "height"),
            allowed_combinations=((300, 600),),
        )


@pytest.mark.unit
def test_property_group_rejects_missing_or_extra_combination_parameters():
    with pytest.raises(ValueError, match=r"missing=\['height'\], extra=\['depth'\]"):
        PropertyGroup(
            "beam_dimensions",
            ("B1",),
            {"width": (300, 350), "height": (500, 550)},
            allowed_combination_parameters=("width", "depth"),
            allowed_combinations=((300, 500),),
        )


@pytest.mark.unit
def test_property_group_requires_parameters_with_allowed_combinations():
    with pytest.raises(ValueError, match="allowed_combination_parameters must be defined"):
        PropertyGroup(
            "beam_dimensions",
            ("B1",),
            {"width": (300, 350), "height": (500, 550)},
            allowed_combinations=((300, 500),),
        )


@pytest.mark.unit
def test_grouped_space_repairs_cross_group_conditional_parameters_before_decode():
    def fit_beam_to_column(space, candidate):
        design = space.decode_repaired(candidate)
        if design["B1"]["width"] > design["C1"]["width"]:
            candidate[space.group_index_for("B1", "width")] = 0
        return candidate

    config = GroupedConcreteOptimizationConfig(
        members=(ConcreteMember("B1", "beam"), ConcreteMember("C1", "column")),
        property_groups=(
            PropertyGroup("beam_width", ("B1",), {"width": (300, 500)}),
            PropertyGroup("column_width", ("C1",), {"width": (400, 450)}),
        ),
        conditional_parameters=(ConditionalParameter("fit", fit_beam_to_column),),
    )

    space = config.design_space()

    assert np.array_equal(space.repair([1, 0]), [0, 0])
    assert space.decode([1, 0])["B1"]["width"] == 300


@pytest.mark.unit
def test_grouped_space_memoizes_equivalent_conditional_repairs_and_returns_copies():
    calls = []

    def force_first_choice(space, candidate):
        calls.append(tuple(candidate))
        candidate[0] = 0
        return candidate

    config = GroupedConcreteOptimizationConfig(
        members=(ConcreteMember("B1", "beam"),),
        property_groups=(
            PropertyGroup("beam_width", ("B1",), {"width": (300, 400)}),
        ),
        conditional_parameters=(ConditionalParameter("first", force_first_choice),),
    )
    space = config.design_space()
    calls.clear()

    first = space.repair([0.8])
    first_call_count = len(calls)
    second = space.repair([0.9])
    first[0] = 1
    third = space.repair([0.8])

    assert first_call_count == 2
    assert len(calls) == first_call_count
    assert np.array_equal(second, [0])
    assert np.array_equal(third, [0])

    space.clear_repair_cache()
    space.repair([0.8])
    assert len(calls) == first_call_count * 2


@pytest.mark.unit
def test_grouped_space_rejects_duplicate_and_invalid_conditional_repairs():
    members = (ConcreteMember("B1", "beam"),)
    groups = (PropertyGroup("beam_width", ("B1",), {"width": (300, 400)}),)
    condition = ConditionalParameter("fit", lambda space, candidate: candidate)

    with pytest.raises(ValueError, match="names must be unique"):
        GroupedConcreteOptimizationConfig(
            members=members,
            property_groups=groups,
            conditional_parameters=(condition, condition),
        )

    with pytest.raises(ConditionalParameterError, match="discrete indexes"):
        GroupedConcreteOptimizationConfig(
            members=members,
            property_groups=groups,
            conditional_parameters=(
                ConditionalParameter("invalid", lambda space, candidate: [0.5]),
            ),
        )


@pytest.mark.unit
def test_member_check_exclusions_whole_rule_and_per_check():
    exclusions = MemberCheckExclusions(
        members=frozenset({"Roof"}),
        by_check={"longitudinal_rebar_size": frozenset({"C1"})},
    )

    assert exclusions.is_excluded("Roof", "anything")
    assert exclusions.is_excluded("C1", "longitudinal_rebar_size")
    assert not exclusions.is_excluded("C1", "section_area")
    assert not exclusions.is_excluded("C2", "longitudinal_rebar_size")


@pytest.mark.unit
def test_member_check_exclusions_default_is_empty():
    exclusions = MemberCheckExclusions()

    assert not exclusions.is_excluded("Any", "check")
