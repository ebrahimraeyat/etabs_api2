from __future__ import annotations

import threading
import time

import pytest

from etabs_api.controls_input import ControlsInput


class TestControlsInput:
    """Test the main controls orchestrator."""

    @pytest.mark.unit
    def test_registry_contains_all_28_controls(self, controls_instance: ControlsInput) -> None:
        controls = controls_instance.available_controls()
        assert len(controls) == 28
        assert controls[0]["control_id"] == 1
        assert controls[-1]["control_id"] == 28

    @pytest.mark.unit
    def test_run_all_controls(self, dummy_controls) -> None:
        results = dummy_controls.run_all_controls(max_workers=2)
        assert len(results) == 3
        assert all("status" in item for item in results)
        assert [item["control_id"] for item in results] == [1, 2, 3]

    @pytest.mark.unit
    def test_run_selected_controls(self, dummy_controls) -> None:
        results = dummy_controls.run_selected_controls(["control_one", 3], max_workers=2)
        assert len(results) == 2
        assert [item["control_id"] for item in results] == [1, 3]

    @pytest.mark.unit
    def test_cancellation(self, dummy_controls) -> None:
        def cancel_after_delay() -> None:
            time.sleep(0.005)
            dummy_controls.cancel()

        thread = threading.Thread(target=cancel_after_delay)
        thread.start()
        results = dummy_controls.run_all_controls(max_workers=3)
        thread.join()
        assert results is not None
        assert any(item["status"] == "CANCELLED" for item in results)

    @pytest.mark.unit
    def test_progress_callback(self, dummy_controls) -> None:
        progress_values: list[tuple[int, int]] = []

        def callback(current: int, total: int) -> None:
            progress_values.append((current, total))

        dummy_controls.run_all_controls(progress_callback=callback, max_workers=2)
        assert len(progress_values) > 0
        assert progress_values[-1] == (3, 3)

    @pytest.mark.unit
    def test_summary_from_results(self, dummy_controls) -> None:
        results = dummy_controls.run_all_controls(max_workers=2)
        summary = dummy_controls.summary_from_results(results)
        assert summary["PASS"] == 2
        assert summary["FAIL"] == 1
