from __future__ import annotations

import math
from typing import Optional

from .controls_base import BaseControlCollection, CancelledError

__all__ = ["MaterialControls"]


class MaterialControls(BaseControlCollection):
    """Material and detailing input controls (#4, #25, #26)."""

    def control_material_property_numbers(
        self,
        expected_ranges: Optional[dict[str, dict[str, tuple[float, float]]]] = None,
    ) -> dict:
        control_id = 4
        control_name = "Material property numbers control"
        details = []
        checked = 0
        expected_ranges = expected_ranges or {
            "concrete": {"fc": (15.0, 120.0), "unit_weight": (1800.0, 2800.0)},
            "steel": {"fy": (200.0, 600.0), "fu": (300.0, 800.0), "unit_weight": (7400.0, 8000.0)},
            "rebar": {"fy": (240.0, 600.0), "fu": (350.0, 900.0), "unit_weight": (7400.0, 8000.0)},
        }
        try:
            materials = getattr(self.etabs, "material", None)
            if materials is None or not hasattr(materials, "all_material"):
                return self._result(control_id, control_name, [], total_checked=0)
            for material_name in materials.all_material():
                self._check_cancelled()
                material_type = materials.material_type(material_name)
                checked += 1
                values = {}
                group = None
                try:
                    basic = self.SapModel.PropMaterial.GetWeightAndMass(material_name)
                    if len(basic) > 1:
                        values["unit_weight"] = self._to_float(basic[1])
                except Exception:
                    pass
                if material_type == 2:
                    group = "concrete"
                    try:
                        values["fc"] = self._to_float(self.SapModel.PropMaterial.GetOConcrete(material_name)[0])
                    except Exception:
                        pass
                elif material_type == 1:
                    group = "steel"
                    try:
                        fy, fu = self.SapModel.PropMaterial.GetOSteel(material_name)[:2]
                        values["fy"] = self._to_float(fy)
                        values["fu"] = self._to_float(fu)
                    except Exception:
                        pass
                elif material_type == 6:
                    group = "rebar"
                    try:
                        fy, fu = self.SapModel.PropMaterial.GetORebar(material_name)[:2]
                        values["fy"] = self._to_float(fy)
                        values["fu"] = self._to_float(fu)
                    except Exception:
                        pass
                if group is None:
                    continue
                limits = expected_ranges.get(group, {})
                failed_fields = {}
                for field, (minimum, maximum) in limits.items():
                    if field not in values:
                        continue
                    value = values[field]
                    if not (minimum <= value <= maximum):
                        failed_fields[field] = {"actual": value, "min": minimum, "max": maximum}
                if failed_fields:
                    details.append(
                        self._make_detail(
                            "Material properties are outside allowed range.",
                            element_id=str(material_name),
                            failed=True,
                            material_type=group,
                            values=values,
                            failed_fields=failed_fields,
                        )
                    )
            return self._result(control_id, control_name, details, total_checked=checked)
        except CancelledError:
            return self._cancelled_result(control_id, control_name)
        except Exception as exc:
            return self._error_result(control_id, control_name, exc)

    def control_rebar_percentage_at_splice_location(
        self,
        max_percentage: float = 6.0,
    ) -> dict:
        control_id = 25
        control_name = "Rebar percentage at splice location <= 6% or 8%"
        details = []
        checked = 0
        prop_frame = getattr(self.etabs, "prop_frame", None)
        try:
            for name in self._column_names():
                self._check_cancelled()
                if self._get_design_procedure(name) != 2:
                    continue
                if not prop_frame or not hasattr(prop_frame, "get_number_of_rebars_and_areas_of_column_section"):
                    continue
                checked += 1
                section = self._get_frame_section(name)
                dims = self._get_rectangular_section_dims(section)
                if not dims:
                    continue
                depth, width = dims
                gross_area = depth * width
                if gross_area <= 0:
                    continue
                n3, n2, area, corner_area = prop_frame.get_number_of_rebars_and_areas_of_column_section(section)
                total_area = 4 * corner_area + ((n3 - 2) + (n2 - 2)) * 2 * area
                ratio = 100.0 * total_area / gross_area
                if ratio - max_percentage > 1e-6:
                    details.append(
                        self._make_detail(
                            "Column longitudinal steel ratio at splice location exceeds code limit.",
                            element_id=name,
                            story=self._get_frame_story(name),
                            failed=True,
                            section=section,
                            ratio_percent=ratio,
                            limit_percent=max_percentage,
                        )
                    )
            return self._result(control_id, control_name, details, total_checked=checked)
        except CancelledError:
            return self._cancelled_result(control_id, control_name)
        except Exception as exc:
            return self._error_result(control_id, control_name, exc)

    def control_concrete_cover_beams_columns(
        self,
        beam_cover: float = 40.0,
        column_cover: float = 40.0,
        tolerance: float = 1e-3,
    ) -> dict:
        control_id = 26
        control_name = "Concrete cover control for beams and columns"
        details = []
        checked = 0
        try:
            beam_df = self._safe_read_table("Frame Section Property Definitions - Concrete Beam Reinforcing")
            if beam_df is not None and not beam_df.empty:
                cover_cols = [col for col in beam_df.columns if "cover" in col.lower()]
                for _, row in beam_df.iterrows():
                    self._check_cancelled()
                    checked += 1
                    actual_cover = max((self._to_float(row[col], beam_cover) for col in cover_cols), default=beam_cover)
                    if abs(actual_cover - beam_cover) > tolerance:
                        details.append(
                            self._make_detail(
                                "Beam concrete cover differs from configured value.",
                                element_id=str(row.get("Name", "")),
                                failed=True,
                                member_type="beam",
                                actual_cover=actual_cover,
                                expected_cover=beam_cover,
                            )
                        )
            column_df = self._safe_read_table("Frame Section Property Definitions - Concrete Column Reinforcing")
            if column_df is not None and not column_df.empty:
                cover_col = next((col for col in column_df.columns if col.lower() == "cover" or "cover" in col.lower()), None)
                for _, row in column_df.iterrows():
                    self._check_cancelled()
                    checked += 1
                    actual_cover = self._to_float(row[cover_col], column_cover) if cover_col else column_cover
                    if abs(actual_cover - column_cover) > tolerance:
                        details.append(
                            self._make_detail(
                                "Column concrete cover differs from configured value.",
                                element_id=str(row.get("Name", "")),
                                failed=True,
                                member_type="column",
                                actual_cover=actual_cover,
                                expected_cover=column_cover,
                            )
                        )
            return self._result(control_id, control_name, details, total_checked=checked)
        except CancelledError:
            return self._cancelled_result(control_id, control_name)
        except Exception as exc:
            return self._error_result(control_id, control_name, exc)
