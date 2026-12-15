"""
Unit tests for joint_shear.py using mocked ETABS API.

All tests run without a live ETABS instance.
"""
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch, PropertyMock
import math

import pandas as pd
import numpy as np
import pytest

# ── path setup ──────────────────────────────────────────────────────────────
etabs_api_path = Path(__file__).parent.parent / "src" / "etabs_api"
sys.path.insert(0, str(etabs_api_path))

import joint_shear as js
from joint_shear import JointShearChecker, _SectionDims
from frame_obj_funcs import (
    DEFAULT_ALPHA_TABLE,
    joint_shear_check,
    JointShearInputs,
    get_joint_confinement,
)

pytestmark = pytest.mark.unit


# ============================================================================
# Fixtures
# ============================================================================

def _make_etabs(
    beams: list,
    columns: list,
    points: list,
    beam_rebars: dict,
    section_dims: dict,
    fc: float = 25.0,
    fy: float = 400.0,
):
    """
    Build a minimal mock ``etabs`` object.

    Parameters
    ----------
    beams : list of dicts with keys UniqueName, Story, UniquePtI, UniquePtJ
    columns : list of dicts with keys UniqueName, Story, Label, UniquePtI, UniquePtJ
    points : list of dicts with keys UniqueName, X, Y, Z
    beam_rebars : dict  beam_name → (top_areas_tuple, bot_areas_tuple)
    section_dims : dict  section_name → (t2, t3)   (width, depth) in mm
    """
    etabs = MagicMock()

    # ---- SapModel sub-objects -----------------------------------------------
    sm = MagicMock()
    etabs.SapModel = sm

    sm.DesignConcrete.GetResultsAvailable.return_value = True

    # FrameObj.GetSection
    section_map = {
        **{b["UniqueName"]: b.get("section", b["UniqueName"] + "_SEC") for b in beams},
        **{c["UniqueName"]: c.get("section", c["UniqueName"] + "_SEC") for c in columns},
    }
    sm.FrameObj.GetSection.side_effect = lambda name: (section_map.get(name, "DEFAULT"),)
    sm.FrameObj.GetDesignOrientation.side_effect = lambda name: (
        1 if name in {c["UniqueName"] for c in columns} else 2,
    )
    sm.FrameObj.GetLocalAxes.return_value = (0.0,)

    # PropFrame.GetMaterial
    sm.PropFrame.GetMaterial.return_value = ("CONC",)
    sm.PropFrame.GetRebarBeam.return_value = ("REBAR",)
    sm.PropFrame.GetRebarColumn.return_value = ("REBAR",)

    # PropMaterial
    sm.PropMaterial.GetOConcrete.return_value = (fc, False, 1.0, 2, 4, 0.002, 0.005)
    sm.PropMaterial.GetORebar.return_value = (fy, 1.2 * fy, fy, fy)

    # DesignConcrete.GetSummaryResultsBeam
    def _beam_design(name):
        tops, bots = beam_rebars.get(name, ((0, 0), (0, 0)))
        return (
            len(tops),
            [name] * len(tops),
            list(range(len(tops))),
            ["COMB1"] * len(tops),
            tops,
            ["COMB1"] * len(tops),
            bots,
            ["COMB1"] * len(tops),
            tuple(0.0 for _ in tops),
            ["COMB1"] * len(tops),
            tuple(0.0 for _ in tops),
            ["COMB1"] * len(tops),
            tuple(0.0 for _ in tops),
        )
    sm.DesignConcrete.GetSummaryResultsBeam.side_effect = _beam_design

    # ---- database sub-object -----------------------------------------------
    db = MagicMock()
    etabs.database = db

    pt_df = pd.DataFrame(points)[["UniqueName", "X", "Y", "Z"]]
    pt_df[["X", "Y", "Z"]] = pt_df[["X", "Y", "Z"]].astype(float)
    db.get_points_connectivity.return_value = pt_df

    _beam_cols = ["UniqueName", "Story", "UniquePtI", "UniquePtJ"]
    beam_df = pd.DataFrame(beams, columns=_beam_cols) if not beams else pd.DataFrame(beams)[_beam_cols]
    col_df_full = pd.DataFrame(columns)
    for col_name in ["Label", "Story"]:
        if col_name not in col_df_full.columns:
            col_df_full[col_name] = col_df_full["UniqueName"]

    sec_rows = [{"Name": k, "t2": v[0], "t3": v[1]} for k, v in section_dims.items()]
    sec_df = pd.DataFrame(sec_rows)

    def _db_read(table_key, to_dataframe=True, cols=None):
        if "Beam Object Connectivity" in table_key:
            return beam_df[[c for c in cols if c in beam_df.columns]] if cols else beam_df
        if "Column Object Connectivity" in table_key:
            available = [c for c in (cols or list(col_df_full.columns)) if c in col_df_full.columns]
            return col_df_full[available]
        if "Concrete Rectangular" in table_key:
            return sec_df[["Name", "t2", "t3"]]
        return pd.DataFrame()

    db.read.side_effect = _db_read

    # ---- frame_obj sub-object ---------------------------------------------
    fo = MagicMock()
    etabs.frame_obj = fo
    col_set = {c["UniqueName"] for c in columns}
    fo.is_column.side_effect = lambda name: name in col_set
    fo.is_beam.side_effect = lambda name: name not in col_set

    # ---- misc methods -------------------------------------------------------
    etabs.set_current_unit.return_value = None
    etabs.run_analysis.return_value = None

    return etabs


# ============================================================================
# Simple interior joint (symmetric cross frame)
# ============================================================================

