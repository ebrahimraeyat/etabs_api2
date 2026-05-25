from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable, Iterable, Optional
import inspect
import logging

from .controls_base import CancellationToken, ControlDefinition, CancelledError
from .diaphragm_controls import DiaphragmControls
from .frame_controls import FrameControls
from .load_controls import LoadControls
from .material_controls import MaterialControls
from .spectrum_control import SpectrumControl

__all__ = ["ControlsInput"]

logger = logging.getLogger(__name__)


class ControlsInput(
    FrameControls,
    LoadControls,
    MaterialControls,
    DiaphragmControls,
    SpectrumControl,
):
    """Main orchestrator for 28 ETABS input controls."""

    CONTROL_DEFINITIONS = (
        ControlDefinition(1, "column_section_size", "Column section size not larger than below", "control_column_section_size_above_below", "frame"),
        ControlDefinition(2, "beam_depth_main_secondary", "Secondary beam depth not larger than main beam", "control_beam_depth_main_vs_secondary", "frame"),
        ControlDefinition(3, "aligned_beams_overlap", "Aligned beams not drawn overlapping", "control_aligned_beams_not_overlapping", "frame"),
        ControlDefinition(4, "material_property_numbers", "Material property numbers control", "control_material_property_numbers", "material"),
        ControlDefinition(5, "automatic_load_combination", "Automatic load combination control", "control_automatic_load_combination", "load"),
        ControlDefinition(6, "end_rigid_zone_factor", "End rigid zone factor control", "control_end_rigid_zone_factor", "frame"),
        ControlDefinition(7, "automatic_end_length_offset", "Automatic End Length Offset control", "control_automatic_end_length_offset", "frame"),
        ControlDefinition(8, "all_floors_have_loads", "All floors have loads", "control_all_floors_have_loads", "load"),
        ControlDefinition(9, "rigid_diaphragm", "Rigid diaphragm applied to floors", "control_rigid_diaphragm_applied_to_floors", "diaphragm"),
        ControlDefinition(10, "opening_no_loads", "Openings have no loads", "control_openings_have_no_loads", "load"),
        ControlDefinition(11, "columns_no_hinges", "Columns have no hinges", "control_columns_have_no_hinges", "frame"),
        ControlDefinition(12, "braces_pinned", "Braces and bracings are pinned at both ends", "control_braces_pinned_both_ends", "frame"),
        ControlDefinition(13, "beam_modifiers", "Mass and stiffness modifiers for beams", "control_mass_stiffness_modifiers_beams", "frame"),
        ControlDefinition(14, "column_modifiers", "Mass and stiffness modifiers for columns", "control_mass_stiffness_modifiers_columns", "frame"),
        ControlDefinition(15, "shearwall_modifiers", "Mass and stiffness modifiers for shear walls", "control_mass_stiffness_modifiers_shear_walls", "diaphragm"),
        ControlDefinition(16, "columns_no_gravity_loads", "Columns have no distributed gravity loads", "control_columns_have_no_distributed_gravity_loads", "load"),
        ControlDefinition(17, "base_supports", "Base column supports are effective", "control_base_column_supports_effective", "frame"),
        ControlDefinition(18, "beams_no_passthrough", "Beams do not pass through each other", "control_beams_do_not_pass_through_each_other", "frame"),
        ControlDefinition(19, "secondary_beams_hinged", "Secondary beam ends are hinged at support", "control_secondary_beam_hinged_at_support", "frame"),
        ControlDefinition(20, "response_spectrum", "Response spectrum control", "control_response_spectrum", "spectrum"),
        ControlDefinition(21, "min_max_floor_loads", "Min/Max floor loads control", "control_min_max_floor_loads", "load"),
        ControlDefinition(22, "min_max_beam_loads", "Min/Max beam dead/live loads control", "control_min_max_beam_dead_live_loads", "load"),
        ControlDefinition(23, "upper_column_rebar_count", "Upper column longitudinal rebar count <= lower", "control_upper_column_rebar_count_not_greater_than_lower", "frame"),
        ControlDefinition(24, "upper_column_rebar_area", "Upper column longitudinal rebar area <= lower", "control_upper_column_rebar_area_not_greater_than_lower", "frame"),
        ControlDefinition(25, "rebar_percentage_splice", "Rebar percentage at splice location <= 6% or 8%", "control_rebar_percentage_at_splice_location", "material"),
        ControlDefinition(26, "concrete_cover", "Concrete cover control for beams and columns", "control_concrete_cover_beams_columns", "material"),
        ControlDefinition(27, "beam_connections_moment", "All beam connections are moment-resisting (concrete)", "control_all_beam_connections_moment_resisting", "frame"),
        ControlDefinition(28, "frame_section_misuse", "No misuse of beam/column/brace sections", "control_no_misuse_of_frame_sections", "frame"),
    )

    def __init__(
        self,
        etabs: Any,
        cancellation_token: Optional[CancellationToken] = None,
    ) -> None:
        super().__init__(etabs=etabs, cancellation_token=cancellation_token)

    @classmethod
    def available_controls(cls) -> list[dict[str, Any]]:
        return [definition.__dict__.copy() for definition in cls.CONTROL_DEFINITIONS]

    def get_control_definition(self, control: str | int) -> ControlDefinition:
        control_text = str(control)
        for definition in self.CONTROL_DEFINITIONS:
            if control_text in {str(definition.control_id), definition.key, definition.method_name, definition.title}:
                return definition
        raise KeyError(f"Unknown control: {control}")

    def _invoke_progress_callback(
        self,
        progress_callback: Optional[Callable[..., None]],
        current: int,
        total: int,
        definition: ControlDefinition,
        result: Optional[dict[str, Any]] = None,
    ) -> None:
        if progress_callback is None:
            return
        try:
            parameters = inspect.signature(progress_callback).parameters
            argc = len(parameters)
        except (TypeError, ValueError):
            argc = 2
        if argc <= 2:
            progress_callback(current, total)
        elif argc == 3:
            progress_callback(current, total, definition.key)
        else:
            progress_callback(current, total, definition.key, result)

    def _execute_control(self, definition: ControlDefinition, settings: Optional[dict[str, dict[str, Any]]] = None) -> dict[str, Any]:
        if self.cancellation_token.cancelled:
            return self._cancelled_result(definition.control_id, definition.title)
        method = getattr(self, definition.method_name)
        kwargs: dict[str, Any] = {}
        if settings:
            raw = settings.get(definition.key) or settings.get(definition.method_name) or {}
            # Filter to only kwargs accepted by the method to avoid TypeError
            valid_params = set(inspect.signature(method).parameters.keys()) - {"self"}
            kwargs = {k: v for k, v in raw.items() if k in valid_params}
        try:
            return method(**kwargs)
        except CancelledError:
            return self._cancelled_result(definition.control_id, definition.title)
        except Exception as exc:
            logger.exception("Control %s failed.", definition.key)
            return self._error_result(definition.control_id, definition.title, exc)

    def run_selected_controls(
        self,
        selected_controls: Iterable[str | int],
        *,
        settings: Optional[dict[str, dict[str, Any]]] = None,
        progress_callback: Optional[Callable[..., None]] = None,
        max_workers: int = 4,
    ) -> list[dict[str, Any]]:
        definitions = [self.get_control_definition(control) for control in selected_controls]
        if not definitions:
            return []
        max_workers = max(1, min(int(max_workers), len(definitions)))
        results: dict[int, dict[str, Any]] = {}
        completed = 0
        with ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="controls-input") as executor:
            future_map = {executor.submit(self._execute_control, definition, settings): definition for definition in definitions}
            try:
                for future in as_completed(future_map):
                    definition = future_map[future]
                    if self.cancellation_token.cancelled:
                        for pending in future_map:
                            pending.cancel()
                    result = future.result()
                    results[definition.control_id] = result
                    completed += 1
                    self._invoke_progress_callback(progress_callback, completed, len(definitions), definition, result)
            finally:
                if self.cancellation_token.cancelled:
                    for future, definition in future_map.items():
                        if definition.control_id not in results:
                            results[definition.control_id] = self._cancelled_result(definition.control_id, definition.title)
        return [results[definition.control_id] for definition in sorted(definitions, key=lambda item: item.control_id)]

    def run_all_controls(
        self,
        *,
        settings: Optional[dict[str, dict[str, Any]]] = None,
        progress_callback: Optional[Callable[..., None]] = None,
        max_workers: int = 4,
    ) -> list[dict[str, Any]]:
        return self.run_selected_controls(
            [definition.control_id for definition in self.CONTROL_DEFINITIONS],
            settings=settings,
            progress_callback=progress_callback,
            max_workers=max_workers,
        )

    def summary_from_results(self, results: Iterable[dict[str, Any]]) -> dict[str, int]:
        summary = {"PASS": 0, "FAIL": 0, "WARNING": 0, "ERROR": 0, "CANCELLED": 0}
        for result in results:
            summary[result.get("status", "WARNING")] = summary.get(result.get("status", "WARNING"), 0) + 1
        return summary
