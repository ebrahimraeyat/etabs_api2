from __future__ import annotations

from typing import Optional
import math

import pandas as pd

from .controls_base import BaseControlCollection, CancelledError
from .prop_frame import CompareTwoColumnsEnum

__all__ = ["FrameControls"]


class FrameControls(BaseControlCollection):
    """Frame-related input controls (#1, #2, #3, #6, #7, #11, #12, #13, #14, #17, #18, #19, #23, #24, #27, #28)."""

    def _stacked_columns_df(self) -> pd.DataFrame:
        frame_obj = getattr(self.etabs, "frame_obj", None)
        if frame_obj and hasattr(frame_obj, "stacked_columns_dataframe_by_points"):
            try:
                return frame_obj.stacked_columns_dataframe_by_points()
            except Exception:
                return pd.DataFrame()
        return pd.DataFrame()

    def _iter_stacked_column_pairs(self):
        df = self._stacked_columns_df()
        if df.empty:
            return
        for column_label in df.columns:
            for idx in range(len(df.index) - 1):
                story_above = str(df.index[idx])
                story_below = str(df.index[idx + 1])
                above = df.iloc[idx, df.columns.get_loc(column_label)]
                below = df.iloc[idx + 1, df.columns.get_loc(column_label)]
                if pd.notna(above) and pd.notna(below) and above and below:
                    yield story_above, story_below, str(above), str(below), str(column_label)

    def _beam_secondary_relations(self, tolerance: float = 1e-3) -> list[dict[str, object]]:
        beams = self._beam_names()
        relations: list[dict[str, object]] = []
        if len(beams) < 2:
            return relations
        joint_map = self._connected_joint_map(beams)
        for secondary in beams:
            self._check_cancelled()
            sx1, sy1, sx2, sy2 = self._get_frame_xy(secondary)
            sec_story = self._get_frame_story(secondary)
            endpoints = [(0, sx1, sy1), (1, sx2, sy2)]
            for main in beams:
                if main == secondary or self._get_frame_story(main) != sec_story:
                    continue
                mx1, my1, mx2, my2 = self._get_frame_xy(main)
                if math.isclose(mx1, mx2) and math.isclose(my1, my2):
                    continue
                for end_index, px, py in endpoints:
                    if not self._point_on_segment(px, py, mx1, my1, mx2, my2, tolerance=tolerance):
                        continue
                    if math.hypot(px - mx1, py - my1) <= tolerance or math.hypot(px - mx2, py - my2) <= tolerance:
                        continue
                    p1, p2 = self._get_frame_points(secondary)
                    support_joint = p1 if end_index == 0 else p2
                    connected = joint_map.get(support_joint, [])
                    if main in connected:
                        relations.append(
                            {
                                "secondary": secondary,
                                "main": main,
                                "story": sec_story,
                                "support_end": end_index,
                            }
                        )
                        break
                else:
                    continue
                break
        unique: dict[tuple[str, str, int], dict[str, object]] = {}
        for item in relations:
            unique[(str(item["secondary"]), str(item["main"]), int(item["support_end"]))] = item
        return list(unique.values())

    def control_column_section_size_above_below(self, story_range: tuple | None = None) -> dict:
        control_id = 1
        control_name = "Column section size not larger than below"
        details = []
        checked = 0
        try:
            section_areas = self._section_area_lookup()
            prop_frame = getattr(self.etabs, "prop_frame", None)
            story_filter = None
            if story_range:
                story_filter = {str(story_range[0]), str(story_range[1])}
            for story_above, story_below, above, below, stack_label in self._iter_stacked_column_pairs() or []:
                self._check_cancelled()
                if story_filter and not ({story_above, story_below} <= story_filter):
                    continue
                checked += 1
                issue = None
                if prop_frame and hasattr(prop_frame, "compare_two_columns"):
                    try:
                        comparison = prop_frame.compare_two_columns(below, above, section_areas)
                        if comparison != CompareTwoColumnsEnum.OK:
                            issue = comparison.name
                    except Exception:
                        issue = None
                if issue is None:
                    below_sec = self._get_frame_section(below)
                    above_sec = self._get_frame_section(above)
                    area_below = section_areas.get(below_sec, 0.0)
                    area_above = section_areas.get(above_sec, 0.0)
                    if area_above > area_below:
                        issue = "section_area"
                if issue:
                    details.append(
                        self._make_detail(
                            f"Upper column is larger than supporting column ({issue}).",
                            element_id=above,
                            story=story_above,
                            failed=True,
                            below_column=below,
                            below_story=story_below,
                            stack_label=stack_label,
                            issue=issue,
                            above_section=self._get_frame_section(above),
                            below_section=self._get_frame_section(below),
                        )
                    )
            return self._result(control_id, control_name, details, total_checked=checked)
        except CancelledError:
            return self._cancelled_result(control_id, control_name)
        except Exception as exc:
            return self._error_result(control_id, control_name, exc)

    def control_beam_depth_main_vs_secondary(self, tolerance_mm: float = 0.0) -> dict:
        control_id = 2
        control_name = "Secondary beam depth not larger than main beam"
        details = []
        relations = []
        try:
            relations = self._beam_secondary_relations()
            for relation in relations:
                self._check_cancelled()
                sec_dims = self._get_frame_dims(str(relation["secondary"]))
                main_dims = self._get_frame_dims(str(relation["main"]))
                if not sec_dims or not main_dims:
                    continue
                sec_depth = max(sec_dims)
                main_depth = max(main_dims)
                if sec_depth - main_depth > tolerance_mm:
                    details.append(
                        self._make_detail(
                            "Secondary beam depth exceeds supporting main beam depth.",
                            element_id=str(relation["secondary"]),
                            story=str(relation["story"]),
                            failed=True,
                            secondary_depth=sec_depth,
                            main_beam=str(relation["main"]),
                            main_depth=main_depth,
                        )
                    )
            return self._result(control_id, control_name, details, total_checked=len(relations))
        except CancelledError:
            return self._cancelled_result(control_id, control_name)
        except Exception as exc:
            return self._error_result(control_id, control_name, exc)

    def control_aligned_beams_not_overlapping(self, tolerance: float = 1e-3) -> dict:
        control_id = 3
        control_name = "Aligned beams not drawn overlapping"
        details = []
        checked = 0
        try:
            beams = self._beam_names()
            for i, beam_a in enumerate(beams):
                self._check_cancelled()
                story_a = self._get_frame_story(beam_a)
                seg_a = self._get_frame_xy(beam_a)
                for beam_b in beams[i + 1:]:
                    if story_a != self._get_frame_story(beam_b):
                        continue
                    seg_b = self._get_frame_xy(beam_b)
                    checked += 1
                    if not self._segments_parallel_and_collinear(seg_a, seg_b, tolerance=tolerance):
                        continue
                    overlap = self._segment_overlap_length(seg_a, seg_b)
                    if overlap > tolerance:
                        details.append(
                            self._make_detail(
                                "Overlapping aligned beams detected.",
                                element_id=beam_a,
                                story=story_a,
                                failed=True,
                                overlapping_beam=beam_b,
                                overlap_length=overlap,
                            )
                        )
            return self._result(control_id, control_name, details, total_checked=checked)
        except CancelledError:
            return self._cancelled_result(control_id, control_name)
        except Exception as exc:
            return self._error_result(control_id, control_name, exc)

    def control_end_rigid_zone_factor(self, expected_factor: float = 0.5, tolerance: float = 1e-3) -> dict:
        control_id = 6
        control_name = "End rigid zone factor control"
        details = []
        checked = 0
        try:
            df = self._safe_read_table(["Frame Assignments - End Offsets", "End Offsets"])
            if df is not None and not df.empty:
                factor_col = next((col for col in df.columns if "rigid" in col.lower()), None)
                name_col = next((col for col in df.columns if "unique" in col.lower() or col.lower() == "label"), None)
                story_col = next((col for col in df.columns if col.lower() == "story"), None)
                if factor_col and name_col:
                    checked = len(df)
                    for _, row in df.iterrows():
                        self._check_cancelled()
                        factor = self._to_float(row[factor_col], expected_factor)
                        if abs(factor - expected_factor) > tolerance:
                            details.append(
                                self._make_detail(
                                    "Rigid zone factor differs from expected value.",
                                    element_id=str(row[name_col]),
                                    story=str(row[story_col]) if story_col else "",
                                    failed=True,
                                    actual=factor,
                                    expected=expected_factor,
                                )
                            )
                    return self._result(control_id, control_name, details, total_checked=checked)
            for name in self._all_frame_names():
                self._check_cancelled()
                checked += 1
                try:
                    data = self.SapModel.FrameObj.GetEndLengthOffset(name)
                except Exception:
                    continue
                numeric_values = [self._to_float(value, math.nan) for value in data[:-1] if isinstance(value, (int, float))]
                factor = next((value for value in reversed(numeric_values) if not math.isnan(value) and 0.0 <= value <= 1.0), None)
                if factor is None:
                    continue
                if abs(factor - expected_factor) > tolerance:
                    details.append(
                        self._make_detail(
                            "Rigid zone factor differs from expected value.",
                            element_id=name,
                            story=self._get_frame_story(name),
                            failed=True,
                            actual=factor,
                            expected=expected_factor,
                        )
                    )
            return self._result(control_id, control_name, details, total_checked=checked)
        except CancelledError:
            return self._cancelled_result(control_id, control_name)
        except Exception as exc:
            return self._error_result(control_id, control_name, exc)

    def control_automatic_end_length_offset(self) -> dict:
        control_id = 7
        control_name = "Automatic End Length Offset control"
        details = []
        checked = 0
        try:
            df = self._safe_read_table(["Frame Assignments - End Offsets", "End Offsets"])
            if df is not None and not df.empty:
                auto_cols = [col for col in df.columns if "auto" in col.lower()]
                name_col = next((col for col in df.columns if "unique" in col.lower() or col.lower() == "label"), None)
                story_col = next((col for col in df.columns if col.lower() == "story"), None)
                if auto_cols and name_col:
                    checked = len(df)
                    for _, row in df.iterrows():
                        self._check_cancelled()
                        if not all(self._to_bool(row[col], default=False) for col in auto_cols):
                            details.append(
                                self._make_detail(
                                    "Manual end offset assignment detected.",
                                    element_id=str(row[name_col]),
                                    story=str(row[story_col]) if story_col else "",
                                    failed=True,
                                )
                            )
                    return self._result(control_id, control_name, details, total_checked=checked)
            for name in self._all_frame_names():
                self._check_cancelled()
                checked += 1
                try:
                    data = self.SapModel.FrameObj.GetEndLengthOffset(name)
                except Exception:
                    continue
                bool_values = [value for value in data[:-1] if isinstance(value, bool)]
                if bool_values and not all(bool_values):
                    details.append(
                        self._make_detail(
                            "Manual end offset assignment detected.",
                            element_id=name,
                            story=self._get_frame_story(name),
                            failed=True,
                        )
                    )
            return self._result(control_id, control_name, details, total_checked=checked)
        except CancelledError:
            return self._cancelled_result(control_id, control_name)
        except Exception as exc:
            return self._error_result(control_id, control_name, exc)

    def control_columns_have_no_hinges(self) -> dict:
        control_id = 11
        control_name = "Columns have no hinges"
        details = []
        columns = []
        try:
            columns = self._column_names()
            for name in columns:
                self._check_cancelled()
                start, end = self._get_frame_releases(name)
                if any(start[3:]) or any(end[3:]):
                    details.append(
                        self._make_detail(
                            "Column has end releases/hinges assigned.",
                            element_id=name,
                            story=self._get_frame_story(name),
                            failed=True,
                        )
                    )
            return self._result(control_id, control_name, details, total_checked=len(columns))
        except CancelledError:
            return self._cancelled_result(control_id, control_name)
        except Exception as exc:
            return self._error_result(control_id, control_name, exc)

    def control_braces_pinned_both_ends(self) -> dict:
        control_id = 12
        control_name = "Braces and bracings are pinned at both ends"
        details = []
        braces = []
        try:
            braces = self._brace_names()
            for name in braces:
                self._check_cancelled()
                start_state = self._endpoint_release_state(name, 0)
                end_state = self._endpoint_release_state(name, 1)
                is_pinned = all((start_state["m2"], start_state["m3"], end_state["m2"], end_state["m3"]))
                if not is_pinned:
                    details.append(
                        self._make_detail(
                            "Brace is not pinned at both ends.",
                            element_id=name,
                            story=self._get_frame_story(name),
                            failed=True,
                        )
                    )
            return self._result(control_id, control_name, details, total_checked=len(braces))
        except CancelledError:
            return self._cancelled_result(control_id, control_name)
        except Exception as exc:
            return self._error_result(control_id, control_name, exc)

    def control_mass_stiffness_modifiers_beams(
        self,
        expected: Optional[dict[str, float]] = None,
        tolerance: float = 1e-3,
    ) -> dict:
        control_id = 13
        control_name = "Mass and stiffness modifiers for beams"
        details = []
        expected = expected or {"i22": 0.35, "i33": 0.35, "mass": 1.0}
        beams = []
        try:
            beams = [name for name in self._beam_names() if self._get_design_procedure(name) == 2]
            for name in beams:
                self._check_cancelled()
                modifiers = self._get_frame_modifiers(name)
                if len(modifiers) < 7:
                    continue
                comparisons = {
                    "i22": modifiers[4],
                    "i33": modifiers[5],
                    "mass": modifiers[6],
                }
                mismatched = {key: value for key, value in comparisons.items() if abs(value - expected[key]) > tolerance}
                is_failed = bool(mismatched)
                details.append(
                    self._make_detail(
                        "Beam modifiers do not match expected cracking factors." if is_failed else "OK",
                        element_id=name,
                        story=self._get_frame_story(name),
                        failed=is_failed,
                        actual=comparisons,
                        expected=expected,
                    )
                )
            return self._result(control_id, control_name, details, total_checked=len(beams))
        except CancelledError:
            return self._cancelled_result(control_id, control_name)
        except Exception as exc:
            return self._error_result(control_id, control_name, exc)

    def control_mass_stiffness_modifiers_columns(
        self,
        expected: Optional[dict[str, float]] = None,
        tolerance: float = 1e-3,
    ) -> dict:
        control_id = 14
        control_name = "Mass and stiffness modifiers for columns"
        details = []
        expected = expected or {"i22": 0.7, "i33": 0.7, "mass": 1.0}
        columns = []
        try:
            columns = [name for name in self._column_names() if self._get_design_procedure(name) == 2]
            for name in columns:
                self._check_cancelled()
                modifiers = self._get_frame_modifiers(name)
                if len(modifiers) < 7:
                    continue
                comparisons = {
                    "i22": modifiers[4],
                    "i33": modifiers[5],
                    "mass": modifiers[6],
                }
                mismatched = {key: value for key, value in comparisons.items() if abs(value - expected[key]) > tolerance}
                is_failed = bool(mismatched)
                details.append(
                    self._make_detail(
                        "Column modifiers do not match expected cracking factors." if is_failed else "OK",
                        element_id=name,
                        story=self._get_frame_story(name),
                        failed=is_failed,
                        actual=comparisons,
                        expected=expected,
                    )
                )
            return self._result(control_id, control_name, details, total_checked=len(columns))
        except CancelledError:
            return self._cancelled_result(control_id, control_name)
        except Exception as exc:
            return self._error_result(control_id, control_name, exc)

    def control_base_column_supports_effective(self) -> dict:
        control_id = 17
        control_name = "Base column supports are effective"
        details = []
        checked = 0
        try:
            base_story = self._sorted_stories_low_to_high(include_base=True)[0] if self._sorted_stories_low_to_high(include_base=True) else ""
            for name in self._column_names():
                self._check_cancelled()
                if base_story and self._get_frame_story(name) != base_story:
                    continue
                p1, p2 = self._get_frame_points(name)
                z1 = self._get_point_coord(p1)[2]
                z2 = self._get_point_coord(p2)[2]
                base_point = p1 if z1 <= z2 else p2
                checked += 1
                try:
                    restraint = tuple(self.SapModel.PointObj.GetRestraint(base_point)[0])
                except Exception:
                    restraint = tuple()
                if not restraint or not any(restraint[:3]):
                    details.append(
                        self._make_detail(
                            "Base column support is not effective.",
                            element_id=name,
                            story=self._get_frame_story(name),
                            failed=True,
                            base_point=base_point,
                        )
                    )
            return self._result(control_id, control_name, details, total_checked=checked)
        except CancelledError:
            return self._cancelled_result(control_id, control_name)
        except Exception as exc:
            return self._error_result(control_id, control_name, exc)

    def control_beams_do_not_pass_through_each_other(self, tolerance: float = 1e-6) -> dict:
        control_id = 18
        control_name = "Beams do not pass through each other"
        details = []
        checked = 0
        try:
            beams = self._beam_names()
            beam_points = {name: set(self._get_frame_points(name)) for name in beams}
            for i, beam_a in enumerate(beams):
                self._check_cancelled()
                story_a = self._get_frame_story(beam_a)
                seg_a = self._get_frame_xy(beam_a)
                for beam_b in beams[i + 1:]:
                    if story_a != self._get_frame_story(beam_b):
                        continue
                    checked += 1
                    seg_b = self._get_frame_xy(beam_b)
                    intersection = self._segment_intersection(seg_a, seg_b, tolerance=tolerance)
                    if intersection is None:
                        continue
                    if beam_points[beam_a].intersection(beam_points[beam_b]):
                        continue
                    px, py = intersection
                    endpoints_a = [(seg_a[0], seg_a[1]), (seg_a[2], seg_a[3])]
                    endpoints_b = [(seg_b[0], seg_b[1]), (seg_b[2], seg_b[3])]
                    if any(math.hypot(px - x, py - y) <= tolerance for x, y in endpoints_a + endpoints_b):
                        continue
                    details.append(
                        self._make_detail(
                            "Beam intersection found without a shared joint split.",
                            element_id=beam_a,
                            story=story_a,
                            failed=True,
                            intersecting_beam=beam_b,
                            intersection_point=(px, py),
                        )
                    )
            return self._result(control_id, control_name, details, total_checked=checked)
        except CancelledError:
            return self._cancelled_result(control_id, control_name)
        except Exception as exc:
            return self._error_result(control_id, control_name, exc)

    def control_secondary_beam_hinged_at_support(self) -> dict:
        control_id = 19
        control_name = "Secondary beam ends are hinged at support"
        details = []
        relations = []
        try:
            relations = self._beam_secondary_relations()
            for relation in relations:
                self._check_cancelled()
                state = self._endpoint_release_state(str(relation["secondary"]), int(relation["support_end"]))
                if not (state["m2"] and state["m3"]):
                    details.append(
                        self._make_detail(
                            "Secondary beam support end is not hinged.",
                            element_id=str(relation["secondary"]),
                            story=str(relation["story"]),
                            failed=True,
                            main_beam=str(relation["main"]),
                            support_end="I" if int(relation["support_end"]) == 0 else "J",
                        )
                    )
            return self._result(control_id, control_name, details, total_checked=len(relations))
        except CancelledError:
            return self._cancelled_result(control_id, control_name)
        except Exception as exc:
            return self._error_result(control_id, control_name, exc)

    def control_upper_column_rebar_count_not_greater_than_lower(self) -> dict:
        control_id = 23
        control_name = "Upper column longitudinal rebar count <= lower"
        details = []
        checked = 0
        prop_frame = getattr(self.etabs, "prop_frame", None)
        try:
            for story_above, story_below, above, below, stack_label in self._iter_stacked_column_pairs() or []:
                self._check_cancelled()
                if self._get_design_procedure(above) != 2 or self._get_design_procedure(below) != 2:
                    continue
                checked += 1
                if not prop_frame or not hasattr(prop_frame, "get_number_of_rebars_and_areas_of_column_section"):
                    continue
                below_sec = self._get_frame_section(below)
                above_sec = self._get_frame_section(above)
                n3_below, n2_below, *_ = prop_frame.get_number_of_rebars_and_areas_of_column_section(below_sec)
                n3_above, n2_above, *_ = prop_frame.get_number_of_rebars_and_areas_of_column_section(above_sec)
                if hasattr(prop_frame, "check_if_rotation_of_two_columns_is_ok_and_need_to_convert_dimention"):
                    _, need_swap = prop_frame.check_if_rotation_of_two_columns_is_ok_and_need_to_convert_dimention(below, above)
                    if need_swap:
                        n3_above, n2_above = n2_above, n3_above
                if n3_above > n3_below or n2_above > n2_below:
                    details.append(
                        self._make_detail(
                            "Upper column bar count exceeds lower column bar count.",
                            element_id=above,
                            story=story_above,
                            failed=True,
                            below_column=below,
                            below_story=story_below,
                            stack_label=stack_label,
                            above_counts=(n3_above, n2_above),
                            below_counts=(n3_below, n2_below),
                        )
                    )
            return self._result(control_id, control_name, details, total_checked=checked)
        except CancelledError:
            return self._cancelled_result(control_id, control_name)
        except Exception as exc:
            return self._error_result(control_id, control_name, exc)

    def control_upper_column_rebar_area_not_greater_than_lower(self) -> dict:
        control_id = 24
        control_name = "Upper column longitudinal rebar area <= lower"
        details = []
        checked = 0
        prop_frame = getattr(self.etabs, "prop_frame", None)
        try:
            for story_above, story_below, above, below, stack_label in self._iter_stacked_column_pairs() or []:
                self._check_cancelled()
                if self._get_design_procedure(above) != 2 or self._get_design_procedure(below) != 2:
                    continue
                checked += 1
                if not prop_frame or not hasattr(prop_frame, "get_number_of_rebars_and_areas_of_column_section"):
                    continue
                below_sec = self._get_frame_section(below)
                above_sec = self._get_frame_section(above)
                n3_below, n2_below, area_below, corner_below = prop_frame.get_number_of_rebars_and_areas_of_column_section(below_sec)
                n3_above, n2_above, area_above, corner_above = prop_frame.get_number_of_rebars_and_areas_of_column_section(above_sec)
                total_below = 4 * corner_below + ((n3_below - 2) + (n2_below - 2)) * 2 * area_below
                total_above = 4 * corner_above + ((n3_above - 2) + (n2_above - 2)) * 2 * area_above
                if total_above > total_below:
                    details.append(
                        self._make_detail(
                            "Upper column total longitudinal rebar area exceeds lower column.",
                            element_id=above,
                            story=story_above,
                            failed=True,
                            below_column=below,
                            below_story=story_below,
                            stack_label=stack_label,
                            above_total_area=total_above,
                            below_total_area=total_below,
                        )
                    )
            return self._result(control_id, control_name, details, total_checked=checked)
        except CancelledError:
            return self._cancelled_result(control_id, control_name)
        except Exception as exc:
            return self._error_result(control_id, control_name, exc)

    def control_all_beam_connections_moment_resisting(self) -> dict:
        control_id = 27
        control_name = "All beam connections are moment-resisting (concrete)"
        details = []
        checked = 0
        try:
            beams = [name for name in self._beam_names() if self._get_design_procedure(name) == 2]
            joint_map = self._connected_joint_map(self._all_frame_names())
            for beam in beams:
                self._check_cancelled()
                p1, p2 = self._get_frame_points(beam)
                for end_index, point in enumerate((p1, p2)):
                    connected_columns = [name for name in joint_map.get(point, []) if name != beam and name in self._column_names()]
                    if not connected_columns:
                        continue
                    checked += 1
                    release_state = self._endpoint_release_state(beam, end_index)
                    if release_state["m2"] or release_state["m3"]:
                        details.append(
                            self._make_detail(
                                "Concrete beam-column connection is not moment-resisting.",
                                element_id=beam,
                                story=self._get_frame_story(beam),
                                failed=True,
                                connected_columns=connected_columns,
                                end="I" if end_index == 0 else "J",
                            )
                        )
            return self._result(control_id, control_name, details, total_checked=checked)
        except CancelledError:
            return self._cancelled_result(control_id, control_name)
        except Exception as exc:
            return self._error_result(control_id, control_name, exc)

    def control_no_misuse_of_frame_sections(self) -> dict:
        control_id = 28
        control_name = "No misuse of beam/column/brace sections"
        details = []
        checked = 0
        try:
            frame_obj = getattr(self.etabs, "frame_obj", None)
            beam_sections = set(frame_obj.concrete_section_names("Beam")) if frame_obj and hasattr(frame_obj, "concrete_section_names") else set()
            column_sections = set(frame_obj.concrete_section_names("Column")) if frame_obj and hasattr(frame_obj, "concrete_section_names") else set()
            for name in self._all_frame_names():
                self._check_cancelled()
                checked += 1
                section = self._get_frame_section(name)
                role = "brace"
                if name in self._beam_names():
                    role = "beam"
                elif name in self._column_names():
                    role = "column"
                if role == "beam" and section in column_sections:
                    details.append(self._make_detail("Column section assigned to a beam.", element_id=name, story=self._get_frame_story(name), failed=True, section=section))
                elif role == "column" and section in beam_sections:
                    details.append(self._make_detail("Beam section assigned to a column.", element_id=name, story=self._get_frame_story(name), failed=True, section=section))
                elif role == "brace" and section in beam_sections.union(column_sections):
                    details.append(self._make_detail("Brace uses a beam/column concrete section type.", element_id=name, story=self._get_frame_story(name), failed=True, section=section))
            return self._result(control_id, control_name, details, total_checked=checked)
        except CancelledError:
            return self._cancelled_result(control_id, control_name)
        except Exception as exc:
            return self._error_result(control_id, control_name, exc)
