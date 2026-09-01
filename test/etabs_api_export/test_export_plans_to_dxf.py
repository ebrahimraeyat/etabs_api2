import sys
from pathlib import Path
import pytest
import pandas as pd

pytest.importorskip("ezdxf")

etabs_api_path = Path(__file__).parent.parent.parent / 'src'
sys.path.insert(0, str(etabs_api_path))

from etabs_api.etabs_api_export import export_plans_to_dxf, export_steel_frame_plan_to_dxf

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


def test_export_to_dxf_slab_rebars_uses_temp_when_filename_omitted(tmp_path, monkeypatch):
    pytest.importorskip("ezdxf")

    class _MockStory:
        def storyname_and_levels(self):
            return {"S1": 0.0}

        def get_story_boundbox(self, story_name, len_unit='m'):
            return (0.0, 0.0, 4.0, 1.0)

    class _MockFrameObj:
        def get_beams_columns_on_stories(self):
            return {"S1": ([], [])}

        def get_section_type_and_geometry(self, names):
            return {}

    class _MockDatabase:
        def get_slab_rebars_for_drawing(self, **kwargs):
            return pd.DataFrame(
                {
                    'Story': ['S1', 'S1'],
                    'StripObject': ['ST1', 'ST1'],
                    'Layer': ['A', 'A'],
                    'Station': [0.0, 4000.0],
                    'Face': ['TOP', 'TOP'],
                    'Area': [180.0, 240.0],
                    'GlobalX': [0.0, 4.0],
                    'GlobalY': [0.0, 0.0],
                    'Status': ['OK', 'OK'],
                    'VArea': [0.0, 0.0],
                }
            )

    class _MockEtabs:
        def __init__(self):
            self.story = _MockStory()
            self.frame_obj = _MockFrameObj()
            self.database = _MockDatabase()

    out = tmp_path / 'temp_slab_rebars.dxf'
    monkeypatch.setattr(export_plans_to_dxf, 'get_temp_filepath', lambda **kwargs: out)

    bridge = export_plans_to_dxf.export_to_dxf_slab_rebars(
        etabs=_MockEtabs(),
        top_bottom='top',
    )

    assert bridge['dxf_output_path'] == out
    assert out.exists()
    assert out.stat().st_size > 0


def test_export_to_dxf_slab_rebars_adds_story_beam_geometry_for_hooks(tmp_path):
    pytest.importorskip("ezdxf")

    class _MockStory:
        def storyname_and_levels(self):
            return {"S1": 0.0}

    class _MockFrameObj:
        def get_beams_columns_on_stories(self):
            return {"S1": (["B1"], [])}

        def get_xy_of_frame_points(self, name):
            return (5000.0, 0.0, 6000.0, 0.0)

        def get_section_type_and_geometry(self, names):
            return {name: {"b": 1000.0, "d": 500.0} for name in names}

    class _MockDatabase:
        def get_slab_rebars_for_drawing(self, **kwargs):
            return pd.DataFrame(
                {
                    'Story': ['S1', 'S1'],
                    'StripObject': ['ST1', 'ST1'],
                    'Layer': ['A', 'A'],
                    'Station': [0.0, 4800.0],
                    'Face': ['TOP', 'TOP'],
                    'Area': [260.0, 260.0],
                    'GlobalX': [0.0, 4800.0],
                    'GlobalY': [0.0, 0.0],
                    'Status': ['OK', 'OK'],
                    'VArea': [0.0, 0.0],
                }
            )

    class _MockEtabs:
        def __init__(self):
            self.story = _MockStory()
            self.frame_obj = _MockFrameObj()
            self.database = _MockDatabase()

        def set_current_unit(self, force, length):
            return None

    out = tmp_path / 'slab_rebars_beam_hooks.dxf'
    bridge = export_plans_to_dxf.export_to_dxf_slab_rebars(
        etabs=_MockEtabs(),
        filename=out,
        top_bottom='top',
        optimizer_params={'d_effective': 400.0, 'cover': 25.0},
        draw_floor_plan=False,
    )

    regions = bridge['strips'][('S1', 'ST1', 'A')]['top']['regions']
    assert regions[0]['hook_end'] is True
    assert regions[0]['end'] == pytest.approx(4975.0, abs=1e-3)
    assert out.exists()