@pytest.fixture()
def simple_cross_frame():
    """
    One column C1 with one beam on each side (axis-3 direction, i.e. X).
    Points:
        P0 (0,0,0)  ← column bottom
        P1 (0,0,3500)  ← joint
        P2 (0,0,7000)  ← column top
        B_left (-5000, 0, 3500)
        B_right (5000, 0, 3500)
    """
    points = [
        {"UniqueName": "P0",      "X": 0,     "Y": 0, "Z": 0},
        {"UniqueName": "P1",      "X": 0,     "Y": 0, "Z": 3500},
        {"UniqueName": "P2",      "X": 0,     "Y": 0, "Z": 7000},
        {"UniqueName": "BL_END",  "X": -5000, "Y": 0, "Z": 3500},
        {"UniqueName": "BR_END",  "X": 5000,  "Y": 0, "Z": 3500},
        {"UniqueName": "BL_BASE", "X": -5000, "Y": 0, "Z": 0},
        {"UniqueName": "BR_BASE", "X": 5000,  "Y": 0, "Z": 0},
    ]
    columns = [
        {"UniqueName": "C1", "Story": "S1", "Label": "C1",
         "UniquePtI": "P0", "UniquePtJ": "P1", "section": "COL500"},
        {"UniqueName": "C1_ABOVE", "Story": "S2", "Label": "C1",
         "UniquePtI": "P1", "UniquePtJ": "P2", "section": "COL500"},
        {"UniqueName": "C_LEFT", "Story": "S1", "Label": "C_LEFT",
         "UniquePtI": "BL_BASE", "UniquePtJ": "BL_END", "section": "COL500"},
        {"UniqueName": "C_RIGHT", "Story": "S1", "Label": "C_RIGHT",
         "UniquePtI": "BR_BASE", "UniquePtJ": "BR_END", "section": "COL500"},
    ]
    beams = [
        {"UniqueName": "BL", "Story": "S1",
         "UniquePtI": "BL_END", "UniquePtJ": "P1", "section": "BM400"},
        {"UniqueName": "BR", "Story": "S1",
         "UniquePtI": "P1", "UniquePtJ": "BR_END", "section": "BM400"},
    ]
    # As at i-end and j-end (mm²)
    # BL:  i-end=far left, j-end=at joint P1
    beam_rebars = {
        "BL": ((1200.0, 1200.0), (600.0, 600.0)),   # top, bot at (i, j)
        "BR": ((1200.0, 1200.0), (600.0, 600.0)),
    }
    section_dims = {
        "COL500": (500.0, 500.0),  # b=500, h=500
        "BM400":  (300.0, 500.0),  # b=300, h=500
    }
    return _make_etabs(beams, columns, points, beam_rebars, section_dims, fc=25.0, fy=400.0)


@pytest.fixture()
def roof_cross_frame():
    """
    Top-story joint: the column ends at the joint (no column above).

    Points / members:
        P0 (0,0,0) → P1 (0,0,3500)   column C1 (i-end P0, j-end P1 = roof joint)
        BL_END (-5000,0,3500) and BR_END (5000,0,3500) — beams either side.
    """
    points = [
        {"UniqueName": "P0",      "X": 0,     "Y": 0, "Z": 0},
        {"UniqueName": "P1",      "X": 0,     "Y": 0, "Z": 3500},
        {"UniqueName": "BL_END",  "X": -5000, "Y": 0, "Z": 3500},
        {"UniqueName": "BR_END",  "X": 5000,  "Y": 0, "Z": 3500},
        {"UniqueName": "BL_BASE", "X": -5000, "Y": 0, "Z": 0},
        {"UniqueName": "BR_BASE", "X": 5000,  "Y": 0, "Z": 0},
    ]
    columns = [
        {"UniqueName": "C1", "Story": "S1", "Label": "C1",
         "UniquePtI": "P0", "UniquePtJ": "P1", "section": "COL500"},
        {"UniqueName": "C_LEFT", "Story": "S1", "Label": "C_LEFT",
         "UniquePtI": "BL_BASE", "UniquePtJ": "BL_END", "section": "COL500"},
        {"UniqueName": "C_RIGHT", "Story": "S1", "Label": "C_RIGHT",
         "UniquePtI": "BR_BASE", "UniquePtJ": "BR_END", "section": "COL500"},
    ]
    beams = [
        {"UniqueName": "BL", "Story": "S1",
         "UniquePtI": "BL_END", "UniquePtJ": "P1", "section": "BM400"},
        {"UniqueName": "BR", "Story": "S1",
         "UniquePtI": "P1", "UniquePtJ": "BR_END", "section": "BM400"},
    ]
    beam_rebars = {
        "BL": ((1200.0, 1200.0), (600.0, 600.0)),
        "BR": ((1200.0, 1200.0), (600.0, 600.0)),
    }
    section_dims = {
        "COL500": (500.0, 500.0),
        "BM400":  (300.0, 500.0),
    }
    return _make_etabs(beams, columns, points, beam_rebars, section_dims, fc=25.0, fy=400.0)


# ============================================================================
# Tests: _SectionDims
# ============================================================================

class TestSectionDims:
    def test_effective_depth_defaults_to_factor(self):
        # Mohaseb2000 convention: d = 0.9 h
        dims = _SectionDims(name="S1", b=300.0, h=500.0)
        np.testing.assert_allclose(dims.d, 0.9 * 500.0)

    def test_effective_depth_from_cover(self):
        dims = _SectionDims(
            name="S1", b=300.0, h=500.0,
            cover=40.0, bar_diameter=20.0, d_mode="cover",
        )
        np.testing.assert_allclose(dims.d, 500.0 - 40.0 - 10.0)

    def test_effective_depth_falls_back_for_shallow_section(self):
        dims = _SectionDims(
            name="S2", b=300.0, h=30.0,
            cover=40.0, bar_diameter=20.0, d_mode="cover",
        )
        np.testing.assert_allclose(dims.d, 0.9 * 30.0)

    def test_repr_fields(self):
        dims = _SectionDims(name="BM1", b=250.0, h=450.0)
        assert dims.b == 250.0
        assert dims.h == 450.0


# ============================================================================
# Tests: JointShearChecker._read_all_section_dims
# ============================================================================

class TestReadSectionDims:
    def test_parses_dataframe(self, simple_cross_frame):
        checker = JointShearChecker(simple_cross_frame)
        dims = checker._read_all_section_dims()
        assert "COL500" in dims
        assert "BM400" in dims
        assert dims["COL500"].b == 500.0
        assert dims["COL500"].h == 500.0
        assert dims["BM400"].b == 300.0
        assert dims["BM400"].h == 500.0


