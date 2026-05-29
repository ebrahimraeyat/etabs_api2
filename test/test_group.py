import sys
from pathlib import Path
import pytest

etabs_api_path = Path(__file__).parent.parent / 'src'
sys.path.insert(0, str(etabs_api_path))

from shayesteh import etabs, open_etabs_file

@open_etabs_file('shayesteh.EDB')
def test_names():
    names = etabs.group.names()
    assert len(names) == 1
    assert names[0] == 'ALL'

@open_etabs_file('shayesteh.EDB')
def test_add():
    etabs.group.add('sec')
    names = etabs.group.names()
    assert 'sec' in names

@open_etabs_file('shayesteh.EDB')
def test_count_group():
    n = etabs.group.count()
    assert n >= 1  # at least 'ALL'

@open_etabs_file('shayesteh.EDB')
def test_get_name_list_group():
    names = etabs.group.get_name_list()
    assert 'ALL' in names

@open_etabs_file('shayesteh.EDB')
def test_get_group():
    result = etabs.group.get_group('ALL')
    assert result is not None

@open_etabs_file('shayesteh.EDB')
def test_get_assignments_group():
    result = etabs.group.get_assignments('ALL')
    assert result is not None
    count = result[0]
    assert count >= 0

@open_etabs_file('shayesteh.EDB')
def test_delete_group():
    etabs.group.add('temp_grp_xyz')
    assert 'temp_grp_xyz' in etabs.group.get_name_list()
    ret = etabs.group.delete('temp_grp_xyz')
    assert ret == 0
    assert 'temp_grp_xyz' not in etabs.group.get_name_list()

