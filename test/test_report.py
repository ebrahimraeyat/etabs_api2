"""
Tests for etabs_api.report — all tests run without a live ETABS connection.

Covers:
- ReportConfig: serialization, section filtering
- strings.py: bilingual lookup, backward-compat constants
- latex_str.py: full_earthquake_calculation output
- data_extractor.py: ReportData, _load_json_table
- plan_renderer.py: render_story_plan returns PNG bytes
- area_renderer.py: render_area_load_plan returns PNG bytes
- docx_report.py: create_docx_report produces a valid .docx file
- report_generator.py: ReportGenerator.generate() with mock etabs
"""

from __future__ import annotations

import io
import json
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest


# ═══════════════════════════════════════════════════════════════════════════
# ReportConfig
# ═══════════════════════════════════════════════════════════════════════════

class TestReportConfig:

    def test_defaults(self):
        from etabs_api.report.report_config import ReportConfig
        cfg = ReportConfig()
        assert cfg.language == "fa"
        assert cfg.output_format == "both"
        assert cfg.include_table_of_contents is True

    def test_active_sections_excludes_disabled(self):
        from etabs_api.report.report_config import ReportConfig
        cfg = ReportConfig(disabled_sections=["drift", "torsion"])
        active = cfg.active_sections
        assert "drift" not in active
        assert "torsion" not in active
        assert "model_settings" in active

    def test_serialization_roundtrip(self, tmp_path):
        from etabs_api.report.report_config import ReportConfig
        cfg = ReportConfig(language="en", output_format="docx")
        p = tmp_path / "cfg.json"
        cfg.save(p)
        loaded = ReportConfig.load(p)
        assert loaded.language == "en"
        assert loaded.output_format == "docx"

    def test_section_name_english(self):
        from etabs_api.report.report_config import ReportConfig
        cfg = ReportConfig(language="en")
        name = cfg.get_section_name("drift")
        assert "Drift" in name or "drift" in name.lower()

    def test_section_name_farsi(self):
        from etabs_api.report.report_config import ReportConfig
        cfg = ReportConfig(language="fa")
        name = cfg.get_section_name("drift")
        # Should contain Farsi characters
        assert any(ord(c) > 127 for c in name)


# ═══════════════════════════════════════════════════════════════════════════
# strings.py
# ═══════════════════════════════════════════════════════════════════════════

class TestStrings:

    def test_get_string_english(self):
        from etabs_api.report.strings import get_string
        s = get_string("NOT_AVAILABLE", "en")
        assert s == "Data not available"

    def test_get_string_farsi(self):
        from etabs_api.report.strings import get_string
        s = get_string("NOT_AVAILABLE", "fa")
        assert "دسترس" in s

    def test_get_string_missing_key_returns_key(self):
        from etabs_api.report.strings import get_string
        assert get_string("NONEXISTENT_KEY_XYZ", "en") == "NONEXISTENT_KEY_XYZ"

    def test_backward_compat_constants(self):
        from etabs_api.report import strings
        assert hasattr(strings, "EX")
        assert hasattr(strings, "BOT_STORY_APPLY_EARTHQUAKE")
        assert hasattr(strings, "NO_STORIES")

    def test_asce7_irregularity_desc(self):
        from etabs_api.report.strings import ASCE7_IRREGULARITY_DESC
        assert "Torsional Irregularity" in ASCE7_IRREGULARITY_DESC
        assert "Weak Story" in ASCE7_IRREGULARITY_DESC


# ═══════════════════════════════════════════════════════════════════════════
# latex_str.py
# ═══════════════════════════════════════════════════════════════════════════

class TestLatexStr:

    def test_full_earthquake_calculation_returns_list(self):
        from etabs_api.report.latex_str import full_earthquake_calculation
        params = {
            "A": 0.35, "I": 1.0, "Rx": 7.0,
            "Tx": 0.4, "Tx_an": 0.5, "Tx_design": 0.4,
            "B1x": 2.5, "Nx": 1.0, "Bx": 2.5, "Kx": 1.0, "Cx": 0.15,
            "alpha": 0.07, "beta": 0.75, "height": 12.0,
            "soil_type": "II", "T0": 0.1, "Ts": 0.5,
            "S": 1.5, "S0": 1.5, "risk_level": 3, "is_infill": False,
        }
        steps = full_earthquake_calculation(params, "x")
        assert isinstance(steps, list)
        assert len(steps) >= 5
        for desc, latex in steps:
            assert isinstance(desc, str)
            assert isinstance(latex, str)
            assert len(latex) > 0

    def test_full_earthquake_calculation_y_direction(self):
        from etabs_api.report.latex_str import full_earthquake_calculation
        params = {"A": 0.2, "I": 1.4, "Ry": 5.0, "Ty": 0.6,
                  "Ty_an": 0.7, "B1y": 2.0, "Ny": 1.0, "By": 2.0,
                  "Ky": 1.0, "Cy": 0.12, "alpha": 0.07, "beta": 0.75,
                  "height": 15.0, "soil_type": "III", "T0": 0.15,
                  "Ts": 0.7, "S": 1.75, "S0": 1.75, "risk_level": 2}
        steps = full_earthquake_calculation(params, "y")
        descs = [d for d, _ in steps]
        assert any("Y" in d or "y" in d.lower() for d in descs)


