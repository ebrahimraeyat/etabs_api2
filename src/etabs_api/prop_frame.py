from ast import Name
from typing import Sequence, Union
import enum
import math
import copy

import pandas as pd

from .python_functions import change_unit, broadcast


__all__ = ['PropFrame', 'resolve_corner_bar_size']

map_columns_of_concrete_rectangular_column = {
            'RebarMatL': 'Longitudinal Bar Material',
            'RebarMatC': 'Tie Bar Material',
            'ReinfConfig': 'Reinforcement Configuration',
            'IsDesigned': 'Is Designed?',
            'Cover': 'Clear Cover to Ties',
            'NumBars3Dir': 'Number Bars 3-Dir',
            'BarSizeLong': 'Longitudinal Bar Size',
            'BarSizeCorn': 'Corner Bar Size',
            'BarSizeConf': 'Tie Bar Size',
            'NumBars2Dir': 'Number Bars 2-Dir',
            'IsSpiral': "Is Spiral Ties?",
            'NumBarsCirc': "Number Longitudinal Bars",
            'SpacingConf': 'Tie Bar Spacing',
            'NumCBars3': 'Number Ties 3-Dir',
            'NumCBars2': 'Number Ties 2-Dir',
        }

@enum.unique
class CompareTwoColumnsEnum(enum.IntEnum):
    section_area = 0
    corner_rebar_size = 1
    longitudinal_rebar_size = 2
    total_rebar_area = 3
    local_axes = 4
    section_dimension = 5
    rebar_number = 6
    rebar_slop = 7
    material = 8
    OK = 9
    not_checked = 10


def resolve_corner_bar_size(
    longitudinal_bar_size: Union[int, float],
    bar_size_catalog: Sequence[Union[int, float]],
    *,
    use_next_corner_bar_size: bool = False,
):
    '''Return the corner bar size derived from the longitudinal bar size.

    By default the corner size equals the longitudinal size. When
    ``use_next_corner_bar_size`` is enabled, it returns the next larger size
    from ``bar_size_catalog``, clamped to the catalog maximum.
    '''
    if not use_next_corner_bar_size:
        return longitudinal_bar_size
    sizes = [float(size) for size in bar_size_catalog]
    if not sizes:
        raise ValueError("bar_size_catalog cannot be empty when use_next_corner_bar_size is enabled")
    if sizes != sorted(sizes) or len(sizes) != len(set(sizes)):
        raise ValueError("bar_size_catalog must be strictly increasing")
    longitudinal_value = float(longitudinal_bar_size)
    if longitudinal_value not in sizes:
        raise ValueError(
            f"longitudinal_bar_size {longitudinal_bar_size!r} is not part of bar_size_catalog"
        )
    index = sizes.index(longitudinal_value)
    if index + 1 < len(sizes):
        return bar_size_catalog[index + 1]
    return bar_size_catalog[index]


