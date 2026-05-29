from typing import Iterable, Union
import math

import numpy as np
import pandas as pd

class Points:
    def __init__(
                self,
                SapModel=None,
                etabs=None,
                ):
        if not SapModel:
            self.etabs = etabs
            self.SapModel = etabs.SapModel
        else:
            self.SapModel = SapModel

    def get_point_names(self):
        return self.SapModel.PointObj.GetNameList()[1]
    
    def get_unique_xyz_coordinates(self):
        xs = set()
        ys = set()
        zs = set()
        points = self.get_point_names()
        for p in points:
            x, y, z = self.get_point_coordinate(p)
            xs.add(x)
            ys.add(y)
            zs.add(z)
        return sorted(xs), sorted(ys), sorted(zs)
    
    def set_point_restraint(self,
            point_names,
            restraint: list= [True, True, False, False, False, False]):
        for point_name in point_names:
            self.SapModel.PointObj.SetRestraint(point_name, restraint)

    def get_distance_between_two_points_in_XY(self,
            p1 : Union[str, tuple],
            p2 : Union[str, tuple],
            ) -> float:
        if isinstance(p1, tuple):
            x1, y1 = p1
        else:
            x1, y1 = self.SapModel.PointObj.GetCoordCartesian(p1)[:2]
        if isinstance(p2, tuple):
            x2, y2 = p2
        else:
            x2, y2 = self.SapModel.PointObj.GetCoordCartesian(p2)[:2]
        d = math.sqrt((x2 - x1) ** 2 + (y2 - y1) ** 2)
        return d
    
    def get_distance_between_two_points(self,
            p1 : Union[str, tuple],
            p2 : Union[str, tuple],
            ) -> tuple:
        if isinstance(p1, tuple):
            x1, y1, z1 = p1
        else:
            x1, y1, z1 = self.SapModel.PointObj.GetCoordCartesian(p1)[:3]
        if isinstance(p2, tuple):
            x2, y2, z2 = p2
        else:
            x2, y2, z2 = self.SapModel.PointObj.GetCoordCartesian(p2)[:3]
        dx = abs(x2 - x1)
        dy = abs(y2 - y1)
        dz = abs(z2 - z1)
        d = math.sqrt(dx ** 2 + dy ** 2 + dz ** 2)
        return dx, dy, dz, d
    
    def get_point_coordinate(self, name):
        x, y, z, _ = self.SapModel.PointObj.GetCoordCartesian(name)
        return x, y, z


    def get_points_coords(self, points : Iterable):
        points_xyz = {}
        for p in points:
            x, y, z, _ = self.SapModel.PointObj.GetCoordCartesian(p)
            points_xyz[p] = (x, y, z)
        return points_xyz
    
    def add_point(self,
        x: float,
        y: float,
        z: float,
        unlock_model: bool=True,
        ):
        if unlock_model:
            self.etabs.unlock_model()
        name = self.SapModel.PointObj.AddCartesian(float(x), float(y), float(z))[0]
        return name
    
    def add_point_on_beam(self,
        name: str,
        distance: Union[str, float]='middle', #start, end 
        unlock_model: bool=True,
        ):
        p1_name, p2_name, _ = self.SapModel.FrameObj.GetPoints(name)
        x1, y1, z1 = self.SapModel.PointObj.GetCoordCartesian(p1_name)[:3]
        x2, y2, z2 = self.SapModel.PointObj.GetCoordCartesian(p2_name)[:3]
        length = math.sqrt((x2 - x1) ** 2 + (y2 - y1) ** 2 + (z2 - z1) ** 2)
        if type(distance) == str:
            if distance == 'middle':
                distance = length / 2
        rel = distance / length
        x = (x2 - x1) * rel + x1
        y = (y2 - y1) * rel + y1
        z = (z2 - z1) * rel + z1
        return self.add_point(x, y, z, unlock_model=unlock_model)
    
    def get_points_coordinates(self,
        points: list=[],
        to_dict: bool=False,
    ):
        '''
        return a dataframe with point_name and x, y, z coordinate,
        or a dictionary like {'10': (0, 0, 0), ...}
        '''
        table_key = 'Point Object Connectivity'
        cols = ['UniqueName', 'X', 'Y', 'Z']
        df = self.etabs.database.read(table_key, to_dataframe=True, cols=cols)
        if points:
            filt = df['UniqueName'].isin(points)
            df = df.loc[filt]
        df = df.astype({'UniqueName': int, 'X': float, 'Y': float, 'Z': float})
        if to_dict:
            return df.set_index("UniqueName").apply(tuple, axis=1).to_dict()
        else:
            return df
        
    def get_objects_and_elements_joints_coordinate(self,
            types: list=[], # [Joint, Shell]
            unit: str = 'mm',
            to_dict: bool=True,
            map_dict: dict={},
            joints: Iterable=[],
            ) -> dict:
        '''
        map_dict: A dictionary for mapping mesh points name to int point name
        Return all joints coordinates in FEM, include mesh joints
        '''
        force, length = self.etabs.get_current_unit()
        self.etabs.set_current_unit(force, unit)
        self.etabs.run_analysis()
        table_key = 'Objects and Elements - Joints'
        cols = ['ObjType', 'ElmName', 'GlobalX', 'GlobalY', 'GlobalZ']
        df = self.etabs.database.read(table_key=table_key, to_dataframe=True, cols=cols)
        if joints:
            df = df[df['ElmName'].isin(joints)]
        if types:
            df = df[df['ObjType'].isin(types)]
        del df['ObjType']
        df = df.astype({'GlobalX': float, 'GlobalY': float, 'GlobalZ': float, })
        self.etabs.set_current_unit(force, length)
        if map_dict:
            col = 'ElmName'
            df[col] = df[col].map(map_dict).fillna(df[col])
            df[col] = df[col].astype(int)
        if to_dict:
            return df.set_index("ElmName").apply(tuple, axis=1).to_dict()
        else:
            return df
        
    def get_maximum_point_number_in_model(self):
        df = self.get_points_coordinates()
        max_number = df.UniqueName.max()
        return max_number
    
    def get_boundbox_coords(self):
        points = self.get_point_names()
        min_x = np.inf
        min_y = np.inf
        min_z = np.inf
        max_x = -np.inf
        max_y = -np.inf
        max_z = -np.inf
        for p in points:
            x, y, z, _ = self.SapModel.PointObj.GetCoordCartesian(p)
            min_x = min(x, min_x)
            max_x = max(x, max_x)
            min_y = min(y, min_y)
            max_y = max(y, max_y)
            min_z = min(z, min_z)
            max_z = max(z, max_z)
        return min_x, min_y, min_z, max_x, max_y, max_z

    def change_name(self, name: str, new_name: str) -> int:
        return self.SapModel.PointObj.ChangeName(name, new_name)

    def count(self) -> int:
        return self.SapModel.PointObj.Count()

    def count_load_displ(self, name: str = '', load_pat: str = '') -> int:
        ret = self.SapModel.PointObj.CountLoadDispl(0, name, load_pat)
        return ret[0]

    def count_load_force(self, name: str = '', load_pat: str = '') -> int:
        ret = self.SapModel.PointObj.CountLoadForce(0, name, load_pat)
        return ret[0]

    def count_panel_zone(self) -> int:
        return self.SapModel.PointObj.CountPanelZone()

    def count_restraint(self) -> int:
        return self.SapModel.PointObj.CountRestraint()

    def count_spring(self) -> int:
        return self.SapModel.PointObj.CountSpring()

    def delete_load_displ(self, name: str, load_pat: str, item_type: int = 0) -> int:
        return self.SapModel.PointObj.DeleteLoadDispl(name, load_pat, item_type)

    def delete_load_force(self, name: str, load_pat: str, item_type: int = 0) -> int:
        return self.SapModel.PointObj.DeleteLoadForce(name, load_pat, item_type)

    def delete_mass(self, name: str, item_type: int = 0) -> int:
        return self.SapModel.PointObj.DeleteMass(name, item_type)

    def delete_panel_zone(self, name: str, item_type: int = 0) -> int:
        return self.SapModel.PointObj.DeletePanelZone(name, item_type)

    def delete_restraint(self, name: str, item_type: int = 0) -> int:
        return self.SapModel.PointObj.DeleteRestraint(name, item_type)

    def delete_special_point(self, name: str, item_type: int = 0) -> int:
        return self.SapModel.PointObj.DeleteSpecialPoint(name, item_type)

    def delete_spring(self, name: str, item_type: int = 0) -> int:
        return self.SapModel.PointObj.DeleteSpring(name, item_type)

    def get_common_to(self, name: str) -> int:
        return self.SapModel.PointObj.GetCommonTo(name)[0]

    def get_connectivity(self, name: str) -> pd.DataFrame:
        ret = self.SapModel.PointObj.GetConnectivity(name)
        if ret[-1] != 0 or ret[0] == 0:
            return pd.DataFrame()
        n = ret[0]
        cols = ['ObjectType', 'ObjectName', 'PointNumber']
        data = {k: list(v)[:n] for k, v in zip(cols, ret[1:4])}
        return pd.DataFrame(data)

    def get_coord_cylindrical(self, name: str, csys: str = 'Global'):
        ret = self.SapModel.PointObj.GetCoordCylindrical(name, csys)
        return ret[0], ret[1], ret[2]

    def get_coord_spherical(self, name: str, csys: str = 'Global'):
        ret = self.SapModel.PointObj.GetCoordSpherical(name, csys)
        return ret[0], ret[1], ret[2]

    def get_elm(self, name: str) -> str:
        return self.SapModel.PointObj.GetElm(name)[0]

    def get_guid(self, name: str) -> str:
        return self.SapModel.PointObj.GetGUID(name)[0]

    def set_guid(self, name: str, guid: str = '') -> int:
        return self.SapModel.PointObj.SetGUID(name, guid)

    def get_load_displ(self, name: str, item_type: int = 0) -> pd.DataFrame:
        ret = self.SapModel.PointObj.GetLoadDispl(name, item_type)
        if ret[-1] != 0 or ret[0] == 0:
            return pd.DataFrame()
        n = ret[0]
        cols = ['PointName', 'LoadPat', 'LcStep', 'CSys', 'U1', 'U2', 'U3', 'R1', 'R2', 'R3']
        data = {k: list(v)[:n] for k, v in zip(cols, ret[1:11])}
        return pd.DataFrame(data)

    def set_load_displ(self, name: str, load_pat: str, value: list,
                       replace: bool = False, csys: str = 'Local', item_type: int = 0) -> int:
        return self.SapModel.PointObj.SetLoadDispl(name, load_pat, value, replace, csys, item_type)

    def get_load_force(self, name: str, item_type: int = 0) -> pd.DataFrame:
        ret = self.SapModel.PointObj.GetLoadForce(name, item_type)
        if ret[-1] != 0 or ret[0] == 0:
            return pd.DataFrame()
        n = ret[0]
        cols = ['PointName', 'LoadPat', 'LcStep', 'CSys', 'F1', 'F2', 'F3', 'M1', 'M2', 'M3']
        data = {k: list(v)[:n] for k, v in zip(cols, ret[1:11])}
        return pd.DataFrame(data)

    def set_load_force(self, name: str, load_pat: str, value: list,
                       replace: bool = False, csys: str = 'Global', item_type: int = 0) -> int:
        return self.SapModel.PointObj.SetLoadForce(name, load_pat, value, replace, csys, item_type)

    def get_local_axes(self, name: str):
        ret = self.SapModel.PointObj.GetLocalAxes(name)
        return ret[0], ret[1], ret[2], ret[3]

    def get_mass(self, name: str) -> list:
        return list(self.SapModel.PointObj.GetMass(name)[0])

    def set_mass(self, name: str, m: list, item_type: int = 0,
                 is_local_csys: bool = True, replace: bool = False) -> int:
        return self.SapModel.PointObj.SetMass(name, m, item_type, is_local_csys, replace)

    def set_mass_by_volume(self, name: str, mat_prop: str, m: list, item_type: int = 0,
                           is_local_csys: bool = True, replace: bool = False) -> int:
        return self.SapModel.PointObj.SetMassByVolume(name, mat_prop, m, item_type, is_local_csys, replace)

    def set_mass_by_weight(self, name: str, m: list, item_type: int = 0,
                           is_local_csys: bool = True, replace: bool = False) -> int:
        return self.SapModel.PointObj.SetMassByWeight(name, m, item_type, is_local_csys, replace)

    def get_panel_zone(self, name: str):
        ret = self.SapModel.PointObj.GetPanelZone(name)
        return ret[0], ret[1], ret[2], ret[3], ret[4], ret[5], ret[6], ret[7]

    def set_panel_zone(self, name: str, prop_type: int, thickness: float,
                       k1: float, k2: float, link_prop: str,
                       connectivity: int, local_axis_from: int,
                       local_axis_angle: float, item_type: int = 0) -> int:
        return self.SapModel.PointObj.SetPanelZone(name, prop_type, thickness, k1, k2,
                                                   link_prop, connectivity, local_axis_from,
                                                   local_axis_angle, item_type)

    def get_restraint(self, name: str) -> list:
        return list(self.SapModel.PointObj.GetRestraint(name)[0])

    def get_selected(self, name: str) -> bool:
        return bool(self.SapModel.PointObj.GetSelected(name)[0])

    def set_selected(self, name: str, selected: bool, item_type: int = 0) -> int:
        return self.SapModel.PointObj.SetSelected(name, selected, item_type)

    def get_special_point(self, name: str) -> bool:
        return bool(self.SapModel.PointObj.GetSpecialPoint(name)[0])

    def set_special_point(self, name: str, special_point: bool, item_type: int = 0) -> int:
        return self.SapModel.PointObj.SetSpecialPoint(name, special_point, item_type)

    def get_spring(self, name: str) -> list:
        return list(self.SapModel.PointObj.GetSpring(name)[0])

    def set_spring(self, name: str, k: list, item_type: int = 0,
                   is_local_csys: bool = True, replace: bool = False) -> int:
        return self.SapModel.PointObj.SetSpring(name, k, item_type, is_local_csys, replace)

    def get_spring_coupled(self, name: str) -> list:
        return list(self.SapModel.PointObj.GetSpringCoupled(name)[0])

    def set_spring_coupled(self, name: str, k: list, item_type: int = 0,
                           is_local_csys: bool = False, replace: bool = False) -> int:
        return self.SapModel.PointObj.SetSpringCoupled(name, k, item_type, is_local_csys, replace)

    def get_transformation_matrix(self, name: str, is_global: bool = True) -> list:
        return list(self.SapModel.PointObj.GetTransformationMatrix(name, is_global)[0])

    def is_spring_coupled(self, name: str) -> bool:
        return bool(self.SapModel.PointObj.IsSpringCoupled(name)[0])

    def set_group_assign(self, name: str, group_name: str, remove: bool = False, item_type: int = 0) -> int:
        return self.SapModel.PointObj.SetGroupAssign(name, group_name, remove, item_type)

    def get_group_assign(self, name: str) -> list:
        return list(self.SapModel.PointObj.GetGroupAssign(name)[1])

    def get_name_list_on_story(self, story_name: str) -> list:
        ret = self.SapModel.PointObj.GetNameListOnStory(story_name)
        return list(ret[1])

    def get_diaphragm(self, name: str):
        ret = self.SapModel.PointObj.GetDiaphragm(name)
        return ret[0], ret[1]

    def set_diaphragm(self, name: str, diaphragm_option: int, diaphragm_name: str = '') -> int:
        return self.SapModel.PointObj.SetDiaphragm(name, diaphragm_option, diaphragm_name)

    def get_label_name_list(self) -> pd.DataFrame:
        ret = self.SapModel.PointObj.GetLabelNameList()
        return pd.DataFrame({'Name': list(ret[1]), 'Label': list(ret[2]), 'Story': list(ret[3])})

    def get_label_from_name(self, name: str):
        ret = self.SapModel.PointObj.GetLabelFromName(name)
        return ret[0], ret[1]

    def get_name_from_label(self, label: str, story: str) -> str:
        return self.SapModel.PointObj.GetNameFromLabel(label, story)[0]

    def get_all_points(self, csys: str = 'Global') -> pd.DataFrame:
        ret = self.SapModel.PointObj.GetAllPoints(csys)
        if ret[-1] != 0 or ret[0] == 0:
            return pd.DataFrame()
        n = ret[0]
        cols = ['Name', 'X', 'Y', 'Z']
        data = {k: list(v)[:n] for k, v in zip(cols, ret[1:5])}
        return pd.DataFrame(data)

    def get_spring_assignment(self, name: str) -> str:
        return self.SapModel.PointObj.GetSpringAssignment(name)[0]

    def set_spring_assignment(self, name: str, spring_prop: str, item_type: int = 0) -> int:
        return self.SapModel.PointObj.SetSpringAssignment(name, spring_prop, item_type)
