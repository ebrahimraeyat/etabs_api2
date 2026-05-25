from __future__ import annotations

from typing import Optional

import pandas as pd

from .controls_base import BaseControlCollection, CancelledError

__all__ = ["LoadControls"]


class LoadControls(BaseControlCollection):
    """Load-related input controls (#5, #8, #10, #16, #21, #22)."""

    def _load_tables(self, prefixes: list[str]) -> list[pd.DataFrame]:
        frames = []
        for prefix in prefixes:
            df = self._safe_read_table(prefix)
            if df is not None and not df.empty:
                frames.append(df)
        return frames

    def control_automatic_load_combination(
        self,
        required_combinations: Optional[dict[str, dict[str, float]]] = None,
        tolerance: float = 1e-6,
    ) -> dict:
        control_id = 5
        control_name = "Automatic load combination control"
        details = []
        checked = 0
        try:
            df = self._safe_read_table("Load Combination Definitions")
            if df is None or df.empty:
                combos = getattr(self.etabs, "load_combinations", None)
                names = combos.get_load_combination_names() if combos and hasattr(combos, "get_load_combination_names") else []
                return self._result(control_id, control_name, [], total_checked=len(names), empty_status="FAIL" if not names else "PASS")
            required_combinations = required_combinations or {}
            checked = len(df["Name"].unique()) if "Name" in df.columns else len(df)
            if not required_combinations:
                return self._result(control_id, control_name, [], total_checked=checked, empty_status="FAIL")
            grouped = {str(name): group for name, group in df.groupby("Name")}
            for combo_name, expected_cases in required_combinations.items():
                self._check_cancelled()
                if combo_name not in grouped:
                    details.append(self._make_detail("Required load combination is missing.", element_id=combo_name, failed=True))
                    continue
                group = grouped[combo_name]
                actual = {str(row["LoadName"]): self._to_float(row["SF"]) for _, row in group.iterrows() if "LoadName" in row and "SF" in row}
                for load_name, expected_sf in expected_cases.items():
                    if load_name not in actual:
                        details.append(
                            self._make_detail(
                                "Required load case is missing from combination.",
                                element_id=combo_name,
                                failed=True,
                                load_name=load_name,
                            )
                        )
                    elif abs(actual[load_name] - expected_sf) > tolerance:
                        details.append(
                            self._make_detail(
                                "Load combination factor differs from expected value.",
                                element_id=combo_name,
                                failed=True,
                                load_name=load_name,
                                actual=actual[load_name],
                                expected=expected_sf,
                            )
                        )
            return self._result(control_id, control_name, details, total_checked=checked)
        except CancelledError:
            return self._cancelled_result(control_id, control_name)
        except Exception as exc:
            return self._error_result(control_id, control_name, exc)

    def control_all_floors_have_loads(self) -> dict:
        control_id = 8
        control_name = "All floors have loads"
        details = []
        try:
            floors = set(getattr(self.etabs.area, "get_names_of_areas_of_type", lambda *_: [])("floor"))
            load_frames = self._load_tables([
                "Area Loads Assignments - Uniform",
                "Area Loads Assignments - Surface Pressure",
            ])
            loaded = set()
            for df in load_frames:
                self._check_cancelled()
                name_col = next((col for col in df.columns if "unique" in col.lower()), None)
                if name_col:
                    loaded.update(df[name_col].astype(str).tolist())
            unchecked = sorted(floors - loaded)
            for floor in unchecked:
                details.append(self._make_detail("Floor area has no applied load.", element_id=floor, failed=True))
            return self._result(control_id, control_name, details, total_checked=len(floors))
        except CancelledError:
            return self._cancelled_result(control_id, control_name)
        except Exception as exc:
            return self._error_result(control_id, control_name, exc)

    def control_openings_have_no_loads(self) -> dict:
        control_id = 10
        control_name = "Openings have no loads"
        details = []
        opening_names = []
        try:
            for name in self._area_names():
                self._check_cancelled()
                try:
                    orientation = int(self.SapModel.AreaObj.GetDesignOrientation(name)[0])
                except Exception:
                    orientation = 0
                if orientation == 4:
                    opening_names.append(name)
            load_frames = self._load_tables([
                "Area Loads Assignments - Uniform",
                "Area Loads Assignments - Surface Pressure",
            ])
            for df in load_frames:
                name_col = next((col for col in df.columns if "unique" in col.lower()), None)
                if name_col is None:
                    continue
                for _, row in df.iterrows():
                    self._check_cancelled()
                    area_name = str(row[name_col])
                    if area_name in opening_names:
                        details.append(
                            self._make_detail(
                                "Opening has load assignment.",
                                element_id=area_name,
                                failed=True,
                                load_pattern=str(row.get("LoadPattern", "")),
                            )
                        )
            return self._result(control_id, control_name, details, total_checked=len(opening_names))
        except CancelledError:
            return self._cancelled_result(control_id, control_name)
        except Exception as exc:
            return self._error_result(control_id, control_name, exc)

    def control_columns_have_no_distributed_gravity_loads(self) -> dict:
        control_id = 16
        control_name = "Columns have no distributed gravity loads"
        details = []
        checked = 0
        try:
            columns = set(self._column_names())
            df = self._safe_read_table("Frame Loads Assignments - Distributed")
            if df is None or df.empty:
                return self._result(control_id, control_name, [], total_checked=len(columns))
            name_col = next((col for col in df.columns if "unique" in col.lower()), None)
            pattern_col = next((col for col in df.columns if "pattern" in col.lower()), None)
            if name_col is None or pattern_col is None:
                return self._result(control_id, control_name, [], total_checked=len(columns))
            checked = len(df)
            for _, row in df.iterrows():
                self._check_cancelled()
                frame_name = str(row[name_col])
                load_pattern = str(row[pattern_col])
                if frame_name in columns and self._is_gravity_load_pattern(load_pattern):
                    details.append(
                        self._make_detail(
                            "Gravity distributed load assigned to column.",
                            element_id=frame_name,
                            story=self._get_frame_story(frame_name),
                            failed=True,
                            load_pattern=load_pattern,
                        )
                    )
            return self._result(control_id, control_name, details, total_checked=checked)
        except CancelledError:
            return self._cancelled_result(control_id, control_name)
        except Exception as exc:
            return self._error_result(control_id, control_name, exc)

    def control_min_max_floor_loads(self, min_load: float = 0.0, max_load: float = 1e12) -> dict:
        control_id = 21
        control_name = "Min/Max floor loads control"
        details = []
        checked = 0
        try:
            floors = set(getattr(self.etabs.area, "get_names_of_areas_of_type", lambda *_: [])("floor"))
            for df in self._load_tables(["Area Loads Assignments - Uniform", "Area Loads Assignments - Surface Pressure"]):
                name_col = next((col for col in df.columns if "unique" in col.lower()), None)
                value_col = next((col for col in df.columns if col.lower() in {"value", "force", "load", "pressure"}), None)
                if name_col is None or value_col is None:
                    continue
                for _, row in df.iterrows():
                    self._check_cancelled()
                    name = str(row[name_col])
                    if name not in floors:
                        continue
                    checked += 1
                    magnitude = abs(self._to_float(row[value_col]))
                    if magnitude < min_load or magnitude > max_load:
                        details.append(
                            self._make_detail(
                                "Floor load is outside configured min/max bounds.",
                                element_id=name,
                                failed=True,
                                actual=magnitude,
                                min_load=min_load,
                                max_load=max_load,
                                load_pattern=str(row.get("LoadPattern", "")),
                            )
                        )
            return self._result(control_id, control_name, details, total_checked=checked)
        except CancelledError:
            return self._cancelled_result(control_id, control_name)
        except Exception as exc:
            return self._error_result(control_id, control_name, exc)

    def control_min_max_beam_dead_live_loads(self, min_load: float = 0.0, max_load: float = 1e12) -> dict:
        control_id = 22
        control_name = "Min/Max beam dead/live loads control"
        details = []
        checked = 0
        try:
            beams = set(self._beam_names())
            for df in self._load_tables(["Frame Loads Assignments - Distributed", "Frame Loads Assignments - Point"]):
                name_col = next((col for col in df.columns if "unique" in col.lower()), None)
                pattern_col = next((col for col in df.columns if "pattern" in col.lower()), None)
                value_col = next((col for col in df.columns if col.lower() in {"force", "forcea", "value"}), None)
                if name_col is None or pattern_col is None or value_col is None:
                    continue
                for _, row in df.iterrows():
                    self._check_cancelled()
                    beam = str(row[name_col])
                    pattern = str(row[pattern_col])
                    if beam not in beams or self._load_pattern_type(pattern) not in {1, 2, 3, 4, 11}:
                        continue
                    checked += 1
                    magnitude = abs(self._to_float(row[value_col]))
                    if magnitude < min_load or magnitude > max_load:
                        details.append(
                            self._make_detail(
                                "Beam dead/live load is outside configured min/max bounds.",
                                element_id=beam,
                                story=self._get_frame_story(beam),
                                failed=True,
                                load_pattern=pattern,
                                actual=magnitude,
                                min_load=min_load,
                                max_load=max_load,
                            )
                        )
            return self._result(control_id, control_name, details, total_checked=checked)
        except CancelledError:
            return self._cancelled_result(control_id, control_name)
        except Exception as exc:
            return self._error_result(control_id, control_name, exc)
