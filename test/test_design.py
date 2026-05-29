import sys
from pathlib import Path
import pytest

import pandas as pd

etabs_api_path = Path(__file__).parent.parent / 'src'
sys.path.insert(0, str(etabs_api_path))

from shayesteh import etabs, open_etabs_file, get_temp_filepath

@open_etabs_file('shayesteh.EDB')
def test_set_concrete_framing_type():
    etabs.design.set_concrete_framing_type()
    beam_names, column_names = etabs.frame_obj.get_beams_columns(type_=2)
    etabs.SapModel.DesignConcrete.SetCode("ACI 318-19")
    etabs.design.set_concrete_framing_type()
    for name in beam_names + column_names:
        ret = etabs.SapModel.DesignConcrete.ACI318_19.GetOverwrite(name,1)
        assert ret[0] == 2
    etabs.design.set_concrete_framing_type(type_=1)
    for name in beam_names + column_names:
        ret = etabs.SapModel.DesignConcrete.ACI318_19.GetOverwrite(name,1)
        assert ret[0] == 1

@open_etabs_file('shayesteh.EDB')
def test_get_code_string():
    code = "ACI 318-08"
    code_string = etabs.design.get_code_string(code=code)
    assert code_string == "ACI318_08_IBC2009"

@open_etabs_file('shayesteh.EDB')
def test_get_code_string_special_cases():
    """Test get_code_string for AS, NZS and AISC special-case codes."""
    design = etabs.design
    assert design.get_code_string(code="AS 3600-09") == "AS_3600_09"
    assert design.get_code_string(code="AS 4100-1998") == "Australian_AS4100_98"
    assert design.get_code_string(code="AS 4100:2020") == "Australian_AS4100_2020"
    assert design.get_code_string(code="NZS 3404-97") == "NewZealand_NZS3404_97"
    assert design.get_code_string(code="AISC 360-05 IBC2006") == "AISC360_05_IBC2006"
    assert design.get_code_string(code="ACI 318-14") == "ACI318_14"
    assert design.get_code_string(code="AISC 360-16") == "AISC360_16"

@open_etabs_file('shayesteh.EDB')
def test_get_overwrite():
    """get_overwrite returns (value, prog_det) tuple via the active concrete code."""
    etabs.SapModel.DesignConcrete.SetCode("ACI 318-14")
    beam_names, column_names = etabs.frame_obj.get_beams_columns(type_=2)
    name = (beam_names + column_names)[0]
    result = etabs.design.get_overwrite(name, 1, type_='Concrete')
    assert result is not None
    value, prog_det = result
    assert isinstance(value, float)
    assert isinstance(prog_det, bool)

@open_etabs_file('shayesteh.EDB')
def test_get_preference():
    """get_preference returns a float for the active concrete code."""
    etabs.SapModel.DesignConcrete.SetCode("ACI 318-14")
    # item 1 is Time history design (0=envelopes, 1=step-by-step) for ACI 318-14
    result = etabs.design.get_preference(1, type_='Concrete')
    assert result is not None
    assert isinstance(result, float)

@open_etabs_file('shayesteh.EDB')
def test_set_phi_joint_shear_aci19():
    phi_joint_shear = 0.87
    etabs.SapModel.DesignConcrete.SetCode("ACI 318-19")
    etabs.design.set_phi_joint_shear(value=phi_joint_shear)
    ret = etabs.SapModel.DesignConcrete.ACI318_19.GetPreference(15)
    assert ret[0] == phi_joint_shear

@open_etabs_file('shayesteh.EDB')
def test_set_phi_joint_shear_aci14():
    phi_joint_shear = 0.87
    etabs.SapModel.DesignConcrete.SetCode("ACI 318-14")
    etabs.design.set_phi_joint_shear(value=phi_joint_shear)
    ret = etabs.SapModel.DesignConcrete.ACI318_14.GetPreference(15)
    assert ret[0] == phi_joint_shear

@open_etabs_file('shayesteh.EDB')
def test_set_phi_joint_shear_aci11():
    phi_joint_shear = 0.87
    etabs.SapModel.DesignConcrete.SetCode("ACI 318-11")
    with pytest.raises(AttributeError) as err:
        etabs.design.set_phi_joint_shear(value=phi_joint_shear)
        ret = etabs.SapModel.DesignConcrete.ACI318_11.GetPreference(15)
        assert ret[0] == phi_joint_shear

@open_etabs_file('shayesteh.EDB')
def test_set_phi_joint_shear_aci08():
    phi_joint_shear = 0.87
    etabs.SapModel.DesignConcrete.SetCode("ACI 318-08")
    etabs.design.set_phi_joint_shear(value=phi_joint_shear)
    ret = etabs.SapModel.DesignConcrete.ACI318_08_IBC2009.GetPreference(10)
    assert ret[0] == phi_joint_shear

