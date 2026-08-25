import sys
from pathlib import Path
import pytest
import math

import numpy as np
import pandas as pd

etabs_api_path = Path(__file__).parent.parent / 'src'
sys.path.insert(0, str(etabs_api_path))

from shayesteh import etabs, open_etabs_file, version


class _ConnectedBeamFrameApi:
    def __init__(self, frames, orientations, sections, connected, local_angle=0.0):
        self.frames = frames
        self.orientations = orientations
        self.sections = sections
        self.connected = connected
        self.local_angle = local_angle

    def GetPoints(self, name):
        return (*self.frames[name], 0)

    def GetDesignOrientation(self, name):
        return self.orientations[name], 0

    def GetSection(self, name):
        return self.sections[name], 0

    def GetConnectedFrames(self, name):
        names = self.connected[name]
        return len(names), names, 0

    def GetLocalAxes(self, name):
        return self.local_angle, 0


class _ConnectedBeamPointApi:
    def __init__(self, points, frames):
        self.points = points
        self.frames = frames

    def GetCoordCartesian(self, name):
        return (*self.points[name], 0)

    def GetConnectivity(self, point_name):
        names = [
            name for name, endpoints in self.frames.items()
            if point_name in endpoints
        ]
        point_numbers = [
            1 if self.frames[name][0] == point_name else 2
            for name in names
        ]
        return len(names), [2] * len(names), names, point_numbers, 0


class _ConnectedBeamPropFrameApi:
    def __init__(self, dimensions):
        self.dimensions = dimensions

    def GetRectangle(self, name):
        t3, t2 = self.dimensions[name]
        return 0, 'CONC', t3, t2, 0


class _ConnectedBeamEtabs:
    def __init__(self, frames, points, orientations, sections, dimensions,
                 connected, local_angle=0.0):
        self.SapModel = type('SapModel', (), {})()
        self.SapModel.FrameObj = _ConnectedBeamFrameApi(
            frames, orientations, sections, connected, local_angle
        )
        self.SapModel.PointObj = _ConnectedBeamPointApi(points, frames)
        self.SapModel.PropFrame = _ConnectedBeamPropFrameApi(dimensions)
        self.unit = ('kgf', 'cm')

    def get_current_unit(self):
        return self.unit

    def set_current_unit(self, force, length):
        self.unit = force, length


def _point_at_angle(angle, radius=1000.0, z=3000.0):
    angle_rad = math.radians(angle)
    return radius * math.cos(angle_rad), radius * math.sin(angle_rad), z


@pytest.mark.unit
def test_connected_beam_geometry_supports_six_beams_and_empty_faces():
    from etabs_api.frame_obj import FrameObj

    frames = {'C1': ('CI', 'CJ')}
    points = {'CI': (0.0, 0.0, 0.0), 'CJ': (0.0, 0.0, 3000.0)}
    beam_angles = {
        'B1': 30.0,
        'B2': 50.0,
        'B3': 120.0,
        'B4': 210.0,
        'B5': 300.0,
        'B6': 340.0,
    }
    for index, (beam, angle) in enumerate(beam_angles.items(), start=1):
        far_point = f'P{index}'
        points[far_point] = _point_at_angle(angle)
        frames[beam] = (far_point, 'CJ') if beam == 'B2' else ('CJ', far_point)

    orientations = {'C1': 1, **{beam: 2 for beam in beam_angles}}
    sections = {'C1': 'COL', **{beam: 'BEAM' for beam in beam_angles}}
    dimensions = {'COL': (600.0, 400.0), 'BEAM': (500.0, 300.0)}
    connected = {'C1': [*beam_angles]}
    etabs_mock = _ConnectedBeamEtabs(
        frames, points, orientations, sections, dimensions, connected,
        local_angle=30.0,
    )

    result = FrameObj(etabs_mock).get_width_of_beams_connected_to_column_in_2_3_axis_direction('C1')

    top_faces = result['joints']['j']['faces']
    assert [beam['name'] for beam in top_faces['+2']['beams']] == ['B1', 'B2']
    assert [beam['name'] for beam in top_faces['+3']['beams']] == ['B3']
    assert [beam['name'] for beam in top_faces['-2']['beams']] == ['B4']
    assert [beam['name'] for beam in top_faces['-3']['beams']] == ['B5', 'B6']
    assert all(not face['beams'] for face in result['joints']['i']['faces'].values())
    assert top_faces['+2']['column_face_width'] == 600.0
    assert top_faces['+3']['column_face_width'] == 400.0
    assert top_faces['+2']['beams'][1]['beam_end'] == 'j'
    assert top_faces['+2']['beams'][1]['local_angle'] == pytest.approx(20.0)
    assert top_faces['+2']['beams'][1]['projected_width'] == pytest.approx(
        300.0 / math.cos(math.radians(20.0))
    )
    assert result['skipped'] == []
    assert etabs_mock.unit == ('kgf', 'cm')


