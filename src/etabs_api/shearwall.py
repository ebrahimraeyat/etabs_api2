from pathlib import Path
from typing import Iterable, Union
import time

import pandas

__all__ = ['ShearWall']


class ShearWall:
    def __init__(
                self,
                etabs=None,
                ):
        self.etabs = etabs
        self.SapModel = self.etabs.SapModel

    def set_modifiers(self,
                      modifiers: list = 6 * [.01],
                      names: Union[list, None]=None,
    ):
        print(f"Set Wall Modifiers: {modifiers}")
        self.etabs.unlock_model()
        if names is None:
            names = self.SapModel.AreaObj.GetLabelNameList()[1]
        for label in names:
            if self.SapModel.AreaObj.GetDesignOrientation(label)[0] == 1: # Wall
                curr_modifiers = list(self.SapModel.AreaObj.GetModifiers(label)[0])
                curr_modifiers[:6] = modifiers
                self.SapModel.AreaObj.SetModifiers(label, curr_modifiers)

    def create_25percent_file(self,
                              modifiers: list = 8 * [.01],
                              dynamic: bool = False,
                              d: Union[dict, None] = None,
                              directory: str='shearwall',
                              suffix: str='25percent',
                              open_main_file: bool=True,
                              ):
        main_file, filename = self.etabs.save_in_folder_and_add_name(directory, suffix)
        # Set Modifiers for Shearwall
        self.set_modifiers(modifiers)
        # Set Realeses for columns
        self.etabs.frame_obj.set_end_release_for_columns_with_pier_label()
        self.etabs.database.multiply_seismic_loads(0.25)
        if dynamic:
            self.etabs.scale_response_spectrum_with_respect_to_settings(
                d,
                analyze=False,
                consider_min_static_base_shear=False,
                reset_scale=True,
                )
        if open_main_file:
            self.etabs.open_model(main_file)
        return main_file, filename
    
    def start_design(self,
                     max_wait: int=120,
                     interval: int=2,
                     cols: Union[None, Iterable]=None,
                     ) -> Union[pandas.DataFrame, None]:
        self.etabs.select_obj.clear_selection()
        pywin_etabs = self.etabs.get_pywinauto_etabs()
        if pywin_etabs is None:
            print("Can not find the ETABS with pywinauto.")
            return
        self.etabs.run_analysis()
        pywin_etabs.set_focus()
        print("Start Design of Shear Walls ...")
        pywin_etabs.type_keys("+{F10}")
        # Wait for the design to complete
        table_key = None
        wait = 0
        last_size = 0
        while wait < max_wait:
            time.sleep(interval)  # Wait for the design to complete
            wait += interval
            texts = ["Shear Wall Pier Design Summary", "ACI", "318"]
            table_key = self.etabs.database.table_name_that_containe_texts(texts)
            if table_key is not None:
                df = self.etabs.database.read(table_key, to_dataframe=True)
                if df.shape[0] > 0 and df.shape[0] == last_size:
                    break
                last_size = df.shape[0]
        print(f"Design Shear Wall completed after {wait} seconds.")
        if cols:
            df = df[cols]
        return df
    
    def set_design_type(self, type_: str="Program Determined"):
        """
        Set the design type for shear walls.
        :param type_: Type of design check, e.g., "Program Determined" means "Check", "Design".
        """
        if type_ not in ("Program Determined", "Design"):
            raise ValueError("type_ must be 'Program Determined' or 'Design'.")
        self.etabs.unlock_model()
        table_key = ['Shear Wall Pier Design Overwrites', 'ACI', '318']
        table_key = self.etabs.database.table_name_that_containe_texts(table_key)
        if table_key is None:
            return None
        df = self.etabs.database.read(table_key, to_dataframe=True)
        if df is None:
            return
        df['DesignCheck'] = type_
        return self.etabs.database.write(table_key, df.astype(str))

    def assign_uniform_reinforcing(
            self,
            piers: Union[str, Iterable[str], None] = None,
            stories: Union[str, Iterable[str], None] = None,
            material: Union[str, None] = None,
            distributed_bar_size: Union[str, int] = '16d',
            spacing: Union[str, int, float] = 250,
            clear_cover: Union[str, int, float] = 25,
            end_bar_size: Union[str, int, None] = None,
            design_check: str = 'Check',
            table_key: Union[str, None] = None,
            ):
        """
        Assign uniform reinforcing data to shear wall pier overwrite rows.
        """
        if design_check not in ('Check', 'Design', 'Program Determined'):
            raise ValueError("design_check must be 'Check', 'Design', or 'Program Determined'.")
        self.etabs.unlock_model()
        if table_key is None:
            table_key = self.etabs.database.table_name_that_containe_texts(
                ('Shear Wall Pier Design Overwrites', 'ACI', '318')
            )
        if table_key is None:
            return None
        df = self.etabs.database.read(table_key, to_dataframe=True)
        if df is None:
            return None
        required_columns = {'Pier', 'Story', 'EndBar', 'EdgeBar', 'EdgeBarSpc', 'ClearCover', 'DesignCheck'}
        missing_columns = required_columns - set(df.columns)
        if missing_columns:
            raise ValueError(f"'{table_key}' is missing columns: {sorted(missing_columns)}")

        pier_names = self._as_tuple(piers)
        story_names = self._as_tuple(stories)
        mask = pandas.Series(True, index=df.index)
        if pier_names is not None:
            mask &= df['Pier'].isin(pier_names)
        if story_names is not None:
            mask &= df['Story'].isin(story_names)
        if not mask.any():
            return None

        distributed_bar_size = self._format_bar_size(distributed_bar_size)
        if end_bar_size is None:
            end_bar_size = distributed_bar_size
        else:
            end_bar_size = self._format_bar_size(end_bar_size)
        df.loc[mask, 'EndBar'] = end_bar_size
        df.loc[mask, 'EdgeBar'] = distributed_bar_size
        df.loc[mask, 'EdgeBarSpc'] = str(spacing)
        df.loc[mask, 'ClearCover'] = str(clear_cover)
        df.loc[mask, 'DesignCheck'] = design_check

        if material is not None:
            for column in ('Material', 'PierMat'):
                if column in df.columns:
                    df.loc[mask, column] = material
                    break
        return self.etabs.database.write(table_key, df.astype(str))

    @staticmethod
    def _as_tuple(value):
        if value is None:
            return None
        if isinstance(value, str):
            return (value,)
        return tuple(value)

    @staticmethod
    def _format_bar_size(bar_size: Union[str, int]) -> str:
        bar_size = str(bar_size)
        if bar_size.endswith('d'):
            return bar_size
        return f'{bar_size}d'

    def get_wall_ratios(self) -> pandas.DataFrame:
        self.start_design()
        texts = ["Shear Wall Pier Design Summary", "ACI", "318"]
        table_key = self.etabs.database.table_name_that_containe_texts(texts)
        if table_key is None:
            return None
        df = self.etabs.database.read(table_key, to_dataframe=True)
        if df is None or "DCRatio" not in df.columns:
            print(f"Table '{table_key}' does not contain 'D/C Ratio' column.")
            return None
        cols = ["Story", "Pier", "DCRatio"]
        df = df[cols]
        df = df.groupby(["Story", "Pier"]).max().reset_index()
        return df


            
        


        
            