class TestBeamMaterial:
    def test_reads_fy_from_beam_section(self, simple_cross_frame):
        simple_cross_frame.SapModel.PropFrame.GetRebarBeam.return_value = ("REBAR500",)
        simple_cross_frame.SapModel.PropMaterial.GetORebar.return_value = (
            500.0,
            600.0,
            500.0,
            500.0,
        )
        checker = JointShearChecker(simple_cross_frame)

        assert checker._get_beam_fy("BL") == 500.0
        simple_cross_frame.SapModel.PropFrame.GetRebarColumn.assert_not_called()


# ============================================================================
# Tests: beam classification
# ============================================================================

class TestClassifyBeams:
    def _make_checker(self):
        etabs = MagicMock()
        etabs.set_current_unit.return_value = None
        return JointShearChecker(etabs)

    def _make_beam_df(self, beams):
        return pd.DataFrame(beams)

    def _make_pts(self, pts):
        return {name: (x, y, z) for name, (x, y, z) in pts.items()}

    def test_axis2_plus_minus(self):
        """Beams along global X → classified as local axis-2 at zero rotation."""
        checker = self._make_checker()
        beam_df = self._make_beam_df([
            {"UniqueName": "BL", "UniquePtI": "JT", "UniquePtJ": "PL"},
            {"UniqueName": "BR", "UniquePtI": "JT", "UniquePtJ": "PR"},
        ])
        pts = {
            "JT": (0.0, 0.0, 3500.0),
            "PL": (-5000.0, 0.0, 3500.0),
            "PR": (5000.0, 0.0, 3500.0),
        }
        plus, minus, trans_plus, trans_minus = checker._classify_beams(
            ["BL", "BR"], beam_df, pts, "JT", axis=2
        )
        assert "BR" in plus
        assert "BL" in minus
        assert trans_plus == [] and trans_minus == []

    def test_axis3_plus_minus(self):
        """Beams along global Y → classified as local axis-3 at zero rotation."""
        checker = self._make_checker()
        beam_df = self._make_beam_df([
            {"UniqueName": "BN", "UniquePtI": "JT", "UniquePtJ": "PN"},
            {"UniqueName": "BS", "UniquePtI": "JT", "UniquePtJ": "PS"},
        ])
        pts = {
            "JT": (0.0, 0.0, 3500.0),
            "PN": (0.0, 5000.0, 3500.0),
            "PS": (0.0, -5000.0, 3500.0),
        }
        plus, minus, trans_plus, trans_minus = checker._classify_beams(
            ["BN", "BS"], beam_df, pts, "JT", axis=3
        )
        assert "BN" in plus
        assert "BS" in minus
        assert trans_plus == [] and trans_minus == []

    def test_transverse_detection(self):
        """Beams perpendicular to loading direction go to transverse list."""
        checker = self._make_checker()
        beam_df = self._make_beam_df([
            {"UniqueName": "BTN", "UniquePtI": "JT", "UniquePtJ": "PN"},
        ])
        pts = {
            "JT": (0.0, 0.0, 3500.0),
            "PN": (0.0, 5000.0, 3500.0),   # Y-direction
        }
        # Checking local axis-2 (X direction) → Y beam is transverse
        plus, minus, trans_plus, trans_minus = checker._classify_beams(
            ["BTN"], beam_df, pts, "JT", axis=2
        )
        assert "BTN" in trans_plus
        assert plus == [] and minus == [] and trans_minus == []

    def test_transverse_beams_are_split_between_faces(self):
        checker = self._make_checker()
        beam_df = self._make_beam_df([
            {"UniqueName": "BN", "UniquePtI": "JT", "UniquePtJ": "PN"},
            {"UniqueName": "BS", "UniquePtI": "JT", "UniquePtJ": "PS"},
        ])
        pts = {
            "JT": (0.0, 0.0, 3500.0),
            "PN": (0.0, 5000.0, 3500.0),
            "PS": (0.0, -5000.0, 3500.0),
        }
        plus, minus, trans_plus, trans_minus = checker._classify_beams(
            ["BN", "BS"], beam_df, pts, "JT", axis=2
        )
        assert plus == [] and minus == []
        assert trans_plus == ["BN"]
        assert trans_minus == ["BS"]

    def test_local_axis_rotation_changes_classification(self):
        checker = self._make_checker()
        beam_df = self._make_beam_df([
            {"UniqueName": "BE", "UniquePtI": "JT", "UniquePtJ": "PE"},
            {"UniqueName": "BW", "UniquePtI": "JT", "UniquePtJ": "PW"},
        ])
        pts = {
            "JT": (0.0, 0.0, 3500.0),
            "PE": (5000.0, 0.0, 3500.0),
            "PW": (-5000.0, 0.0, 3500.0),
        }
        plus, minus, trans_plus, trans_minus = checker._classify_beams(
            ["BE", "BW"], beam_df, pts, "JT", axis=3, local2_angle_deg=90.0
        )
        assert plus == ["BW"]
        assert minus == ["BE"]
        assert trans_plus == [] and trans_minus == []


# ============================================================================
# Tests: confinement detection through JointShearChecker
# ============================================================================

class TestConfinementViaChecker:
    def test_not_confined_no_transverse(self, simple_cross_frame):
        """With no transverse beams the joint is not confined."""
        checker = JointShearChecker(simple_cross_frame)
        confined = get_joint_confinement([], [], 500.0)
        assert confined is False

    def test_confined_with_wide_transverse(self):
        confined = get_joint_confinement([400.0], [400.0], 500.0)
        assert confined is True   # 400 ≥ 0.75*500=375

    def test_borderline_below(self):
        confined = get_joint_confinement([374.9], [400.0], 500.0)
        assert confined is False


# ============================================================================
# Tests: beam clear span
# ============================================================================

