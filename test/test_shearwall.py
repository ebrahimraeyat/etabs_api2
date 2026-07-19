import sys
from pathlib import Path
import pytest

import numpy as np
import pandas as pd

etabs_api_path = Path(__file__).parent.parent / 'src'
sys.path.insert(0, str(etabs_api_path))

from shayesteh import etabs, open_etabs_file, version
from etabs_api.shearwall import ShearWall


class FakeShearWallDatabase:
    def __init__(self):
        self.table_key = 'Shear Wall Pier Design Overwrites - ACI 318-19'
        self.written_table_key = None
        self.written_df = None
        self.df = pd.DataFrame([
            {
                'Story': 'Story1',
                'Pier': 'P1',
                'EndBar': '12d',
                'EdgeBar': '12d',
                'EdgeBarSpc': '200',
                'ClearCover': '30',
                'DesignCheck': 'Design',
                'Material': 'C25',
            },
            {
                'Story': 'Story2',
                'Pier': 'P2',
                'EndBar': '12d',
                'EdgeBar': '12d',
                'EdgeBarSpc': '200',
                'ClearCover': '30',
                'DesignCheck': 'Design',
                'Material': 'C25',
            },
        ])

    def table_name_that_containe_texts(self, partial_strings):
        return self.table_key

    def read(self, table_key, to_dataframe=True):
        return self.df.copy()

    def write(self, table_key, data):
        self.written_table_key = table_key
        self.written_df = data.copy()
        return 'write-result'


class FakeShearWallEtabs:
    def __init__(self):
        self.SapModel = object()
        self.database = FakeShearWallDatabase()
        self.unlocked = False

    def unlock_model(self):
        self.unlocked = True


@pytest.mark.unit
def test_assign_uniform_reinforcing_updates_selected_pier_story():
    fake_etabs = FakeShearWallEtabs()
    shearwall = ShearWall(fake_etabs)

    ret = shearwall.assign_uniform_reinforcing(
        piers='P1',
        stories='Story1',
        material='C30',
        distributed_bar_size=16,
        spacing=250,
        clear_cover=25,
        end_bar_size=20,
    )

    assert ret == 'write-result'
    assert fake_etabs.unlocked
    assert fake_etabs.database.written_table_key == fake_etabs.database.table_key
    df = fake_etabs.database.written_df
    assert df.loc[0, 'EndBar'] == '20d'
    assert df.loc[0, 'EdgeBar'] == '16d'
    assert df.loc[0, 'EdgeBarSpc'] == '250'
    assert df.loc[0, 'ClearCover'] == '25'
    assert df.loc[0, 'DesignCheck'] == 'Check'
    assert df.loc[0, 'Material'] == 'C30'
    assert df.loc[1, 'EndBar'] == '12d'
    assert df.loc[1, 'Material'] == 'C25'

@open_etabs_file('two_earthquakes.EDB')
def test_set_modifiers():
    etabs.shearwall.set_modifiers()
    names = etabs.SapModel.AreaObj.GetLabelNameList()[1]
    for label in names:
        if etabs.SapModel.AreaObj.GetDesignOrientation(label)[0] == 1:
            curr_modifiers = list(etabs.SapModel.AreaObj.GetModifiers(label)[0])
            assert set(curr_modifiers[:6]) == {.01}

def test_create_25percent_file():
    main_file_path, filename = etabs.shearwall.create_25percent_file()
    assert filename.exists()
    assert main_file_path == etabs.get_filename()

@open_etabs_file('two_earthquakes.EDB')
def test_start_design():
    df = etabs.shearwall.start_design()
    assert "DCRatio" in df.columns
    assert df.shape[0] == 14

@open_etabs_file('two_earthquakes.EDB')
def test_set_design_type():
    etabs.shearwall.set_design_type(type_="Design")
    table_key = 'Shear Wall Pier Design Overwrites - ACI 318-14'
    df = etabs.database.read(table_key, to_dataframe=True)
    assert df['DesignCheck'].iloc[0] == 'Design'
    etabs.shearwall.set_design_type()
    df = etabs.database.read(table_key, to_dataframe=True)
    assert df['DesignCheck'].iloc[0] == 'Program Determined'

@open_etabs_file('two_earthquakes.EDB')
def test_get_wall_ratios():
    # etabs.shearwall.set_design_type(type_="Program Determined")
    df = etabs.shearwall.get_wall_ratios()
    assert "DCRatio" in df.columns
    assert df.shape[0] == 5
    
if __name__ == '__main__':
    test_get_wall_ratios()