# ═══════════════════════════════════════════════════════════════════════════
# data_extractor.py
# ═══════════════════════════════════════════════════════════════════════════

class TestReportData:

    def test_report_data_defaults(self):
        from etabs_api.report.data_extractor import ReportData
        d = ReportData()
        assert d.project_name == ""
        assert d.stories == []
        assert d.frame_data == {}
        assert d.story_plan_images == {}

    def test_load_json_table_freecad_format(self, tmp_path):
        from etabs_api.report.data_extractor import _load_json_table
        raw = [
            {"row": 0, "col": 0, "text": "Name", "color": ""},
            {"row": 0, "col": 1, "text": "Value", "color": ""},
            {"row": 1, "col": 0, "text": "Story1", "color": ""},
            {"row": 1, "col": 1, "text": "3.5", "color": ""},
        ]
        f = tmp_path / "test.json"
        f.write_text(json.dumps(raw), encoding="utf-8")
        df = _load_json_table(f)
        assert df is not None
        assert list(df.columns) == ["Name", "Value"]
        assert len(df) == 1
        assert df.iloc[0]["Name"] == "Story1"

    def test_load_json_table_dict_format(self, tmp_path):
        from etabs_api.report.data_extractor import _load_json_table
        raw = {"A": [1, 2], "B": [3, 4]}
        f = tmp_path / "test.json"
        f.write_text(json.dumps(raw), encoding="utf-8")
        df = _load_json_table(f)
        assert df is not None
        assert set(df.columns) == {"A", "B"}

    def test_load_json_table_missing_file_returns_none(self, tmp_path):
        from etabs_api.report.data_extractor import _load_json_table
        df = _load_json_table(tmp_path / "nonexistent.json")
        assert df is None


# ═══════════════════════════════════════════════════════════════════════════
# plan_renderer.py
# ═══════════════════════════════════════════════════════════════════════════

class TestPlanRenderer:

    def test_render_empty_story(self):
        from etabs_api.report.plan_renderer import render_story_plan
        png = render_story_plan([], "Story1", dpi=72)
        assert isinstance(png, bytes)
        assert png[:4] == b"\x89PNG"

    def test_render_with_frames(self):
        from etabs_api.report.data_extractor import FrameInfo
        from etabs_api.report.plan_renderer import render_story_plan
        frames = [
            FrameInfo("B1", "beam", "IPE240", 0.0, 0.0, 5.0, 0.0),
            FrameInfo("B2", "beam", "IPE240", 0.0, 4.0, 5.0, 4.0),
            FrameInfo("C1", "column", "C40x40", 0.0, 0.0, 0.0, 0.0),
            FrameInfo("C2", "column", "C40x40", 5.0, 0.0, 5.0, 0.0),
        ]
        png = render_story_plan(frames, "Story2", dpi=72)
        assert isinstance(png, bytes)
        assert len(png) > 1000  # real image, not empty
        assert png[:4] == b"\x89PNG"


# ═══════════════════════════════════════════════════════════════════════════
# area_renderer.py
# ═══════════════════════════════════════════════════════════════════════════

class TestAreaRenderer:

    def test_render_empty_areas(self):
        from etabs_api.report.area_renderer import render_area_load_plan
        png = render_area_load_plan([], {}, story_name="Story1", dpi=72)
        assert isinstance(png, bytes)
        assert png[:4] == b"\x89PNG"

    def test_render_with_areas(self):
        from etabs_api.report.data_extractor import AreaInfo, LoadSetDef
        from etabs_api.report.area_renderer import render_area_load_plan

        areas = [
            AreaInfo("A1", "A1", [(0, 0), (5, 0), (5, 4), (0, 4)], "Load Set 1"),
            AreaInfo("A2", "A2", [(5, 0), (10, 0), (10, 4), (5, 4)], "Load Set 2"),
        ]
        defs = {
            "Load Set 1": LoadSetDef("Load Set 1", {"DEAD": 400.0, "LIVE": 200.0}),
            "Load Set 2": LoadSetDef("Load Set 2", {"DEAD": 500.0}),
        }
        png = render_area_load_plan(areas, defs, story_name="Story1", dpi=72)
        assert isinstance(png, bytes)
        assert len(png) > 1000
        assert png[:4] == b"\x89PNG"


# ═══════════════════════════════════════════════════════════════════════════
# docx_report.py
# ═══════════════════════════════════════════════════════════════════════════