@pytest.mark.unit
def test_connected_beam_geometry_reports_unusable_beams():
    from etabs_api.frame_obj import FrameObj

    frames = {
        'C1': ('CI', 'CJ'),
        'GOOD': ('CJ', 'PG'),
        'ZERO': ('CJ', 'PZ'),
        'BAD_SECTION': ('CJ', 'PB'),
        'OTHER_COLUMN': ('CJ', 'PC'),
    }
    points = {
        'CI': (0.0, 0.0, 0.0),
        'CJ': (0.0, 0.0, 3000.0),
        'PG': (1000.0, 0.0, 3000.0),
        'PZ': (0.0, 0.0, 3000.0),
        'PB': (0.0, 1000.0, 3000.0),
        'PC': (0.0, 0.0, 6000.0),
    }
    orientations = {
        'C1': 1,
        'GOOD': 2,
        'ZERO': 2,
        'BAD_SECTION': 2,
        'OTHER_COLUMN': 1,
    }
    sections = {
        'C1': 'COL',
        'GOOD': 'BEAM',
        'ZERO': 'BEAM',
        'BAD_SECTION': 'NOT_RECTANGULAR',
        'OTHER_COLUMN': 'COL',
    }
    dimensions = {
        'COL': (600.0, 400.0),
        'BEAM': (500.0, 300.0),
    }
    connected = {'C1': ['GOOD', 'ZERO', 'BAD_SECTION', 'OTHER_COLUMN']}
    etabs_mock = _ConnectedBeamEtabs(
        frames, points, orientations, sections, dimensions, connected
    )

    result = FrameObj(etabs_mock).get_width_of_beams_connected_to_column_in_2_3_axis_direction('C1')

    assert [beam['name'] for beam in result['joints']['j']['faces']['+2']['beams']] == ['GOOD']
    assert {item['name'] for item in result['skipped']} == {'ZERO', 'BAD_SECTION'}
    assert etabs_mock.unit == ('kgf', 'cm')


@pytest.mark.integration
@open_etabs_file('akhonzadeh.EDB')
def test_connected_beam_geometry_akhonzadeh_column_213():
    column_name = '213'
    original_unit = etabs.get_current_unit()

    result = etabs.frame_obj.get_width_of_beams_connected_to_column_in_2_3_axis_direction(
        column_name
    )

    assert result['column']['name'] == column_name
    assert result['column']['t2'] > 0
    assert result['column']['t3'] > 0
    assert set(result['joints']) == {'i', 'j'}
    assert etabs.get_current_unit() == original_unit

    column_points = set(etabs.SapModel.FrameObj.GetPoints(column_name)[:2])
    connected_frames = set()
    for point_name in column_points:
        connectivity = etabs.SapModel.PointObj.GetConnectivity(point_name)
        connected_frames.update(
            name for object_type, name in zip(connectivity[1], connectivity[2])
            if object_type == 2
        )
    connected_beams = {
        name for name in connected_frames
        if etabs.frame_obj.is_beam(name)
    }
    returned_beams = set()

    for joint in result['joints'].values():
        assert joint['point'] in column_points
        assert set(joint['faces']) == {'+2', '-2', '+3', '-3'}
        for face_name, face in joint['faces'].items():
            expected_width = (
                result['column']['t3']
                if face_name in ('+2', '-2')
                else result['column']['t2']
            )
            assert face['column_face_width'] == pytest.approx(expected_width)
            for beam in face['beams']:
                returned_beams.add(beam['name'])
                beam_points = set(
                    etabs.SapModel.FrameObj.GetPoints(beam['name'])[:2]
                )
                assert joint['point'] in beam_points
                assert 0 <= beam['local_angle'] < 360
                assert 0 <= beam['face_deviation'] <= 45
                assert beam['projected_width'] >= beam['t2']

    skipped_beams = {beam['name'] for beam in result['skipped']}
    assert returned_beams | skipped_beams == connected_beams
    assert returned_beams

    top_faces = result['joints']['j']['faces']
    assert top_faces['+2']['beams'] == []
    assert {beam['name'] for beam in top_faces['-2']['beams']} == {'446'}
    assert {beam['name'] for beam in top_faces['+3']['beams']} == {'432', '460'}
    assert {beam['name'] for beam in top_faces['-3']['beams']} == {'431'}

    expected_beams = {
        '-2': {'446'},
        '+3': {'432', '460'},
        '-3': {'431'},
    }
    for face_name, beam_names in expected_beams.items():
        for beam in top_faces[face_name]['beams']:
            assert beam['name'] in beam_names
            assert beam['t2'] == pytest.approx(500)
            assert beam['t3'] == pytest.approx(550)

    diagonal = next(
        beam for beam in top_faces['+3']['beams']
        if beam['name'] == '432'
    )
    assert diagonal['local_angle'] == pytest.approx(121.87709)
    assert diagonal['face_deviation'] == pytest.approx(31.87709)
    assert diagonal['projected_width'] == pytest.approx(588.80129)