class PropFrame:
    def __init__(
            self,
            etabs=None,
            ):
        self.etabs = etabs
        self.SapModel = self.etabs.SapModel

    def create_concrete_beam(
        self,
        name : str,
        concrete : str,
        height : float,
        width : float,
        rebar_mat: str,
        tie_mat: str,
        cover: float,
        ):
        self.SapModel.PropFrame.SetRectangle(name, concrete, height, width)
        ret = self.SapModel.propframe.SetRebarBeam(name, rebar_mat, tie_mat, cover, cover, 0, 0, 0, 0)
        if ret == 0:
            return True
        return False
    
    def create_concrete_column(
        self,
        name: str,
        concrete: str,
        height: float,
        width: float,
        rebar_mat: str,
        tie_mat: str,
        cover: float,
        number_3dir_main_bars: int,
        number_2dir_main_bars: int,
        main_rebar_size: str,
        tie_rebar_size: str,
        tie_space: float = 100,
        number_2dir_tie_bars: int = 2,
        number_3dir_tie_bars: int = 2,
        design: bool = False,
        corner_bar_size: Union[str, None] = None,
        ):
        self.SapModel.PropFrame.SetRectangle(name, concrete, height, width)
        ret = self.SapModel.propframe.SetRebarColumn(
            name, rebar_mat, tie_mat, 1, 1, cover, 0,
            number_3dir_main_bars, number_2dir_main_bars,
            main_rebar_size, tie_rebar_size, tie_space,
            number_2dir_tie_bars, number_3dir_tie_bars, design,
            )
        if ret != 0:
            return False
        if corner_bar_size is not None and corner_bar_size != main_rebar_size:
            self.set_corner_bar_sizes({name: corner_bar_size})
        return True

    def set_corner_bar_sizes(self, corner_sizes: dict) -> int:
        '''Override corner bar sizes for the given sections via the reinforcing table.'''
        if not corner_sizes:
            return 0
        table_key = "Frame Section Property Definitions - Concrete Column Reinforcing"
        df = self.etabs.database.read(table_key, to_dataframe=True)
        df["BarSizeCorn"] = df["Name"].map(corner_sizes).fillna(df["BarSizeCorn"])
        if self.etabs.etabs_main_version < 20:
            df = df.rename(columns=map_columns_of_concrete_rectangular_column)
        return self.etabs.database.write(table_key, df)
    
    def create_concrete_column_sections(
        self,
        names: list,
        concretes: list,
        heights: list,
        widths: list,
        rebar_mats: list,
        tie_mats: list,
        covers: list,
        number_3dir_main_bars: list,
        number_2dir_main_bars: list,
        longitudinal_bar_sizes: list,
        corner_bar_sizes: list,
        tie_rebar_sizes: list,
        tie_spaces: list,
        number_2dir_tie_bars: list=2,
        number_3dir_tie_bars: list=2,
        designs: list='None',
        ):
        # TODO for etabs 19 did not work
        n = len(names)
        number_2dir_main_bars = broadcast(number_2dir_main_bars, n)
        number_3dir_main_bars = broadcast(number_3dir_main_bars, n)
        designs = broadcast(designs, n)
        table_key = "Frame Section Property Definitions - Concrete Column Reinforcing"
        df = self.etabs.database.read(table_key, to_dataframe=True)
        additional_rows = []
        section_names = df.Name.unique()
        for i, name in enumerate(names):
            concrete = concretes[i]
            height = heights[i]
            width = widths[i]
            rebar_mat = rebar_mats[i]
            tie_mat = tie_mats[i]
            cover = covers[i]
            number_3dir_main_bar = number_3dir_main_bars[i]
            number_2dir_main_bar = number_2dir_main_bars[i]
            longitudinal_rebar_size = longitudinal_bar_sizes[i]
            corner_rebar_size = corner_bar_sizes[i]
            tie_rebar_size = tie_rebar_sizes[i]
            tie_space = tie_spaces[i]
            number_3dir_tie_bar = number_3dir_tie_bars[i]
            number_2dir_tie_bar = number_2dir_tie_bars[i]
            design = designs[i]
            mask = df['Name'].astype(str) == str(name)
            if name in section_names:
                row = df[mask].iloc[0]
                row['RebarMatL'] = rebar_mat
                row['RebarMatC'] = tie_mat
                row['ReinfConfig'] = 'Rectangular'
                if 'IsSpiral' in df.columns:
                    row['IsSpiral'] = 'None'
                if 'NumBarsCirc' in df.columns:
                    row['NumBarsCirc'] = 'None'
                row['IsDesigned'] = design
                row['Cover'] = cover
                row['NumBars3Dir'] = number_3dir_main_bar
                row['NumBars2Dir'] = number_2dir_main_bar
                row['BarSizeLong'] = longitudinal_rebar_size
                row['BarSizeCorn'] = corner_rebar_size
                row['BarSizeConf'] = tie_rebar_size
                row['SpacingConf'] = tie_space
                row['NumCBars3'] = number_3dir_tie_bar
                row['NumCBars2'] = number_2dir_tie_bar
            else:
                self.SapModel.PropFrame.SetRectangle(name, concrete, height, width)
                row = [name, rebar_mat, tie_mat, 'Rectangular']
                if 'IsSpiral' in df.columns or map_columns_of_concrete_rectangular_column.get('IsSpiral') in df.columns:
                    row.append('None')
                row += [design, cover, number_3dir_main_bar, number_2dir_main_bar]
                if 'NumBarsCirc' in df.columns or map_columns_of_concrete_rectangular_column.get('NumBarsCirc') in df.columns:
                    row.append('None')
                row += [longitudinal_rebar_size, corner_rebar_size, tie_rebar_size,
                tie_space, number_3dir_tie_bar, number_2dir_tie_bar]
                additional_rows.append(row)
        if additional_rows:
            df2 = pd.DataFrame.from_records(additional_rows, columns=df.columns)
            df = pd.concat([df, df2], ignore_index=True)
        if self.etabs.etabs_main_version < 20:
            df = df.rename(columns=map_columns_of_concrete_rectangular_column)
        return self.etabs.database.write(table_key, df)

    @change_unit('N', 'mm')
    def create_steel_tube_with_command(self,
                          name: str,
                          mat: str,
                          total_depth: float,
                          total_width: float,
                          tf: float,
                          tw: float,
                          ):
        self.etabs.unlock_model()
        ret = self.SapModel.PropFrame.SetTube(
            name,
            mat,
            total_depth,
            total_width,
            tf,
            tw,
            )
        assert ret == 0, f'Section {name} did not created.'

    @change_unit('N', 'mm')
    def create_steel_tube(self,
                          name: str,
                          mat: str,
                          total_depth: float,
                          total_width: float,
                          tf: float,
                          tw: float,
                          radius: float=0,
                          ):
        self.etabs.unlock_model()
        table_key = "Frame Section Property Definitions - Steel Tube"
        cols = ['Name', 'Material', 't3', 't2', 'tf', 'tw', 'CornerRad']
        columns = cols
        new_data =  [name, mat, str(total_depth), str(total_width), str(tf), str(tw), str(radius)]
        if self.etabs.database.table_name_that_containe(table_key):
            df = self.etabs.database.read(table_key, to_dataframe=True)
            row = copy.deepcopy(df.iloc[0])
            row[cols] = new_data
            cols = ['FromFile', 'AMod', 'A2Mod', 'A3Mod', 'JMod', 'I2Mod', 'I3Mod', 'MMod', 'WMod']
            columns += cols
            row[cols] = ['No'] + ['1'] * (len(cols) - 1)
            for col in  ('FileName', 'SectInFile'):
                if col in df.columns:
                    row[col] = ''
                    columns.append(col)
            df2 = pd.DataFrame([row])
            df = pd.concat([df, df2], ignore_index=True)
        else:
            df = pd.DataFrame([new_data], columns=cols)
        print(f"{df=}")
        df = df[columns]
        return self.etabs.database.write(table_key, df)

        
    
    def change_beams_columns_section_fc(
        self,
        names: list,
        concrete: str,
        suffix: str,
        clean_names: bool=True,
        # rebar_mat: Union[None, str, float],
        # rebar_suffix: str,
        # cover: float,
        # design: bool = False,
        frame_types: list=['column'],
        prefix: str = '',
        apply_with_tables_if_needed: bool=False,
        ):
        rets = set()
        convert_names = {}
        concretes = self.etabs.material.get_material_of_type(2)
        names = [str(name) for name in names]
        section_that_corner_bars_is_different = {}
        for name in names:
            sec_name = self.SapModel.FrameObj.GetSection(name)[0]
            _, mat, height, width, *args = self.SapModel.PropFrame.GetRectangle(sec_name)
            # try to remove previous suffix
            original_sec_name = sec_name
            if clean_names:
                for conc in concretes:
                    if sec_name.endswith(conc):
                        sec_name = sec_name[:-len(conc)]
                        if sec_name.endswith("_"):
                            sec_name = sec_name[:-1]
                        break
            new_sec_name = prefix + sec_name + suffix # + rebar_suffix
            if convert_names.get(original_sec_name, None) is None:
                if ('column' in frame_types and self.etabs.frame_obj.is_column(str(name))):
                    args = self.SapModel.propframe.GetRebarColumn_1(
                        original_sec_name
                        )
                    self.SapModel.PropFrame.SetRectangle(new_sec_name, concrete, height, width)
                    ret = self.SapModel.propframe.SetRebarColumn(
                        new_sec_name, *args[:-4]
                        )
                    if args[8] != args[14]: # corner bar is different than other bars
                        section_that_corner_bars_is_different[new_sec_name] = args[14]
                    rets.add(ret)
                elif ('beam' in frame_types and self.etabs.frame_obj.is_beam(str(name))): 
                    args = self.SapModel.propframe.GetRebarBeam(
                        original_sec_name
                        )
                    self.SapModel.PropFrame.SetRectangle(new_sec_name, concrete, height, width)
                    ret = self.SapModel.propframe.SetRebarBeam(
                        new_sec_name, *args[:-1]
                        )
                    rets.add(ret)
                else:
                    continue
                convert_names[original_sec_name] = new_sec_name
            self.SapModel.FrameObj.SetSection(name, new_sec_name)
        if apply_with_tables_if_needed and len(section_that_corner_bars_is_different) > 0:
            table_key = "Frame Section Property Definitions - Concrete Column Reinforcing"
            df = self.etabs.database.read(table_key, to_dataframe=True)
            df["BarSizeCorn"] = df["Name"].map(section_that_corner_bars_is_different).fillna(df["BarSizeCorn"])
            if self.etabs.etabs_main_version < 20:
                df = df.rename(columns=map_columns_of_concrete_rectangular_column)
            self.etabs.database.write(table_key, df)
        if rets == {0}:
            return True, convert_names, section_that_corner_bars_is_different.keys()
        return False, convert_names, section_that_corner_bars_is_different.keys()

    def get_concrete_rectangular_of_type(self,
        type_ : str = 'Column',
        ):
        table_key = "Frame Section Property Definitions - Concrete Rectangular"
        df = self.etabs.database.read(table_key, to_dataframe=True)
        filt = df.DesignType == type_
        return df[filt].Name

    def convert_columns_design_types(self,
        design : bool = True,
        columns : list = [],
        sections : list = [],
        ):
        '''
        columns : unique name for columns that their section design type must be changed
        sections : sections that their design type must be changed
        '''
        if columns:
            col_sections = [self.SapModel.FrameObj.GetSection(col)[0] for col in columns]
        else:
            col_sections = self.get_concrete_rectangular_of_type(type_='Column')
        for sec in col_sections:
            ret = self.SapModel.PropFrame.GetRebarColumn(sec)
            ret[-2] = design
            self.SapModel.PropFrame.SetRebarColumn(sec, *ret[:-1])

    def get_number_of_rebars_and_areas_of_column_section(self,
                                                         name: str,
                                                         ) -> tuple:
        '''
        return the number of rebars in 3 and 2 dir of section and the
        area of corner and other rebars in section
        '''
        ret = self.SapModel.propframe.GetRebarColumn_1(name)
        n3 = ret[6]
        n2 = ret[7]
        area = ret[15]
        corner_area = ret[16]
        return n3, n2, area, corner_area
    
    def check_if_rotation_of_two_columns_is_ok_and_need_to_convert_dimention(self,
                                                                        below_col: str,
                                                                        above_col: str,
                                                                        ) -> tuple:
        below_angle = self.etabs.SapModel.FrameObj.GetLocalAxes(below_col)[0]
        above_angle = self.etabs.SapModel.FrameObj.GetLocalAxes(above_col)[0]
        below_angle = below_angle % 180
        above_angle = above_angle % 180
        n1 = below_angle % 90
        n2 = above_angle % 90
        rotation_is_ok = True
        if n1 != n2:
            rotation_is_ok = False
        n1 = below_angle // 90
        n2 = above_angle // 90
        need_to_convert_dimention = False
        if n1 != n2:
            need_to_convert_dimention = True
        return rotation_is_ok, need_to_convert_dimention
    
    def check_if_dimention_of_above_column_is_greater_than_below_column(self,
                                                                        below_col: str,
                                                                        above_col: str,
                                                                        below_sec: Union[str, None]=None,
                                                                        above_sec: Union[str, None]=None,
                                                                        rotation_is_ok: Union[bool, None]=None,
                                                                        need_to_convert_dimention: Union[bool, None]=None,
                                                                        ):
        if below_sec is None:
            below_sec = self.etabs.SapModel.FrameObj.GetSection(below_col)[0]
        if above_sec is None:
            above_sec = self.etabs.SapModel.FrameObj.GetSection(above_col)[0]
        x_below, y_below = self.etabs.SapModel.PropFrame.GetRectangle(below_sec)[2:4]
        x_above, y_above = self.etabs.SapModel.PropFrame.GetRectangle(above_sec)[2:4]
        if rotation_is_ok is None:
            rotation_is_ok, need_to_convert_dimention = \
            self.check_if_rotation_of_two_columns_is_ok_and_need_to_convert_dimention(below_col, above_col)
        if need_to_convert_dimention:
            x_above, y_above = y_above, x_above
        x_ratio = x_above / x_below
        y_ratio = y_above / y_below
        if (not math.isclose(x_ratio, 1) and x_ratio > 1) or (not math.isclose(y_ratio, 1) and y_ratio > 1):
            return True, (x_above, y_above, x_below, y_below)
        return False, (x_above, y_above, x_below, y_below)

    def compare_two_columns(self,
                            below_col: str,
                            above_col: str,
                            section_areas: Union[dict, None]=None,
                            below_sec: Union[str, None]=None,
                            above_sec: Union[str, None]=None,
                            ) -> CompareTwoColumnsEnum:
        # self.etabs.SapModel.PropFrame.GetTypeOAPI()  8: rectangle 9: circle
        if section_areas is None:
            column_names = self.etabs.frame_obj.concrete_section_names('Column')
            section_areas = self.etabs.frame_obj.get_section_area(column_names)
        if below_sec is None:
            below_sec = self.SapModel.FrameObj.GetSection(below_col)[0]
        if above_sec is None:
            above_sec = self.SapModel.FrameObj.GetSection(above_col)[0]
        below_area = section_areas.get(below_sec, None)
        above_area = section_areas.get(above_sec, None)
        if above_area > below_area:
            return CompareTwoColumnsEnum.section_area
        # check the rebars areas
        n3_below, n2_below, area_below, corner_area_below = self.get_number_of_rebars_and_areas_of_column_section(below_sec)
        n3_above, n2_above, area_above, corner_area_above = self.get_number_of_rebars_and_areas_of_column_section(above_sec)
        if corner_area_above > corner_area_below:
            return CompareTwoColumnsEnum.corner_rebar_size
        if area_above > area_below:
            return CompareTwoColumnsEnum.longitudinal_rebar_size
        total_rebar_area_above = 4 * corner_area_above + ((n3_above - 2) + (n2_above - 2)) * 2 * area_above
        total_rebar_area_below = 4 * corner_area_below + ((n3_below - 2) + (n2_below - 2)) * 2 * area_below
        if total_rebar_area_above > total_rebar_area_below:
            return CompareTwoColumnsEnum.total_rebar_area
        # Control dimension
        rotation_is_ok, need_to_convert_dimention = \
            self.check_if_rotation_of_two_columns_is_ok_and_need_to_convert_dimention(below_col, above_col)
        if not rotation_is_ok:
            return CompareTwoColumnsEnum.local_axes
        is_dimention_greater, dimentions = \
            self.check_if_dimention_of_above_column_is_greater_than_below_column(
                                                                        below_col,
                                                                        above_col,
                                                                        below_sec,
                                                                        above_sec,
                                                                        rotation_is_ok,
                                                                        need_to_convert_dimention,
        )
        if is_dimention_greater:
            return CompareTwoColumnsEnum.section_dimension
        # Control number of rebars
        if need_to_convert_dimention:
            n3_above, n2_above = n2_above, n3_above
        if n3_above > n3_below or n2_above > n2_below:
            return CompareTwoColumnsEnum.rebar_number
        # Rebar Slop error
        x_above, y_above, x_below, y_below = dimentions
        if (x_below - x_above) > 10 or (y_below - y_above) > 10:
            return CompareTwoColumnsEnum.rebar_slop
        if self.is_fc_section_above_is_greater_than_below(below_sec=below_sec, above_sec=above_sec)[0]:
            return CompareTwoColumnsEnum.material
        # There is no error
        return CompareTwoColumnsEnum.OK
    
    def get_material(self,
                     frame_name: str,
                     ):
        section = self.SapModel.FrameObj.GetSection(frame_name)[0]
        material = self.SapModel.PropFrame.GetMaterial(section)[0] if section else None
        return material
    
    def get_fc(self,
               material: Union[str, None]=None,
               frame_name: Union[str, None]=None,
               sec_name: Union[str, None]=None,
                     ):
        if material is None:
            if sec_name is None:
                sec_name = self.SapModel.FrameObj.GetSection(frame_name)[0]
            _, material, *_ = self.SapModel.PropFrame.GetRectangle(sec_name)
        fc = self.SapModel.PropMaterial.GetOConcrete(material)[0]
        return fc
    
    def is_fc_section_above_is_greater_than_below(
        self,
        below_col: Union[str, None]=None,
        above_col: Union[str, None]=None,
        below_sec: Union[str, None]=None,
        above_sec: Union[str, None]=None,
        ):
        if below_sec is None:
            below_sec = self.SapModel.FrameObj.GetSection(below_col)[0]
        if above_sec is None:
            above_sec = self.SapModel.FrameObj.GetSection(above_col)[0]
        fc_below = self.get_fc(sec_name=below_sec)
        fc_above = self.get_fc(sec_name=above_sec)
        return fc_above > fc_below, (fc_above, fc_below)

    # --- Direct COM wrappers for cPropFrame ---

    def get_rebar_column(
            self,
	        name: str,
    ):
        '''Returns the rebar design parameters for a concrete column section property.
        MatPropLong,
        MatPropConfine,
        Pattern,
        ConfineType,
        Cover,
        NumberCBars,
        NumberR3Bars,
        NumberR2Bars,
        RebarSize,
        TieSize,
        TieSpacingLongit,
        Number2DirTieBars,
        Number3DirTieBars,
        ToBeDesigned,
        LongitCornerRebarSize,
        LongitRebarArea,
        LongitCornerRebarArea
        '''
        ret = self.SapModel.propframe.GetRebarColumn_1(name)
        if ret[-1] != 0:
            return None
        return ret[:-1]


    def change_name(self, name: str, new_name: str) -> int:
        return self.SapModel.PropFrame.ChangeName(name, new_name)

    def _is_blank_value(self, value) -> bool:
        if value is None:
            return True
        return str(value).strip().lower() in ('', 'none', 'null', 'nan')

    def _build_concrete_rec_name_with_pattern(self, name: str, pattern: str):
        ret = self.get_rectangle(name)
        if ret is None:
            return None
        _, mat, height, width, *args = ret
        new_text = pattern.replace(
            '$Width', str(int(width))).replace(
                '$Height', str(int(height))).replace(
                                    '$Fc', str(mat)
                                    )
        if self.get_type_rebar(name) == 1: # column
            args = self.get_rebar_column(name)
            if args is None:
                return None
            n, m, rebar_size, corner_rebar_size = args[6], args[7], args[8], args[14]
            if rebar_size == corner_rebar_size:
                corner_rebar_size = ''
            total_rebars = 2 * (n + m - 4) + 4
            new_text = new_text.replace(
                '$TotalRebars', str(total_rebars)).replace(
                    '$RebarSize', str(rebar_size)).replace(
                        '$CornerRebarSize', str(corner_rebar_size)).replace(
                            '$NumBars3Dir', str(n)).replace(
                                '$NumBars2Dir', str(m))
        return new_text

    @change_unit('N', 'cm')
    def get_concrete_rec_name_with_pattern(self, name: str, pattern: str):
        return self._build_concrete_rec_name_with_pattern(name, pattern)

    @change_unit('N', 'cm')
    def get_concrete_rec_new_names_with_pattern(
            self,
            beam_pattern: str="B$WidthH$Height",
            column_pattern: str="C$WidthX$Height$TotalRebarsT$RebarSize$CornerRebarSize"):
        all_names = self.get_name_list()
        names = [name for name in all_names if self.get_type_oapi(name) == 8] # 8 is rectangle section
        new_names = {}
        for name in names:
            if self.get_type_rebar(name) == 2 and beam_pattern: # beam
                pat = copy.deepcopy(beam_pattern)
            elif self.get_type_rebar(name) == 1 and column_pattern: # column
                pat = copy.deepcopy(column_pattern)
            else:
                continue
            new_name = self._build_concrete_rec_name_with_pattern(name, pat)
            if new_name is None:
                return None
            new_names[name] = new_name
        return new_names

    def get_concrete_rec_rename_preview(
            self,
            beam_pattern: str="B$WidthH$Height",
            column_pattern: str="C$WidthX$Height$TotalRebarsT$RebarSize$CornerRebarSize"):
        """Returns list of dicts {old_name, new_name, conflict, missing_rebar_data}.
        conflict is True when the proposed new_name collides with an existing section
        or is a duplicate target among all proposed renames."""
        from collections import Counter
        all_names = self.get_name_list()
        new_names = self.get_concrete_rec_new_names_with_pattern(beam_pattern, column_pattern)
        if new_names is None:
            return None
        existing_names = set(all_names)
        target_counts = Counter(
            new_name for old_name, new_name in new_names.items() if old_name != new_name
        )
        preview = []
        needs_rebar_size = '$RebarSize' in column_pattern
        needs_corner_rebar_size = '$CornerRebarSize' in column_pattern
        for old_name, new_name in new_names.items():
            conflict = False
            if new_name != old_name:
                if new_name in existing_names or target_counts[new_name] > 1:
                    conflict = True
            missing_rebar_data = False
            if self.get_type_rebar(old_name) == 1 and (needs_rebar_size or needs_corner_rebar_size):
                rebar_args = self.get_rebar_column(old_name)
                if rebar_args is None:
                    missing_rebar_data = True
                else:
                    rebar_size = rebar_args[8]
                    corner_rebar_size = rebar_args[14]
                    if needs_rebar_size and self._is_blank_value(rebar_size):
                        missing_rebar_data = True
                    if needs_corner_rebar_size and self._is_blank_value(corner_rebar_size):
                        missing_rebar_data = True
            preview.append({
                'old_name': old_name,
                'new_name': new_name,
                'conflict': conflict,
                'missing_rebar_data': missing_rebar_data,
            })
        return preview

    def change_concrete_rec_name_with_pattern(self, name: str, pattern: str) -> int:
        new_text = self.get_concrete_rec_name_with_pattern(name, pattern)
        if new_text is None:
            return -1
        all_names = set(self.get_name_list())
        if new_text != name and new_text in all_names:
            return -1
        return self.change_name(name, new_text)
    
    def change_concrete_rec_names_with_pattern(
            self,
            beam_pattern: str="B$WidthH$Height",
            column_pattern: str="C$WidthX$Height$TotalRebarsT$RebarSize$CornerRebarSize") -> int:
        all_names = self.get_name_list()
        new_names = self.get_concrete_rec_new_names_with_pattern(beam_pattern, column_pattern)
        if new_names is None:
            return -1
        existing_names = set(all_names)
        for name, new_name in new_names.items():
            if new_name != name and new_name in existing_names:
                return -1

        targets = [new_name for old_name, new_name in new_names.items() if old_name != new_name]
        if len(targets) != len(set(targets)):
            return -1

        rets = set()
        for name, new_name in new_names.items():
            if new_name == name:
                continue
            ret = self.change_name(name, new_name)
            rets.add(ret)
        if rets == {0}:
            return 0
        return -1

    def count(self) -> int:
        return self.SapModel.PropFrame.Count()

    def delete(self, name: str) -> int:
        return self.SapModel.PropFrame.Delete(name)

    def get_name_list(self):
        ret = self.SapModel.PropFrame.GetNameList()
        if ret[-1] != 0:
            return []
        return list(ret[1])
    
    def get_type_rebar(self, name: str):
        '''Retrieves the rebar design type for the specified frame section property.
        0: None
        1: Column
        2: Beam

        This function applies only to the following section property types. Calling this function for any other type of frame section property returns an error. 
        Concrete Tee
        Concrete Angle
        Concrete Rectangle
        Concrete Circle
        A nonzero rebar type is returned only if the frame section property has a concrete material. 
        '''
        return self.SapModel.PropFrame.GetTypeRebar(name)[0]
    
    def get_type_oapi(self, name: str):
        '''Returns section type integer.
        1: I-section
        6: Box
        7: pipe
        8: rectangle
        9: circle
        '''
        ret = self.SapModel.PropFrame.GetTypeOAPI(name)
        if ret[-1] != 0:
            return None
        return ret[0]

    def get_modifiers(self, name: str):
        '''Returns property modifiers tuple for a section.'''
        ret = self.SapModel.PropFrame.GetModifiers(name)
        if ret[-1] != 0:
            return None
        return list(ret[0])  # list of 8 modifiers

    def set_modifiers(self, name: str, modifiers: list) -> int:
        return self.SapModel.PropFrame.SetModifiers(name, modifiers)

    def get_rectangle(self, name: str):
        '''Returns (_, mat, height, width, ...) for a rectangular section.'''
        ret = self.SapModel.PropFrame.GetRectangle(name)
        if ret[-1] != 0:
            return None
        return ret[:-1]

    def set_rectangle(self, name: str, t3: float, t2: float,
                      mat_prop: str = 'Default', color: int = -1,
                      notes: str = '', guid: str = '') -> int:
        # COM signature: SetRectangle(Name, MatProp, T3, T2, Color, notes, GUID)
        return self.SapModel.PropFrame.SetRectangle(name, mat_prop, t3, t2, color, notes, guid)

    def get_circle(self, name: str):
        '''Returns (t3, color, notes, guid) for a circular section.'''
        ret = self.SapModel.PropFrame.GetCircle(name)
        if ret[-1] != 0:
            return None
        return ret[:-1]

    def set_circle(self, name: str, t3: float, mat_prop: str = 'Default',
                   color: int = -1, notes: str = '', guid: str = '') -> int:
        return self.SapModel.PropFrame.SetCircle(name, t3, mat_prop, color, notes, guid)

    def get_i_section(self, name: str):
        '''Returns geometric properties of an I-section (Wide Flange) section.

        I-section parameters:
            Name (str): Name of the existing frame section property.
            FileName (str): Name of the source file, if the section was
                imported.
            MatProp (str): Name of the material assigned to the section.
            T3 (float): Overall depth of the section (dimension along local
                axis 3) [length unit].
            T2 (float): Width of the top flange [length unit].
            Tf (float): Thickness of the top flange [length unit].
            Tw (float): Web thickness (thickness of the vertical part)
                [length unit].
            T2b (float): Width of the bottom flange [length unit].
            Tfb (float): Thickness of the bottom flange [length unit].
            Color, Notes, GUID: Display/identification properties only; they
                do not affect the section geometry.

        Note:
            The top and bottom flanges may have different dimensions
            (T2/Tf vs T2b/Tfb), i.e. the section may be asymmetric.

        Returns:
            tuple: (t3, t2, tf, tw, t2b, tfb, color, notes, guid) or None on
                failure.
        '''
        ret = self.SapModel.PropFrame.GetISection(name)
        if ret[-1] != 0:
            return None
        return ret[:-1]

    def set_i_section(self, name: str, t3: float, t2: float, tf: float, tw: float,
                      t2b: float = 0, tfb: float = 0, mat_prop: str = 'Default',
                      color: int = -1, notes: str = '', guid: str = '') -> int:
        '''Defines or modifies an I-section (Wide Flange) frame section property.

        I-section parameters:
            name (str): Name of the frame section property to define/modify.
            t3 (float): Overall depth of the section (dimension along local
                axis 3) [length unit].
            t2 (float): Width of the top flange [length unit].
            tf (float): Thickness of the top flange [length unit].
            tw (float): Web thickness (thickness of the vertical part)
                [length unit].
            t2b (float): Width of the bottom flange [length unit]. Defaults
                to 0, meaning it matches the top flange (t2) in ETABS.
            tfb (float): Thickness of the bottom flange [length unit].
                Defaults to 0, meaning it matches the top flange (tf).
            mat_prop (str): Name of the material to assign to the section.
            color, notes, guid: Display/identification properties only; they
                do not affect the section geometry.

        Note:
            The top and bottom flanges may be defined independently
            (t2/tf vs t2b/tfb), i.e. the section may be asymmetric.

        Returns:
            int: 0 if successful, nonzero otherwise.
        '''
        return self.SapModel.PropFrame.SetISection(name, t3, t2, tf, tw, t2b, tfb,
                                                    mat_prop, color, notes, guid)

    def get_pipe(self, name: str):
        '''Returns (od, t, color, notes, guid) for a pipe section.'''
        ret = self.SapModel.PropFrame.GetPipe(name)
        if ret[-1] != 0:
            return None
        return ret[:-1]

    def set_pipe(self, name: str, od: float, t: float,
                 mat_prop: str = 'Default', color: int = -1,
                 notes: str = '', guid: str = '') -> int:
        return self.SapModel.PropFrame.SetPipe(name, od, t, mat_prop, color, notes, guid)

    def get_tube(self, name: str):
        '''Returns geometric properties of a Box (Tube/HSS) section.

        Box section parameters:
            Name (str): Name of the existing frame section property.
            FileName (str): Name of the source file, if the section was imported.
            MatProp (str): Name of the material assigned to the section.
            T3 (float): Overall depth of the section (dimension along local
                axis 3) [length unit].
            T2 (float): Overall width of the section (dimension along local
                axis 2) [length unit].
            Tf (float): Flange thickness (wall thickness of the top and
                bottom walls) [length unit].
            Tw (float): Web thickness (wall thickness of the left and right
                walls) [length unit].
            Color, Notes, GUID: Display/identification properties only; they
                do not affect the section geometry.

        Returns:
            tuple: (t3, t2, tf, tw, color, notes, guid) or None on failure.
        '''
        ret = self.SapModel.PropFrame.GetTube(name)
        if ret[-1] != 0:
            return None
        return ret[:-1]

    def set_tube(self, name: str, t3: float, t2: float, tf: float, tw: float,
                 mat_prop: str = 'Default', color: int = -1,
                 notes: str = '', guid: str = '') -> int:
        '''Defines or modifies a Box (Tube/HSS) frame section property.

        Box section parameters:
            name (str): Name of the frame section property to define/modify.
            t3 (float): Overall depth of the section (dimension along local
                axis 3) [length unit].
            t2 (float): Overall width of the section (dimension along local
                axis 2) [length unit].
            tf (float): Flange thickness (wall thickness of the top and
                bottom walls) [length unit].
            tw (float): Web thickness (wall thickness of the left and right
                walls) [length unit].
            mat_prop (str): Name of the material to assign to the section.
            color, notes, guid: Display/identification properties only; they
                do not affect the section geometry.

        Returns:
            int: 0 if successful, nonzero otherwise.
        '''
        return self.SapModel.PropFrame.SetTube(name, t3, t2, tf, tw, mat_prop, color, notes, guid)

    def get_material_of_section(self, name: str):
        '''Returns material name for a frame section.'''
        ret = self.SapModel.PropFrame.GetMaterial(name)
        if ret[-1] != 0:
            return None
        return ret[0]

    def set_material_of_section(self, name: str, mat_prop: str) -> int:
        return self.SapModel.PropFrame.SetMaterial(name, mat_prop)

    def get_rebar_beam(self, name: str):
        '''Returns rebar data for a beam section.'''
        ret = self.SapModel.PropFrame.GetRebarBeam(name)
        if ret[-1] != 0:
            return None
        return ret[:-1]

    def get_sect_props(self, name: str):
        '''Returns calculated section properties (area, torsion, I22, I33, ...).'''
        ret = self.SapModel.PropFrame.GetSectProps(name)
        if ret[-1] != 0:
            return None
        return ret[:-1]

    def get_name_in_prop_file(self, name: str):
        '''Returns the section name in the section database file.'''
        ret = self.SapModel.PropFrame.GetNameInPropFile(name)
        if ret[-1] != 0:
            return None
        return ret[0], ret[1]  # file_name, prop_name

    def get_non_prismatic(self, name: str):
        '''Returns non-prismatic section data.'''
        ret = self.SapModel.PropFrame.GetNonPrismatic(name)
        if ret[-1] != 0:
            return None
        return ret[:-1]

    def get_all_frame_properties(self):
        '''Returns all frame property names and their types.'''
        ret = self.SapModel.PropFrame.GetAllFrameProperties()
        if ret[-1] != 0:
            return None
        return list(ret[1]), list(ret[2])  # names, types
    

