import sys
from pathlib import Path
import pytest
import math

etabs_api_path = Path(__file__).parent.parent / 'src'
sys.path.insert(0, str(etabs_api_path))

from shayesteh import etabs, open_etabs_file


@open_etabs_file('shayesteh.EDB')
def test_get_material_of_type():
    rebars = etabs.material.get_material_of_type(6)
    assert len(rebars) == 3

@open_etabs_file('shayesteh.EDB')
def test_get_all_rebars():
    rebars = etabs.material.get_all_rebars()
    assert len(rebars) == 32

@open_etabs_file('shayesteh.EDB')
def test_get_S340_S400_rebars():
    s340, s400 = etabs.material.get_S340_S400_rebars()
    assert set(s340) == {'RMAT-1'}
    assert set(s400) == {'A615Gr60', 'RMAT'}

@open_etabs_file('shayesteh.EDB')
def test_get_tie_main_rebar_all_sizes():
    ties, mains, _all = etabs.material.get_tie_main_rebar_all_sizes()
    assert len(ties) == 2
    assert len(mains) == 7
    assert len(_all) == 9

@open_etabs_file('shayesteh.EDB')
def test_get_fc():
    fc = etabs.material.get_fc('CONC')
    assert fc == 25

@open_etabs_file('shayesteh.EDB')
def test_get_unit_weight_of_materials():
    etabs.set_current_unit('kgf', 'm')
    ret = etabs.material.get_unit_weight_of_materials()
    assert ret['CONC'] == 2400

@open_etabs_file('shayesteh.EDB')
def test_add_AIII_rebar():
    etabs.set_current_unit('kgf', 'm')
    rebar_aiii = 'rebar_aiii'
    ret = etabs.material.add_AIII_rebar(name=rebar_aiii)
    rebars = etabs.material.get_material_of_type(6)
    assert rebar_aiii in rebars
    etabs.set_current_unit('N', 'mm')
    fy, _ = etabs.material.get_rebar_fy_fu(rebar_aiii)
    assert fy == 400

@open_etabs_file('shayesteh.EDB')
def test_add_AII_rebar():
    etabs.set_current_unit('kgf', 'm')
    rebar_aii = 'rebar_aii'
    etabs.material.add_AII_rebar(name=rebar_aii)
    rebars = etabs.material.get_material_of_type(6)
    assert rebar_aii in rebars
    etabs.set_current_unit('N', 'mm')
    fy, _ = etabs.material.get_rebar_fy_fu(rebar_aii)
    assert fy == 300

@open_etabs_file('shayesteh.EDB')
def test_add_concrete():
    name = 'concrete'
    fc = 40
    etabs.set_current_unit('kgf', 'm')
    etabs.material.add_concrete(name=name, fc=fc)
    concretes = etabs.material.get_material_of_type(2)
    assert name in concretes
    etabs.set_current_unit('N', 'mm')
    fcc = etabs.material.get_fc(name)
    assert math.isclose(fcc, fc)

@open_etabs_file('shayesteh.EDB')
def test_add_rebar():
    name = 'rebarIII'
    fy = 400
    fu = 600
    etabs.set_current_unit('kgf', 'm')
    etabs.material.add_rebar(name=name, fy=fy, fu=fu)
    rebars = etabs.material.get_material_of_type(6)
    assert name in rebars
    etabs.set_current_unit('N', 'mm')
    fya, fua = etabs.material.get_rebar_fy_fu(name)
    assert math.isclose(fya, fy)
    assert math.isclose(fua, fu)

@open_etabs_file('shayesteh.EDB')
def test_add_steel():
    name = 'STEEL_AIII'
    fy = 240
    fu = 360
    etabs.set_current_unit('kgf', 'm')
    etabs.material.add_steel(name=name, fy=fy, fu=fu)
    steels = etabs.material.get_material_of_type(1)
    assert name in steels
    etabs.set_current_unit('N', 'mm')
    fya, fua = etabs.material.get_steel_fy_fu(name)
    assert math.isclose(fya, fy)
    assert math.isclose(fua, fu)

