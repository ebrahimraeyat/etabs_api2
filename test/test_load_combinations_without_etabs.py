import sys
from pathlib import Path
import math

# etabs_api_path = Path(__file__).parent.parent / 'src'
# sys.path.insert(0, str(etabs_api_path))

from etabs_api.load_combinations import (
    get_mabhas6_load_combinations,
    generate_concrete_load_combinations,
    get_363_2_linear_load_combinations,
    generate_363_2_load_combinations,
)


def test_get_mabhas6_load_combinations():
    for way in ('LRFD', 'ASD'):
        for separate_direction in (True, False):
            for retaining_wall in (True, False):
                for code in ('ACI', 'CSA'):
                    for dynamic in ('', '100-30', 'angular'):
                        # print(f"\n{way=}, {separate_direction=}, {retaining_wall=}, {code=}, {dynamic=}")
                        d = get_mabhas6_load_combinations(way, separate_direction, retaining_wall, code, dynamic)
                        assert len(d) > 0

def test_get_mabhas6_load_combinations_1():
    ret = get_mabhas6_load_combinations(way='LRFD', separate_direction=False, retaining_wall=True, code='ACI', dynamic='100-30')
    assert math.isclose(ret['11']['Dead'], 1.4, abs_tol=.0001)

def test_generate_concrete_load_combinations_1():
    equivalent_loads= {'Dead': ['DL', 'SD'], 'L': ['LL2', 'Lpar'], 'L_5': ['LL0.5'], 'RoofLive': ['LR'], 'Snow': ['S'], 'EX': ['EX'], 'EXP': ['EXP'], 'EXN': ['EXN'], 'EY': ['EY'], 'EYP': ['EYP'], 'EYN': ['EYN'], 'SX': ['SX'], 'SXE': ['SXE'], 'SY': ['SY'], 'SYE': ['SYE'], 'EV': ['EV'], 'HXP': ['HXP'], 'HXN': ['HXN'], 'HYP': ['HYP'], 'HYN': ['HYN']}
    prefix= "DYNAMIC-"
    rho_x= 1.2
    rho_y= 1.2
    type_= "Linear Add"
    design_type= "LRFD"
    separate_direction= False
    ev_negative= True
    A= 0.3
    I= 1.2
    sequence_numbering= False
    retaining_wall= True
    dynamic= "100-30"
    data, notional_loads = generate_concrete_load_combinations(
        equivalent_loads= equivalent_loads,
        prefix= prefix,
        rho_x= rho_x,
        rho_y= rho_y,
        type_= type_,
        design_type= design_type,
        separate_direction= separate_direction,
        ev_negative= ev_negative,
        A= A,
        I= I,
        sequence_numbering= sequence_numbering,
        retaining_wall= retaining_wall,
        dynamic= dynamic,
        )

def test_generate_concrete_load_combinations():
    equal_loads = {'Dead' : ['Dead'],
                    'L' : ['Live'],
                    'L_5': ['L0.5'],
                    'RoofLive' : ['Roof'],
                    'Snow' : ['snow'],
                    'AngularDynamic': ['S0', 'S15', 'S30'],
                    'EV': ['ev'],
                    }
    mabhas6_load_combinations = {
            '2_1'   : {'Dead':1.0, 'L':1.2, 'L_5':0.6, 'RoofLive':1.2, 'AngularDynamic': 0.84, 'EV':0.84},
            '2_2'   : {'Dead':1.0, 'L':1.2, 'L_5':0.6, 'Snow':1.2, 'AngularDynamic': 0.84, 'EV':0.84},
            '3_1'   : {'Dead':0.85, 'AngularDynamic': 0.84, 'EV':-0.84},
            '81'   : {'EV':-0.84},
            }
    data, notional_loads = generate_concrete_load_combinations(
        equivalent_loads  = equal_loads,
        add_notional_loads = False,
        dynamic = 'angular',
        mabhas6_load_combinations = mabhas6_load_combinations,
        )
    print(data)
    for i in range(1, 7):
        assert data.count(f'COMBO2{i}') == 6
    for i in range(1, 4):
        assert data.count(f'COMBO3{i}') == 3
    assert data.count('COMBO81') == 1
    # Test for all conditions
    for design_type in ('LRFD', 'ASD'):
        for separate_direction in (True, False):
            for ev_negative in (True, False):
                for A in (0.3, 0.35):
                    for sequence_numbering in (True, False):
                        for add_notional_loads in (True, False):
                            for retaining_wall in (True, False):
                                for code in ("ACI", "CSA"):
                                    for dynamic in ('', '100-30', 'angular'):
                                        generate_concrete_load_combinations(
                                            equal_loads,
                                            design_type=design_type,
                                            separate_direction=separate_direction,
                                            ev_negative=ev_negative,
                                            A=A,
                                            sequence_numbering=sequence_numbering,
                                            add_notional_loads=add_notional_loads,
                                            retaining_wall=retaining_wall,
                                            code=code,
                                            dynamic=dynamic,
                                        )


def test_get_363_2_linear_load_combinations_deformation_controlled():
    combos = get_363_2_linear_load_combinations(
        load_comb_type='deformation_controlled',
        orthogonal_factor=0.3,
        use_eccentric_load_patterns=True,
    )
    assert len(combos) == 17
    assert combos['01'] == {'Dead': 1.1, 'L': 1.1}
    assert combos['02']['EXP'] == 1
    assert combos['02']['EYP'] == 0.3
    assert combos['10']['Dead'] == 0.9


def test_get_363_2_linear_load_combinations_force_controlled_scaling():
    combos = get_363_2_linear_load_combinations(
        load_comb_type='force_controlled',
        c1=1.2,
        c2=1,
        c3=1.1,
        j=2,
        orthogonal_factor=0.3,
        use_eccentric_load_patterns=False,
    )
    scale = 1 / (1.2 * 1 * 1.1 * 2)
    assert math.isclose(combos['02']['EX'], scale)
    assert math.isclose(combos['02']['EY'], 0.3 * scale)
    assert math.isclose(combos['03']['EY'], -0.3 * scale)


def test_generate_363_2_load_combinations_with_multiple_gravity_cases():
    equivalent_loads = {
        'Dead': ['DL', 'SDL'],
        'L': ['LL', 'LRED'],
        'EXP': ['EXP'],
        'EXN': ['EXN'],
        'EYP': ['EYP'],
        'EYN': ['EYN'],
    }
    data = generate_363_2_load_combinations(
        equivalent_loads=equivalent_loads,
        prefix='COMBD',
        load_comb_type='deformation_controlled',
        orthogonal_factor=0.3,
        use_eccentric_load_patterns=True,
    )
    rows = [data[i:i + 4] for i in range(0, len(data), 4)]
    combo01 = [r for r in rows if r[0] == 'COMBD01']
    assert len(combo01) == 4
    assert any(r[2] == 'DL' and r[3] == 1.1 for r in combo01)
    assert any(r[2] == 'SDL' and r[3] == 1.1 for r in combo01)
    assert any(r[2] == 'LL' and r[3] == 1.1 for r in combo01)
    assert any(r[2] == 'LRED' and r[3] == 1.1 for r in combo01)

    combo02 = [r for r in rows if r[0] == 'COMBD02']
    assert any(r[2] == 'EXP' and r[3] == 1 for r in combo02)
    assert any(r[2] == 'EYP' and r[3] == 0.3 for r in combo02)
        
if __name__ == "__main__":
    test_get_mabhas6_load_combinations_1()