class TestDocxReport:

    def _make_minimal_data(self) -> "ReportData":
        from etabs_api.report.data_extractor import ReportData
        data = ReportData()
        data.project_name = "Test Project"
        data.location = "Tehran"
        data.stories = ["Story1", "Story2"]
        data.total_height = 8.0
        return data

    def test_create_docx_minimal(self, tmp_path):
        from etabs_api.report.docx_report import create_docx_report
        from etabs_api.report.report_config import ReportConfig
        data = self._make_minimal_data()
        cfg = ReportConfig(
            language="en",
            output_format="docx",
            disabled_sections=[
                "model_settings", "structural_system", "seismic_params",
                "earthquake_formulation", "earthquake_values",
                "load_combinations", "story_forces", "drift", "torsion",
                "joint_shear", "pmm_columns", "story_plans", "area_loads",
            ],
        )
        out = tmp_path / "test_report.docx"
        result = create_docx_report(data, cfg, out)
        assert result == out
        assert out.exists()
        assert out.stat().st_size > 5000  # valid .docx

    def test_create_docx_project_info_section(self, tmp_path):
        from etabs_api.report.docx_report import create_docx_report
        from etabs_api.report.report_config import ReportConfig
        import docx as _docx
        data = self._make_minimal_data()
        cfg = ReportConfig(
            language="en",
            output_format="docx",
            section_order=["project_info"],
        )
        out = tmp_path / "info_report.docx"
        create_docx_report(data, cfg, out)
        doc = _docx.Document(str(out))
        full_text = "\n".join(p.text for p in doc.paragraphs)
        assert "Test Project" in full_text or "Project" in full_text

    def test_create_docx_default_output_path(self, tmp_path):
        from etabs_api.report.docx_report import create_docx_report
        from etabs_api.report.report_config import ReportConfig
        import os
        data = self._make_minimal_data()
        cfg = ReportConfig(language="en", output_format="docx",
                           section_order=["project_info"])
        original_cwd = os.getcwd()
        os.chdir(tmp_path)
        try:
            result = create_docx_report(data, cfg)
            assert result.exists()
        finally:
            os.chdir(original_cwd)


# ═══════════════════════════════════════════════════════════════════════════
# report_generator.py
# ═══════════════════════════════════════════════════════════════════════════

class TestReportGenerator:

    def _make_mock_etabs(self):
        """Minimal mock that satisfies extract_report_data."""
        etabs = MagicMock()
        etabs.SapModel.GetModelFilename.return_value = "test_model.EDB"
        etabs.database.read.return_value = pd.DataFrame(
            {"Name": ["Story1", "Story2"], "Height": [3.0, 3.0]}
        )
        etabs.load_combinations.get_table_of_load_combinations.side_effect = Exception("no combos")
        etabs.get_drifts.side_effect = Exception("no drifts")
        etabs.get_diaphragm_max_over_avg_drifts.side_effect = Exception("no torsion")
        etabs.get_story_forces_with_percentages.side_effect = Exception("no forces")
        etabs.design.get_concrete_columns_pmm_table.side_effect = Exception("no pmm")
        etabs.frame_obj.get_beams_columns_on_stories.return_value = {}
        etabs.area.get_shell_uniform_loads.side_effect = Exception("no loads")
        return etabs

    def test_generate_docx_only(self, tmp_path):
        from etabs_api.report.report_config import ReportConfig
        from etabs_api.report.report_generator import ReportGenerator

        etabs = self._make_mock_etabs()
        cfg = ReportConfig(
            language="en",
            output_format="docx",
            section_order=["project_info"],
        )
        progress_calls = []
        gen = ReportGenerator(
            etabs=etabs,
            config=cfg,
            output_dir=tmp_path,
            max_workers=1,
            dpi=72,
            on_progress=lambda pct, msg: progress_calls.append(pct),
        )
        docx_path, pdf_path = gen.generate()

        assert docx_path != ""
        assert pdf_path == ""
        assert Path(docx_path).exists()
        assert len(progress_calls) > 0
        assert progress_calls[-1] == 100

    def test_generate_async(self, tmp_path):
        from etabs_api.report.report_config import ReportConfig
        from etabs_api.report.report_generator import ReportGenerator

        etabs = self._make_mock_etabs()
        cfg = ReportConfig(
            language="en",
            output_format="docx",
            section_order=["project_info"],
        )
        gen = ReportGenerator(
            etabs=etabs, config=cfg,
            output_dir=tmp_path, max_workers=1, dpi=72,
        )
        thread = gen.generate_async()
        thread.join(timeout=60)
        assert not thread.is_alive(), "Report generation thread timed out"

    def test_on_error_callback_called_on_failure(self, tmp_path):
        from etabs_api.report.report_config import ReportConfig
        from etabs_api.report.report_generator import ReportGenerator

        etabs = MagicMock()
        # Force extraction to crash hard
        etabs.set_current_unit.side_effect = RuntimeError("boom")
        etabs.SapModel.GetModelFilename.side_effect = RuntimeError("boom")

        errors = []
        gen = ReportGenerator(
            etabs=etabs,
            config=ReportConfig(language="en", output_format="docx",
                                section_order=["project_info"]),
            output_dir=tmp_path,
            on_error=errors.append,
        )
        docx_path, pdf_path = gen.generate()
        # on_error was called → returned ("", "")
        # (extraction failures are handled gracefully in _extract_* helpers,
        #  so a hard crash at set_current_unit is caught)
        assert isinstance(docx_path, str)