@open_etabs_file('shayesteh.EDB')
def test_get_rho_of_beams():
    rhos, texts = etabs.design.get_rho_of_beams(['130'], distances=[0])
    assert len(rhos) == len(texts)
    assert isinstance(texts[0], str)
    print(texts[0])
    assert pytest.approx(rhos[0], abs=.001) == .014598

@open_etabs_file('madadi.EDB')
def test_get_deflection_of_beams():
    filename = Path(__file__).absolute().parent / 'files' / 'dataframe' / 'beam_deflection_madadi_157.csv'
    df = pd.read_csv(filename)
    df.Name = df.Name.astype(str)
    dead = etabs.load_patterns.get_special_load_pattern_names(1)
    supper_dead = etabs.load_patterns.get_special_load_pattern_names(2)
    l1 = etabs.load_patterns.get_special_load_pattern_names(3)
    l2 = etabs.load_patterns.get_special_load_pattern_names(4)
    l3 = etabs.load_patterns.get_special_load_pattern_names(11)
    lives = l1 + l2 + l3
    defs1, defs2, *_ = etabs.design.get_deflection_of_beams(
        dead=dead,
        supper_dead=supper_dead,
        lives=lives,
        beam_names=df,
        distances_for_calculate_rho=['middle'],
    )
    assert pytest.approx(defs1[0], abs=.01) == 0.3496
    assert pytest.approx(defs2[0], abs=.01) == 2.2288

@open_etabs_file('madadi.EDB')
def test_get_deflection_of_beams_console():
    filename = Path(__file__).absolute().parent / 'files' / 'dataframe' / 'beam_deflection_madadi_10.csv'
    df = pd.read_csv(filename)
    df.Name = df.Name.astype(str)
    dead = etabs.load_patterns.get_special_load_pattern_names(1)
    supper_dead = etabs.load_patterns.get_special_load_pattern_names(2)
    l1 = etabs.load_patterns.get_special_load_pattern_names(3)
    l2 = etabs.load_patterns.get_special_load_pattern_names(4)
    l3 = etabs.load_patterns.get_special_load_pattern_names(11)
    lives = l1 + l2 + l3
    etabs.design.get_deflection_of_beams(
        dead=dead,
        supper_dead=supper_dead,
        lives=lives,
        beam_names=df,
        distances_for_calculate_rho=['start'],
        rhos=[0.002533],
    )
    assert True

# @open_etabs_file('madadi.EDB')
@open_etabs_file('rashidzadeh.EDB')
def test_get_deflection_of_beams_console2():
    filename = Path(__file__).absolute().parent / 'files' / 'dataframe' / 'beam_deflection_rashidzadeh_console2.csv'
    df = pd.read_csv(filename)
    df.Name = df.Name.astype(str)
    dead = etabs.load_patterns.get_special_load_pattern_names(1)
    supper_dead = etabs.load_patterns.get_special_load_pattern_names(2)
    l1 = etabs.load_patterns.get_special_load_pattern_names(3)
    l2 = etabs.load_patterns.get_special_load_pattern_names(4)
    l3 = etabs.load_patterns.get_special_load_pattern_names(11)
    lives = l1 + l2 + l3
    defs1, defs2, texts = etabs.design.get_deflection_of_beams(
        dead=dead,
        supper_dead=supper_dead,
        lives=lives,
        beam_names=df,
        distances_for_calculate_rho='start', #The frame is reverse
    )
    # print(f'{defs1=}\n\n\n')
    # print(f'{defs2=}')
    # print(f'{texts=}')
    assert True

@open_etabs_file('madadi.EDB')
def test_get_deflection_check_result():
    from etabs_api import design
    text = design.get_deflection_check_result(
        -1.8,
        -2.4,
        800,
    )
    print(text)
    assert isinstance(text, str)

@open_etabs_file('madadi.EDB')
def test_model_designed():
    assert not etabs.design.model_designed()
    etabs.run_analysis()
    assert not etabs.design.model_designed()
    etabs.start_design()
    assert etabs.design.model_designed()
    assert not etabs.design.model_designed(type_='Steel')

@open_etabs_file('madadi.EDB')
def test_get_concrete_columns_pmm_table():
    df = etabs.design.get_concrete_columns_pmm_table()
    assert df is not None
    assert isinstance(df, pd.DataFrame)

@open_etabs_file('shayesteh.EDB')
def test_set_code():
    etabs.design.set_code("ACI 318-14", type_='Concrete')
    code = etabs.SapModel.DesignConcrete.GetCode()[0]
    assert code == "ACI 318-14"

@open_etabs_file('shayesteh.EDB')
def test_get_results_available():
    result = etabs.design.get_results_available(type_='Concrete')
    assert isinstance(result, bool)

@open_etabs_file('shayesteh.EDB')
def test_get_design_section():
    etabs.SapModel.DesignConcrete.SetCode("ACI 318-14")
    beam_names, _ = etabs.frame_obj.get_beams_columns(type_=2)
    name = beam_names[0]
    section = etabs.design.get_design_section(name, type_='Concrete')
    assert section is not None
    assert isinstance(section, str)

