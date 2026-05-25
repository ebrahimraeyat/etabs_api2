from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Iterable, Optional
import logging
import math
import threading

import pandas as pd

__all__ = [
    "CancellationToken",
    "CancelledError",
    "ControlDefinition",
    "ControlDetail",
    "ControlResult",
    "BaseControlCollection",
]

logger = logging.getLogger(__name__)


class CancelledError(RuntimeError):
    """Raised when control execution is cancelled."""


@dataclass
class CancellationToken:
    """Thread-safe cancellation token."""

    _event: threading.Event = field(default_factory=threading.Event, init=False, repr=False)

    def cancel(self) -> None:
        self._event.set()

    def reset(self) -> None:
        """Clear the cancellation flag so the token can be reused."""
        self._event.clear()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()


@dataclass(frozen=True)
class ControlDefinition:
    """Metadata describing one input control."""

    control_id: int
    key: str
    title: str
    method_name: str
    category: str = "general"


@dataclass
class ControlDetail:
    """One detailed check item produced by a control."""

    message: str
    element_id: str = ""
    story: str = ""
    failed: bool = False
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "message": self.message,
            "element_id": self.element_id,
            "story": self.story,
            "failed": self.failed,
        }
        payload.update(self.data)
        return payload


@dataclass
class ControlResult:
    """Structured result returned by each control."""

    control_id: int
    control_name: str
    status: str
    details: list[ControlDetail] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["details"] = [detail.to_dict() for detail in self.details]
        return payload