def test_get_continuous_beam_groups_descending_x_chain():
    """Regression: continuity grouping should not assume increasing X.

    Example chain (connected end-to-end):
    p1 = (2, 10)
    p2 = (0, 0)
    p3 = (1, -10)
    p4 = (-1, -20)
    """

    from etabs_api.frame_obj import FrameObj

    points = {
        'P1': (2.0, 10.0, 0.0),
        'P2': (0.0, 0.0, 0.0),
        'P3': (1.0, -10.0, 0.0),
        'P4': (-1.0, -20.0, 0.0),
    }
    frames = {
        'F12': ('P1', 'P2'),
        'F23': ('P2', 'P3'),
        'F34': ('P3', 'P4'),
    }

    class _FakeFrameObjAPI:
        def GetPoints(self, name):
            p1, p2 = frames[name]
            return (p1, p2, 0)

    class _FakePointObjAPI:
        def GetCoordCartesian(self, pt_name):
            return points[pt_name]

    class _FakeSapModel:
        def __init__(self):
            self.FrameObj = _FakeFrameObjAPI()
            self.PointObj = _FakePointObjAPI()

    fake = _FakeSapModel()

    frame_obj = FrameObj.__new__(FrameObj)
    frame_obj.SapModel = fake
    frame_obj.etabs = None

    groups = frame_obj.get_continuous_beam_groups(
        beams=['F12', 'F23', 'F34'],
        max_turn_angle_deg=45.0,
    )

    # Single chain expected; order should be preserved for the provided beam list.
    assert groups == [['F12', 'F23', 'F34']]

@open_etabs_file('madadi.EDB')
def test_get_start_end_releases():
    ret = etabs.frame_obj.get_start_end_releases(['215', '157', '152', '150', '123'])
    assert ret == ['Fixed', 'Fixed']
    ret = etabs.frame_obj.get_start_end_releases(['15', '16', '19', '20'])
    assert ret == ['Pinned', 'Pinned']
    ret = etabs.frame_obj.get_start_end_releases(['15', '157', '152', '150', '123'])
    assert ret == ['Pinned', 'Pinned']

@open_etabs_file('shayesteh.EDB')
def test_get_beams_columns():
    beams, columns = etabs.frame_obj.get_beams_columns()
    assert len(beams) == 92
    assert len(columns) == 48
    # Remove frames
    etabs.frame_obj.delete_frames()
    beams, columns = etabs.frame_obj.get_beams_columns()
    assert len(beams) == len(columns) == 0
    beams, columns = etabs.frame_obj.get_beams_columns(type_=1)
    assert len(beams) == len(columns) == 0

@open_etabs_file('shayesteh.EDB')
def test_get_columns_type_names():
    col_type_names = etabs.frame_obj.get_columns_type_names()
    assert len(col_type_names) == 11
    assert col_type_names['C5'] == ['107', '245', '199', '153', None]
    assert col_type_names['C3'] == ['105', '243', '197', '151', '288']

def test_get_columns_type_sections():
    col_type_section, _ = etabs.frame_obj.get_columns_type_sections()
    assert len(col_type_section) == 11
    assert col_type_section['C5'] == ['C5016F20', 'C4512F18', 'C4012F16', 'C3510F16', None]

