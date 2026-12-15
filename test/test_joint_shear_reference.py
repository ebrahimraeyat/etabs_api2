"""
Reference joint-shear expectations for the Madadi / Rashidzadeh test models.

The expectations come from
``docs/joint_shear/Joint Shear Capacity_test.xlsx``, where each case lists a
joint's column / beam names and the continuity & confinement flags the
reference software reports for both directions (``-2`` → axis 2 / Major,
``-3`` → axis 3 / Minor).

The loader is unit-tested (no ETABS needed); the comparisons run against a live
ETABS instance through :class:`~etabs_api.joint_shear.JointShearChecker`.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from etabs_api.joint_shear import JointShearChecker

REFERENCE_XLSX = (
    Path(__file__).parent.parent
    / "docs"
    / "joint_shear"
    / "Joint Shear Capacity_test.xlsx"
)

# Labels of one case, in order (see the spreadsheet).
CASE_LABELS = (
    "File Name",
    "Story",
    "Joint Unique name",
    "Column Unique name",
    "Beam-Left Unique name",
    "Beam-Right Unique name",
    "Beam-Bottom Unique name",
    "Beam-Top Unique name",
    "Column Section",
    "Beam-Left Section",
    "Beam-Right Section",
    "Beam-Bottom Section",
    "Beam-Top Section",
    "Cantilever Beam Unique name",
    "Beam Continuity-2",
    "Beam Continuity-3",
    "Column Continuity-2",
    "Column Continuity-3",
    "Joint Confinement-2",
    "Joint Confinement-3",
)

# Column pairs that hold a case: (label column, value column)
CASE_COLUMN_PAIRS = ((1, 2), (11, 12))


def parse_yes_no(value) -> bool | None:
    """``"YES"``/``"NO"`` (and their Persian forms) → bool; anything else → None."""
    text = str(value).strip().lower()
    if text in ("yes", "y", "بله", "دارد"):
        return True
    if text in ("no", "n", "خیر", "ندارد"):
        return False
    return None


def load_reference_cases(path: Path = REFERENCE_XLSX) -> list[dict]:
    """
    Read every case in the workbook as a dict of ``CASE_LABELS``.

    A case starts at a cell equal to ``"File Name"``; the labels run down the
    same label column with their values one column to the right.  Blank or
    placeholder cells (``"-"``, ``...``) are kept as-is.
    """
    frame = pd.read_excel(path, header=None)
    cases: list[dict] = []
    for label_col, value_col in CASE_COLUMN_PAIRS:
        if label_col >= frame.shape[1]:
            continue
        for row in range(frame.shape[0]):
            if str(frame.iat[row, label_col]).strip() != CASE_LABELS[0]:
                continue
            case: dict = {}
            for offset, label in enumerate(CASE_LABELS):
                r = row + offset
                if r >= frame.shape[0]:
                    break
                present = str(frame.iat[r, label_col]).strip()
                if present != label:
                    continue
                case[label] = frame.iat[r, value_col]
            if case.get("Column Unique name") not in (None, ""):
                cases.append(case)
    return cases


def _case_key(case: dict) -> tuple[str, str]:
    return (
        str(case["File Name"]).strip(),
        str(case["Column Unique name"]).strip(),
    )


@pytest.mark.unit
def test_reference_workbook_is_readable():
    if not REFERENCE_XLSX.exists():
        pytest.skip(f"reference workbook not present: {REFERENCE_XLSX}")
    cases = load_reference_cases()

    assert cases, "no case found in the reference workbook"
    for case in cases:
        assert case["File Name"]
        assert case["Column Unique name"]
    models = {str(case["File Name"]).strip().lower() for case in cases}
    assert {"madadi", "rashidzadeh"} <= models


# ---------------------------------------------------------------------------
# Live ETABS: the flags must match the spreadsheet
# ---------------------------------------------------------------------------

def _check_model(etabs, model_stem: str) -> None:
    """Compare every reference case of ``model_stem`` with the live checker."""
    expected = [
        case
        for case in load_reference_cases()
        if str(case["File Name"]).strip().lower() == model_stem
    ]
    if not expected:
        pytest.skip(f"no reference case for {model_stem}")

    columns = sorted({str(case["Column Unique name"]).strip() for case in expected})
    result = JointShearChecker(etabs).run(columns=columns)
    by_column = {
        (str(row["UniqueName"]).strip(), row["Direction"]): row
        for _, row in result.iterrows()
    }

    mismatches = []
    for case in expected:
        column = str(case["Column Unique name"]).strip()
        for axis, direction in ((2, "Major"), (3, "Minor")):
            row = by_column.get((column, direction))
            if row is None:
                mismatches.append((case["Joint Unique name"], column, direction, "missing row"))
                continue
            for label, column_name in (
                (f"Column Continuity-{axis}", "Col_Cont"),
                (f"Beam Continuity-{axis}", "Beam_Cont"),
                (f"Joint Confinement-{axis}", "Confined"),
            ):
                want = parse_yes_no(case.get(label))
                if want is None:
                    continue
                if bool(row[column_name]) != want:
                    mismatches.append(
                        (case["Joint Unique name"], column, direction,
                         f"{label}: expected {want}, got {bool(row[column_name])}")
                    )

    assert not mismatches, mismatches


@pytest.mark.integration
def test_reference_flags_match_madadi():
    from shayesteh import etabs, open_etabs_file

    open_etabs_file("madadi.EDB")(lambda: _check_model(etabs, "madadi"))()


@pytest.mark.integration
def test_reference_flags_match_rashidzadeh():
    from shayesteh import etabs, open_etabs_file

    open_etabs_file("rashidzadeh.EDB")(lambda: _check_model(etabs, "rashidzadeh"))()