@open_etabs_file('shayesteh.EDB')
def test_set_design_section():
    etabs.SapModel.DesignConcrete.SetCode("ACI 318-14")
    beam_names, _ = etabs.frame_obj.get_beams_columns(type_=2)
    name = beam_names[0]
    current_section = etabs.design.get_design_section(name, type_='Concrete')
    result = etabs.design.set_design_section(
        name, current_section, last_analysis=True, type_='Concrete',
    )
    assert result is True

@open_etabs_file('shayesteh.EDB')
def test_set_combo_strength():
    combos = etabs.SapModel.RespCombo.GetNameList()[1]
    if combos:
        result = etabs.design.set_combo_strength(combos[0], True, type_='Concrete')
        assert result is True

@open_etabs_file('madadi.EDB')
def test_get_summary_results_beam():
    etabs.run_analysis()
    etabs.start_design()
    beam_names, _ = etabs.frame_obj.get_beams_columns(type_=2)
    name = beam_names[0]
    df = etabs.design.get_summary_results_beam(name)
    assert df is not None
    assert isinstance(df, pd.DataFrame)
    assert 'TopArea' in df.columns
    assert 'BotArea' in df.columns

@open_etabs_file('madadi.EDB')
def test_get_summary_results_column():
    etabs.run_analysis()
    etabs.start_design()
    _, column_names = etabs.frame_obj.get_beams_columns(type_=2)
    name = column_names[0]
    df = etabs.design.get_summary_results_column(name)
    assert df is not None
    assert isinstance(df, pd.DataFrame)
    assert 'PMMRatio' in df.columns

@open_etabs_file('madadi.EDB')
def test_get_summary_results_joint():
    etabs.run_analysis()
    etabs.start_design()
    _, column_names = etabs.frame_obj.get_beams_columns(type_=2)
    name = column_names[0]
    df = etabs.design.get_summary_results_joint(name)
    # May be None if no joint design results exist; just check type
    assert df is None or isinstance(df, pd.DataFrame)

@open_etabs_file('shayesteh.EDB')
def test_get_rebar_prefs_beam():
    etabs.SapModel.DesignConcrete.SetCode("ACI 318-14")
    result = etabs.design.get_rebar_prefs_beam(1)
    assert result is not None
    assert isinstance(result, str)

@open_etabs_file('shayesteh.EDB')
def test_get_rebar_prefs_column():
    etabs.SapModel.DesignConcrete.SetCode("ACI 318-14")
    result = etabs.design.get_rebar_prefs_column(1)
    assert result is not None
    assert isinstance(result, str)

# ------------------------------------------------------------------ #
#  Slab design / DesignStrip tests                                    #
# ------------------------------------------------------------------ #

@open_etabs_file('shayesteh.EDB')
def test_get_design_strip_names():
    names = etabs.design.get_design_strip_names()
    assert isinstance(names, list)

@open_etabs_file('shayesteh.EDB')
def test_get_design_strip():
    names = etabs.design.get_design_strip_names()
    if not names:
        return
    df = etabs.design.get_design_strip(names[0])
    assert df is not None
    assert isinstance(df, pd.DataFrame)
    assert 'Point' in df.columns
    assert 'GlobalX' in df.columns

@open_etabs_file('shayesteh.EDB')
def test_get_design_strip_include_type():
    names = etabs.design.get_design_strip_names()
    if not names:
        return
    df = etabs.design.get_design_strip(names[0], include_type=True)
    assert df is not None
    assert isinstance(df, pd.DataFrame)
    assert 'DesignType' in df.columns

@open_etabs_file('shayesteh.EDB')
def test_get_slab_flexure_and_shear():
    etabs.start_slab_design()
    df = etabs.design.get_slab_flexure_and_shear()
    assert df is None or isinstance(df, pd.DataFrame)
    if df is not None:
        assert 'FTopArea' in df.columns
        assert 'FBotArea' in df.columns

@open_etabs_file('shayesteh.EDB')
def test_get_slab_summary_results_flexure_and_shear():
    etabs.start_slab_design()
    df = etabs.design.get_slab_summary_results_flexure_and_shear()
    assert df is None or isinstance(df, pd.DataFrame)
    if df is not None:
        assert 'SpanID' in df.columns
        assert 'Status' in df.columns

@open_etabs_file('shayesteh.EDB')
def test_get_slab_summary_results_span_definition():
    etabs.start_slab_design()
    df = etabs.design.get_slab_summary_results_span_definition()
    assert df is None or isinstance(df, pd.DataFrame)
    if df is not None:
        assert 'SpanLength' in df.columns
        assert 'DesignStripName' in df.columns

if __name__ == '__main__':
    test_get_deflection_of_beams_console()

