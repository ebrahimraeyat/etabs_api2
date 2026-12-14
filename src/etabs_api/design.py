'''
Design Module
'''



from pathlib import Path
import sys
from typing import Union

import pandas as pd
pd.options.mode.chained_assignment = None

from .python_functions import change_unit


__all__ = ['Design']

class Design:
    def __init__(
                self,
                etabs=None,
                ):
        self.etabs = etabs
        self.SapModel = etabs.SapModel

    def get_code(self,
            type_ : str = 'Concrete',  # 'Steel'
            ):
            if type_ == 'Concrete':
                return self.SapModel.DesignConcrete.getCode()[0]
            elif type_ == 'Steel':
                return self.SapModel.DesignSteel.getCode()[0]

    def get_code_string(self,
        type_: str = 'Concrete', # 'Steel'
        code : Union[str, None] = None,
        ):
        ''' 
        get code of design in format 'ACI 318-14' and return the COM property
        name, e.g. 'ACI318_14', 'Australian_AS4100_98', 'NewZealand_NZS3404_97'.
        '''
        if code is None:
            code = self.get_code(type_=type_)
        # Special cases where the COM property name differs from the naive transformation
        _special = {
            # Concrete
            'AS 3600-09': 'AS_3600_09',
            'AS 3600-18': 'AS_3600_18',
            # Steel – Australian
            'AS 4100-1998': 'Australian_AS4100_98',
            'AS 4100:2020': 'Australian_AS4100_2020',
            # Steel – New Zealand
            'NZS 3404-97': 'NewZealand_NZS3404_97',
            # Steel – AISC (IBC variant)
            'AISC 360-05 IBC2006': 'AISC360_05_IBC2006',
        }
        if code in _special:
            return _special[code]
        code = code.replace(" ", "")
        sep = '-' if '-' in code else ':'
        i = code.find(sep)
        if i == -1:
            return code
        code = code[:i] + '_' + code[i + 1:]
        if 'ACI318_08' in code:
            code += '_IBC2009'
        return code

    def set_overwrite(self,
        name: str,
        item: int,
        value: float,
        type_: str = 'Concrete', # 'Steel'
        code: Union[str, bool] = None,
        ):
        if code is None:
            code = self.get_code_string(type_)
        exec(f"self.SapModel.Design{type_}.{code}.SetOverwrite('{name}',{item}, {value})")

    def get_overwrite(self,
        name: str,
        item: int,
        type_: str = 'Concrete',  # 'Steel'
        code: Union[str, None] = None,
        ):
        '''
        Retrieves the value of a design overwrite item for a frame object.

        Parameters
        ----------
        name : str
            The name of a frame object.
        item : int
            The overwrite item number (code-specific, 1-based).
        type_ : str
            'Concrete' or 'Steel'.
        code : str or None
            COM property name (e.g. 'ACI318_14').  When None the active
            design code is used automatically.

        Returns
        -------
        tuple (value: float, prog_det: bool) or None on failure.
            prog_det is True when the value is program-determined.
        '''
        if code is None:
            code = self.get_code_string(type_)
        ret = eval(f"self.SapModel.Design{type_}.{code}.GetOverwrite('{name}', {item})")
        if ret[-1] != 0:
            return None
        return ret[0], ret[1]  # value, prog_det

    def set_concrete_framing_type(self,
        type_: str = 2,
        beams: bool = True,
        columns: bool = True,
        ):
        '''
        type_:
            0 = Program Default
            1 = Sway special
            2 = Sway Intermediate
            3 = Sway Ordinary
            4 = Non-sway
        '''
        beam_names, column_names = self.etabs.frame_obj.get_beams_columns(type_=2)
        if columns:
            for name in column_names:
                self.set_overwrite(
                    name = name,
                    item = 1, # Framing Type
                    value = type_, # Sway special
                    )
        if beams:
            for name in beam_names:
                self.set_overwrite(
                    name = name,
                    item = 1, # Framing Type
                    value = type_, # Sway special
                    )
                
    def set_preference(self,
        item: int,
        value,
        type_: str = 'Concrete', # 'Steel'
        code: Union[str, bool] = None,
        ):
        if code is None:
            code = self.get_code_string(type_)
        exec(f"self.SapModel.Design{type_}.{code}.SetPreference({item}, {value})")

    def get_preference(self,
        item: int,
        type_: str = 'Concrete',  # 'Steel'
        code: Union[str, None] = None,
        ):
        '''
        Retrieves a global design preference value for the active code.

        Parameters
        ----------
        item : int
            The preference item number (code-specific, 1-based).
        type_ : str
            'Concrete' or 'Steel'.
        code : str or None
            COM property name (e.g. 'AISC360_16').  When None the active
            design code is used automatically.

        Returns
        -------
        float or None on failure.
        '''
        if code is None:
            code = self.get_code_string(type_)
        ret = eval(f"self.SapModel.Design{type_}.{code}.GetPreference({item})")
        if ret[-1] != 0:
            return None
        return ret[0]

    # ------------------------------------------------------------------ #
    #  Top-level DesignConcrete / DesignSteel wrappers                    #
    # ------------------------------------------------------------------ #

    def set_code(self,
        code_name: str,
        type_: str = 'Concrete',
        ):
        '''Set the active design code.  type_ is "Concrete" or "Steel".'''
        exec(f"self.SapModel.Design{type_}.SetCode('{code_name}')")

    def get_results_available(self,
        type_: str = 'Concrete',
        ):
        '''Return True when design results are available for the given type_.'''
        if type_ == 'Concrete':
            return bool(self.SapModel.DesignConcrete.GetResultsAvailable())
        return bool(self.SapModel.DesignSteel.GetResultsAvailable())

    def delete_results(self):
        '''Delete all steel frame design results.'''
        return self.SapModel.DesignSteel.DeleteResults() == 0

    def reset_overwrites(self):
        '''Reset all steel frame design overwrites to their default values.'''
        return self.SapModel.DesignSteel.ResetOverwrites() == 0

    def get_design_section(self,
        name: str,
        type_: str = 'Concrete',
        ):
        '''Return the design section property name for frame object *name*, or None on failure.'''
        if type_ == 'Concrete':
            ret = self.SapModel.DesignConcrete.GetDesignSection(name)
        else:
            ret = self.SapModel.DesignSteel.GetDesignSection(name)
        if ret[-1] != 0:
            return None
        return ret[0]

    def set_design_section(self,
        name: str,
        prop_name: str,
        last_analysis: bool = True,
        item_type: int = 0,
        type_: str = 'Concrete',
        ):
        '''
        Assign the design section for frame object(s).

        Parameters
        ----------
        name : str
            Frame object name (or group/selection label depending on item_type).
        prop_name : str
            Section property name.
        last_analysis : bool
            True = use the last analysis section; False = use prop_name.
        item_type : int
            0 = Object, 1 = Group, 2 = Selection.
        type_ : str
            "Concrete" or "Steel".
        '''
        if type_ == 'Concrete':
            return self.SapModel.DesignConcrete.SetDesignSection(name, prop_name, last_analysis, item_type) == 0
        return self.SapModel.DesignSteel.SetDesignSection(name, prop_name, last_analysis, item_type) == 0

    def get_combo_strength(self):
        '''Return list of strength design combination names (steel).'''
        ret = self.SapModel.DesignSteel.GetComboStrength()
        if ret[-1] != 0:
            return []
        return list(ret[1])

    def set_combo_strength(self,
        name: str,
        selected: bool,
        type_: str = 'Concrete',
        ):
        '''Select or deselect a load combination for strength design.'''
        if type_ == 'Concrete':
            return self.SapModel.DesignConcrete.SetComboStrength(name, selected) == 0
        return self.SapModel.DesignSteel.SetComboStrength(name, selected) == 0

    def get_combo_deflection(self):
        '''Return list of deflection design combination names (steel only).'''
        ret = self.SapModel.DesignSteel.GetComboDeflection()
        if ret[-1] != 0:
            return []
        return list(ret[1])

    def set_combo_deflection(self,
        name: str,
        selected: bool,
        ):
        '''Select or deselect a load combination for deflection design (steel only).'''
        return self.SapModel.DesignSteel.SetComboDeflection(name, selected) == 0

    def get_group(self):
        '''Return list of group names used for steel frame design.'''
        ret = self.SapModel.DesignSteel.GetGroup()
        if ret[-1] != 0:
            return []
        return list(ret[1])

    def set_group(self,
        name: str,
        selected: bool,
        ):
        '''Select or deselect a group for steel frame design.'''
        return self.SapModel.DesignSteel.SetGroup(name, selected) == 0

    @staticmethod
    def _normalize_bulk_summary(df, frame_names, aliases, required_columns):
        if not isinstance(df, pd.DataFrame) or df.empty:
            return None
        rename = {}
        for normalized, candidates in aliases.items():
            source = next((candidate for candidate in candidates if candidate in df.columns), None)
            if source is not None:
                rename[source] = normalized
        normalized = df.rename(columns=rename)
        if any(column not in normalized for column in required_columns):
            return None
        normalized = normalized.copy()
        for message_column in ("ErrorSummary", "WarningSummary"):
            if message_column in normalized:
                normalized[message_column] = normalized[message_column].replace(
                    {"No Message": "", "None": ""}
                ).fillna("")
        normalized["FrameName"] = normalized["FrameName"].astype(str)
        wanted = {str(name) for name in frame_names}
        normalized = normalized[normalized["FrameName"].isin(wanted)]
        return {
            frame_name: group.reset_index(drop=True)
            for frame_name, group in normalized.groupby("FrameName", sort=False)
        }

    def get_summary_results_beams(self, names):
        '''Read all requested concrete beam summaries with one database-table call.'''
        table_key = self.etabs.database.table_name_that_containe_texts(
            ("Concrete Beam Design", "Summary")
        )
        if table_key is None:
            return None
        df = self.etabs.database.read(table_key, to_dataframe=True)
        aliases = {
            "FrameName": ("FrameName", "UniqueName", "Unique Name"),
            "Location": ("Location", "Station"),
            "TopCombo": ("TopCombo", "Top Combo", "AsTopCombo"),
            "TopArea": ("TopArea", "Top Area", "AsTop"),
            "BotCombo": ("BotCombo", "Bottom Combo", "Bot Combo", "AsBotCombo"),
            "BotArea": ("BotArea", "Bottom Area", "Bot Area", "AsBot"),
            "ErrorSummary": ("ErrorSummary", "Error Summary", "Error", "ErrMsg"),
            "WarningSummary": ("WarningSummary", "Warning Summary", "Warning", "WarnMsg"),
        }
        return self._normalize_bulk_summary(
            df,
            names,
            aliases,
            ("FrameName", "TopArea", "BotArea"),
        )

    def get_summary_results_columns(self, names):
        '''Read all requested concrete column summaries with one database-table call.'''
        table_key = self.etabs.database.table_name_that_containe_texts(
            ("Concrete Column Design", "Summary")
        )
        if table_key is None:
            return None
        df = self.etabs.database.read(table_key, to_dataframe=True)
        aliases = {
            "FrameName": ("FrameName", "UniqueName", "Unique Name"),
            "Location": ("Location", "Station"),
            "PMMCombo": ("PMMCombo", "PMM Combo"),
            "PMMArea": ("PMMArea", "PMM Area", "As"),
            "PMMRatio": ("PMMRatio", "PMM Ratio"),
            "ErrorSummary": ("ErrorSummary", "Error Summary", "Error", "ErrMsg"),
            "WarningSummary": ("WarningSummary", "Warning Summary", "Warning", "WarnMsg"),
        }
        return self._normalize_bulk_summary(
            df,
            names,
            aliases,
            ("FrameName", "PMMArea", "PMMRatio"),
        )

    def set_auto_select_null(self,
        name: str,
        item_type: int = 0,
        ):
        '''
        Remove the auto-select section list from frame object(s) (steel).

        item_type: 0=Object, 1=Group, 2=Selection.
        '''
        return self.SapModel.DesignSteel.SetAutoSelectNull(name, item_type) == 0

    def get_summary_results_beam(self,
        name: str,
        item_type: int = 0,
        ) -> 'Union[pd.DataFrame, None]':
        '''
        Return concrete beam design summary results as a DataFrame, or None on failure.

        Columns: FrameName, Location, TopCombo, TopArea, BotCombo, BotArea,
                 VMajorCombo, VMajorArea, TLCombo, TLArea, TTCombo, TTArea,
                 ErrorSummary, WarningSummary.
        '''
        ret = self.SapModel.DesignConcrete.GetSummaryResultsBeam(name, item_type)
        if ret[-1] != 0:
            return None
        return pd.DataFrame({
            'FrameName':     ret[1],
            'Location':      ret[2],
            'TopCombo':      ret[3],
            'TopArea':       ret[4],
            'BotCombo':      ret[5],
            'BotArea':       ret[6],
            'VMajorCombo':   ret[7],
            'VMajorArea':    ret[8],
            'TLCombo':       ret[9],
            'TLArea':        ret[10],
            'TTCombo':       ret[11],
            'TTArea':        ret[12],
            'ErrorSummary':  ret[13],
            'WarningSummary': ret[14],
        })

    def get_summary_results_column(self,
        name: str,
        item_type: int = 0,
        ) -> 'Union[pd.DataFrame, None]':
        '''
        Return concrete column design summary results as a DataFrame, or None on failure.

        Columns: FrameName, MyOption, Location, PMMCombo, PMMArea, PMMRatio,
                 VMajorCombo, AVMajor, VMinorCombo, AVMinor, ErrorSummary, WarningSummary.
        '''
        ret = self.SapModel.DesignConcrete.GetSummaryResultsColumn(name, item_type)
        if ret[-1] != 0:
            return None
        return pd.DataFrame({
            'FrameName':     ret[1],
            'MyOption':      ret[2],
            'Location':      ret[3],
            'PMMCombo':      ret[4],
            'PMMArea':       ret[5],
            'PMMRatio':      ret[6],
            'VMajorCombo':   ret[7],
            'AVMajor':       ret[8],
            'VMinorCombo':   ret[9],
            'AVMinor':       ret[10],
            'ErrorSummary':  ret[11],
            'WarningSummary': ret[12],
        })

    def get_summary_results_joint(self,
        name: str,
        item_type: int = 0,
        ) -> 'Union[pd.DataFrame, None]':
        '''
        Return concrete joint design summary results as a DataFrame, or None on failure.

        Columns: FrameName, LCJSRatioMajor, JSRatioMajor, LCJSRatioMinor, JSRatioMinor,
                 LCBCCRatioMajor, BCCRatioMajor, LCBCCRatioMinor, BCCRatioMinor,
                 ErrorSummary, WarningSummary.
        '''
        ret = self.SapModel.DesignConcrete.GetSummaryResultsJoint(name, item_type)
        if ret[-1] != 0:
            return None
        return pd.DataFrame({
            'FrameName':       ret[1],
            'LCJSRatioMajor':  ret[2],
            'JSRatioMajor':    ret[3],
            'LCJSRatioMinor':  ret[4],
            'JSRatioMinor':    ret[5],
            'LCBCCRatioMajor': ret[6],
            'BCCRatioMajor':   ret[7],
            'LCBCCRatioMinor': ret[8],
            'BCCRatioMinor':   ret[9],
            'ErrorSummary':    ret[10],
            'WarningSummary':  ret[11],
        })

    def get_summary_results_steel(self,
        name: str,
        item_type: int = 0,
        ) -> 'Union[pd.DataFrame, None]':
        '''
        Return steel frame design summary results as a DataFrame, or None on failure.

        Columns: FrameName, Ratio, RatioType, Location, ComboName,
                 ErrorSummary, WarningSummary.
        '''
        ret = self.SapModel.DesignSteel.GetSummaryResults(name, item_type)
        if ret[-1] != 0:
            return None
        return pd.DataFrame({
            'FrameName':      ret[1],
            'Ratio':          ret[2],
            'RatioType':      ret[3],
            'Location':       ret[4],
            'ComboName':      ret[5],
            'ErrorSummary':   ret[6],
            'WarningSummary': ret[7],
        })

    def verify_passed(self):
        '''
        Check whether steel design has passed for all frame objects.

        Returns (n_pass, n_fail, failed_names) or None on failure.
        '''
        ret = self.SapModel.DesignSteel.VerifyPassed()
        if ret[-1] != 0:
            return None
        return ret[1], ret[2], list(ret[3])  # N1 (pass), N2 (fail), names

    def verify_sections(self):
        '''
        Return list of frame object names whose design section does not match
        the analysis section (steel), or None on failure.
        '''
        ret = self.SapModel.DesignSteel.VerifySections()
        if ret[-1] != 0:
            return None
        return list(ret[1])

    def get_rebar_prefs_beam(self,
        item: int,
        ) -> 'Union[str, None]':
        '''Return rebar preference string for concrete beam (item is 1-based), or None on failure.'''
        ret = self.SapModel.DesignConcrete.GetRebarPrefsBeam(item)
        if ret[-1] != 0:
            return None
        return ret[0]

    def get_rebar_prefs_column(self,
        item: int,
        ) -> 'Union[str, None]':
        '''Return rebar preference string for concrete column (item is 1-based), or None on failure.'''
        ret = self.SapModel.DesignConcrete.GetRebarPrefsColumn(item)
        if ret[-1] != 0:
            return None
        return ret[0]

    # ------------------------------------------------------------------ #
    #  DesignConcreteSlab wrappers (two-way slab / design strip)          #
    # ------------------------------------------------------------------ #

    def get_slab_flexure_and_shear(self) -> 'Union[pd.DataFrame, None]':
        '''
        Return detailed slab design flexure-and-shear results for all strips.

        Requires a completed slab design (etabs.start_slab_design()).

        Columns: StoryName, DesignStripName, Station, ConcWidth,
                 FTopCombo, FTopMoment, FTopArea, FTopAMin,
                 FBotCombo, FBotMoment, FBotArea, FBotAMin,
                 AxialForce, VCombo, VForce, VArea,
                 Status, GlobalX, GlobalY, Layer.
        '''
        ret = self.SapModel.DesignConcreteSlab.GetFlexureAndShear()
        if ret[-1] != 0:
            return None
        return pd.DataFrame({
            'StoryName':       ret[0],
            'DesignStripName': ret[1],
            'Station':         ret[2],
            'ConcWidth':       ret[3],
            'FTopCombo':       ret[4],
            'FTopMoment':      ret[5],
            'FTopArea':        ret[6],
            'FTopAMin':        ret[7],
            'FBotCombo':       ret[8],
            'FBotMoment':      ret[9],
            'FBotArea':        ret[10],
            'FBotAMin':        ret[11],
            'AxialForce':      ret[12],
            'VCombo':          ret[13],
            'VForce':          ret[14],
            'VArea':           ret[15],
            'Status':          ret[16],
            'GlobalX':         ret[17],
            'GlobalY':         ret[18],
            'Layer':           ret[19],
        })

    def get_slab_summary_results_flexure_and_shear(self) -> 'Union[pd.DataFrame, None]':
        '''
        Return slab design summary (flexure and shear) for all design strips.

        Requires a completed slab design (etabs.start_slab_design()).

        Columns: StoryName, DesignStripName, SpanID, Location,
                 FTopCombo, FTopMoment, FTopArea,
                 FBotCombo, FBotMoment, FBotArea,
                 VCombo, VForce, VArea, Status, Layer.
        '''
        ret = self.SapModel.DesignConcreteSlab.GetSummaryResultsFlexureAndShear()
        if ret[-1] != 0:
            return None
        return pd.DataFrame({
            'StoryName':       ret[0],
            'DesignStripName': ret[1],
            'SpanID':          ret[2],
            'Location':        ret[3],
            'FTopCombo':       ret[4],
            'FTopMoment':      ret[5],
            'FTopArea':        ret[6],
            'FBotCombo':       ret[7],
            'FBotMoment':      ret[8],
            'FBotArea':        ret[9],
            'VCombo':          ret[10],
            'VForce':          ret[11],
            'VArea':           ret[12],
            'Status':          ret[13],
            'Layer':           ret[14],
        })

    def get_slab_summary_results_span_definition(self) -> 'Union[pd.DataFrame, None]':
        '''
        Return slab span geometry/definition for all design strips.

        Requires a completed slab design (etabs.start_slab_design()).

        Columns: StoryName, DesignStripName, SpanID, SpanLength,
                 StartDist, EndDist, GlobalX1, GlobalY1, GlobalX2, GlobalY2.
        '''
        ret = self.SapModel.DesignConcreteSlab.GetSummaryResultsSpanDefinition()
        if ret[-1] != 0:
            return None
        return pd.DataFrame({
            'StoryName':       ret[0],
            'DesignStripName': ret[1],
            'SpanID':          ret[2],
            'SpanLength':      ret[3],
            'StartDist':       ret[4],
            'EndDist':         ret[5],
            'GlobalX1':        ret[6],
            'GlobalY1':        ret[7],
            'GlobalX2':        ret[8],
            'GlobalY2':        ret[9],
        })

    # ------------------------------------------------------------------ #
    #  DesignStrip wrappers                                               #
    # ------------------------------------------------------------------ #

    def get_design_strip_names(self) -> list:
        '''Return list of all design strip names.'''
        ret = self.SapModel.DesignConcreteSlab.DesignStrip.GetNameList()
        if ret[-1] != 0:
            return []
        return list(ret[1])

    def get_design_strip(self,
        name: str,
        include_type: bool = False,
        ) -> 'Union[pd.DataFrame, None]':
        '''
        Return the geometry of a design strip as a DataFrame, or None on failure.

        Parameters
        ----------
        name : str
            Design strip name.
        include_type : bool
            When True, also returns the design type integer as the first column
            (uses the extended GetDesignStrip_1 API call).

        Columns (include_type=False):
            Point, GlobalX, GlobalY, GlobalZ, WBLeft, WBRight, WALeft, WARight, AutoWiden.
        Columns (include_type=True):
            DesignType (scalar for all rows), Point, GlobalX, GlobalY, GlobalZ,
            WBLeft, WBRight, WALeft, WARight, AutoWiden.
        '''
        if include_type:
            ret = self.SapModel.DesignConcreteSlab.DesignStrip.GetDesignStrip_1(name)
            if ret[-1] != 0:
                return None
            n = len(ret[1])
            return pd.DataFrame({
                'DesignType': [int(ret[0])] * n,
                'Point':      list(ret[1]),
                'GlobalX':    list(ret[2]),
                'GlobalY':    list(ret[3]),
                'GlobalZ':    list(ret[4]),
                'WBLeft':     list(ret[5]),
                'WBRight':    list(ret[6]),
                'WALeft':     list(ret[7]),
                'WARight':    list(ret[8]),
                'AutoWiden':  list(ret[9]),
            })
        ret = self.SapModel.DesignConcreteSlab.DesignStrip.GetDesignStrip(name)
        if ret[-1] != 0:
            return None
        return pd.DataFrame({
            'Point':    list(ret[0]),
            'GlobalX':  list(ret[1]),
            'GlobalY':  list(ret[2]),
            'GlobalZ':  list(ret[3]),
            'WBLeft':   list(ret[4]),
            'WBRight':  list(ret[5]),
            'WALeft':   list(ret[6]),
            'WARight':  list(ret[7]),
            'AutoWiden': list(ret[8]),
        })

    def rename_design_strip(self,
        name: str,
        new_name: str,
        ) -> bool:
        '''Rename a design strip.  Returns True on success.'''
        return self.SapModel.DesignConcreteSlab.DesignStrip.ChangeName(name, new_name) == 0

    def delete_design_strip(self,
        name: str,
        ) -> bool:
        '''Delete a design strip.  Returns True on success.'''
        return self.SapModel.DesignConcreteSlab.DesignStrip.Delete(name) == 0

    def model_designed(self,
                       type_: str='Concrete',
                       ):
        all_table = self.SapModel.DatabaseTables.GetAvailableTables()[1]
        from . import python_functions
        if (
            type_ == 'Concrete' and
            python_functions.is_text_in_list_elements(all_table, 'Concrete Beam Design Summary')
        ) or (
            type_ == 'Steel' and
            python_functions.is_text_in_list_elements(all_table, 'Steel Frame Design Summary')
        ):
            return True
        return False

    def set_phi_joint_shear(self,
        value=0.75,
        code=None,
        ):
        if code is None:
            code = self.get_code_string('Concrete')
        item = 15
        if '11' in code:
            item = 14
        elif '08' in code:
            item = 10
        self.set_preference(item, value, code=code)
    
    def get_rho_of_beams(
            self,
            names: "list[str]",
            distances: "list[Union[float, str], float, str]"='middle', # start, end
            locations: "Union[list[str], str]" = 'top',
            torsion_areas: "Union[list[float], bool]" = None,
            frame_areas: "Union[list[float], bool]" = None,
            covers: "list[float]"= [6],
            additionals_rebars: "Union[list[float], float]"=0,
            widths: "Union[list[float], None]" = None,
            heights: "Union[list[float], None]" = None,
    ) -> "tuple(list, list)":
        from scipy.interpolate import interp1d
        rhos = []
        texts = []
        units = self.etabs.get_current_unit()
        self.etabs.set_current_unit('N', 'cm')
        self.etabs.run_analysis()
        self.etabs.frame_obj.set_frame_obj_selected(names)
        self.etabs.start_design(check_designed=True)
        if torsion_areas is None:
            torsion_areas = len(names) * [None]
        if frame_areas is None:
            frame_areas = len(names) * [None]
        if widths is None:
            widths = len(names) * [None]
        if heights is None:
            heights = len(names) * [None]
        if isinstance(covers, (int, float)):
            covers = len(names) * [covers]
        if isinstance(distances, (float, int, str)):
            distances = len(names) * [distances]
        if isinstance(locations, (float, int, str)):
            locations = len(names) * [locations]
        if isinstance(additionals_rebars, (int, float)):
            additionals_rebars = len(names) * [additionals_rebars]
        for i, name in enumerate(names):
            location = locations[i]
            distance = distances[i]
            torsion_area = torsion_areas[i]
            frame_area = frame_areas[i]
            width = widths[i]
            height = heights[i]
            cover = covers[i]
            additional_rebars = additionals_rebars[i]
            text = ''
            print(f'{name=}\n')
            beam_rebars = self.SapModel.DesignConcrete.GetSummaryResultsBeam(name)
            if location == 'top':
                areas = beam_rebars[4]
            elif location == 'bot':
                areas = beam_rebars[6]
            first_dist = beam_rebars[2][0]
            last_dist = beam_rebars[2][-1]
            text += f'The Calculated area of main rebar of beam name {name} at {location} in '
            if isinstance(distance, str):
                text += f'{distance} of beam = '
                if distance == 'start':
                    distance = first_dist
                elif distance == 'end':
                    distance = last_dist
                elif distance == 'middle':
                    distance = (last_dist - first_dist) / 2
            else:
                text += f'{distance:.1f} cm = '
            torsion_percent = 3 / 8
            total_torsion_area = None
            if distance < first_dist:
                area = areas[0]
                if torsion_area is None:
                    total_torsion_area = beam_rebars[10][0]
            elif distance > last_dist:
                area = areas[-1]
                if torsion_area is None:
                    total_torsion_area = beam_rebars[10][-1]
            else:
                f = interp1d(beam_rebars[2], areas)
                area = f(distance)
                if torsion_area is None:
                    f = interp1d(beam_rebars[2], beam_rebars[10])
                    total_torsion_area = f(distance)
            text += f'{area:.1f} Cm2\n'
            if torsion_area is None:
                torsion_area = total_torsion_area * torsion_percent
            if total_torsion_area is not None:
                text += f'Total torsion area = {total_torsion_area:0.1f} Cm2, Assume 3/8 for {location} ==> '
            text += f'Torsion Area = {torsion_area:0.1f} Cm2\n'
            text += f'As = bending + torsion + added rebar = {area:0.1f} + {torsion_area:0.1f} + {additional_rebars:0.1f}'
            area += torsion_area
            area += additional_rebars
            text += f' = {area:0.1f} Cm2\n'
            if frame_area is None:
                frame_area = self.etabs.frame_obj.get_area(name, cover=cover)
            rho = area / frame_area
            if width is not None:
                text += f'b = {int(width)}, d = {int(height)} - {cover} = {height - cover} ==> '
            text += f'b x d = {frame_area:.1f} Cm2\n'
            text += f'rho = As / b x d = {area:.1f} / {frame_area:.1f} = {rho:.4f}\n'
            rhos.append(rho)
            texts.append(text)
        self.etabs.set_current_unit(*units)
        return rhos, texts
    
    def get_deflection_of_beams(self,
        dead: list,
        supper_dead: list,
        lives: list,
        beam_names: "Union[list[str], pd.DataFrame]",
        distances_for_calculate_rho: "list[Union[float, str], float, str]"='middle', # start, end
        locations: "Union[list[str], str]" = 'top',
        torsion_areas: "Union[list[float], bool]" = None,
        frame_areas: "Union[list[float], bool]" = None,
        covers: "Union[list[float, int], float, int]"= 6,
        lives_percentage: float = 0.25,
        filename: str='',
        points_for_get_deflection: "Union[list[str], bool]" = None,
        is_consoles: "Union[list[bool], bool]"=False,
        rhos: "Union[list[float, bool], bool]" = None,
        additionals_rebars: "Union[list[float, int], int, float]"=0,
        ):
        '''
        dead: a list of Dead loads
        supper_dead: a list of supper Dead loads
        lives: a list of live loads
        beam_name: The name of beam for calculating deflection
        distance_for_calculate_rho: A string or float length for calculating rho, string can be 'middle', 'start' and 'end'
        location: location for getting rebar area, 'top' and 'bot'
        torsion_area: area of torsion rebars, if it None, automatically 1/2 of torsion area added to flextural rebar area
        frame_area: The area of concrete section, when it is None, obtain automatically
        cover: cover of beam
        lives_percentage: live load percentage for considering to calculate short term cracking deflection
        filename: The etabs file name for creating deflection model
        point_for_get_deflection: The name of the point for calculate deflection on it, if it is None, for console it is 'start'
                and for contiues beam it is 'middle'
        is_console: If beam is console
        rho: As / bd
        additional_rebars: Add this to rebar area for calculating rho
        '''
            # prepare inputs for calculate deflections
        texts = ['' for i in range(len(beam_names))]
        if isinstance(beam_names, pd.DataFrame):
            def add_beam_prop_to_df(row):
                torsion_rebar = 'Torsion Rebar'
                if row[torsion_rebar]:
                    row[torsion_rebar] = None
                else:
                    row[torsion_rebar] = 0
                if row['Console']:
                    row['location'] = 'bot'
                    row['distance_for_calculate_rho'] = 'start'
                else:
                    row['location'] = 'top'
                    row['distance_for_calculate_rho'] = 'middle'
                cover = row['Cover']
                b = row['Width']
                h = row['Height']
                row['d'] = h - cover
                row['frame_area'] = b * row['d']
                return row
            
            df = beam_names.apply(add_beam_prop_to_df, axis=1)
            beam_names = df['Name']
            torsion_areas = df['Torsion Rebar']
            is_consoles = df['Console']
            locations = df['location']
            distances = df['distance_for_calculate_rho']
            covers = df['Cover']
            widths = df['Width']
            heights = df['Height']
            frame_areas = df['frame_area']
            additionals_rebars = df['Add Rebar']
        else:
            if isinstance(distances_for_calculate_rho, (float, int, str)):
                distances = len(beam_names) * [distances_for_calculate_rho]
            else:
                distances = distances_for_calculate_rho
            if isinstance(is_consoles, bool):
                is_consoles = len(beam_names) * [is_consoles]
        if points_for_get_deflection is None:
            points_for_get_deflection = len(beam_names) * [None]
        # Get rhos of beams
        if rhos is None:
            rhos, texts = self.get_rho_of_beams(
                beam_names,
                distances=distances,
                locations=locations,
                torsion_areas=torsion_areas,
                frame_areas=frame_areas,
                covers = covers,
                additionals_rebars=additionals_rebars,
                widths = widths,
                heights = heights,
            )
        units = self.etabs.get_current_unit()
        self.etabs.set_current_unit('N', 'cm')
        # Save As etabs model with filename
        if not filename:
            filename = 'deflection_beams_' + '_'.join(beam_names) + '.EDB'
        print(f'Save file as {filename} ...')
        file_path = self.etabs.get_filepath()
        deflection_path = file_path / 'deflections'
        if not deflection_path.exists():
            import os
            os.mkdir(str(deflection_path))
        self.SapModel.File.Save(str(deflection_path / filename))
        # Set frame stiffness modifiers
        print("Set frame stiffness modifiers ...")
        beams, columns = self.etabs.frame_obj.get_beams_columns()
        self.etabs.frame_obj.assign_frame_modifiers(
            frame_names=beams + columns,
            area=1,
            as2=1,
            as3=1,
            # torsion=1,
            i22=1,
            i33=1,
        )
        # Multiply j of beams and columns with 1.4
        print("Multiply j of beams and columns with 1.4")
        self.etabs.frame_obj.multiply_modifiers(
            mult=[1, 1, 1, 1.4, 1, 1, 1, 1],
            frame_names=beams + columns,
        )
        print("Set Slab stiffness modifiers ...")
        self.etabs.area.assign_slab_modifiers(m11=1, m22=1, m12=1, reset=True)
        print("Set floor cracking for beams and floors ...")
        self.etabs.database.set_floor_cracking(type_='Frame')
        self.etabs.database.set_floor_cracking(type_='Area')
        print("Create nonlinear load cases ...")
        lc1, lc2, lc3 = self.etabs.database.create_nonlinear_loadcases(
            dead=dead,
            supper_dead=supper_dead,
            lives=lives,
            lives_percentage=lives_percentage,
            )
        print("Create deflection load combinations ...")
        self.SapModel.RespCombo.Add('deflection1', 0)
        self.SapModel.RespCombo.SetCaseList('deflection1', 0, lc2, 1)
        self.SapModel.RespCombo.SetCaseList('deflection1', 0, lc1, -1)
        if supper_dead:
            self.etabs.analyze.set_load_cases_to_analyze((lc1, lc2, lc3))
        else:
            self.etabs.analyze.set_load_cases_to_analyze((lc1, lc2))
        new_points_for_get_deflection = []
        beams_points = []
        for i, beam_name in enumerate(beam_names):
            print(20 * '=' + '\n')
            print(f'Calculating Deflection for {beam_name=}\n')

            point_for_get_deflection = points_for_get_deflection[i]
            is_console = is_consoles[i]
            distance = distances[i]
            rho = rhos[i]
            landa = 2 / (1 + 50 * rho)
            texts[i] += f'lambda = 2 / (1 + 50 x rho) = 2 / (1 + 50 x {rho:.4f}) = {landa:.2f}'
            print(f'\n{rho=}\n{landa=}')
            p1_name, p2_name, _ = self.SapModel.FrameObj.GetPoints(beam_name)
            beams_points.append([p1_name, p2_name])
            if (
                point_for_get_deflection is None and \
                not is_console and \
                isinstance(distance, str)
                ):
                point_for_get_deflection = self.etabs.points.add_point_on_beam(
                    name=beam_name,
                    distance=distance,
                    unlock_model=False,
                    )
            if (
                point_for_get_deflection is None and \
                is_console
                ):
                point_for_get_deflection = p2_name
            new_points_for_get_deflection.append(point_for_get_deflection)
            print("Create deflection load combinations ...")
            self.SapModel.RespCombo.Add(f'deflection2_beam{beam_name}', 0)
            self.SapModel.RespCombo.SetCaseList(f'deflection2_beam{beam_name}', 0, lc2, 1)
            self.SapModel.RespCombo.SetCaseList(f'deflection2_beam{beam_name}', 0, lc1, landa - 1)
            if supper_dead:
                # scale factor set to 0.5 due to xi for 3 month equal to 1.0
                self.SapModel.RespCombo.SetCaseList(f'deflection2_beam{beam_name}', 0, lc3, -0.5)
        self.etabs.run_analysis()
        from . import python_functions
        pts = python_functions.flatten_list(beams_points) + new_points_for_get_deflection
        combos = ['deflection1'] + [f'deflection2_beam{beam_name}' for beam_name in beam_names]
        pts_displacements = self.etabs.results.get_points_min_max_displacements(points=pts, load_combinations=combos)
        deflections1 = []
        deflections2 = []
        for i, beam_name in enumerate(beam_names):
            p1_name, p2_name = beams_points[i]
            p1_def1 = pts_displacements.loc[(p1_name, 'deflection1'), ('Uz', 'min')]
            p2_def1 = pts_displacements.loc[(p2_name, 'deflection1'), ('Uz', 'min')]
            p1_def2 = pts_displacements.loc[(p1_name, f'deflection2_beam{beam_name}'), ('Uz', 'min')]
            p2_def2 = pts_displacements.loc[(p2_name, f'deflection2_beam{beam_name}'), ('Uz', 'min')]
            print(f'\n{p1_def1=}, {p1_def2=}, {p2_def1=}, {p2_def2=}')
            if is_consoles[i]:
                def1 = p2_def1 - p1_def1
                def2 = p2_def2 - p1_def2
            else:
                def_def1 =  pts_displacements.loc[(new_points_for_get_deflection[i], 'deflection1'), ('Uz', 'min')]
                def_def2 =  pts_displacements.loc[(new_points_for_get_deflection[i], f'deflection2_beam{beam_name}'), ('Uz', 'min')]
                print(f'\n{def_def1=}, {def_def2=}')
                def1 = def_def1 - (p1_def1 + p2_def1) / 2
                def2 = def_def2 - (p1_def2 + p2_def2) / 2
            print(f'\n{def1=}, {def2=}')
            deflections1.append(abs(def1))
            deflections2.append(abs(def2))
        self.etabs.set_current_unit(*units)
        return deflections1, deflections2, texts
    
    @change_unit('kgf', 'm')
    def get_concrete_columns_pmm_table(self,
                                       columns: Union[list, None]=['Story',	'Label', 'UniqueName', 'DesignSect', 'PMMRatio', 'PMMCombo', 'Station']
                                       ):
        self.etabs.start_design(type_ = 'Concrete')
        table_key = self.etabs.database.table_name_that_containe("Concrete Column Design Summary")
        if table_key is None:
            return None
        if columns is not None:
            df = self.etabs.database.read(table_key, to_dataframe=True, cols=columns)
        else:
            df = self.etabs.database.read(table_key, to_dataframe=True)
        cols = ['PMMRatio', 'Station']
        df[cols] = df[cols].astype(float).round(2)
        return df

    def get_concrete_columns_pmm_summary(self,
                                         columns: Union[list, None]=['Story',	'Label', 'UniqueName', 'DesignSect', 'PMMRatio', 'PMMCombo', 'Station'],
                                         group_columns: Union[list, None]=None,
                                         ):
        '''
        Return one row per column, keeping the governing (maximum) PMMRatio.

        The design summary table has a row per station and combination, so a
        single column shows up many times. A check, a report or a table view
        needs the worst row only.

        columns: which table columns to read. None reads all of them.
        group_columns: the columns that identify one column. Defaults to
            Story, Label, UniqueName, DesignSect — whichever exist.
        Returns None when the design summary table is missing.
        '''
        df = self.get_concrete_columns_pmm_table(columns=columns)
        if df is None or df.empty:
            return df
        if 'PMMRatio' not in df.columns:
            return df
        if group_columns is None:
            group_columns = [
                col for col in ('Story', 'Label', 'UniqueName', 'DesignSect')
                if col in df.columns
            ]
        if not group_columns:
            return df
        df = df.copy()
        df['PMMRatio'] = pd.to_numeric(df['PMMRatio'], errors='coerce')
        valid = df[df['PMMRatio'].notna()]
        if valid.empty:
            return df
        idx = valid.groupby(group_columns, dropna=False)['PMMRatio'].idxmax()
        return df.loc[idx].reset_index(drop=True)
        