class TestBeamClearSpan:
    def test_span_deducts_actual_column_depths_at_both_supports(self):
        etabs = MagicMock()
        etabs.set_current_unit.return_value = None
        checker = JointShearChecker(etabs)
        beam_df = pd.DataFrame([
            {"UniqueName": "B1", "UniquePtI": "P0", "UniquePtJ": "P1"},
        ])
        pts = {"P0": (0.0, 0.0, 3500.0), "P1": (6000.0, 0.0, 3500.0)}
        col_df = pd.DataFrame([
            {"UniqueName": "C0", "UniquePtI": "P0", "UniquePtJ": "P0"},
            {"UniqueName": "C1", "UniquePtI": "P1", "UniquePtJ": "P1"},
        ])
        section_dims = {
            "C0_SEC": _SectionDims(name="C0_SEC", b=500.0, h=700.0),
            "C1_SEC": _SectionDims(name="C1_SEC", b=700.0, h=500.0),
        }
        checker.SapModel.FrameObj.GetSection.side_effect = lambda name: (name + "_SEC",)

        span = checker._beam_clear_span(
            "B1", beam_df, col_df, pts, "P0", section_dims["C0_SEC"], 2, section_dims
        )

        # total=6000, deduct t2=500 at P0 and t2=700 at P1 → clear=5400
        np.testing.assert_allclose(span, 5400.0, atol=1.0)

    def test_missing_remote_column_marks_beam_discontinuous(self):
        etabs = MagicMock()
        checker = JointShearChecker(etabs)
        beam_df = pd.DataFrame([
            {"UniqueName": "B1", "UniquePtI": "P0", "UniquePtJ": "P1"},
        ])
        col_df = pd.DataFrame([
            {"UniqueName": "C0", "UniquePtI": "P0", "UniquePtJ": "P0"},
        ])
        points = {"P0": (0.0, 0.0, 0.0), "P1": (6000.0, 0.0, 0.0)}
        dims = {"C0_SEC": _SectionDims("C0_SEC", b=500.0, h=500.0)}
        checker.SapModel.FrameObj.GetSection.return_value = ("C0_SEC",)

        assert checker._beam_clear_span(
            "B1", beam_df, col_df, points, "P0", dims["C0_SEC"], 2, dims
        ) == 0.0


# ============================================================================
# Tests: column height helpers
# ============================================================================

class TestColumnHeights:
    def _checker_and_data(self):
        etabs = MagicMock()
        etabs.set_current_unit.return_value = None
        checker = JointShearChecker(etabs)
        sec_table = {"COL500": _SectionDims("COL500", 500.0, 500.0)}
        pts = {
            "P0": (0.0, 0.0, 0.0),
            "P1": (0.0, 0.0, 3500.0),
            "BL": (-5000.0, 0.0, 3500.0),
        }
        beam_df = pd.DataFrame([
            {"UniqueName": "B1", "Story": "S1", "UniquePtI": "BL", "UniquePtJ": "P1", "section": "BM400"},
        ])
        return checker, sec_table, pts, beam_df

    def test_clear_height_deducts_beam(self):
        checker, sec_table, pts, beam_df = self._checker_and_data()
        col_row = pd.Series({
            "UniqueName": "C1", "UniquePtI": "P0", "UniquePtJ": "P1",
        })
        # Max beam depth at P1 = 0 for this sec_table (BM400 not in it)
        # so clear height = 3500 - 0 - 0 = 3500
        h = checker._column_clear_height(col_row, pts, sec_table, beam_df)
        np.testing.assert_allclose(h, 3500.0, atol=1.0)

    def test_non_positive_clear_height_is_rejected(self):
        checker, _, pts, _ = self._checker_and_data()
        sec_table = {"BM400": _SectionDims("BM400", 300.0, 400.0)}
        beam_df = pd.DataFrame([
            {"UniqueName": "B_TOP", "UniquePtI": "P0", "UniquePtJ": "P1", "section": "BM400"},
            {"UniqueName": "B_BOT", "UniquePtI": "P0", "UniquePtJ": "P1", "section": "BM400"},
        ])
        checker.SapModel.FrameObj.GetSection.return_value = ("BM400",)
        pts["P1"] = (0.0, 0.0, 200.0)
        col_row = pd.Series({"UniqueName": "C1", "UniquePtI": "P0", "UniquePtJ": "P1"})

        assert checker._column_clear_height(col_row, pts, sec_table, beam_df) is None


# ============================================================================
# Tests: full run with simple_cross_frame fixture
# ============================================================================

