"""
joint_shear.py
==============
ACI 318-19 §18.8  —  Joint Shear Check for beam-column connections.

This module reads all required data from a live ETABS model and produces a
Pandas DataFrame of joint-shear capacity ratios for every beam-column joint,
in both the major (axis-2) and minor (axis-3) directions.

Units
-----
All internal calculations use N and mm.
ETABS is temporarily switched to (N, mm) when reading geometric data and
(N, mm) when reading design results.

Typical usage
-------------
>>> from etabs_api.joint_shear import JointShearChecker
>>> checker = JointShearChecker(etabs, ductility="intermediate")
>>> df = checker.run()
>>> print(df.to_string())
>>> df.to_excel("joint_shear_results.xlsx", index=False)
"""

from __future__ import annotations

import json
import logging
import math
import warnings
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import pandas as pd

try:
    from .frame_obj_funcs import (
        DEFAULT_ALPHA_TABLE,
        JointShearInputs,
        JointShearResult,
        get_joint_confinement,
        joint_shear_check,
    )
except ImportError:
    from frame_obj_funcs import (   # type: ignore[no-redef]
        DEFAULT_ALPHA_TABLE,
        JointShearInputs,
        JointShearResult,
        get_joint_confinement,
        joint_shear_check,
    )

__all__ = ["JointShearChecker"]

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Named constants
# ---------------------------------------------------------------------------
COVER_DEFAULT_MM: float = 40.0       # clear cover (mm) if not read from section
BEAM_D_FACTOR: float = 0.9           # effective depth d ≈ 0.9 × total depth
CONFINEMENT_RATIO: float = 0.75      # ACI 318-19 §18.8.4.1
ANGLE_TOL_DEG: float = 20.0          # tolerance for classifying beam as axis-2 or axis-3

# Map design orientation integers returned by ETABS
DESIGN_ORIENT_COLUMN = 1
DESIGN_ORIENT_BEAM   = 2


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

@dataclass
class _SectionDims:
    """Cross-section dimensions in mm."""
    name: str
    b: float   # width  (t2 in ETABS) — perpendicular to strong axis
    h: float   # depth  (t3 in ETABS) — along strong axis

    @property
    def d(self) -> float:
        """Approximate effective depth (mm)."""
        return BEAM_D_FACTOR * self.h


@dataclass
class _BeamEndRebars:
    """Design rebar areas at i- and j-ends of a single beam (mm²)."""
    as_top_i: float
    as_bot_i: float
    as_top_j: float
    as_bot_j: float


# ---------------------------------------------------------------------------
# Main class
# ---------------------------------------------------------------------------

