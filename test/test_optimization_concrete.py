import numpy as np
import pytest

from etabs_api.optimization import (
    ConcreteMemberGroup,
    ConcreteOptimizationConfig,
    ObjectiveWeights,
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