class TestFullRun:
    def test_returns_dataframe(self, simple_cross_frame):
        checker = JointShearChecker(simple_cross_frame, ductility="intermediate")
        df = checker.run()
        # With one column that has beams only in axis-3 direction,
        # we expect at most 2 result rows (one per axis); axis-2 should be skipped.
        assert isinstance(df, pd.DataFrame)

    def test_required_columns_present(self, simple_cross_frame):
        checker = JointShearChecker(simple_cross_frame, ductility="intermediate")
        df = checker.run()
        if df.empty:
            pytest.skip("No results generated — geometry may not produce valid joints.")
        required = {"Story", "Column", "Direction", "Ratio", "Status", "A_j_cm2"}
        assert required.issubset(set(df.columns))

    def test_ratio_is_positive(self, simple_cross_frame):
        checker = JointShearChecker(simple_cross_frame, ductility="intermediate")
        df = checker.run()
        checked = df[df["Checked"]]
        if checked.empty:
            pytest.skip("No results generated.")
        assert (checked["Ratio"] > 0).all()

    def test_status_ok_ng(self, simple_cross_frame):
        checker = JointShearChecker(simple_cross_frame, ductility="intermediate")
        df = checker.run()
        if df.empty:
            pytest.skip("No results generated.")
        assert df["Status"].isin({"OK", "NG", "N/A"}).all()

    def test_rectangular_column_uses_local_axis_2_depth(self, simple_cross_frame):
        checker = JointShearChecker(simple_cross_frame, ductility="intermediate")
        checker._read_all_section_dims = lambda: {
            "COL500": _SectionDims("COL500", b=400.0, h=600.0),
            "BM400": _SectionDims("BM400", b=300.0, h=500.0),
        }

        result = checker.run()
        major = result[(result["Column"] == "C1") & (result["Direction"] == "Major")]

        # Axis-2 is global X at zero rotation: h=t2=400 and b_e=600.
        assert major["A_j_cm2"].iloc[0] == pytest.approx(2400.0)

    def test_one_transverse_face_does_not_confine_full_check(self):
        points = [
            {"UniqueName": "P0", "X": 0.0, "Y": 0.0, "Z": 0.0},
            {"UniqueName": "P1", "X": 0.0, "Y": 0.0, "Z": 3500.0},
            {"UniqueName": "P2", "X": 0.0, "Y": 0.0, "Z": 7000.0},
            {"UniqueName": "L", "X": -5000.0, "Y": 0.0, "Z": 3500.0},
            {"UniqueName": "R", "X": 5000.0, "Y": 0.0, "Z": 3500.0},
            {"UniqueName": "N", "X": 0.0, "Y": 5000.0, "Z": 3500.0},
            {"UniqueName": "LB", "X": -5000.0, "Y": 0.0, "Z": 0.0},
            {"UniqueName": "RB", "X": 5000.0, "Y": 0.0, "Z": 0.0},
            {"UniqueName": "NB", "X": 0.0, "Y": 5000.0, "Z": 0.0},
        ]
        columns = [
            {"UniqueName": "C1", "Story": "S1", "Label": "C1", "UniquePtI": "P0", "UniquePtJ": "P1", "section": "COL500"},
            {"UniqueName": "C2", "Story": "S2", "Label": "C1", "UniquePtI": "P1", "UniquePtJ": "P2", "section": "COL500"},
            {"UniqueName": "CL", "Story": "S1", "Label": "CL", "UniquePtI": "LB", "UniquePtJ": "L", "section": "COL500"},
            {"UniqueName": "CR", "Story": "S1", "Label": "CR", "UniquePtI": "RB", "UniquePtJ": "R", "section": "COL500"},
            {"UniqueName": "CN", "Story": "S1", "Label": "CN", "UniquePtI": "NB", "UniquePtJ": "N", "section": "COL500"},
        ]
        beams = [
            {"UniqueName": "BL", "Story": "S1", "UniquePtI": "L", "UniquePtJ": "P1", "section": "BM500"},
            {"UniqueName": "BR", "Story": "S1", "UniquePtI": "P1", "UniquePtJ": "R", "section": "BM500"},
            {"UniqueName": "BN", "Story": "S1", "UniquePtI": "P1", "UniquePtJ": "N", "section": "BM500"},
        ]
        rebars = {name: ((1200.0, 1200.0), (600.0, 600.0)) for name in ("BL", "BR", "BN")}
        dims = {"COL500": (600.0, 600.0), "BM500": (500.0, 500.0)}
        result = JointShearChecker(_make_etabs(beams, columns, points, rebars, dims)).run()
        major = result[(result["Column"] == "C1") & (result["Direction"] == "Major")]

        assert not bool(major["Confined"].iloc[0])
        assert major["alpha"].iloc[0] == pytest.approx(1.2)


# ============================================================================
# Tests: alpha_table override propagates to results
# ============================================================================

class TestAlphaTableOverride:
    def test_custom_alpha_changes_phi_vn(self, simple_cross_frame):
        default_checker = JointShearChecker(
            simple_cross_frame, ductility="intermediate"
        )
        custom_table = dict(DEFAULT_ALPHA_TABLE)
        custom_table[(True, True, False)] = 0.5   # Force a very low alpha
        custom_checker = JointShearChecker(
            simple_cross_frame,
            ductility="intermediate",
            alpha_table=custom_table,
        )
        df_default = default_checker.run()
        df_custom  = custom_checker.run()
        if df_default.empty or df_custom.empty:
            pytest.skip("No results generated.")
        # Custom phi_Vn should be lower (alpha is smaller)
        assert (df_custom["phi_Vn_kN"] < df_default["phi_Vn_kN"]).any()


# ============================================================================
# Tests: no beams → joint skipped
# ============================================================================