def test_story_geometry_infers_opening_from_missing_floor_and_beam_area():
    pytest.importorskip("shapely")

    class _MockFrameObj:
        def get_beams_columns_on_stories(self):
            return {"S1": ([], [])}

    class _MockArea:
        def get_points_coordinate_of_all_areas(self, type_='floor'):
            if type_ in ('opening', 'wall'):
                return {}
            return {
                'F1': [(0, 0), (10000, 0), (10000, 4000), (0, 4000)],
                'F2': [(0, 6000), (10000, 6000), (10000, 10000), (0, 10000)],
                'F3': [(0, 4000), (4000, 4000), (4000, 6000), (0, 6000)],
                'F4': [(6000, 4000), (10000, 4000), (10000, 6000), (6000, 6000)],
            }

        def get_label_from_name(self, name):
            return name, 'S1'

    mock_etabs = type(
        '_MockEtabs',
        (),
        {'frame_obj': _MockFrameObj(), 'area': _MockArea()},
    )()

    geometry = export_plans_to_dxf._build_slab_rebar_story_geometry(mock_etabs)

    story_geometry = geometry['by_story']['S1']
    assert len(story_geometry['slab_polygons']) == 4
    assert len(story_geometry['opening_polygons']) == 1
    opening = story_geometry['opening_polygons'][0]
    assert min(x for x, _ in opening) == pytest.approx(4000.0)
    assert max(x for x, _ in opening) == pytest.approx(6000.0)
    assert min(y for _, y in opening) == pytest.approx(4000.0)
    assert max(y for _, y in opening) == pytest.approx(6000.0)


def test_story_geometry_uses_wall_polygons_to_close_floor_void():
    pytest.importorskip("shapely")

    class _MockFrameObj:
        def get_beams_columns_on_stories(self):
            return {"S1": ([], [])}

    class _MockArea:
        def get_points_coordinate_of_all_areas(self, type_='floor'):
            if type_ == 'opening':
                return {}
            if type_ == 'wall':
                return {
                    'W1': [(0, 4000), (100, 4000), (100, 6000), (0, 6000)],
                }
            return {
                'F1': [(0, 0), (10000, 0), (10000, 4000), (0, 4000)],
                'F2': [(0, 6000), (10000, 6000), (10000, 10000), (0, 10000)],
                'F3': [(4000, 4000), (10000, 4000), (10000, 6000), (4000, 6000)],
            }

        def get_label_from_name(self, name):
            return name, 'S1'

    mock_etabs = type(
        '_MockEtabs',
        (),
        {'frame_obj': _MockFrameObj(), 'area': _MockArea()},
    )()

    geometry = export_plans_to_dxf._build_slab_rebar_story_geometry(mock_etabs)

    story_geometry = geometry['by_story']['S1']
    assert len(story_geometry['wall_polygons']) == 1
    assert len(story_geometry['keepout_polygons']) == 1
    opening = story_geometry['opening_polygons'][0]
    assert min(x for x, _ in opening) == pytest.approx(100.0)
    assert max(x for x, _ in opening) == pytest.approx(4000.0)
    assert min(y for _, y in opening) == pytest.approx(4000.0)
    assert max(y for _, y in opening) == pytest.approx(6000.0)


def test_story_geometry_does_not_infer_exterior_notch_as_void():
    pytest.importorskip("shapely")

    class _MockFrameObj:
        def get_beams_columns_on_stories(self):
            return {"S1": ([], [])}

    class _MockArea:
        def get_points_coordinate_of_all_areas(self, type_='floor'):
            if type_ in ('opening', 'wall'):
                return {}
            return {
                'F1': [(0, 0), (10000, 0), (10000, 4000), (0, 4000)],
                'F2': [(4000, 4000), (10000, 4000), (10000, 10000), (4000, 10000)],
            }

        def get_label_from_name(self, name):
            return name, 'S1'

    mock_etabs = type(
        '_MockEtabs',
        (),
        {'frame_obj': _MockFrameObj(), 'area': _MockArea()},
    )()

    geometry = export_plans_to_dxf._build_slab_rebar_story_geometry(mock_etabs)

    assert 'opening_polygons' not in geometry['by_story']['S1']


