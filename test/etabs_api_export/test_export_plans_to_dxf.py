import sys
from pathlib import Path
import pytest
import pandas as pd

pytest.importorskip("ezdxf")

etabs_api_path = Path(__file__).parent.parent.parent / 'src'
sys.path.insert(0, str(etabs_api_path))

from etabs_api.etabs_api_export import export_plans_to_dxf

from shayesteh import etabs, open_etabs_file
from etabs_api.python_functions import get_temp_filepath


@open_etabs_file('shayesteh.EDB')
def test_export_to_dxf():
    filename = get_temp_filepath(suffix='dxf', random=True)
    export_plans_to_dxf.export_to_dxf(etabs=etabs, filename=filename, Open_file=True)
    assert filename.exists()


def test_export_to_dxf_slab_rebars_mock(tmp_path):
    pytest.importorskip("ezdxf")

    class _MockStory:
        def storyname_and_levels(self):
            return {"S1": 0.0}

        def get_story_boundbox(self, story_name, len_unit='m'):
            return (0.0, 0.0, 4.0, 1.0)

    class _MockFrameObj:
        def get_beams_columns_on_stories(self):
            return {"S1": (["B1"], ["C1"])}

        def get_xy_of_frame_points(self, name):
            if name == "B1":
                return (0.0, 0.0, 4.0, 0.0)
            return (2.0, -0.5, 2.0, 0.5)

        def get_section_type_and_geometry(self, names):
            return {name: {"b": 0.3, "d": 0.5} for name in names}

        def get_section_name(self, name):
            return "RECT"

    class _MockSapFrameObj:
        def GetLocalAxes(self, name):
            return (0.0,)

    class _MockDatabase:
        def get_slab_rebars_for_drawing(self, **kwargs):
            return pd.DataFrame(
                {
                    'Story': ['S1', 'S1', 'S1', 'S1'],
                    'StripObject': ['ST1', 'ST1', 'ST1', 'ST1'],
                    'Layer': ['A', 'A', 'A', 'A'],
                    'Station': [0.0, 4000.0, 0.0, 4000.0],
                    'Face': ['TOP', 'TOP', 'BOT', 'BOT'],
                    'Area': [180.0, 240.0, 170.0, 220.0],
                    'GlobalX': [0.0, 4.0, 0.0, 4.0],
                    'GlobalY': [0.0, 0.0, 0.0, 0.0],
                    'Status': ['OK', 'OK', 'OK', 'OK'],
                    'VArea': [0.0, 0.0, 0.0, 0.0],
                }
            )

    class _MockEtabs:
        def __init__(self):
            self.story = _MockStory()
            self.frame_obj = _MockFrameObj()
            self.SapModel = type("_Sap", (), {"FrameObj": _MockSapFrameObj()})()
            self.database = _MockDatabase()

    out = tmp_path / 'slab_rebars_export.dxf'
    export_plans_to_dxf.export_to_dxf_slab_rebars(
        etabs=_MockEtabs(),
        filename=out,
        top_bottom='both',
    )
    assert out.exists()
    assert out.stat().st_size > 0