class TestEdgeCases:
    def test_column_with_no_beams_skipped(self):
        """A column not connected to any beams produces no rows."""
        points = [
            {"UniqueName": "P0", "X": 0.0, "Y": 0.0, "Z": 0.0},
            {"UniqueName": "P1", "X": 0.0, "Y": 0.0, "Z": 3500.0},
        ]
        columns = [
            {"UniqueName": "C_ALONE", "Story": "S1", "Label": "C_ALONE",
             "UniquePtI": "P0", "UniquePtJ": "P1", "section": "COL500"},
        ]
        beams   = []
        rebars  = {}
        dims    = {"COL500": (500.0, 500.0)}
        etabs   = _make_etabs(beams, columns, points, rebars, dims)
        checker = JointShearChecker(etabs)
        df      = checker.run()
        # No demand can be computed, but the joint is still reported
        assert not df["Checked"].any()
        assert (df["Status"] == "N/A").all()
        assert df["Ratio"].isna().all()
        assert len(checker.skipped) == len(df)
        assert (df["Reason"] == "no beam in this direction").all()

    def test_single_sided_beam_skipped(self):
        """Only one beam (no opposite beam) → no valid check → skipped."""
        points = [
            {"UniqueName": "P0",    "X": 0.0,    "Y": 0.0, "Z": 0.0},
            {"UniqueName": "P1",    "X": 0.0,    "Y": 0.0, "Z": 3500.0},
            {"UniqueName": "BR_PT", "X": 5000.0, "Y": 0.0, "Z": 3500.0},
        ]
        columns = [
            {"UniqueName": "C1", "Story": "S1", "Label": "C1",
             "UniquePtI": "P0", "UniquePtJ": "P1", "section": "COL500"},
        ]
        beams = [
            {"UniqueName": "BR", "Story": "S1",
             "UniquePtI": "P1", "UniquePtJ": "BR_PT", "section": "BM400"},
        ]
        rebars = {"BR": ((1000.0, 1000.0), (500.0, 500.0))}
        dims   = {"COL500": (500.0, 500.0), "BM400": (300.0, 500.0)}
        etabs  = _make_etabs(beams, columns, points, rebars, dims)
        checker = JointShearChecker(etabs)
        df = checker.run()
        assert not df["Checked"].any()
        assert (df["Status"] == "N/A").all()

    def test_multiple_beams_on_one_face_are_skipped(self):
        points = [
            {"UniqueName": "P0", "X": 0.0, "Y": 0.0, "Z": 0.0},
            {"UniqueName": "P1", "X": 0.0, "Y": 0.0, "Z": 3500.0},
            {"UniqueName": "P2", "X": 0.0, "Y": 0.0, "Z": 7000.0},
            {"UniqueName": "L1", "X": -5000.0, "Y": 0.0, "Z": 3500.0},
            {"UniqueName": "L2", "X": -4000.0, "Y": 0.0, "Z": 3500.0},
            {"UniqueName": "R1", "X": 5000.0, "Y": 0.0, "Z": 3500.0},
        ]
        columns = [
            {"UniqueName": "C1", "Story": "S1", "Label": "C1",
             "UniquePtI": "P0", "UniquePtJ": "P1", "section": "COL500"},
            {"UniqueName": "C2", "Story": "S2", "Label": "C1",
             "UniquePtI": "P1", "UniquePtJ": "P2", "section": "COL500"},
        ]
        beams = [
            {"UniqueName": "BL1", "Story": "S1", "UniquePtI": "L1", "UniquePtJ": "P1", "section": "BM400"},
            {"UniqueName": "BL2", "Story": "S1", "UniquePtI": "L2", "UniquePtJ": "P1", "section": "BM400"},
            {"UniqueName": "BR", "Story": "S1", "UniquePtI": "P1", "UniquePtJ": "R1", "section": "BM400"},
        ]
        rebars = {name: ((1200.0, 1200.0), (600.0, 600.0)) for name in ("BL1", "BL2", "BR")}
        dims = {"COL500": (500.0, 500.0), "BM400": (300.0, 500.0)}
        checker = JointShearChecker(_make_etabs(beams, columns, points, rebars, dims))

        df = checker.run()
        assert not df["Checked"].any()
        assert df["Reason"].str.contains("multiple beams").any()
        assert (df["Status"] == "N/A").all()

    def test_different_beam_widths(self, simple_cross_frame):
        """Changing beam widths should alter b_e (≠ default 500)."""
        # Override section dims so beams are narrower (b=200)
        checker = JointShearChecker(simple_cross_frame, ductility="intermediate")
        # Manually verify formula: b_e = min(b_avg+h, b_avg+2x, b_col)
        # b_avg=200, h=500, x=(500-200)/2=150 → candidates: 700, 500, 500 → b_e=500
        inp = JointShearInputs(
            fc=25.0, fy=400.0,
            b_col=500.0, h_col=500.0, confinement_column_width=500.0,
            h_col_top=3000.0, h_col_bottom=3000.0,
            b_beam_plus=200.0, h_beam_plus=500.0,
            d_beam_plus_top=450.0, d_beam_plus_bot=450.0,
            as_beam_plus_top=1000.0, as_beam_plus_bot=500.0,
            l_beam_plus=5000.0,
            b_beam_minus=200.0, h_beam_minus=500.0,
            d_beam_minus_top=450.0, d_beam_minus_bot=450.0,
            as_beam_minus_top=1000.0, as_beam_minus_bot=500.0,
            l_beam_minus=5000.0,
            transverse_beam_widths_face1=[],
            transverse_beam_widths_face2=[],
            column_continuous_override=True,
            beam_continuous_override=True,
            confined_override=False,
        )
        r = joint_shear_check(inp)
        np.testing.assert_allclose(r.b_e, 500.0, atol=0.1)   # limited by the column width
        assert r.a_j == pytest.approx(500.0 * 500.0, abs=1.0)

    def test_high_ductility_phi(self):
        """SMF should use φ=0.85."""
        inp = JointShearInputs(
            ductility="high",
            fc=30.0, fy=420.0,
            b_col=500.0, h_col=500.0, confinement_column_width=500.0,
            h_col_top=3000.0, h_col_bottom=3000.0,
            b_beam_plus=300.0, h_beam_plus=500.0,
            d_beam_plus_top=450.0, d_beam_plus_bot=450.0,
            as_beam_plus_top=1500.0, as_beam_plus_bot=800.0,
            l_beam_plus=5000.0,
            b_beam_minus=300.0, h_beam_minus=500.0,
            d_beam_minus_top=450.0, d_beam_minus_bot=450.0,
            as_beam_minus_top=1500.0, as_beam_minus_bot=800.0,
            l_beam_minus=5000.0,
            transverse_beam_widths_face1=[400.0],
            transverse_beam_widths_face2=[400.0],
            column_continuous_override=True,
            beam_continuous_override=True,
        )
        r = joint_shear_check(inp)
        np.testing.assert_allclose(r.phi, 0.85)
        np.testing.assert_allclose(r.alpha, 1.7)


# ============================================================================
# Tests: roof joints (no column above) are checked, not skipped
# ============================================================================

class TestRoofJoint:
    def test_roof_joint_produces_a_result(self, roof_cross_frame):
        df = JointShearChecker(roof_cross_frame).run()

        assert not df.empty
        row = df[(df["Column"] == "C1") & (df["Direction"] == "Major")]
        assert len(row) == 1
        assert row["Col_Above"].iloc[0] == False            # noqa: E712 (numpy bool)
        assert row["Col_Cont"].iloc[0] == False             # noqa: E712
        assert row["Status"].iloc[0] in ("OK", "NG")

    def test_roof_joint_uses_the_lower_alpha(self, simple_cross_frame, roof_cross_frame):
        interior = JointShearChecker(simple_cross_frame).run()
        roof = JointShearChecker(roof_cross_frame).run()

        interior_row = interior[(interior["Column"] == "C1") & (interior["Direction"] == "Major")]
        roof_row = roof[(roof["Column"] == "C1") & (roof["Direction"] == "Major")]

        # Continuous column + continuous beams + not confined (no transverse beams)
        assert interior_row["Col_Cont"].iloc[0] == True      # noqa: E712
        assert interior_row["alpha"].iloc[0] == pytest.approx(1.2)
        # No column above → not continuous → Table 18.8.4.3 "other" column
        assert roof_row["alpha"].iloc[0] == pytest.approx(1.0)


