"""
Qt-free report generator for etabs_api.

Orchestrates data extraction, parallel image rendering, and document
generation without any dependency on PySide6 / Qt.

Usage (blocking)::

    from etabs_api.report.report_generator import ReportGenerator
    from etabs_api.report.report_config import ReportConfig

    gen = ReportGenerator(
        etabs=etabs_model,
        building=building,
        config=ReportConfig(language="en"),
        output_dir="/path/to/output",
        on_progress=lambda pct, msg: print(f"{pct}% {msg}"),
    )
    docx_path, pdf_path = gen.generate()

Usage (non-blocking)::

    thread = gen.generate_async()
    thread.join()  # or just let it run
"""

from __future__ import annotations

import logging
import threading
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Callable, Any

from etabs_api.report.report_config import ReportConfig
from etabs_api.report.data_extractor import (
    ReportData,
    extract_report_data,
    FrameInfo,
    AreaInfo,
    LoadSetDef,
)

log = logging.getLogger(__name__)


def _ensure_output_file_writable(path: Path, file_label: str) -> None:
    """Raise a friendly error if an existing output file is locked/open."""
    if not path.exists():
        return
    try:
        with path.open("ab"):
            pass
    except PermissionError as exc:
        raise PermissionError(
            f"Cannot write {file_label} because the file is open or locked: {path}\n"
            f"Please close it in Word/PDF viewer and try again."
        ) from exc
    except OSError as exc:
        raise OSError(
            f"Cannot access {file_label}: {path}\n"
            f"Please close any application using it and try again."
        ) from exc


# ═══════════════════════════════════════════════════════════════════════════
# Process-safe render wrappers (must be importable / picklable)
# ═══════════════════════════════════════════════════════════════════════════

def _render_plan(frames: list[FrameInfo], story: str, dpi: int = 150) -> bytes:
    """Process-safe wrapper for plan_renderer.render_story_plan."""
    from etabs_api.report.plan_renderer import render_story_plan
    return render_story_plan(frames, story, dpi)


def _render_area(
    areas: list[AreaInfo],
    load_set_defs: dict[str, LoadSetDef],
    frames: list[FrameInfo],
    story: str,
    dpi: int = 150,
) -> bytes:
    """Process-safe wrapper for area_renderer.render_area_load_plan."""
    from etabs_api.report.area_renderer import render_area_load_plan
    return render_area_load_plan(areas, load_set_defs, frames, story, dpi)


# ═══════════════════════════════════════════════════════════════════════════
# ReportGenerator
# ═══════════════════════════════════════════════════════════════════════════