@open_etabs_file('shayesteh.EDB')
def test_get_section_area():
    etabs.set_current_unit('kgf', 'cm')
    areas = etabs.frame_obj.get_section_area()
    assert isinstance(areas, dict)
    assert len(areas) == 149
    assert areas['B25X40'] == 1000

@open_etabs_file('shayesteh.EDB')
def test_set_pier():
    names = (103, 104)
    pier_name = 'P1'
    etabs.frame_obj.set_pier(names, pier_name)
    for name in names:
        p_name = etabs.SapModel.FrameObj.GetPier(str(name))[0]
        assert p_name == pier_name 
    



@open_etabs_file('shayesteh.EDB')
def test_get_beams_columns_on_stories():
    ret = etabs.frame_obj.get_beams_columns_on_stories()
    assert len(ret) == 5
    for story in etabs.SapModel.Story.GetNameList()[1]:
        assert len(ret[story]) == 2
    assert len(ret['STORY5'][1]) == 4 # Columns of Ridge

@open_etabs_file('shayesteh.EDB')
def test_get_beams_columns_in_stories():
    # frame_names = '116', '253']
    # etabs.frame_obj.set_frame_obj_selected(frame_names)
    beams, columns = etabs.frame_obj.get_beams_columns(stories=['STORY1', 'STORY2'])
    assert len(beams) == 44
    assert len(columns) == 22

@open_etabs_file('shayesteh.EDB')
def test_get_beams_columns_weakness_structure():
    if version < 20:
        assert True
        return
    cols_pmm, col_fields, beams_rebars, beam_fields = etabs.frame_obj.get_beams_columns_weakness_structure('115')
    assert isinstance(cols_pmm, list)
    assert isinstance(beams_rebars, list)
    assert len(col_fields) == 5
    assert len(beam_fields) == 9
    assert len(cols_pmm) == 11

@open_etabs_file('zibaei.EDB')
def test_get_beams_columns_weakness_structure_dynamic_angular():
    if version < 20:
        assert True
        return
    d = {}
    d["ex_combobox"] = 'EX'
    d["ey_combobox"] = 'EY'
    d["x_scalefactor_combobox"] = "1"
    d["y_scalefactor_combobox"] = "1"
    d["combination_response_spectrum_checkbox"] = False
    d["angular_response_spectrum_checkbox"] = True
    d_angles = {}
    for angle in range(0, 180, 15):
        d_angles[angle] = [ f"SEC{angle}", f"SPECT{angle}"]
    d["angular_tableview"] = d_angles
    cols_pmm, col_fields, beams_rebars, beam_fields = etabs.frame_obj.get_beams_columns_weakness_structure(
        '67',
        dynamic=True,
        d = d,
        )
    assert isinstance(cols_pmm, list)
    assert isinstance(beams_rebars, list)
    assert len(col_fields) == 5
    assert len(beam_fields) == 9
    assert len(cols_pmm) == 16

@open_etabs_file('shayesteh.EDB')
def test_get_beams_columns_weakness_structure_dynamic_combination():
    if version < 20:
        assert True
        return
    d = {}
    d["ex_combobox"] = 'QX'
    d["ey_combobox"] = 'QY'
    d["sx_combobox"] = "SX"
    d["sxe_combobox"] = "SX"
    d["sy_combobox"] = "SY"
    d["sye_combobox"] = "SY"
    d["x_scalefactor_combobox"] = "1"
    d["y_scalefactor_combobox"] = "1"
    d["combination_response_spectrum_checkbox"] = True
    cols_pmm, col_fields, beams_rebars, beam_fields = etabs.frame_obj.get_beams_columns_weakness_structure(
        '115',
        dynamic=True,
        d = d,
        )
    assert isinstance(cols_pmm, list)
    assert isinstance(beams_rebars, list)
    assert len(col_fields) == 5
    assert len(beam_fields) == 9
    assert len(cols_pmm) == 11

@open_etabs_file('shayesteh.EDB')
def test_set_constant_j():
    etabs.frame_obj.set_constant_j(.15)
    js = set()
    beams, _ = etabs.frame_obj.get_beams_columns(2)
    for name in beams:
        j = etabs.SapModel.FrameObj.GetModifiers(name)[0][3]
        js.add(j)
    assert js == {.15}