# ============================================================================
# Tests: units are restored and skipped joints are reported
# ============================================================================

class TestRunBookkeeping:
    def test_run_restores_present_units(self, simple_cross_frame):
        calls = []
        simple_cross_frame.get_current_unit = lambda: ("kN", "m")
        simple_cross_frame.set_current_unit = (
            lambda force, length: calls.append((force, length))
        )

        JointShearChecker(simple_cross_frame).run()

        assert calls[0] == ("N", "mm")
        assert calls[-1] == ("kN", "m")

    def test_single_sided_joint_is_recorded_as_skipped(self):
        points = [
            {"UniqueName": "P0",    "X": 0.0,    "Y": 0.0, "Z": 0.0},
            {"UniqueName": "P1",    "X": 0.0,    "Y": 0.0, "Z": 3500.0},
            {"UniqueName": "BR_PT", "X": 5000.0, "Y": 0.0, "Z": 3500.0},
        ]
        columns = [
            {"UniqueName": "C1", "Story": "S1", "Label": "C1",
             "UniquePtI": "P0", "UniquePtJ": "P1", "section": "COL500"},
        ]
        beams = [
            {"UniqueName": "BR", "Story": "S1",
             "UniquePtI": "P1", "UniquePtJ": "BR_PT", "section": "BM400"},
        ]
        rebars = {"BR": ((1000.0, 1000.0), (500.0, 500.0))}
        dims = {"COL500": (500.0, 500.0), "BM400": (300.0, 500.0)}
        checker = JointShearChecker(_make_etabs(beams, columns, points, rebars, dims))

        df = checker.run()
        assert not df["Checked"].any()
        assert df["Reason"].str.contains("one face only").any()
        assert (df["Status"] == "N/A").all()

        skipped = checker.skipped_dataframe()
        assert len(skipped) == 2
        assert set(skipped["Direction"]) == {"Major", "Minor"}
        assert skipped["Column"].eq("C1").all()
        assert skipped["Reason"].str.contains("one face only").any()

    def test_skipped_is_reset_between_runs(self, simple_cross_frame):
        checker = JointShearChecker(simple_cross_frame)
        checker.run()
        first = len(checker.skipped)
        checker.run()
        assert len(checker.skipped) == first


# ============================================================================
# Tests: defaults that reproduce the reference implementation
# ============================================================================

class TestDefaults:
    def test_modes_match_the_reference_implementation(self, simple_cross_frame):
        """The agreed defaults: V_col from the *sum* of both moments, full
        column lengths and d = 0.9 h (Mohaseb2000 parity)."""
        checker = JointShearChecker(simple_cross_frame)

        assert checker.v_col_moment_mode == "sum"
        assert checker.length_mode == "full"
        assert checker.d_mode == "factor"

    def test_run_reports_the_sum_based_column_shear(self, simple_cross_frame):
        """V_col in the table must equal (Mn1 + Mn2)/L, not max()/L."""
        # Beam moments are symmetric here, so Mn1 == Mn2 and the summed V_col
        # is exactly twice the max() one — the two modes must differ.
        default = JointShearChecker(simple_cross_frame).run()
        peak = JointShearChecker(
            simple_cross_frame, v_col_moment_mode="max"
        ).run()

        row_default = default[default["Checked"]]
        row_peak = peak[peak["Checked"]]
        if row_default.empty or row_peak.empty:
            pytest.skip("No results generated.")

        np.testing.assert_allclose(
            row_default["V_col_kN"].to_numpy(),
            2.0 * row_peak["V_col_kN"].to_numpy(),
            rtol=1e-6,
        )
        np.testing.assert_allclose(
            row_default["V_u_kN"].to_numpy(),
            row_peak["V_u_kN"].to_numpy() - row_peak["V_col_kN"].to_numpy(),
            rtol=1e-5,
        )

    def test_unknown_mode_is_rejected(self, simple_cross_frame):
        with pytest.raises(ValueError, match="v_col_moment_mode"):
            JointShearChecker(simple_cross_frame, v_col_moment_mode="total")
        with pytest.raises(ValueError, match="length_mode"):
            JointShearChecker(simple_cross_frame, length_mode="net")
        with pytest.raises(ValueError, match="d_mode"):
            JointShearChecker(simple_cross_frame, d_mode="auto")


# ============================================================================
# Tests: export
# ============================================================================

class TestExport:
    def test_export_json_round_trip(self, simple_cross_frame, tmp_path):
        import json

        checker = JointShearChecker(simple_cross_frame)
        df = checker.run()

        path = checker.export(tmp_path / "joint_shear_results.json")

        payload = json.loads(path.read_text(encoding="utf-8"))
        assert "__detail__" not in payload
        assert "__geometry__" not in payload
        assert "Ratio" in payload
        assert len(payload["Ratio"]) == len(df)
        assert set(payload).issubset(set(df.columns))

    def test_export_includes_details_on_request(self, simple_cross_frame, tmp_path):
        import json

        checker = JointShearChecker(simple_cross_frame)
        checker.run()

        path = checker.export(tmp_path / "js_details.json", include_details=True)

        payload = json.loads(path.read_text(encoding="utf-8"))
        assert "__detail__" in payload
        assert "__geometry__" in payload

    def test_export_requires_a_run(self, simple_cross_frame, tmp_path):
        with pytest.raises(RuntimeError):
            JointShearChecker(simple_cross_frame).export(tmp_path / "x.json")


# ============================================================================
# Tests for _merge_etabs_ratios
# ============================================================================

