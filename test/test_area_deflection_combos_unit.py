"""Unit tests for Area.create_deflection_combinations. No ETABS instance required."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / 'src'))

from etabs_api.area import Area


class FakeRespCombo:
    def __init__(self):
        self.added = []
        self.cases = []

    def Add(self, name, type_):
        self.added.append((name, type_))
        return 0

    def SetCaseList(self, combo, type_, case, factor):
        self.cases.append((combo, case, factor))
        return 0


class FakeSapModel:
    def __init__(self):
        self.RespCombo = FakeRespCombo()


class FakeDatabase:
    def __init__(self, lc=('NL1', 'NL2', 'NL3')):
        self._lc = lc
        self.calls = []

    def create_nonlinear_loadcases(self, dead, supper_dead, lives, lives_percentage):
        self.calls.append((dead, supper_dead, lives, lives_percentage))
        return self._lc


class FakeAnalyze:
    def __init__(self):
        self.analyzed = []

    def set_load_cases_to_analyze(self, cases):
        self.analyzed.append(tuple(cases))


class FakeEtabs:
    def __init__(self, lc=('NL1', 'NL2', 'NL3')):
        self.database = FakeDatabase(lc)
        self.analyze = FakeAnalyze()


class FakeArea(Area):
    """Area without its COM-backed __init__."""

    def __init__(self, etabs):
        self.etabs = etabs
        self.SapModel = etabs.SapModel


def _area(supper_dead):
    etabs = FakeEtabs()
    etabs.SapModel = FakeSapModel()
    area = FakeArea(etabs)
    return area, etabs


@pytest.mark.unit
def test_combinations_use_the_landa_factor_and_the_two_cases():
    area, etabs = _area(supper_dead=[])
    lc1, lc2, lc3 = area.create_deflection_combinations(
        dead=['DEAD'], supper_dead=[], lives=['LIVE'], lives_percentage=0.25, landa=1.6,
    )

    assert (lc1, lc2, lc3) == ('NL1', 'NL2', 'NL3')
    combos = etabs.SapModel.RespCombo
    assert combos.added == [('deflection1', 0), ('deflection2', 0)]
    assert combos.cases == [
        ('deflection1', 'NL2', 1),
        ('deflection1', 'NL1', -1),
        ('deflection2', 'NL2', 1),
        ('deflection2', 'NL1', pytest.approx(0.6)),
    ]


@pytest.mark.unit
def test_supper_dead_adds_the_long_term_case_with_factor_half():
    area, etabs = _area(supper_dead=['SDEAD'])
    area.create_deflection_combinations(
        dead=['DEAD'], supper_dead=['SDEAD'], lives=['LIVE'], lives_percentage=0.3, landa=1.6,
    )

    assert etabs.SapModel.RespCombo.cases[-1] == ('deflection2', 'NL3', -0.5)
    assert etabs.analyze.analyzed == [('NL1', 'NL2', 'NL3')]
    assert etabs.database.calls == [(['DEAD'], ['SDEAD'], ['LIVE'], 0.3)]


@pytest.mark.unit
def test_without_supper_dead_only_two_cases_are_marked_for_analysis():
    area, etabs = _area(supper_dead=[])
    area.create_deflection_combinations(
        dead=['DEAD'], supper_dead=[], lives=['LIVE'], landa=1.6,
    )

    assert etabs.analyze.analyzed == [('NL1', 'NL2')]
    assert all(case != 'NL3' for _combo, case, _factor in etabs.SapModel.RespCombo.cases)


@pytest.mark.unit
def test_analysis_is_left_to_the_caller():
    """get_deflection_of_slab used to run the analysis inline; the helper must not."""
    area, etabs = _area(supper_dead=[])
    assert not hasattr(etabs, 'run_analysis')
    area.create_deflection_combinations(dead=['D'], supper_dead=[], lives=[], landa=2.0)
    assert etabs.analyze.analyzed == [('NL1', 'NL2')]
