import sys
from pathlib import Path
import pytest

etabs_api_path = Path(__file__).parent.parent / 'src'
sys.path.insert(0, str(etabs_api_path))

from shayesteh import etabs, open_etabs_file, get_temp_filepath


@open_etabs_file('shayesteh.EDB')
def test_set_load_cases_to_analyze():
    etabs.analyze.set_load_cases_to_analyze()
    flags = etabs.SapModel.Analyze.GetRunCaseFlag()[2]
    assert set(flags) == {True}

@open_etabs_file('shayesteh.EDB')
def test_get_run_case_flag():
    names, flags = etabs.analyze.get_run_case_flag()
    assert len(names) > 0
    assert len(names) == len(flags)

@open_etabs_file('shayesteh.EDB')
def test_get_case_status():
    names, status = etabs.analyze.get_case_status()
    assert len(names) > 0
    assert len(names) == len(status)

@open_etabs_file('shayesteh.EDB')
def test_get_active_dof():
    dof = etabs.analyze.get_active_dof()
    assert dof is not None
    assert len(dof) == 6

@open_etabs_file('shayesteh.EDB')
def test_set_run_case_flag():
    # disable all, then re-enable all
    etabs.analyze.set_run_case_flag('', False, all_=True)
    _, flags = etabs.analyze.get_run_case_flag()
    assert set(flags) == {False}
    etabs.analyze.set_run_case_flag('', True, all_=True)

@open_etabs_file('shayesteh.EDB')
def test_get_solver_option():
    opts = etabs.analyze.get_solver_option()
    assert opts is not None