def get_deflection_check_result(
    def1: float,
    def2: float,
    ln: float,
    short_term: float=360,
    long_term: float=480,
    ):
    allow_def1 = ln / short_term
    allow_def2 = ln / long_term
    ret = f'Ln = {ln:.0f} Cm\n'
    ret += 20 * '-'
    ret += f'\ncombo1 deflection = {def1:.3f} Cm '
    if def1 <= allow_def1:
        ret += f'< Ln / {short_term} = {allow_def1:.2f} Cm ==> OK'
    else:
        ret += f'> Ln / {short_term} = {allow_def1:.2f} Cm ==> Not OK'
    # combo 2
    ret += f'\ncombo2 deflection = {def2:.3f} Cm '
    if def2 <= allow_def2:
        ret += f'< Ln / {long_term} = {allow_def2:.2f} Cm ==> OK\n'
    else:
        ret += f'> Ln / {long_term} = {allow_def2:.2f} Cm ==> Not OK\n'
    ret += 20 * '-'
    return ret


        


if __name__ == '__main__':
    from pathlib import Path
    current_path = Path(__file__).parent
    import sys
    sys.path.insert(0, str(current_path))
    from etabs_obj import EtabsModel
    etabs = EtabsModel(backup=False)
    etabs.design.get_code()
    print('Wow')
