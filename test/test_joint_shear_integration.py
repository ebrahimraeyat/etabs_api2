"""Live-ETABS integration tests for the joint-shear checker."""

from __future__ import annotations

import pytest

from etabs_api.joint_shear import JointShearChecker
from shayesteh import etabs, open_etabs_file


@pytest.mark.integration
@open_etabs_file("akhonzadeh.EDB")
def test_joint_shear_checker_runs_for_akhonzadeh_column_213():
    result = JointShearChecker(etabs).run(columns=["213"])

    assert not result.empty
    assert {"Story", "Column", "Direction", "Ratio", "Status"}.issubset(result.columns)
    assert result["Column"].eq("213").all()
    assert result["Direction"].isin({"Major", "Minor"}).all()
    assert result["Ratio"].notna().all()
    assert result["Status"].isin({"OK", "NG"}).all()


@pytest.mark.integration
@open_etabs_file("akhonzadeh.EDB")
def test_joint_shear_checker_reaches_top_story_joints():
    """Roof joints (no column above) must be checked, not skipped."""
    checker = JointShearChecker(etabs)
    result = checker.run()

    assert not result.empty
    assert "Col_Above" in result.columns
    assert (~result["Col_Above"].astype(bool)).any(), (
        "no roof joint was checked — top-story joints are being skipped"
    )
    # Roof joints have no column continuing through them
    roof = result[~result["Col_Above"].astype(bool)]
    assert not roof["Col_Cont"].astype(bool).any()
    # Whatever was left out is reported with a reason
    skipped = checker.skipped_dataframe()
    if not skipped.empty:
        assert skipped["Reason"].astype(str).str.len().gt(0).all()