@open_etabs_file('shayesteh.EDB')
def test_get_beams_sections():
    beams_names = ('115',)
    beams_sections = etabs.frame_obj.get_beams_sections(beams_names)
    assert beams_sections == {'115': 'B35X50'}

@open_etabs_file('shayesteh.EDB')
def test_get_t_crack():
    beams_names = ('115',)
    sec_t_crack = etabs.frame_obj.get_t_crack(beams_names=beams_names)
    assert pytest.approx(sec_t_crack, abs=.01) == {'B35X50': 2.272}

@open_etabs_file('shayesteh.EDB')
def test_get_beams_torsion_prop_modifiers():
    beams_names = ('115', '120')
    beams_j = etabs.frame_obj.get_beams_torsion_prop_modifiers(beams_names)
    assert len(beams_j) == 2
    assert pytest.approx(beams_j['115'], abs=.01) == .35
    assert pytest.approx(beams_j['120'], abs=.01) == 1.0

@open_etabs_file('shayesteh.EDB')
def test_correct_torsion_stiffness_factor():
    num_iteration = 1
    g = etabs.frame_obj.correct_torsion_stiffness_factor(
        num_iteration = num_iteration,
        )
    i = 0
    try:
        while True:
            ret = g.__next__()
            if isinstance(ret, int):
                print(f'{ret=}, {i=}')
                assert ret == i
            else:
                print('Return df')
                import pandas as pd
                assert isinstance(ret, pd.DataFrame)
                assert len(ret) == 92
            i += 1
    except StopIteration:
        return


@open_etabs_file('shayesteh.EDB')
def test_get_above_frames():
    beams = etabs.frame_obj.get_above_frames('115')
    assert len(beams) == 5
    assert set(beams) == set(['253', '207', '161', '291', '115'])
    beams = etabs.frame_obj.get_above_frames('115', stories=['STORY1', 'STORY2'])
    assert len(beams) == 2
    beams = etabs.frame_obj.get_above_frames('115', stories=['STORY2'])
    assert len(beams) == 1
    assert set(beams) == set(['253'])
    etabs.view.show_frame('115')
    beams = etabs.frame_obj.get_above_frames()
    assert len(beams) == 5
    assert set(beams) == set(['253', '207', '161', '291', '115'])

@open_etabs_file('shayesteh.EDB')
def test_get_height_of_beam():
    h = etabs.frame_obj.get_height_of_beam('115')
    assert h == .5

@open_etabs_file('shayesteh.EDB')
def test_get_heigth_from_top_of_beam_to_buttom_of_above_beam():
    h = etabs.frame_obj.get_heigth_from_top_of_beam_to_buttom_of_above_beam('115')
    assert h == 3.02

@open_etabs_file('shayesteh.EDB')
def test_get_heigth_from_top_of_below_story_to_below_of_beam():
    h = etabs.frame_obj.get_heigth_from_top_of_below_story_to_below_of_beam('115')
    assert h == 4.72

@open_etabs_file('shayesteh.EDB')
def test_is_beam():
    ret = etabs.frame_obj.is_beam('115')
    assert ret

@open_etabs_file('shayesteh.EDB')
def test_is_column():
    ret = etabs.frame_obj.is_column('103')
    assert ret

@open_etabs_file('shayesteh.EDB')
def test_assign_gravity_load():
    ret = etabs.frame_obj.assign_gravity_load('115', 'DEAD', 1000, 1000)
    assert ret == None

@open_etabs_file('shayesteh.EDB')
def test_assign_gravity_load_from_wall():
    ret = etabs.frame_obj.assign_gravity_load_from_wall('115', 'DEAD', 220)
    assert ret == None

@open_etabs_file('shayesteh.EDB')
def test_assign_gravity_load_to_selfs_and_above_beams():
    ret = etabs.frame_obj.assign_gravity_load_to_selfs_and_above_beams('DEAD', 220, names=['115'])
    assert ret == None

