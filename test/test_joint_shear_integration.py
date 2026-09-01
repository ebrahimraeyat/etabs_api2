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
