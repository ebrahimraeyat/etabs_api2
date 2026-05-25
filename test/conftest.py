from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sys
import time

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from etabs_api.controls_input import ControlsInput
from etabs_api.controls_base import ControlDefinition


@dataclass
class DummyEtabs:
    """Lightweight stub ETABS object for orchestrator tests."""

    SapModel: object | None = None


class DummyControls(ControlsInput):
    CONTROL_DEFINITIONS = (
        ControlDefinition(1, "control_one", "Control One", "control_one"),
        ControlDefinition(2, "control_two", "Control Two", "control_two"),
        ControlDefinition(3, "control_three", "Control Three", "control_three"),
    )

    def control_one(self) -> dict:
        return {
            "control_id": 1,
            "control_name": "Control One",
            "status": "PASS",
            "details": [],
            "summary": {"total_checked": 1, "failed": 0, "passed": 1},
            "metadata": {},
        }

    def control_two(self) -> dict:
        return {
            "control_id": 2,
            "control_name": "Control Two",
            "status": "FAIL",
            "details": [{"message": "Issue", "failed": True}],
            "summary": {"total_checked": 1, "failed": 1, "passed": 0},
            "metadata": {},
        }

    def control_three(self) -> dict:
        time.sleep(0.02)
        if self.cancellation_token.cancelled:
            return self._cancelled_result(3, "Control Three")
        return {
            "control_id": 3,
            "control_name": "Control Three",
            "status": "PASS",
            "details": [],
            "summary": {"total_checked": 1, "failed": 0, "passed": 1},
            "metadata": {},
        }


@pytest.fixture
def dummy_controls() -> DummyControls:
    return DummyControls(DummyEtabs())


@pytest.fixture
def controls_instance() -> ControlsInput:
    return ControlsInput(DummyEtabs())
