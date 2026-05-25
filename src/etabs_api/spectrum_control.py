from __future__ import annotations

from typing import Iterable, Optional

from .controls_base import BaseControlCollection, CancelledError

__all__ = ["SpectrumControl"]


class SpectrumControl(BaseControlCollection):
    """Response-spectrum input control (#20)."""

    def control_response_spectrum(
        self,
        target_curve: Optional[dict[str, Iterable[float]]] = None,
        tolerance: float = 1e-4,
    ) -> dict:
        control_id = 20
        control_name = "Response spectrum control"
        details = []
        checked = 0
        try:
            func = getattr(self.etabs, "func", None)
            names = func.response_spectrum_names() if func and hasattr(func, "response_spectrum_names") else []
            checked = len(names)
            if not names:
                return self._result(control_id, control_name, [], total_checked=0, empty_status="FAIL")
            df = self._find_table_by_texts(["Functions", "Response", "Spectrum"]) or self._safe_read_table([
                "Functions - Response Spectrum - User",
                "Functions - Response Spectrum",
            ])
            if df is None or df.empty:
                return self._result(control_id, control_name, [], total_checked=checked, empty_status="WARNING")
            name_col = next((col for col in df.columns if col.lower() == "name" or "function" in col.lower()), None)
            period_col = next((col for col in df.columns if "period" in col.lower() or col.lower() == "x"), None)
            value_col = next((col for col in df.columns if "value" in col.lower() or "sa" in col.lower() or col.lower() == "y"), None)
            if name_col is None or period_col is None or value_col is None:
                return self._result(control_id, control_name, [], total_checked=checked, empty_status="WARNING")
            for name, group in df.groupby(name_col):
                self._check_cancelled()
                periods = [self._to_float(value) for value in group[period_col]]
                values = [self._to_float(value) for value in group[value_col]]
                if periods != sorted(periods):
                    details.append(self._make_detail("Spectrum periods are not monotonic.", element_id=str(name), failed=True))
                    continue
                if target_curve and str(name) in target_curve:
                    target_values = list(target_curve[str(name)])
                    for idx, (actual, expected) in enumerate(zip(values, target_values)):
                        if abs(actual - expected) > tolerance:
                            details.append(
                                self._make_detail(
                                    "Spectrum ordinate differs from target Standard 2800 curve.",
                                    element_id=str(name),
                                    failed=True,
                                    index=idx,
                                    actual=actual,
                                    expected=expected,
                                )
                            )
                            break
            return self._result(control_id, control_name, details, total_checked=checked)
        except CancelledError:
            return self._cancelled_result(control_id, control_name)
        except Exception as exc:
            return self._error_result(control_id, control_name, exc)