@open_etabs_file("rashidzadeh.EDB")
def test_get_frame_steel_fy_fu():
    ret = etabs.material.get_frame_steel_fy_fu("414")
    assert ret is None
    fy, fu = etabs.material.get_frame_steel_fy_fu("404")
    assert math.isclose(fy, 2400, abs_tol=1)
    assert math.isclose(fu, 4200, abs_tol=1)

@open_etabs_file('shayesteh.EDB')
def test_count():
    n = etabs.material.count()
    assert n > 0
    n_conc = etabs.material.count(mat_type=2)
    assert n_conc >= 1

@open_etabs_file('shayesteh.EDB')
def test_get_name_list():
    names = etabs.material.get_name_list()
    assert len(names) > 0
    conc_names = etabs.material.get_name_list(mat_type=2)
    assert 'CONC' in conc_names

@open_etabs_file('shayesteh.EDB')
def test_get_type_oapi():
    t = etabs.material.get_type_oapi('CONC')
    assert t == 2  # Concrete
    t = etabs.material.get_type_oapi('RMAT')
    assert t == 6  # Rebar

@open_etabs_file('shayesteh.EDB')
def test_get_mp_isotropic():
    etabs.set_current_unit('N', 'mm')
    e, nu, alpha = etabs.material.get_mp_isotropic('CONC')
    assert e > 0
    assert 0 < nu < 0.5

@open_etabs_file('shayesteh.EDB')
def test_set_mp_isotropic():
    etabs.set_current_unit('N', 'mm')
    ret = etabs.material.set_mp_isotropic('CONC', 28000, 0.2, 1e-5)
    assert ret == 0
    e, nu, _ = etabs.material.get_mp_isotropic('CONC')
    assert math.isclose(e, 28000, rel_tol=1e-3)

@open_etabs_file('shayesteh.EDB')
def test_get_weight_and_mass():
    etabs.set_current_unit('kgf', 'm')
    w, m = etabs.material.get_weight_and_mass('CONC')
    assert w > 0

@open_etabs_file('shayesteh.EDB')
def test_get_oconcrete():
    etabs.set_current_unit('N', 'mm')
    props = etabs.material.get_oconcrete('CONC')
    assert props is not None
    fc = props[0]
    assert fc > 0

@open_etabs_file('shayesteh.EDB')
def test_get_orebar():
    etabs.set_current_unit('N', 'mm')
    props = etabs.material.get_orebar('RMAT')
    assert props is not None
    fy = props[0]
    assert fy > 0

@open_etabs_file('shayesteh.EDB')
def test_change_name_and_delete():
    # Clean up any leftovers from prior runs (use overwrite+delete for robustness)
    etabs.SapModel.SetModelIsLocked(False)
    for nm in ('temp_mat_aaa', 'temp_mat_bbb'):
        etabs.SapModel.PropMaterial.SetMaterial(nm, 1)  # overwrite as Steel so Delete works
        etabs.SapModel.SetModelIsLocked(False)
        etabs.material.delete(nm)
    # add a temp Steel material, rename it, then delete it
    etabs.SapModel.SetModelIsLocked(False)
    etabs.SapModel.PropMaterial.SetMaterial('temp_mat_aaa', 1)  # Steel (type 1 is deletable)
    names_before = etabs.material.get_name_list()
    assert 'temp_mat_aaa' in names_before
    etabs.SapModel.SetModelIsLocked(False)
    ret_cn = etabs.material.change_name('temp_mat_aaa', 'temp_mat_bbb')
    assert ret_cn == 0
    names = etabs.material.get_name_list()
    assert 'temp_mat_bbb' in names
    assert 'temp_mat_aaa' not in names
    etabs.SapModel.SetModelIsLocked(False)
    ret = etabs.material.delete('temp_mat_bbb')
    assert ret == 0
    names = etabs.material.get_name_list()
    assert 'temp_mat_bbb' not in names

if __name__ == '__main__':
    from pathlib import Path
    etabs_api = Path(__file__).parent.parent
    import sys
    sys.path.insert(0, str(etabs_api))
    from etabs_obj import EtabsModel
    etabs = EtabsModel(backup=False)
    SapModel = etabs.SapModel
    test_get_rebar_sizes(etabs)