@open_etabs_file('shayesteh.EDB')
def test_update_gravity_loads_from_wall():
    frame_1 = "115"
    frame_2 = "114"
    load = 200
    wall_loads_dict = {'beams_wall_loads': {
                'wall_loadpat': {frame_1: 'DEAD', frame_2: "QZ"},
                'wall_weight_per_area': {frame_1: load, frame_2: load},
                'wall_opening_ratio': {frame_1: 0.3, frame_2: 0},
                'wall_dist1': {frame_1: .1, frame_2: 0},
                'wall_dist2': {frame_1: .9, frame_2: 1},
                'height_from_below': {frame_1: False, frame_2: True},
                'parapet': {frame_1: 0, frame_2: 0},
                'none_beam_h': {frame_1: 0, frame_2: 0},
                }}
    etabs.set_settings_to_model(wall_loads_dict)
    etabs.frame_obj.update_gravity_loads_from_wall([frame_1])
    ret = etabs.SapModel.FrameObj.GetLoadDistributed(frame_1)
    assert ret[1][0] == frame_1
    assert ret[2][0] == 'DEAD'
    assert ret[10][0] == ret[11][0] == 423

@open_etabs_file('shayesteh.EDB')
def test_concrete_section_names():
    beam_names = etabs.frame_obj.concrete_section_names('Beam')
    assert len(beam_names) == 37
    beam_names = etabs.frame_obj.concrete_section_names('Column')
    assert len(beam_names) == 112

@open_etabs_file('shayesteh.EDB')
def test_all_section_names():
    all_names = etabs.frame_obj.all_section_names()
    assert len(all_names) == 149

@open_etabs_file('shayesteh.EDB')
def test_require_100_30():
    loads = ['QX', 'QXN', 'QXP', 'QY', 'QYN', 'QYP']
    df = etabs.frame_obj.require_100_30(loads, file_name=f'100_30_{version}.EDB')
    assert len(df) == 48
    assert set(df.PMMCombo.unique()) == {'QXN_100_30', 'QXP_100_30', 'QYN_100_30', 'QYP_100_30'}

@open_etabs_file('shayesteh.EDB')
def test_get_unit_weight_of_beams():
    df = etabs.frame_obj.get_unit_weight_of_beams()
    assert len(df) == 92

@open_etabs_file('shayesteh.EDB')
def test_assign_frame_modifiers_mass():
    mod = 10
    beams, _ = etabs.frame_obj.get_beams_columns(type_=2)
    etabs.frame_obj.assign_frame_modifiers(beams, mass=mod)
    modifier = etabs.SapModel.FrameObj.GetModifiers('115')[0][-2]
    assert modifier == 0.8
    modifier = etabs.SapModel.FrameObj.GetModifiers('253')[0][-2]
    assert modifier == 0.75

@open_etabs_file('shayesteh.EDB')
def test_multiply_modifiers():
    beams, columns = etabs.frame_obj.get_beams_columns(type_=2)
    etabs.frame_obj.set_constant_j(.1)
    etabs.frame_obj.multiply_modifiers(frame_names=beams)
    for beam in beams:
        modifiers = etabs.SapModel.FrameObj.GetModifiers(beam)[0]
        math.isclose(modifiers[3], 0.14, abs_tol=.001)

@open_etabs_file('shayesteh.EDB')
def test_assign_frame_modifiers():
    i33_beam = 0.5
    i33_column = 0.7
    beams, columns = etabs.frame_obj.get_beams_columns(type_=2)
    etabs.frame_obj.assign_frame_modifiers(beams, i33=i33_beam)
    etabs.frame_obj.assign_frame_modifiers(columns, i33=i33_column)
    for beam in beams:
        modifiers = etabs.SapModel.FrameObj.GetModifiers(beam)[0]
        assert modifiers[5] == i33_beam
    for column in columns:
        modifiers = etabs.SapModel.FrameObj.GetModifiers(column)[0]
        assert modifiers[5] == i33_column
    # filter design_procedure
    etabs.frame_obj.assign_frame_modifiers(beams, i33=0.8, design_procedure='steel')
    etabs.frame_obj.assign_frame_modifiers(columns, i33=0.9, design_procedure='steel')
    for beam in beams:
        modifiers = etabs.SapModel.FrameObj.GetModifiers(beam)[0]
        assert modifiers[5] == i33_beam
    for column in columns:
        modifiers = etabs.SapModel.FrameObj.GetModifiers(column)[0]
        assert modifiers[5] == i33_column
    # filter design orientation
    etabs.frame_obj.assign_frame_modifiers(beams, i33=0.8, design_orientation='column')
    etabs.frame_obj.assign_frame_modifiers(columns, i33=0.9, design_orientation='beam')
    for beam in beams:
        modifiers = etabs.SapModel.FrameObj.GetModifiers(beam)[0]
        assert modifiers[5] == i33_beam
    for column in columns:
        modifiers = etabs.SapModel.FrameObj.GetModifiers(column)[0]
        assert modifiers[5] == i33_column