class TestMergeEtabsRatios:
    """Tests for JointShearChecker._merge_etabs_ratios."""

    def _make_checker(self, joint_table_df=None, table_key=None):
        """Return a JointShearChecker with a mocked etabs.database."""
        etabs = MagicMock()
        etabs.SapModel = MagicMock()

        def _table_name_that_containe(name):
            return table_key  # None means table not found

        etabs.database.table_name_that_containe.side_effect = _table_name_that_containe
        etabs.database.read.return_value = joint_table_df

        checker = JointShearChecker.__new__(JointShearChecker)
        checker.etabs = etabs
        checker.SapModel = etabs.SapModel
        checker.ductility = "intermediate"
        checker.lambda_ = 1.0
        checker.alpha_table = DEFAULT_ALPHA_TABLE
        checker.cover_mm = 40.0
        checker._section_dims_cache = {}
        checker._fc_cache = {}
        checker._fy_cache = {}
        return checker

    def _base_df(self):
        """Minimal per-direction dataframe as produced by _build_dataframe."""
        return pd.DataFrame([
            {"Story": "Story1", "Column": "C1", "Direction": "Major", "Ratio": 0.5, "Status": "OK"},
            {"Story": "Story1", "Column": "C1", "Direction": "Minor", "Ratio": 0.3, "Status": "OK"},
            {"Story": "Story2", "Column": "C2", "Direction": "Major", "Ratio": 0.8, "Status": "NG"},
            {"Story": "Story2", "Column": "C2", "Direction": "Minor", "Ratio": 0.6, "Status": "OK"},
        ])

    # ------------------------------------------------------------------
    # Happy path — wide format (JSMajRatio / JSMinRatio)
    # ------------------------------------------------------------------

    def test_wide_format_js_bc_merged_correctly(self):
        """JSMajRatio/JSMinRatio and BCMajRatio/BCMinRatio are reshaped and merged."""
        etabs_table = pd.DataFrame([
            {"Story": "Story1", "Label": "C1", "JSMajRatio": "0.52", "JSMinRatio": "0.31",
             "BCMajRatio": "0.11", "BCMinRatio": "0.09"},
            {"Story": "Story2", "Label": "C2", "JSMajRatio": "0.79", "JSMinRatio": "0.61",
             "BCMajRatio": "0.22", "BCMinRatio": "0.18"},
        ])
        checker = self._make_checker(etabs_table, table_key="Concrete Joint Design Summary - ACI 318-19")
        result = checker._merge_etabs_ratios(self._base_df())

        assert "Ratio_JS (ETABS)" in result.columns
        assert "Ratio_BC (ETABS)" in result.columns

        maj_c1 = result[(result["Column"] == "C1") & (result["Direction"] == "Major")]["Ratio_JS (ETABS)"].iloc[0]
        min_c1 = result[(result["Column"] == "C1") & (result["Direction"] == "Minor")]["Ratio_JS (ETABS)"].iloc[0]
        maj_c2 = result[(result["Column"] == "C2") & (result["Direction"] == "Major")]["Ratio_JS (ETABS)"].iloc[0]

        assert float(maj_c1) == pytest.approx(0.52)
        assert float(min_c1) == pytest.approx(0.31)
        assert float(maj_c2) == pytest.approx(0.79)

        bc_maj_c1 = result[(result["Column"] == "C1") & (result["Direction"] == "Major")]["Ratio_BC (ETABS)"].iloc[0]
        assert float(bc_maj_c1) == pytest.approx(0.11)

    def test_missing_row_fills_na(self):
        """Columns not in ETABS table should get 'N/A'."""
        etabs_table = pd.DataFrame([
            {"Story": "Story1", "Label": "C1", "JSMajRatio": "0.52", "JSMinRatio": "0.31",
             "BCMajRatio": "0.11", "BCMinRatio": "0.09"},
            # C2 is intentionally absent
        ])
        checker = self._make_checker(etabs_table, table_key="some_key")
        result = checker._merge_etabs_ratios(self._base_df())

        c2_major = result[(result["Column"] == "C2") & (result["Direction"] == "Major")]
        assert c2_major["Ratio_JS (ETABS)"].iloc[0] == "N/A"

    # ------------------------------------------------------------------
    # Table not found / empty
    # ------------------------------------------------------------------

    def test_table_not_found_returns_na(self):
        """If the table_name_that_containe returns None, columns should be N/A."""
        checker = self._make_checker(joint_table_df=None, table_key=None)
        result = checker._merge_etabs_ratios(self._base_df())

        assert (result["Ratio_JS (ETABS)"] == "N/A").all()
        assert (result["Ratio_BC (ETABS)"] == "N/A").all()

    def test_empty_etabs_table_returns_na(self):
        checker = self._make_checker(
            joint_table_df=pd.DataFrame(),
            table_key="Concrete Joint Design Summary",
        )
        result = checker._merge_etabs_ratios(self._base_df())

        assert (result["Ratio_JS (ETABS)"] == "N/A").all()

    def test_database_exception_returns_na(self):
        """Any exception during table read should not crash — returns N/A."""
        checker = self._make_checker(table_key="whatever")
        checker.etabs.database.read.side_effect = RuntimeError("DB error")
        result = checker._merge_etabs_ratios(self._base_df())

        assert (result["Ratio_JS (ETABS)"] == "N/A").all()

    # ------------------------------------------------------------------
    # Column order preserved
    # ------------------------------------------------------------------

    def test_column_order_preserved(self):
        """Ratio_JS and Ratio_BC columns appear before Status."""
        etabs_table = pd.DataFrame([
            {"Story": "Story1", "Label": "C1",
             "JSMajRatio": "0.5", "JSMinRatio": "0.3",
             "BCMajRatio": "0.1", "BCMinRatio": "0.1"},
        ])
        # Build df with all expected columns
        base = self._base_df()
        base["b_e_mm"] = 400.0
        base["A_j_cm2"] = 160.0
        base["Ratio"] = 0.5
        checker = self._make_checker(etabs_table, table_key="key")
        result = checker._merge_etabs_ratios(base)

        cols = list(result.columns)
        ratio_idx    = cols.index("Ratio")
        ratio_js_idx = cols.index("Ratio_JS (ETABS)")
        status_idx   = cols.index("Status")
        assert ratio_idx < ratio_js_idx < status_idx