def test_story_geometry_ignores_floor_areas_without_structural_section():
    pytest.importorskip("shapely")

    class _MockStory:
        def get_story_boundbox(self, story_name, len_unit='mm'):
            return (0.0, 0.0, 10000.0, 10000.0)

    class _MockFrameObj:
        def get_beams_columns_on_stories(self):
            return {"S1": ([], [])}

    class _MockDatabase:
        def read(self, table_key, to_dataframe=True):
            assert table_key == "Area Assignments - Section Properties"
            return pd.DataFrame(
                {
                    'UniqueName': ['F1', 'F2', 'F3', 'F4', 'VOID'],
                    'PropType': ['Slab', 'Slab', 'Slab', 'Slab', 'None'],
                }
            )

    class _MockArea:
        def get_points_coordinate_of_all_areas(self, type_='floor'):
            if type_ in ('opening', 'wall'):
                return {}
            return {
                'F1': [(0, 0), (10000, 0), (10000, 4000), (0, 4000)],
                'F2': [(0, 6000), (10000, 6000), (10000, 10000), (0, 10000)],
                'F3': [(0, 4000), (4000, 4000), (4000, 6000), (0, 6000)],
                'F4': [(6000, 4000), (10000, 4000), (10000, 6000), (6000, 6000)],
                'VOID': [(4000, 4000), (6000, 4000), (6000, 6000), (4000, 6000)],
            }

        def get_label_from_name(self, name):
            return name, 'S1'

    mock_etabs = type(
        '_MockEtabs',
        (),
        {'story': _MockStory(), 'frame_obj': _MockFrameObj(), 'area': _MockArea(), 'database': _MockDatabase()},
    )()

    geometry = export_plans_to_dxf._build_slab_rebar_story_geometry(mock_etabs)

    story_geometry = geometry['by_story']['S1']
    assert len(story_geometry['slab_polygons']) == 4
    opening = story_geometry['opening_polygons'][0]
    assert min(x for x, _ in opening) == pytest.approx(4000.0)
    assert max(x for x, _ in opening) == pytest.approx(6000.0)
    assert min(y for _, y in opening) == pytest.approx(4000.0)
    assert max(y for _, y in opening) == pytest.approx(6000.0)


def test_export_to_dxf_slab_rebars_cuts_bars_at_wall_closed_void(tmp_path):
    pytest.importorskip("ezdxf")
    pytest.importorskip("shapely")

    class _MockStory:
        def storyname_and_levels(self):
            return {"S1": 0.0}

    class _MockFrameObj:
        def get_beams_columns_on_stories(self):
            return {"S1": ([], [])}

        def get_section_type_and_geometry(self, names):
            return {}

    class _MockArea:
        def get_points_coordinate_of_all_areas(self, type_='floor'):
            if type_ == 'opening':
                return {}
            if type_ == 'wall':
                return {
                    'W1': [(0, 4000), (100, 4000), (100, 6000), (0, 6000)],
                }
            return {
                'F1': [(0, 0), (10000, 0), (10000, 4000), (0, 4000)],
                'F2': [(0, 6000), (10000, 6000), (10000, 10000), (0, 10000)],
                'F3': [(4000, 4000), (10000, 4000), (10000, 6000), (4000, 6000)],
            }

        def get_label_from_name(self, name):
            return name, 'S1'

    class _MockDatabase:
        def get_slab_rebars_for_drawing(self, **kwargs):
            return pd.DataFrame(
                {
                    'Story': ['S1', 'S1'],
                    'StripObject': ['ST1', 'ST1'],
                    'Layer': ['A', 'A'],
                    'Station': [0.0, 10000.0],
                    'Face': ['TOP', 'TOP'],
                    'Area': [260.0, 260.0],
                    'GlobalX': [0.0, 10000.0],
                    'GlobalY': [5000.0, 5000.0],
                    'Status': ['OK', 'OK'],
                    'VArea': [0.0, 0.0],
                }
            )

    class _MockEtabs:
        def __init__(self):
            self.story = _MockStory()
            self.frame_obj = _MockFrameObj()
            self.area = _MockArea()
            self.database = _MockDatabase()

        def set_current_unit(self, force, length):
            return None

    out = tmp_path / 'slab_rebars_perimeter_void.dxf'
    bridge = export_plans_to_dxf.export_to_dxf_slab_rebars(
        etabs=_MockEtabs(),
        filename=out,
        top_bottom='top',
        optimizer_params={'cover': 25.0},
        draw_floor_plan=False,
    )

    regions = bridge['strips'][('S1', 'ST1', 'A')]['top']['regions']
    assert len(regions) == 1
    assert regions[0]['start'] == pytest.approx(4025.0, abs=1e-3)
    assert regions[0]['hook_start'] is True
    assert bridge['dxf_drawn_region_count'] == 1
    assert out.exists()


