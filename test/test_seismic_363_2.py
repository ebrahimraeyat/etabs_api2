from pathlib import Path
import sys


etabs_api_path = Path(__file__).parent.parent / "src"
sys.path.insert(0, str(etabs_api_path))

from etabs_api import seismic_363_2


def test_calculate_seismic_factors_example_values():
    factors = seismic_363_2.calculate_seismic_factors(
        t=0.4,
        t_s=0.5,
        a=0.21,
        b=2.5,
        theta_max=0.053,
        frame_type="moment_frame",
        num_stories=3,
    )

    assert factors.c1 == 1.125
    assert factors.c2 == 1.0
    assert factors.c3 == 1.0
    assert factors.cm == 0.9
    assert factors.sa == 0.525
    assert factors.v_over_w == 0.5315625


def test_generate_deformation_controlled_combinations():
    combos = seismic_363_2.generate_iranian_seismic_load_combinations(
        load_comb_type="deformation_controlled"
    )

    assert len(combos) == 17
    assert combos[0].name == "COMBD01"
    assert combos[0].expression == "1.1*(QD + QL)"
    assert "EX" in combos[1].expression
    assert "EY" in combos[1].expression


def test_generate_force_controlled_combinations():
    combos = seismic_363_2.generate_iranian_seismic_load_combinations(
        load_comb_type="force_controlled",
        scale_factor="C1*C2*C3*J",
    )

    assert len(combos) == 17
    assert combos[0].name == "COMBF01"
    assert combos[0].expression == "1.1*(QD + QL)"
    assert "/(C1*C2*C3*J)" in combos[1].expression