class ReportGenerator:
    """Qt-free orchestrator for generating DOCX/PDF structural reports.

    Parameters
    ----------
    etabs : EtabsModel
        Connected ETABS model instance.
    building : optional
        Building object with seismic calculations.
    config : ReportConfig, optional
        Report configuration. Defaults to English output.
    output_dir : str | Path
        Directory where report files are saved.
    max_workers : int
        Number of parallel processes for image rendering.
    dpi : int
        Image resolution for plan renders.
    on_progress : callable(int, str), optional
        Progress callback ``(percent_0_to_100, message)``.
    on_error : callable(str), optional
        Error callback ``(traceback_string)``.  If not provided, exceptions
        propagate normally from ``generate()``.
    """

    def __init__(
        self,
        etabs: Any,
        building: Any = None,
        config: ReportConfig | None = None,
        output_dir: str | Path = ".",
        max_workers: int = 4,
        dpi: int = 150,
        on_progress: Callable[[int, str], None] | None = None,
        on_error: Callable[[str], None] | None = None,
    ):
        self.etabs = etabs
        self.building = building
        self.config = config or ReportConfig(language="en")
        self.output_dir = Path(output_dir)
        self.max_workers = max_workers
        self.dpi = dpi
        self.on_progress = on_progress
        self.on_error = on_error

    # ── Public API ────────────────────────────────────────────────────

    def generate(self) -> tuple[str, str]:
        """Run the full report pipeline synchronously.

        Returns
        -------
        tuple[str, str]
            ``(docx_path, pdf_path)`` — either may be empty string if
            the corresponding format was disabled in config.

        Raises
        ------
        Exception
            Any error that occurs during generation (unless ``on_error``
            callback is provided, in which case it is called instead).
        """
        try:
            return self._generate()
        except Exception:
            tb = traceback.format_exc()
            log.error("Report generation failed:\n%s", tb)
            if self.on_error:
                self.on_error(tb)
                return "", ""
            raise

    def generate_async(self) -> threading.Thread:
        """Run report generation in a background thread.

        Returns
        -------
        threading.Thread
            The started thread. Call ``.join()`` to wait for completion.
        """
        t = threading.Thread(target=self.generate, name="ReportGenerator", daemon=True)
        t.start()
        return t

    # ── Internal pipeline ─────────────────────────────────────────────

    def _prog(self, pct: int, msg: str):
        if self.on_progress:
            self.on_progress(pct, msg)
        else:
            log.info("[%3d%%] %s", pct, msg)

    def _generate(self) -> tuple[str, str]:
        # ── Phase 1: Data extraction (must be sequential — COM is STA) ─
        self._prog(0, "Phase 1 — Extracting data from ETABS…")

        def _ext_progress(pct: int, msg: str):
            self._prog(int(pct * 0.33), f"Data: {msg}")

        data = extract_report_data(
            self.etabs,
            self.building,
            progress=_ext_progress,
        )

        # ── Phase 2: Parallel image rendering (ProcessPoolExecutor) ────
        self._prog(33, "Phase 2 — Rendering images…")

        total_images = len(data.frame_data) + len(data.area_data)
        done_images = 0

        if total_images > 0:
            with ProcessPoolExecutor(max_workers=self.max_workers) as pool:
                futures: dict = {}

                for story, frames in data.frame_data.items():
                    fut = pool.submit(_render_plan, frames, story, self.dpi)
                    futures[fut] = ("plan", story)

                for story, areas in data.area_data.items():
                    ctx_frames = data.frame_data.get(story, [])
                    fut = pool.submit(
                        _render_area, areas,
                        dict(data.load_set_defs),
                        ctx_frames, story, self.dpi,
                    )
                    futures[fut] = ("area", story)

                for fut in as_completed(futures):
                    kind, story = futures[fut]
                    try:
                        img_bytes = fut.result()
                        if kind == "plan":
                            data.story_plan_images[story] = img_bytes
                        else:
                            data.area_load_images[story] = img_bytes
                    except Exception as exc:
                        log.warning("Image render failed for %s/%s: %s", kind, story, exc)

                    done_images += 1
                    pct = 33 + int(34 * done_images / max(total_images, 1))
                    self._prog(pct, f"Images: {story} ({kind})")

        # ── Phase 3: Document generation ────────────────────────────────
        self._prog(67, "Phase 3 — Generating documents…")

        docx_path = ""
        pdf_path = ""
        fmt = self.config.output_format

        stem = (
            (data.project_name or "report")
            .replace(" ", "_")
            .replace("/", "_")
            .replace("\\", "_")
        )
        self.output_dir.mkdir(parents=True, exist_ok=True)

        docx_out = self.output_dir / f"{stem}_report.docx"
        pdf_out = self.output_dir / f"{stem}_report.pdf"

        if fmt in ("docx", "both"):
            _ensure_output_file_writable(docx_out, "to the Word report")
        if fmt in ("pdf", "both"):
            _ensure_output_file_writable(pdf_out, "to the PDF report")

        if fmt in ("docx", "both"):
            self._prog(70, "Writing Word document…")
            from etabs_api.report.docx_report import create_docx_report
            create_docx_report(data, self.config, docx_out)
            docx_path = str(docx_out)
            log.info("DOCX saved: %s", docx_path)

        if fmt in ("pdf", "both"):
            self._prog(85, "Writing PDF document…")
            try:
                from etabs_api.report.pdf_report import create_pdf_report
                create_pdf_report(data, self.config, pdf_out)
                pdf_path = str(pdf_out)
                log.info("PDF saved: %s", pdf_path)
            except ImportError:
                log.warning("pdf_report module not available — skipping PDF.")

        self._prog(100, "Report generation complete!")
        return docx_path, pdf_path