class BaseControlCollection:
    """Shared helpers for ETABS input-control checks."""

    def __init__(
        self,
        etabs: Any,
        cancellation_token: Optional[CancellationToken] = None,
    ) -> None:
        self.etabs = etabs
        self.SapModel = getattr(etabs, "SapModel", None)
        self.cancellation_token = cancellation_token or CancellationToken()
        self.logger = logging.getLogger(self.__class__.__module__)

    def cancel(self) -> None:
        self.cancellation_token.cancel()

    def _check_cancelled(self) -> None:
        if self.cancellation_token.cancelled:
            raise CancelledError("Control execution cancelled by user.")

    def _make_detail(
        self,
        message: str,
        *,
        element_id: str = "",
        story: str = "",
        failed: bool = False,
        **data: Any,
    ) -> ControlDetail:
        return ControlDetail(
            message=message,
            element_id=str(element_id or ""),
            story=str(story or ""),
            failed=failed,
            data=data,
        )

    def _result(
        self,
        control_id: int,
        control_name: str,
        details: Optional[list[ControlDetail]] = None,
        *,
        total_checked: Optional[int] = None,
        metadata: Optional[dict[str, Any]] = None,
        empty_status: str = "WARNING",
    ) -> dict[str, Any]:
        details = details or []
        failed_count = sum(1 for detail in details if detail.failed)
        total = total_checked if total_checked is not None else len(details)
        if self.cancellation_token.cancelled:
            status = "CANCELLED"
        elif failed_count:
            status = "FAIL"
        elif total == 0:
            status = empty_status
        else:
            status = "PASS"
        return ControlResult(
            control_id=control_id,
            control_name=control_name,
            status=status,
            details=details,
            summary={
                "total_checked": total,
                "failed": failed_count,
                "passed": max(total - failed_count, 0),
            },
            metadata=metadata or {},
        ).to_dict()

    def _error_result(self, control_id: int, control_name: str, exc: Exception) -> dict[str, Any]:
        self.logger.exception("%s failed: %s", control_name, exc)
        return ControlResult(
            control_id=control_id,
            control_name=control_name,
            status="ERROR",
            details=[self._make_detail(str(exc), failed=True)],
            summary={"total_checked": 0, "failed": 1, "passed": 0},
            metadata={"exception_type": exc.__class__.__name__},
        ).to_dict()

    def _cancelled_result(self, control_id: int, control_name: str) -> dict[str, Any]:
        return ControlResult(
            control_id=control_id,
            control_name=control_name,
            status="CANCELLED",
            details=[self._make_detail("Execution cancelled.")],
            summary={"total_checked": 0, "failed": 0, "passed": 0},
        ).to_dict()

    def _to_float(self, value: Any, default: float = 0.0) -> float:
        if value in (None, "", "None"):
            return default
        try:
            return float(value)
        except (TypeError, ValueError):
            return default

    def _to_bool(self, value: Any, default: bool = False) -> bool:
        if isinstance(value, bool):
            return value
        if value is None:
            return default
        text = str(value).strip().lower()
        if text in {"yes", "true", "1", "y"}:
            return True
        if text in {"no", "false", "0", "n"}:
            return False
        return default

    def _as_list(self, values: Any) -> list[Any]:
        if values is None:
            return []
        if isinstance(values, (list, tuple, set)):
            return list(values)
        return [values]

    def _story_elevation_map(self) -> dict[str, float]:
        story = getattr(self.etabs, "story", None)
        if story is None:
            return {}
        try:
            return story.storyname_and_levels()
        except Exception:
            return {}

    def _sorted_stories_low_to_high(self, include_base: bool = True) -> list[str]:
        story = getattr(self.etabs, "story", None)
        if story is None:
            return []
        try:
            return story.get_sorted_story_name(reverse=False, include_base=include_base)
        except Exception:
            mapping = self._story_elevation_map()
            return [name for name, _ in sorted(mapping.items(), key=lambda item: item[1])]

    def _safe_read_table(
        self,
        table_candidates: str | Iterable[str],
        *,
        cols: Optional[list[str]] = None,
    ) -> Optional[pd.DataFrame]:
        database = getattr(self.etabs, "database", None)
        if database is None:
            return None
        candidates = self._as_list(table_candidates)
        table_key: Optional[str] = None
        for candidate in candidates:
            try:
                if hasattr(database, "table_exist") and database.table_exist(candidate):
                    table_key = candidate
                    break
                if hasattr(database, "table_name_that_containe"):
                    table_key = database.table_name_that_containe(candidate)
                    if table_key:
                        break
            except Exception:
                continue
        if not table_key:
            return None
        try:
            return database.read(table_key, to_dataframe=True, cols=cols)
        except Exception:
            return None

    def _find_table_by_texts(self, texts: Iterable[str], cols: Optional[list[str]] = None) -> Optional[pd.DataFrame]:
        database = getattr(self.etabs, "database", None)
        if database is None or not hasattr(database, "table_name_that_containe_texts"):
            return None
        try:
            table_key = database.table_name_that_containe_texts(list(texts))
        except Exception:
            table_key = None
        if not table_key:
            return None
        try:
            return database.read(table_key, to_dataframe=True, cols=cols)
        except Exception:
            return None

    def _all_frame_names(self) -> list[str]:
        if self.SapModel is None:
            return []
        try:
            return list(self.SapModel.FrameObj.GetNameList()[1])
        except Exception:
            return []

    def _beam_names(self) -> list[str]:
        frame_obj = getattr(self.etabs, "frame_obj", None)
        if frame_obj and hasattr(frame_obj, "get_beams_columns"):
            try:
                beams, _ = frame_obj.get_beams_columns(types=[1, 2, 3])
                return list(beams)
            except Exception:
                pass
        names = []
        frame_obj = getattr(self.etabs, "frame_obj", None)
        for name in self._all_frame_names():
            try:
                if frame_obj and frame_obj.is_beam(name):
                    names.append(name)
            except Exception:
                continue
        return names

    def _column_names(self) -> list[str]:
        frame_obj = getattr(self.etabs, "frame_obj", None)
        if frame_obj and hasattr(frame_obj, "get_beams_columns"):
            try:
                _, columns = frame_obj.get_beams_columns(types=[1, 2, 3])
                return list(columns)
            except Exception:
                pass
        names = []
        for name in self._all_frame_names():
            try:
                if frame_obj and frame_obj.is_column(name):
                    names.append(name)
            except Exception:
                continue
        return names

    def _brace_names(self) -> list[str]:
        frame_obj = getattr(self.etabs, "frame_obj", None)
        names = []
        for name in self._all_frame_names():
            try:
                if frame_obj and frame_obj.is_brace(name):
                    names.append(name)
            except Exception:
                continue
        return names

    def _area_names(self) -> list[str]:
        area = getattr(self.etabs, "area", None)
        if area and hasattr(area, "get_all_names"):
            try:
                return list(area.get_all_names())
            except Exception:
                return []
        return []

    def _get_frame_story(self, frame_name: str) -> str:
        if self.SapModel is None:
            return ""
        try:
            return str(self.SapModel.FrameObj.GetLabelFromName(frame_name)[1])
        except Exception:
            return ""

    def _get_frame_section(self, frame_name: str) -> str:
        if self.SapModel is None:
            return ""
        try:
            return str(self.SapModel.FrameObj.GetSection(frame_name)[0] or "")
        except Exception:
            return ""

    def _get_design_procedure(self, frame_name: str) -> Optional[int]:
        try:
            return int(self.SapModel.FrameObj.GetDesignProcedure(frame_name)[0])
        except Exception:
            return None

    def _get_frame_material(self, frame_name: str) -> str:
        prop_frame = getattr(self.etabs, "prop_frame", None)
        if prop_frame and hasattr(prop_frame, "get_material"):
            try:
                return str(prop_frame.get_material(frame_name) or "")
            except Exception:
                pass
        section = self._get_frame_section(frame_name)
        if not section:
            return ""
        try:
            return str(self.SapModel.PropFrame.GetMaterial(section)[0] or "")
        except Exception:
            return ""

    def _get_material_type(self, material_name: str) -> Optional[int]:
        material = getattr(self.etabs, "material", None)
        if material and hasattr(material, "material_type"):
            try:
                return int(material.material_type(material_name))
            except Exception:
                return None
        return None

    def _get_frame_releases(self, frame_name: str) -> tuple[tuple[bool, ...], tuple[bool, ...]]:
        try:
            data = self.SapModel.FrameObj.GetReleases(frame_name)
            return tuple(data[0]), tuple(data[1])
        except Exception:
            return (False,) * 6, (False,) * 6

    def _get_frame_modifiers(self, frame_name: str) -> list[float]:
        try:
            return list(self.SapModel.FrameObj.GetModifiers(frame_name)[0])
        except Exception:
            return []

    def _get_area_modifiers(self, area_name: str) -> list[float]:
        try:
            return list(self.SapModel.AreaObj.GetModifiers(area_name)[0])
        except Exception:
            return []

    def _get_frame_points(self, frame_name: str) -> tuple[str, str]:
        try:
            p1, p2, _ = self.SapModel.FrameObj.GetPoints(frame_name)
            return str(p1), str(p2)
        except Exception:
            return "", ""

    def _get_point_coord(self, point_name: str) -> tuple[float, float, float]:
        try:
            x, y, z, *_ = self.SapModel.PointObj.GetCoordCartesian(point_name)
            return float(x), float(y), float(z)
        except Exception:
            return 0.0, 0.0, 0.0

    def _get_frame_xy(self, frame_name: str) -> tuple[float, float, float, float]:
        p1, p2 = self._get_frame_points(frame_name)
        x1, y1, _ = self._get_point_coord(p1)
        x2, y2, _ = self._get_point_coord(p2)
        return x1, y1, x2, y2

    def _section_area_lookup(self, names: Optional[list[str]] = None) -> dict[str, float]:
        frame_obj = getattr(self.etabs, "frame_obj", None)
        if frame_obj and hasattr(frame_obj, "get_section_area"):
            try:
                return frame_obj.get_section_area(names)
            except Exception:
                return {}
        return {}

    def _get_rectangular_section_dims(self, section_name: str) -> Optional[tuple[float, float]]:
        if not section_name:
            return None
        try:
            ret = self.SapModel.PropFrame.GetRectangle(section_name)
        except Exception:
            return None
        if len(ret) < 4:
            return None
        return self._to_float(ret[2]), self._to_float(ret[3])

    def _get_frame_dims(self, frame_name: str) -> Optional[tuple[float, float]]:
        return self._get_rectangular_section_dims(self._get_frame_section(frame_name))

    def _endpoint_release_state(self, frame_name: str, end_index: int) -> dict[str, bool]:
        start, end = self._get_frame_releases(frame_name)
        releases = start if end_index == 0 else end
        return {
            "axial": bool(releases[0]) if len(releases) > 0 else False,
            "shear2": bool(releases[1]) if len(releases) > 1 else False,
            "shear3": bool(releases[2]) if len(releases) > 2 else False,
            "torsion": bool(releases[3]) if len(releases) > 3 else False,
            "m2": bool(releases[4]) if len(releases) > 4 else False,
            "m3": bool(releases[5]) if len(releases) > 5 else False,
        }

    def _load_pattern_type(self, load_pattern: str) -> Optional[int]:
        try:
            return int(self.SapModel.LoadPatterns.GetLoadType(load_pattern)[0])
        except Exception:
            return None

    def _is_gravity_load_pattern(self, load_pattern: str) -> bool:
        return self._load_pattern_type(load_pattern) in {1, 2, 3, 4, 11}

    @staticmethod
    def _point_on_segment(
        px: float,
        py: float,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        tolerance: float = 1e-6,
    ) -> bool:
        cross = abs((px - x1) * (y2 - y1) - (py - y1) * (x2 - x1))
        if cross > tolerance:
            return False
        dot = (px - x1) * (px - x2) + (py - y1) * (py - y2)
        return dot <= tolerance

    @staticmethod
    def _distance_point_to_segment(
        px: float,
        py: float,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
    ) -> float:
        dx = x2 - x1
        dy = y2 - y1
        if math.isclose(dx, 0.0) and math.isclose(dy, 0.0):
            return math.hypot(px - x1, py - y1)
        t = ((px - x1) * dx + (py - y1) * dy) / (dx * dx + dy * dy)
        t = max(0.0, min(1.0, t))
        proj_x = x1 + t * dx
        proj_y = y1 + t * dy
        return math.hypot(px - proj_x, py - proj_y)

    @staticmethod
    def _segments_parallel_and_collinear(
        a: tuple[float, float, float, float],
        b: tuple[float, float, float, float],
        tolerance: float = 1e-6,
    ) -> bool:
        x1, y1, x2, y2 = a
        x3, y3, x4, y4 = b
        vx1, vy1 = x2 - x1, y2 - y1
        vx2, vy2 = x4 - x3, y4 - y3
        cross = abs(vx1 * vy2 - vy1 * vx2)
        if cross > tolerance:
            return False
        return abs((x3 - x1) * vy1 - (y3 - y1) * vx1) <= tolerance

    @staticmethod
    def _segment_overlap_length(
        a: tuple[float, float, float, float],
        b: tuple[float, float, float, float],
    ) -> float:
        x1, y1, x2, y2 = a
        x3, y3, x4, y4 = b
        if abs(x2 - x1) >= abs(y2 - y1):
            s1 = sorted([x1, x2])
            s2 = sorted([x3, x4])
        else:
            s1 = sorted([y1, y2])
            s2 = sorted([y3, y4])
        return max(0.0, min(s1[1], s2[1]) - max(s1[0], s2[0]))

    @staticmethod
    def _segment_intersection(
        a: tuple[float, float, float, float],
        b: tuple[float, float, float, float],
        tolerance: float = 1e-9,
    ) -> Optional[tuple[float, float]]:
        x1, y1, x2, y2 = a
        x3, y3, x4, y4 = b
        den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
        if abs(den) <= tolerance:
            return None
        px = ((x1 * y2 - y1 * x2) * (x3 - x4) - (x1 - x2) * (x3 * y4 - y3 * x4)) / den
        py = ((x1 * y2 - y1 * x2) * (y3 - y4) - (y1 - y2) * (x3 * y4 - y3 * x4)) / den
        if (
            BaseControlCollection._point_on_segment(px, py, x1, y1, x2, y2, tolerance=tolerance)
            and BaseControlCollection._point_on_segment(px, py, x3, y3, x4, y4, tolerance=tolerance)
        ):
            return px, py
        return None

    def _connected_joint_map(self, frame_names: Iterable[str]) -> dict[str, list[str]]:
        joint_map: dict[str, list[str]] = {}
        for name in frame_names:
            p1, p2 = self._get_frame_points(name)
            if p1:
                joint_map.setdefault(p1, []).append(name)
            if p2:
                joint_map.setdefault(p2, []).append(name)
        return joint_map
