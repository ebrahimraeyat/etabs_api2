"""Unit tests for the grouped concrete-column P-M-M summary. No ETABS required."""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / 'src'))

from etabs_api.design import Design


class _FakeDesign(Design):
    """Design with the ETABS table read replaced by a fixture frame."""

    def __init__(self, table):
        self.table = table
        self.calls = []

    def get_concrete_columns_pmm_table(self, columns=None):
        self.calls.append(columns)
        return self.table


def _table(rows):
    return pd.DataFrame(
        rows,
        columns=['Story', 'Label', 'UniqueName', 'DesignSect', 'PMMRatio', 'Station'],
    )


@pytest.mark.unit
def test_keeps_the_worst_row_per_column():
    design = _FakeDesign(_table([
        ['Story2', 'C1', '31', 'COL40X40', 0.45, 0.0],
        ['Story2', 'C1', '31', 'COL40X40', 0.92, 1.5],
        ['Story2', 'C1', '31', 'COL40X40', 0.30, 3.0],
    ]))
    df = design.get_concrete_columns_pmm_summary()
    assert len(df) == 1
    assert df.iloc[0]['PMMRatio'] == pytest.approx(0.92)
    assert df.iloc[0]['Station'] == pytest.approx(1.5)


@pytest.mark.unit
def test_one_row_per_column_across_stories():
    design = _FakeDesign(_table([
        ['Story2', 'C1', '31', 'COL40X40', 0.40, 0.0],
        ['Story2', 'C1', '31', 'COL40X40', 0.55, 1.5],
        ['Story1', 'C1', '32', 'COL50X50', 1.10, 0.0],
        ['Story1', 'C1', '32', 'COL50X50', 0.70, 1.5],
    ]))
    df = design.get_concrete_columns_pmm_summary()
    assert len(df) == 2
    assert set(df['UniqueName']) == {'31', '32'}
    assert set(df['PMMRatio']) == {0.55, 1.10}


@pytest.mark.unit
def test_result_is_reindexed_from_zero():
    design = _FakeDesign(_table([
        ['Story2', 'C1', '31', 'COL40X40', 0.40, 0.0],
        ['Story2', 'C2', '33', 'COL40X40', 0.60, 0.0],
    ]))
    df = design.get_concrete_columns_pmm_summary()
    assert list(df.index) == [0, 1]


@pytest.mark.unit
def test_missing_table_returns_none():
    design = _FakeDesign(None)
    assert design.get_concrete_columns_pmm_summary() is None


@pytest.mark.unit
def test_empty_table_returns_empty_frame():
    design = _FakeDesign(_table([]))
    df = design.get_concrete_columns_pmm_summary()
    assert df is not None
    assert df.empty


@pytest.mark.unit
def test_ratios_read_as_text_are_compared_numerically():
    # '1.0' > '0.9' only as numbers; as strings '0.9' would win.
    design = _FakeDesign(_table([
        ['Story2', 'C1', '31', 'COL40X40', '0.9', 0.0],
        ['Story2', 'C1', '31', 'COL40X40', '1.0', 1.5],
    ]))
    df = design.get_concrete_columns_pmm_summary()
    assert len(df) == 1
    assert float(df.iloc[0]['PMMRatio']) == pytest.approx(1.0)


@pytest.mark.unit
def test_non_numeric_ratio_is_ignored_not_fatal():
    design = _FakeDesign(_table([
        ['Story2', 'C1', '31', 'COL40X40', 'n/a', 0.0],
        ['Story2', 'C1', '31', 'COL40X40', 0.80, 1.5],
    ]))
    df = design.get_concrete_columns_pmm_summary()
    assert len(df) == 1
    assert df.iloc[0]['PMMRatio'] == pytest.approx(0.80)


@pytest.mark.unit
def test_all_ratios_non_numeric_returns_the_table_unchanged():
    design = _FakeDesign(_table([
        ['Story2', 'C1', '31', 'COL40X40', 'n/a', 0.0],
        ['Story2', 'C1', '31', 'COL40X40', 'n/a', 1.5],
    ]))
    df = design.get_concrete_columns_pmm_summary()
    assert len(df) == 2


@pytest.mark.unit
def test_missing_pmm_ratio_column_returns_the_table_unchanged():
    table = pd.DataFrame(
        [['Story2', 'C1', '31', 'COL40X40', 0.0]],
        columns=['Story', 'Label', 'UniqueName', 'DesignSect', 'Station'],
    )
    df = _FakeDesign(table).get_concrete_columns_pmm_summary()
    assert len(df) == 1


@pytest.mark.unit
def test_custom_group_columns():
    design = _FakeDesign(_table([
        ['Story2', 'C1', '31', 'COL40X40', 0.40, 0.0],
        ['Story2', 'C1', '31', 'COL40X40', 0.90, 1.5],
        ['Story2', 'C2', '33', 'COL40X40', 0.20, 0.0],
    ]))
    df = design.get_concrete_columns_pmm_summary(group_columns=['UniqueName'])
    assert len(df) == 2
    assert set(df['UniqueName']) == {'31', '33'}


@pytest.mark.unit
def test_passes_the_columns_argument_through():
    design = _FakeDesign(_table([['Story2', 'C1', '31', 'COL40X40', 0.40, 0.0]]))
    design.get_concrete_columns_pmm_summary(columns=['Story', 'Label', 'PMMRatio'])
    assert design.calls == [['Story', 'Label', 'PMMRatio']]


@pytest.mark.unit
def test_source_table_is_not_mutated():
    table = _table([
        ['Story2', 'C1', '31', 'COL40X40', '0.9', 0.0],
        ['Story2', 'C1', '31', 'COL40X40', '1.0', 1.5],
    ])
    _FakeDesign(table).get_concrete_columns_pmm_summary()
    assert list(table['PMMRatio']) == ['0.9', '1.0']