@open_etabs_file('shayesteh.EDB')
def test_assign_ev():
    etabs.frame_obj.assign_ev(
        frames=['129', '267'],
        load_patterns=['DEAD'],
        acc = 0.3,
        ev = 'QZ',
        self_weight=True,
    )
    self_multiple = etabs.SapModel.LoadPatterns.GetSelfWTMultiplier('QZ')[0]
    assert self_multiple == 0
    ret = etabs.SapModel.FrameObj.GetLoadDistributed('129')[10:12]
    np.testing.assert_allclose(121, [ret[0][1], ret[1][1]], atol=1)

@open_etabs_file('shayesteh.EDB')
def test_set_column_dns_overwrite():
    etabs.frame_obj.set_column_dns_overwrite(
        code='ACI 318-14',
    )
    assert True

@open_etabs_file('shayesteh.EDB')
def test_get_area():
    etabs.set_current_unit('N', 'cm')
    area = etabs.frame_obj.get_area(
        '130',
    )
    assert area == 40 * (50 - 6)
    cover = 6.5
    area = etabs.frame_obj.get_area(
        '130',
        cover = cover,
    )
    assert area == 40 * (50 - cover)
    # change unit
    etabs.set_current_unit('N', 'm')
    area = etabs.frame_obj.get_area(
        '130',
    )
    assert pytest.approx(area, abs=.0001) == .40 * (.50 - 0.06)

@open_etabs_file('shayesteh.EDB')
def test_get_length_of_frame():
    length = etabs.frame_obj.get_length_of_frame(
        '126',
        'cm'
        )
    assert pytest.approx(length, abs=0.01) == 599.715
    length = etabs.frame_obj.get_length_of_frame(
        '126',
        'm'
        )
    assert pytest.approx(length, abs=.01) == 5.997

@open_etabs_file('shayesteh.EDB')
def test_get_offset_coordinate_of_beam_in_plan():
    etabs.set_current_unit('kgf', 'cm')
    dist = 20
    x1, y1, z1, x2, y2, z2 = etabs.frame_obj.get_offset_coordinate_of_beam_in_plan(
        '115',
        dist,
        )
    assert y1 == y2 == 20
    assert pytest.approx(z1, abs=.01) == z2

@open_etabs_file('shayesteh.EDB')
def test_set_end_length_offsets():
    etabs.frame_obj.set_end_length_offsets(0.5)
    table_key = 'Frame Assignments - End Length Offsets'
    df = etabs.database.read(table_key, to_dataframe=True)
    assert set(df.RigidFact.unique()) == {'0.5'}

@open_etabs_file('shayesteh.EDB')
def test_delete_frames():
    etabs.frame_obj.delete_frames()
    beams, columns = etabs.frame_obj.get_beams_columns()
    assert len(beams) == len(columns) == 0

@open_etabs_file('madadi.EDB')
def test_delete_frames_1():
    etabs.frame_obj.delete_frames()
    beams, columns = etabs.frame_obj.get_beams_columns()
    assert len(beams) == len(columns) == 0
    beams, columns = etabs.frame_obj.get_beams_columns(type_=1)
    assert len(beams) == len(columns) == 0

@open_etabs_file('shayesteh.EDB')
def test_assign_wall_loads_to_etabs():
    FREECADPATH = 'G:\\program files\\FreeCAD 0.19\\bin'
    sys.path.append(FREECADPATH)
    import FreeCAD
    freecad_model = etabs_api_path / 'test' / 'files' / 'freecad' / 'shayesteh.FCStd'
    FreeCAD.openDocument(str(freecad_model))
    etabs.frame_obj.assign_wall_loads_to_etabs()
    ret = etabs.SapModel.FrameObj.GetLoadDistributed('124')
    np.testing.assert_allclose(665, [ret[10], ret[11]])

@open_etabs_file('steel.EDB')
def test_set_lateral_bracing():
    names = ['94', '95', '96']
    ret = etabs.frame_obj.set_lateral_bracing(names)
    assert set(ret) == {0}

@open_etabs_file('steel.EDB')
def test_get_section_type_and_geometry():
    names = ['94', '95', '96']
    ret = etabs.frame_obj.get_section_type_and_geometry(names)
    assert set(ret.keys()) == set(names)
    for name in names:
        assert ret[name]['sec_type'] == "WB"
    assert len(ret) == len(names)