class JointShearChecker:
    """
    Read ETABS model data and compute ACI 318-19 §18.8 joint shear ratios.

    Parameters
    ----------
    etabs : EtabsModel
        The connected ``etabs_api`` wrapper instance.
    ductility : str
        ``"intermediate"`` (IMF, φ=0.75, uses Mn) or
        ``"high"``         (SMF, φ=0.85, uses Mpr×1.25).
    lambda_ : float
        Concrete lightweight factor λ (default 1.0 for normal weight).
    alpha_table : dict, optional
        User-supplied alpha table.  Keys are
        ``(col_continuous, beam_continuous, confined)`` → α.
        Falls back to :data:`DEFAULT_ALPHA_TABLE` when ``None``.
    cover_mm : float
        Default concrete clear cover (mm) used when reading is unavailable.
    """

    def __init__(
        self,
        etabs,
        ductility: str = "intermediate",
        lambda_: float = 1.0,
        alpha_table: Optional[dict] = None,
        cover_mm: float = COVER_DEFAULT_MM,
    ) -> None:
        self.etabs = etabs
        self.SapModel = etabs.SapModel
        self.ductility = ductility.lower()
        self.lambda_ = lambda_
        self.alpha_table: dict = alpha_table or DEFAULT_ALPHA_TABLE
        self.cover_mm = cover_mm

        # Caches filled lazily
        self._section_dims_cache: Dict[str, _SectionDims] = {}
        self._fc_cache: Dict[str, float] = {}
        self._beam_fy_cache: Dict[str, float] = {}

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def run(
        self,
        stories: Optional[List[str]] = None,
        columns: Optional[List[str]] = None,
    ) -> pd.DataFrame:
        """
        Run joint shear check for all (or selected) columns.

        Parameters
        ----------
        stories : list of str, optional
            Limit check to these stories.  ``None`` → all stories.
        columns : list of str, optional
            Limit check to these column unique names.  ``None`` → all columns.

        Returns
        -------
        pandas.DataFrame
            One row per column per direction (Major / Minor).
            Columns: Story, Column, Direction, b_e_mm, A_j_cm2,
                     Col_Cont, Beam_Cont, Confined, alpha, phi,
                     V_n_kN, phi_Vn_kN, T1_kN, T2_kN, V_col_kN,
                     V_u_kN, Ratio, Status.
        """
        # ---- ensure design results exist --------------------------------
        self._ensure_designed()

        # ---- switch to N / mm for reading --------------------------------
        self.etabs.set_current_unit("N", "mm")

        # ---- load geometry tables once -----------------------------------
        beam_conn_df   = self._read_beam_connectivity()
        col_conn_df    = self._read_column_connectivity()
        points_df      = self.etabs.database.get_points_connectivity()
        sec_dims_table = self._read_all_section_dims()

        # Build point → XYZ lookup
        pt_xyz: Dict[str, Tuple[float, float, float]] = {
            row["UniqueName"]: (row["X"], row["Y"], row["Z"])
            for _, row in points_df.iterrows()
        }

        # Build point → list[beam_name] lookup
        pt_to_beams: Dict[str, List[str]] = {}
        for _, row in beam_conn_df.iterrows():
            for pt in (row["UniquePtI"], row["UniquePtJ"]):
                pt_to_beams.setdefault(pt, []).append(row["UniqueName"])

        # Filter columns
        col_rows = col_conn_df.copy()
        if stories:
            col_rows = col_rows[col_rows["Story"].isin(stories)]
        if columns:
            col_rows = col_rows[col_rows["UniqueName"].isin(columns)]

        # ---- iterate over columns ----------------------------------------
        rows: List[dict] = []
        for _, col_row in col_rows.iterrows():
            col_name = col_row["UniqueName"]
            story    = col_row.get("Story", "")
            col_label = col_row.get("Label", col_name)

            # The joint we check is the UPPER end of the column (pt_j)
            joint_pt = col_row["UniquePtJ"]

            # Section dims for this column
            col_sec_name = self._get_section_name(col_name)
            if col_sec_name not in sec_dims_table:
                logger.warning("Column %s: section %s dims not found, skipping.", col_name, col_sec_name)
                continue
            col_dims = sec_dims_table[col_sec_name]

            # Column above (for continuity & column shear)
            col_above = self._find_column_above(joint_pt, col_conn_df)
            if col_above is None:
                logger.debug(
                    "Column %s has no column above joint %s; skipping unsupported exterior joint.",
                    col_name,
                    joint_pt,
                )
                continue
            col_below_dims = col_dims
            col_above_dims = sec_dims_table.get(
                self._get_section_name(col_above),
                col_dims,
            )

            # Column clear heights
            h_col_below = self._column_clear_height(col_row, pt_xyz, sec_dims_table, beam_conn_df, end="top")
            h_col_above = self._column_clear_height_above(col_above, pt_xyz, sec_dims_table, beam_conn_df)
            if h_col_below is None or h_col_above is None:
                continue

            # Material
            fc = self._get_fc(col_sec_name)

            # Beams at this joint
            beams_here = pt_to_beams.get(joint_pt, [])

            # Check both axes
            for axis in (2, 3):
                result_row = self._check_joint_axis(
                    col_name=col_name,
                    story=story,
                    col_label=col_label,
                    axis=axis,
                    col_dims=col_dims,
                    col_above_dims=col_above_dims,
                    h_col_below=h_col_below,
                    h_col_above=h_col_above,
                    beams_here=beams_here,
                    sec_dims_table=sec_dims_table,
                    beam_conn_df=beam_conn_df,
                    col_conn_df=col_conn_df,
                    pt_xyz=pt_xyz,
                    joint_pt=joint_pt,
                    fc=fc,
                )
                if result_row is not None:
                    rows.append(result_row)

        df = self._build_dataframe(rows)
        df = self._merge_etabs_ratios(df)
        return df

    # ------------------------------------------------------------------
    # Joint check for one axis
    # ------------------------------------------------------------------

    def _check_joint_axis(
        self,
        col_name: str,
        story: str,
        col_label: str,
        axis: int,
        col_dims: _SectionDims,
        col_above_dims: _SectionDims,
        h_col_below: float,
        h_col_above: float,
        beams_here: List[str],
        sec_dims_table: Dict[str, _SectionDims],
        beam_conn_df: pd.DataFrame,
        col_conn_df: pd.DataFrame,
        pt_xyz: dict,
        joint_pt: str,
        fc: float,
    ) -> Optional[dict]:
        """
        Return a result dict for one column × one axis, or None if skipped.

        axis=2 → checks beams aligned with the local-2 (Y) direction.
        axis=3 → checks beams aligned with the local-3 (X) direction.
        """
        # h_col = column depth in loading direction
        # b_col = column width perpendicular to loading direction
        if axis == 2:
            h_col = col_dims.b       # t2: depth along local-2
            b_col = col_dims.h       # t3: width perpendicular to local-2
            b_col_perp = col_dims.h
        else:  # axis == 3
            h_col = col_dims.h       # t3: depth along local-3
            b_col = col_dims.b       # t2: width perpendicular to local-3
            b_col_perp = col_dims.b

        local2_angle_deg = self._get_column_local2_angle(col_name)

        # Classify beams
        (
            beams_plus,
            beams_minus,
            beams_transverse_plus,
            beams_transverse_minus,
        ) = self._classify_beams(
            beams_here,
            beam_conn_df,
            pt_xyz,
            joint_pt,
            axis,
            local2_angle_deg,
        )

        # Need at least one beam on each side to perform the check
        if not beams_plus or not beams_minus:
            logger.debug(
                "Column %s axis-%d: not enough beams (plus=%d, minus=%d), skipping.",
                col_name, axis, len(beams_plus), len(beams_minus)
            )
            return None
        if len(beams_plus) != 1 or len(beams_minus) != 1:
            logger.warning(
                "Column %s axis-%d has multiple beams on one face (plus=%d, minus=%d); "
                "skipping unsupported joint topology.",
                col_name,
                axis,
                len(beams_plus),
                len(beams_minus),
            )
            return None

        beam_plus_name = beams_plus[0]
        beam_minus_name = beams_minus[0]

        bp_sec   = sec_dims_table.get(self._get_section_name(beam_plus_name))
        bm_sec   = sec_dims_table.get(self._get_section_name(beam_minus_name))
        if bp_sec is None or bm_sec is None:
            return None
        fy_beam_plus = self._get_beam_fy(beam_plus_name)
        fy_beam_minus = self._get_beam_fy(beam_minus_name)
        if fy_beam_plus is None or fy_beam_minus is None:
            return None

        # Rebar at ends
        bp_rebar = self._get_beam_end_rebars(beam_plus_name)
        bm_rebar = self._get_beam_end_rebars(beam_minus_name)
        if bp_rebar is None or bm_rebar is None:
            return None

        # Determine which end of each beam is at the joint
        bp_at_j = self._beam_end_at_joint(beam_plus_name, joint_pt, beam_conn_df)
        bm_at_j = self._beam_end_at_joint(beam_minus_name, joint_pt, beam_conn_df)

        if bp_at_j:   # j-end of beam+ is at joint → beam comes from the right
            as_plus_top = bp_rebar.as_top_j
            as_plus_bot = bp_rebar.as_bot_j
        else:         # i-end at joint → beam extends to the right
            as_plus_top = bp_rebar.as_top_i
            as_plus_bot = bp_rebar.as_bot_i

        if bm_at_j:
            as_minus_top = bm_rebar.as_top_j
            as_minus_bot = bm_rebar.as_bot_j
        else:
            as_minus_top = bm_rebar.as_top_i
            as_minus_bot = bm_rebar.as_bot_i

        # Clear spans for continuity check
        l_plus = self._beam_clear_span(
            beam_plus_name,
            beam_conn_df,
            col_conn_df,
            pt_xyz,
            joint_pt,
            col_dims,
            axis,
            sec_dims_table,
        )
        l_minus = self._beam_clear_span(
            beam_minus_name,
            beam_conn_df,
            col_conn_df,
            pt_xyz,
            joint_pt,
            col_dims,
            axis,
            sec_dims_table,
        )
        if l_plus is None or l_minus is None:
            return None

        # Transverse beams (perpendicular direction)
        trans_face1 = [
            sec_dims_table[self._get_section_name(b)].b
            for b in beams_transverse_plus
            if self._get_section_name(b) in sec_dims_table
        ]
        trans_face2 = [
            sec_dims_table[self._get_section_name(b)].b
            for b in beams_transverse_minus
            if self._get_section_name(b) in sec_dims_table
        ]

        # Build input dataclass
        inp = JointShearInputs(
            ductility=self.ductility,
            fc=fc,
            fy_beam_plus=fy_beam_plus,
            fy_beam_minus=fy_beam_minus,
            lambda_=self.lambda_,
            b_col=b_col,
            h_col=h_col,
            b_col_perp=b_col_perp,
            h_col_top=h_col_above,
            h_col_bottom=h_col_below,
            b_beam_plus=bp_sec.b,
            h_beam_plus=bp_sec.h,
            d_beam_plus_top=bp_sec.d,
            d_beam_plus_bot=bp_sec.d,
            as_beam_plus_top=as_plus_top,
            as_beam_plus_bot=as_plus_bot,
            l_beam_plus=l_plus,
            b_beam_minus=bm_sec.b,
            h_beam_minus=bm_sec.h,
            d_beam_minus_top=bm_sec.d,
            d_beam_minus_bot=bm_sec.d,
            as_beam_minus_top=as_minus_top,
            as_beam_minus_bot=as_minus_bot,
            l_beam_minus=l_minus,
            transverse_beam_widths_face1=trans_face1,
            transverse_beam_widths_face2=trans_face2,
            alpha_table=self.alpha_table,
        )

        result: JointShearResult = joint_shear_check(inp)
        direction = "Major" if axis == 2 else "Minor"

        # ── geometry for plan-view drawing ───────────────────────────
        # Column local-2 angle: angle of local-2 axis measured from global +X
        # (ETABS returns it as degrees; 0° means local-2 points along +X)
        geom_beams: List[dict] = []
        for side, beam_list in [
            ("plus", beams_plus),
            ("minus", beams_minus),
            ("transverse_plus", beams_transverse_plus),
            ("transverse_minus", beams_transverse_minus),
        ]:
            for b in beam_list:
                angle = self._beam_angle_from_joint(b, joint_pt, beam_conn_df, pt_xyz)
                sec_name = self._get_section_name(b)
                dims = sec_dims_table.get(sec_name)
                geom_beams.append({
                    "name": b,
                    "angle_deg": round(angle, 2),
                    "width": dims.b if dims else 300.0,
                    "height": dims.h if dims else 500.0,
                    "side": side,
                })

        geometry = json.dumps({
            "col_b": col_dims.b,
            "col_h": col_dims.h,
            "col_local2_angle_deg": round(local2_angle_deg, 3),
            "direction": direction,
            "beams": geom_beams,
        })

        return {
            "Story": story,
            "Column": col_label,
            "Direction": direction,
            "b_e_mm": round(result.b_e, 1),
            "A_j_cm2": round(result.a_j / 100, 1),
            "Col_Cont": result.column_continuous,
            "Beam_Cont": result.beam_continuous,
            "Confined": result.confined,
            "alpha": result.alpha,
            "phi": result.phi,
            "V_n_kN": round(result.v_n_kn, 2),
            "phi_Vn_kN": round(result.phi_v_n_kn, 2),
            "T1_kN": round(result.t1_kn, 2),
            "T2_kN": round(result.t2_kn, 2),
            "V_col_kN": round(result.v_col_kn, 2),
            "V_u_kN": round(result.v_u_kn, 2),
            "Ratio": round(result.ratio, 3),
            "Status": "OK" if result.passed else "NG",
            "__detail__": result.summary(),
            "__geometry__": geometry,
        }

    # ------------------------------------------------------------------
    # ETABS data readers
    # ------------------------------------------------------------------

    def _ensure_designed(self) -> None:
        """Run analysis + design if results are not yet available."""
        if not self.SapModel.DesignConcrete.GetResultsAvailable():
            logger.info("Design results not available — running analysis and design.")
            self.etabs.run_analysis()
            self.SapModel.DesignConcrete.StartDesign()

    def _read_beam_connectivity(self) -> pd.DataFrame:
        """Return DataFrame with columns [UniqueName, Story, UniquePtI, UniquePtJ]."""
        return self.etabs.database.read(
            "Beam Object Connectivity",
            to_dataframe=True,
            cols=["UniqueName", "Story", "UniquePtI", "UniquePtJ"],
        )

    def _read_column_connectivity(self) -> pd.DataFrame:
        """Return DataFrame with columns [UniqueName, Story, Label, UniquePtI, UniquePtJ]."""
        try:
            return self.etabs.database.read(
                "Column Object Connectivity",
                to_dataframe=True,
                cols=["UniqueName", "Story", "Label", "UniquePtI", "UniquePtJ"],
            )
        except Exception:
            return self.etabs.database.read(
                "Column Object Connectivity",
                to_dataframe=True,
                cols=["UniqueName", "Story", "UniquePtI", "UniquePtJ"],
            )

    def _read_all_section_dims(self) -> Dict[str, _SectionDims]:
        """
        Read concrete rectangular section dims (t3=depth, t2=width) in mm.
        Returns dict: section_name → _SectionDims.
        """
        # Switch to mm before reading
        self.etabs.set_current_unit("N", "mm")
        try:
            df = self.etabs.database.read(
                "Frame Section Property Definitions - Concrete Rectangular",
                to_dataframe=True,
                cols=["Name", "t3", "t2"],
            )
        except Exception as exc:
            logger.warning("Could not read concrete rectangular section table: %s", exc)
            return {}
        result = {}
        for _, row in df.iterrows():
            name = row["Name"]
            try:
                result[name] = _SectionDims(
                    name=name,
                    b=float(row["t2"]),
                    h=float(row["t3"]),
                )
            except (ValueError, TypeError) as exc:
                logger.warning("Section %s: could not parse dims: %s", name, exc)
        return result

    def _get_section_name(self, frame_name: str) -> str:
        """Return the section name assigned to a frame object."""
        return self.SapModel.FrameObj.GetSection(frame_name)[0]

    def _get_fc(self, section_name: str) -> float:
        """Return f'c in MPa for the concrete material of a section."""
        if section_name in self._fc_cache:
            return self._fc_cache[section_name]
        try:
            mat_name = self.SapModel.PropFrame.GetMaterial(section_name)[0]
            self.etabs.set_current_unit("N", "mm")
            fc = self.SapModel.PropMaterial.GetOConcrete(mat_name)[0]
        except Exception as exc:
            logger.warning("Could not read fc for section %s: %s. Using default 25 MPa.", section_name, exc)
            fc = 25.0
        self._fc_cache[section_name] = fc
        return fc

    def _get_beam_fy(self, beam_name: str) -> Optional[float]:
        """Return fy in MPa for the longitudinal rebar assigned to a beam."""
        try:
            section_name = self._get_section_name(beam_name)
            if section_name in self._beam_fy_cache:
                return self._beam_fy_cache[section_name]
            rebar_mat = self.SapModel.PropFrame.GetRebarBeam(section_name)[0]
            self.etabs.set_current_unit("N", "mm")
            fy = self.SapModel.PropMaterial.GetORebar(rebar_mat)[0]
        except Exception as exc:
            logger.warning("Could not read beam fy for %s: %s. Skipping joint check.", beam_name, exc)
            return None
        self._beam_fy_cache[section_name] = float(fy)
        return fy

    def _get_beam_end_rebars(self, beam_name: str) -> Optional[_BeamEndRebars]:
        """
        Return As at i-end and j-end from ETABS concrete design results.

        ``GetSummaryResultsBeam`` indices:
            [0] count, [1] names, [2] distances, [3] combo_top,
            [4] TopArea, [5] combo_bot, [6] BotArea, ...
        Units: current unit (set to N/mm → area in mm²).
        """
        self.etabs.set_current_unit("N", "mm")
        try:
            data = self.SapModel.DesignConcrete.GetSummaryResultsBeam(beam_name)
        except Exception as exc:
            logger.warning("GetSummaryResultsBeam failed for %s: %s", beam_name, exc)
            return None
        top_areas: tuple = data[4]
        bot_areas: tuple = data[6]
        if not top_areas or not bot_areas:
            logger.warning("Beam %s has no design rebar data.", beam_name)
            return None
        return _BeamEndRebars(
            as_top_i=float(top_areas[0]),
            as_bot_i=float(bot_areas[0]),
            as_top_j=float(top_areas[-1]),
            as_bot_j=float(bot_areas[-1]),
        )

    # ------------------------------------------------------------------
    # Geometry helpers
    # ------------------------------------------------------------------

    def _find_column_above(
        self, joint_pt: str, col_conn_df: pd.DataFrame
    ) -> Optional[str]:
        """Return the unique name of the column whose i-end is at ``joint_pt``."""
        mask = col_conn_df["UniquePtI"] == joint_pt
        candidates = col_conn_df.loc[mask, "UniqueName"].tolist()
        return candidates[0] if candidates else None

    def _column_clear_height(
        self,
        col_row: pd.Series,
        pt_xyz: dict,
        sec_dims_table: Dict[str, _SectionDims],
        beam_conn_df: pd.DataFrame,
        end: str = "top",
    ) -> Optional[float]:
        """
        Clear height of a column = total length minus half beam depth at each end.
        Returns length in mm.
        """
        pt_i = col_row["UniquePtI"]
        pt_j = col_row["UniquePtJ"]
        zi = pt_xyz[pt_i][2]
        zj = pt_xyz[pt_j][2]
        total_length = abs(zj - zi)

        # Deduct half depths of beams at top joint
        half_beam_top = self._max_beam_half_depth(pt_j, beam_conn_df, sec_dims_table)
        half_beam_bot = self._max_beam_half_depth(pt_i, beam_conn_df, sec_dims_table)
        clear = total_length - half_beam_top - half_beam_bot
        if clear <= 0:
            logger.warning(
                "Column %s has non-positive clear height %.1f mm; skipping joint check.",
                col_row.get("UniqueName", "<unknown>"),
                clear,
            )
            return None
        return clear

    def _column_clear_height_above(
        self,
        col_above: Optional[str],
        pt_xyz: dict,
        sec_dims_table: Dict[str, _SectionDims],
        beam_conn_df: pd.DataFrame,
    ) -> Optional[float]:
        """Clear height of the column above the joint."""
        if col_above is None:
            return None
        col_conn_df = self.etabs.database.read(
            "Column Object Connectivity",
            to_dataframe=True,
            cols=["UniqueName", "UniquePtI", "UniquePtJ"],
        )
        mask = col_conn_df["UniqueName"] == col_above
        if not mask.any():
            logger.warning("Column %s connectivity was not found; skipping joint check.", col_above)
            return None
        col_row = col_conn_df.loc[mask].iloc[0]
        return self._column_clear_height(col_row, pt_xyz, sec_dims_table, beam_conn_df)

    def _max_beam_half_depth(
        self,
        pt: str,
        beam_conn_df: pd.DataFrame,
        sec_dims_table: Dict[str, _SectionDims],
    ) -> float:
        """Return half of the deepest beam framing into point ``pt``."""
        mask = (beam_conn_df["UniquePtI"] == pt) | (beam_conn_df["UniquePtJ"] == pt)
        beams = beam_conn_df.loc[mask, "UniqueName"].tolist()
        depths = []
        for b in beams:
            sec = self._get_section_name(b)
            dims = sec_dims_table.get(sec)
            if dims:
                depths.append(dims.h)
        return max(depths) / 2 if depths else 0.0

    def _beam_clear_span(
        self,
        beam_name: str,
        beam_conn_df: pd.DataFrame,
        col_conn_df: pd.DataFrame,
        pt_xyz: dict,
        joint_pt: str,
        col_dims: _SectionDims,
        axis: int,
        sec_dims_table: Dict[str, _SectionDims],
    ) -> Optional[float]:
        """
        Clear span is node-to-node length less half the column depth at both
        supports, measured in the beam's checked local-axis direction.
        """
        mask = beam_conn_df["UniqueName"] == beam_name
        if not mask.any():
            logger.warning("Beam %s connectivity was not found; skipping joint check.", beam_name)
            return None
        row = beam_conn_df.loc[mask].iloc[0]
        if joint_pt not in (row["UniquePtI"], row["UniquePtJ"]):
            logger.warning("Beam %s is not connected to joint %s; skipping joint check.", beam_name, joint_pt)
            return None
        remote_pt = row["UniquePtJ"] if row["UniquePtI"] == joint_pt else row["UniquePtI"]
        remote_mask = (
            (col_conn_df["UniquePtI"] == remote_pt)
            | (col_conn_df["UniquePtJ"] == remote_pt)
        )
        remote_columns = col_conn_df.loc[remote_mask, "UniqueName"].tolist()
        remote_depths = []
        for remote_column in remote_columns:
            section_name = self._get_section_name(remote_column)
            remote_dims = sec_dims_table.get(section_name)
            if remote_dims is not None:
                remote_depths.append(self._column_depth_in_axis(remote_dims, axis))
        if not remote_depths:
            logger.warning(
                "Beam %s remote support at point %s has no usable column section; "
                "treating the beam as discontinuous.",
                beam_name,
                remote_pt,
            )
            return 0.0

        xi, yi, zi = pt_xyz[row["UniquePtI"]]
        xj, yj, zj = pt_xyz[row["UniquePtJ"]]
        total = math.sqrt((xj - xi) ** 2 + (yj - yi) ** 2 + (zj - zi) ** 2)
        clear = total - (self._column_depth_in_axis(col_dims, axis) + max(remote_depths)) / 2.0
        if clear <= 0:
            logger.warning("Beam %s has non-positive clear span %.1f mm; skipping joint check.", beam_name, clear)
            return None
        return clear

    @staticmethod
    def _column_depth_in_axis(dims: _SectionDims, axis: int) -> float:
        """Return the column cross-section dimension in local axis ``axis``."""
        return dims.b if axis == 2 else dims.h

    def _get_column_local2_angle(self, column_name: str) -> float:
        """Return the local-2 plan angle of a column in degrees."""
        try:
            return float(self.SapModel.FrameObj.GetLocalAxes(column_name)[0])
        except Exception as exc:
            logger.warning(
                "Column %s: could not read local axes (%s); assuming local-2 is global X.",
                column_name,
                exc,
            )
            return 0.0

    def _classify_beams(
        self,
        beam_names: List[str],
        beam_conn_df: pd.DataFrame,
        pt_xyz: dict,
        joint_pt: str,
        axis: int,
        local2_angle_deg: float = 0.0,
    ) -> Tuple[List[str], List[str], List[str], List[str]]:
        """
        Split ``beam_names`` into four lists in the column's local plan axes:
        - plus/minus side in the checked local axis;
        - plus/minus side in the perpendicular local axis.
        """
        beams_plus:       List[str] = []
        beams_minus:      List[str] = []
        beams_transverse_plus: List[str] = []
        beams_transverse_minus: List[str] = []

        local2_angle_rad = math.radians(local2_angle_deg)
        local2 = (math.cos(local2_angle_rad), math.sin(local2_angle_rad))
        local3 = (-math.sin(local2_angle_rad), math.cos(local2_angle_rad))
        axis_vector = local2 if axis == 2 else local3
        transverse_vector = local3 if axis == 2 else local2
        axis_limit = math.cos(math.radians(ANGLE_TOL_DEG))

        for b in beam_names:
            mask = beam_conn_df["UniqueName"] == b
            if not mask.any():
                continue
            row = beam_conn_df.loc[mask].iloc[0]
            pt_i, pt_j = row["UniquePtI"], row["UniquePtJ"]

            xi, yi, _ = pt_xyz[pt_i]
            xj, yj, _ = pt_xyz[pt_j]

            # Vector FROM joint TO the other end
            if pt_i == joint_pt:
                dx, dy = xj - xi, yj - yi
            else:
                dx, dy = xi - xj, yi - yj

            length = math.hypot(dx, dy)
            if length == 0:
                logger.warning("Beam %s has zero plan length at joint %s; skipping.", b, joint_pt)
                continue
            unit_vector = (dx / length, dy / length)
            axis_projection = (
                unit_vector[0] * axis_vector[0]
                + unit_vector[1] * axis_vector[1]
            )
            transverse_projection = (
                unit_vector[0] * transverse_vector[0]
                + unit_vector[1] * transverse_vector[1]
            )

            if abs(axis_projection) >= axis_limit:
                if axis_projection > 0:
                    beams_plus.append(b)
                else:
                    beams_minus.append(b)
            else:
                if abs(transverse_projection) >= axis_limit:
                    if transverse_projection > 0:
                        beams_transverse_plus.append(b)
                    else:
                        beams_transverse_minus.append(b)
                else:
                    logger.warning(
                        "Beam %s at joint %s is not aligned with a column local axis; skipping.",
                        b,
                        joint_pt,
                    )

        return (
            beams_plus,
            beams_minus,
            beams_transverse_plus,
            beams_transverse_minus,
        )

    def _beam_end_at_joint(
        self, beam_name: str, joint_pt: str, beam_conn_df: pd.DataFrame
    ) -> bool:
        """Return True if the **j-end** (far end) of the beam is at ``joint_pt``."""
        mask = beam_conn_df["UniqueName"] == beam_name
        if not mask.any():
            return False
        row = beam_conn_df.loc[mask].iloc[0]
        return row["UniquePtJ"] == joint_pt

    def _beam_angle_from_joint(
        self,
        beam_name: str,
        joint_pt: str,
        beam_conn_df: pd.DataFrame,
        pt_xyz: dict,
    ) -> float:
        """
        Return the angle (degrees, 0–360) from the joint point to the far end
        of ``beam_name`` in the horizontal plane.
        """
        mask = beam_conn_df["UniqueName"] == beam_name
        if not mask.any():
            return 0.0
        row = beam_conn_df.loc[mask].iloc[0]
        pt_i, pt_j = row["UniquePtI"], row["UniquePtJ"]
        xi, yi, _ = pt_xyz[pt_i]
        xj, yj, _ = pt_xyz[pt_j]
        # vector FROM joint TO far end
        if pt_i == joint_pt:
            dx, dy = xj - xi, yj - yi
        else:
            dx, dy = xi - xj, yi - yj
        return math.degrees(math.atan2(dy, dx)) % 360

    # ------------------------------------------------------------------
    # Output helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _build_dataframe(rows: List[dict]) -> pd.DataFrame:
        if not rows:
            return pd.DataFrame()
        df = pd.DataFrame(rows)
        col_order = [
            "Story", "Column", "Direction",
            "b_e_mm", "A_j_cm2",
            "Col_Cont", "Beam_Cont", "Confined",
            "alpha", "phi",
            "V_n_kN", "phi_Vn_kN",
            "T1_kN", "T2_kN", "V_col_kN", "V_u_kN",
            "Ratio", "Ratio (ETABS)", "Status",
            "__detail__", "__geometry__",
        ]
        return df[[c for c in col_order if c in df.columns]]

    def _merge_etabs_ratios(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Best-effort: read 'Concrete Joint Design Summary' from ETABS and merge
        the joint shear (JS) and beam-column (BC) ratios into the dataframe.

        ETABS tables store Major and Minor ratios as **separate columns** on a
        single row per column (e.g. ``JSMajRatio``, ``JSMinRatio``).  This
        method reshapes that wide format into long format so it can be joined
        with our per-direction dataframe.

        Falls back gracefully — returns df unchanged if the table is unavailable.
        """
        try:
            # Try known table names (varies by version and code)
            table_key = self.etabs.database.table_name_that_containe("Concrete Joint Design Summary")
            if table_key is None:
                logger.info("ETABS joint design summary table not found.")
                df["Ratio_JS (ETABS)"] = "N/A"
                df["Ratio_BC (ETABS)"] = "N/A"
                return df

            etabs_df = self.etabs.database.read(table_key, to_dataframe=True)
            if etabs_df is None or etabs_df.empty:
                df["Ratio_JS (ETABS)"] = "N/A"
                df["Ratio_BC (ETABS)"] = "N/A"
                return df

            cols_lower = {c.lower(): c for c in etabs_df.columns}
            logger.debug("ETABS joint summary columns: %s", list(etabs_df.columns))

            # --- find Story and Column label columns -----------------------
            story_orig = cols_lower.get("story")
            label_orig = next(
                (cols_lower[k] for k in ("label", "column", "frame") if k in cols_lower),
                None,
            )
            if story_orig is None or label_orig is None:
                logger.warning("Cannot identify Story/Label columns in ETABS joint table.")
                df["Ratio_JS (ETABS)"] = "N/A"
                df["Ratio_BC (ETABS)"] = "N/A"
                return df

            etabs_df = etabs_df.rename(columns={story_orig: "Story", label_orig: "Column"})

            # --- detect JS / BC ratio columns ------------------------------
            # Handles any of: JSMajRatio, JSMajorRatio, JS_Maj_Ratio, etc.
            def _find_col(etabs_cols, *keywords):
                """Return first column name whose lower-case contains ALL keywords."""
                lower_map = {c.lower(): c for c in etabs_cols}
                for c_low, c_orig in lower_map.items():
                    if all(kw in c_low for kw in keywords):
                        return c_orig
                return None

            js_maj = _find_col(etabs_df.columns, "js", "maj")
            js_min = _find_col(etabs_df.columns, "js", "min")
            bc_maj = _find_col(etabs_df.columns, "bc", "maj")
            bc_min = _find_col(etabs_df.columns, "bc", "min")

            # Fall back: look for generic "ratio" columns if the specific ones
            # aren't found (some older ETABS versions use DCRatio / Ratio)
            if js_maj is None and js_min is None:
                # Wide format with a single direction column
                ratio_col = _find_col(etabs_df.columns, "ratio") or _find_col(etabs_df.columns, "dcr")
                dir_col   = _find_col(etabs_df.columns, "dir") or _find_col(etabs_df.columns, "major") or _find_col(etabs_df.columns, "minor")
                if ratio_col:
                    if dir_col:
                        def _norm_dir(v):
                            v = str(v).lower()
                            return "Major" if ("major" in v or "2" in v) else "Minor"
                        etabs_df["Direction"] = etabs_df[dir_col].apply(_norm_dir)
                        etabs_sub = etabs_df[["Story", "Column", "Direction", ratio_col]].rename(
                            columns={ratio_col: "Ratio_JS (ETABS)"}
                        )
                        df = df.merge(etabs_sub, on=["Story", "Column", "Direction"], how="left")
                    else:
                        etabs_sub = etabs_df[["Story", "Column", ratio_col]].rename(
                            columns={ratio_col: "Ratio_JS (ETABS)"}
                        )
                        df = df.merge(etabs_sub, on=["Story", "Column"], how="left")
                    df["Ratio_JS (ETABS)"] = df["Ratio_JS (ETABS)"].fillna("N/A")
                    df["Ratio_BC (ETABS)"] = "N/A"
                    return df

            # --- reshape wide → long (one row per column × direction) ------
            key_cols = ["Story", "Column"]
            long_rows = []
            for _, row in etabs_df.iterrows():
                base = {k: row[k] for k in key_cols}
                for direction, js_c, bc_c in (
                    ("Major", js_maj, bc_maj),
                    ("Minor", js_min, bc_min),
                ):
                    r = {**base, "Direction": direction}
                    r["Ratio_JS (ETABS)"] = row[js_c] if js_c else "N/A"
                    r["Ratio_BC (ETABS)"] = row[bc_c] if bc_c else "N/A"
                    long_rows.append(r)

            long_df = pd.DataFrame(long_rows)

            # Convert numeric where possible
            for rc in ("Ratio_JS (ETABS)", "Ratio_BC (ETABS)"):
                long_df[rc] = pd.to_numeric(long_df[rc], errors="coerce").fillna(long_df[rc])

            # Drop any existing conflicting columns before merge
            for rc in ("Ratio_JS (ETABS)", "Ratio_BC (ETABS)"):
                if rc in df.columns:
                    df = df.drop(columns=[rc])

            df = df.merge(long_df, on=["Story", "Column", "Direction"], how="left")
            df["Ratio_JS (ETABS)"] = df["Ratio_JS (ETABS)"].fillna("N/A")
            df["Ratio_BC (ETABS)"] = df["Ratio_BC (ETABS)"].fillna("N/A")

        except Exception as exc:
            logger.warning("Could not read ETABS joint summary table: %s", exc)
            df["Ratio_JS (ETABS)"] = "N/A"
            df["Ratio_BC (ETABS)"] = "N/A"

        # Re-apply column order
        col_order = [
            "Story", "Column", "Direction",
            "b_e_mm", "A_j_cm2",
            "Col_Cont", "Beam_Cont", "Confined",
            "alpha", "phi",
            "V_n_kN", "phi_Vn_kN",
            "T1_kN", "T2_kN", "V_col_kN", "V_u_kN",
            "Ratio", "Ratio_JS (ETABS)", "Ratio_BC (ETABS)", "Status",
            "__detail__", "__geometry__",
        ]
        return df[[c for c in col_order if c in df.columns]]