def test_inferred_openings_exclude_exterior_gaps_and_beam_footprints():
    pytest.importorskip("shapely")
    slabs_around_void = [
        [(0, 0), (10000, 0), (10000, 4000), (0, 4000)],
        [(0, 6000), (10000, 6000), (10000, 10000), (0, 10000)],
        [(0, 4000), (4000, 4000), (4000, 6000), (0, 6000)],
        [(6000, 4000), (10000, 4000), (10000, 6000), (6000, 6000)],
    ]
    beam = [[(4900, 4000), (5100, 4000), (5100, 6000), (4900, 6000)]]

    openings = export_plans_to_dxf._infer_opening_polygons(slabs_around_void, beam)

    assert len(openings) == 2
    assert all(not any(4900 < x < 5100 for x, _ in opening) for opening in openings)

    slabs_with_exterior_gap = slabs_around_void[:-1]
    assert export_plans_to_dxf._infer_opening_polygons(slabs_with_exterior_gap, []) == []


def test_export_steel_frame_plan_to_dxf_mock(tmp_path):
    pytest.importorskip("ezdxf")

    class _MockStory:
        def storyname_and_levels(self):
            return {"S1": 0.0}

        def get_story_boundbox(self, story_name, len_unit='m'):
            return (0.0, 0.0, 4.0, 3.0)

    class _MockFrameObj:
        def get_beams_columns_on_stories(self):
            return {"S1": (["B1", "B2"], [])}

        def get_xy_of_frame_points(self, name):
            if name == "B1":
                return (0.0, 0.0, 4.0, 0.0)
            return (2.0, 3.0, 2.0, 0.0)

        def get_section_type_and_geometry(self, names):
            return {
                "B1": {"b": 0.3, "d": 0.5},
                "B2": {"b": 0.2, "d": 0.25},
            }

        def get_section_name(self, name):
            return "W300x50" if name == "B1" else "W200x40"

    class _MockSapFrameObj:
        def GetReleases(self, name):
            if name == "B1":
                return ((False, False, False, False, False, False), (True, True, True, True, True, True))
            return ((True, True, True, True, True, True), (False, False, False, False, False, False))

    class _MockEtabs:
        def __init__(self):
            self.story = _MockStory()
            self.frame_obj = _MockFrameObj()
            self.SapModel = type("_Sap", (), {"FrameObj": _MockSapFrameObj()})()

        def set_current_unit(self, force, length):
            return None

    out = tmp_path / 'steel_frame_plan.dxf'
    export_steel_frame_plan_to_dxf(
        etabs=_MockEtabs(),
        filename=out,
        Open_file=False,
        stories=["S1"],
        trim_intersections=True,
    )
    assert out.exists()
    assert out.stat().st_size > 0
    import ezdxf
    doc = ezdxf.readfile(str(out))
    layer_names = {layer.dxf.name for layer in doc.layers}
    assert 'STEEL_MAIN_BEAM' in layer_names
    assert 'STEEL_SECONDARY_BEAM' in layer_names
    assert 'STEEL_CONNECTION' in layer_names
    assert 'STEEL_LABEL' in layer_names