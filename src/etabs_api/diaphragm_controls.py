from __future__ import annotations

from typing import Optional

from .controls_base import BaseControlCollection, CancelledError

__all__ = ["DiaphragmControls"]


class DiaphragmControls(BaseControlCollection):
    """Diaphragm and wall-related controls (#9, #15)."""

    def control_rigid_diaphragm_applied_to_floors(self) -> dict:
        control_id = 9
        control_name = "Rigid diaphragm applied to floors"
        details = []
        floors = []
        try:
            floors = list(getattr(self.etabs.area, "get_names_of_areas_of_type", lambda *_: [])("floor"))
            for floor in floors:
                self._check_cancelled()
                try:
                    diaphragm = str(self.SapModel.AreaObj.GetDiaphragm(floor)[0] or "")
                except Exception:
                    diaphragm = ""
                if diaphragm in {"", "None"}:
                    details.append(
                        self._make_detail(
                            "Floor area has no rigid diaphragm assignment.",
                            element_id=floor,
                            failed=True,
                        )
                    )
                    continue
                try:
                    is_semi_rigid = bool(self.SapModel.Diaphragm.GetDiaphragm(diaphragm)[0])
                except Exception:
                    is_semi_rigid = False
                if is_semi_rigid:
                    details.append(
                        self._make_detail(
                            "Semi-rigid diaphragm found where rigid diaphragm is expected.",
                            element_id=floor,
                            failed=True,
                            diaphragm=diaphragm,
                        )
                    )
            return self._result(control_id, control_name, details, total_checked=len(floors))
        except CancelledError:
            return self._cancelled_result(control_id, control_name)
        except Exception as exc:
            return self._error_result(control_id, control_name, exc)

    def control_mass_stiffness_modifiers_shear_walls(
        self,
        expected: Optional[dict[str, float]] = None,
        tolerance: float = 1e-3,
    ) -> dict:
        control_id = 15
        control_name = "Mass and stiffness modifiers for shear walls"
        details = []
        expected = expected or {"m11": 1.0, "m22": 1.0, "mass": 1.0}
        checked = 0
        try:
            walls = list(getattr(self.etabs.area, "get_names_of_areas_of_type", lambda *_: [])("wall"))
            for wall in walls:
                self._check_cancelled()
                checked += 1
                try:
                    pier = str(self.SapModel.AreaObj.GetPier(wall)[0] or "")
                except Exception:
                    pier = ""
                if pier in {"", "None"}:
                    details.append(
                        self._make_detail(
                            "Shear wall does not have Pier assignment.",
                            element_id=wall,
                            failed=True,
                        )
                    )
                    continue
                modifiers = self._get_area_modifiers(wall)
                if len(modifiers) < 9:
                    continue
                comparisons = {
                    "m11": modifiers[3],
                    "m22": modifiers[4],
                    "mass": modifiers[8],
                }
                mismatched = {key: value for key, value in comparisons.items() if abs(value - expected[key]) > tolerance}
                if mismatched:
                    details.append(
                        self._make_detail(
                            "Shear wall modifiers do not match expected values.",
                            element_id=wall,
                            failed=True,
                            pier=pier,
                            actual=comparisons,
                            expected=expected,
                        )
                    )
            return self._result(control_id, control_name, details, total_checked=checked)
        except CancelledError:
            return self._cancelled_result(control_id, control_name)
        except Exception as exc:
            return self._error_result(control_id, control_name, exc)