@open_etabs_file('steel.EDB')
def test_get_lateral_bracing():
    etabs.set_current_unit('N', 'm')
    name = '94'
    ret = etabs.frame_obj.get_lateral_bracing(name)
    assert ret[0] == []
    assert ret[1] == []
    etabs.frame_obj.set_lateral_bracing([name], 1, 3, 3, relative=False)
    ret = etabs.frame_obj.set_lateral_bracing([name], 2, 1, 1, 2, relative=False)
    assert set(ret) == {0}
    ret = etabs.frame_obj.get_lateral_bracing(name)
    assert set(ret[1]) == set([3])
    assert [1,2] in ret[0]
    assert 3 in ret[0]

@open_etabs_file('steel.EDB')
def test_group_stacked_columns_by_points_working():
    etabs.frame_obj.group_stacked_columns_by_points()
    assert True  # If no exception is raised, the test passes

@open_etabs_file('steel.EDB')
def test_stacked_columns_dataframe_by_points_working():
    etabs.frame_obj.stacked_columns_dataframe_by_points()
    assert True  # If no exception is raised, the test passes


def test_group_stacked_columns_by_points():
    # Points: Z values are floats
    points_df = pd.DataFrame([
        {'UniqueName': 1, 'X': 0, 'Y': 0, 'Z': 0.0},
        {'UniqueName': 2, 'X': 0, 'Y': 0, 'Z': 3.0},
        {'UniqueName': 3, 'X': 0, 'Y': 0, 'Z': 6.0},
        {'UniqueName': 4, 'X': 0, 'Y': 0, 'Z': 9.0},
        {'UniqueName': 5, 'X': 1, 'Y': 0, 'Z': 0.0},
        {'UniqueName': 6, 'X': 1, 'Y': 0, 'Z': 3.0},
    ])
    # Columns: one stack of 3, one stack of 2
    columns_df = pd.DataFrame([
        {'UniqueName': 101, 'UniquePtI': 1, 'UniquePtJ': 2},
        {'UniqueName': 102, 'UniquePtI': 2, 'UniquePtJ': 3},
        {'UniqueName': 103, 'UniquePtI': 3, 'UniquePtJ': 4},
        {'UniqueName': 201, 'UniquePtI': 5, 'UniquePtJ': 6},
    ])
    from etabs_api.frame_obj import FrameObj
    frame_obj = FrameObj(etabs=None)
    groups = frame_obj.group_stacked_columns_by_points(points_df=points_df, columns_df=columns_df)
    # Should be two groups, one with 3 columns, one with 1
    assert isinstance(groups, list)
    assert any(len(g) == 3 for g in groups)
    assert any(len(g) == 1 for g in groups)

@open_etabs_file('shayesteh.EDB')
def test_stacked_columns_dataframe_by_points():
    points_df = pd.DataFrame([
        {'UniqueName': 1, 'X': 0, 'Y': 0, 'Z': 0.0},
        {'UniqueName': 2, 'X': 0, 'Y': 0, 'Z': 3.0},
        {'UniqueName': 3, 'X': 0, 'Y': 0, 'Z': 6.0},
        {'UniqueName': 4, 'X': 0, 'Y': 0, 'Z': 9.0},
        {'UniqueName': 5, 'X': 1, 'Y': 0, 'Z': 0.0},
        {'UniqueName': 6, 'X': 1, 'Y': 0, 'Z': 3.0},
    ])
    columns_df = pd.DataFrame([
        {'UniqueName': 101, 'UniquePtI': 1, 'UniquePtJ': 2},
        {'UniqueName': 102, 'UniquePtI': 2, 'UniquePtJ': 3},
        {'UniqueName': 103, 'UniquePtI': 3, 'UniquePtJ': 4},
        {'UniqueName': 201, 'UniquePtI': 5, 'UniquePtJ': 6},
    ])
    df = etabs.frame_obj.stacked_columns_dataframe_by_points(points_df=points_df, columns_df=columns_df)
    # Should have 3 rows (excluding lowest Z=0.0), and 2 columns (2 stacks)
    assert isinstance(df, pd.DataFrame)
    assert df.shape[0] == 3
    assert df.shape[1] == 2
    print(df)


if __name__ == '__main__':
    test_assign_gravity_load_to_selfs_and_above_beams()





