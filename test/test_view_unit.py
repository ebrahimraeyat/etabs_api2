"""Unit tests for View's refresh control. No ETABS instance required."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / 'src'))

from etabs_api.view import View


class FakeFrameObj:
    def __init__(self):
        self.selected = []
        self.label_map = {}

    def SetSelected(self, name, state):
        self.selected.append((name, state))

    def GetNameFromLabel(self, label, story):
        return (self.label_map.get((label, story), ''), 0)


class FakeSelectObj:
    def __init__(self):
        self.cleared = 0

    def ClearSelection(self):
        self.cleared += 1


class FakeViewApi:
    def __init__(self):
        self.refreshed = 0

    def RefreshView(self):
        self.refreshed += 1

    def RefreshWindow(self):
        return 0


class FakeSapModel:
    def __init__(self):
        self.FrameObj = FakeFrameObj()
        self.SelectObj = FakeSelectObj()
        self.View = FakeViewApi()


class FakeEtabs:
    def __init__(self):
        self.SapModel = FakeSapModel()


@pytest.fixture
def view():
    return View(FakeEtabs())


@pytest.mark.unit
def test_show_frame_selects_and_refreshes_by_default(view):
    assert view.show_frame('31') is True
    assert view.SapModel.FrameObj.selected == [('31', True)]
    assert view.SapModel.SelectObj.cleared == 1
    assert view.SapModel.View.refreshed == 1


@pytest.mark.unit
def test_show_frame_without_refresh_still_selects(view):
    view.show_frame('31', refresh=False)
    assert view.SapModel.FrameObj.selected == [('31', True)]
    assert view.SapModel.SelectObj.cleared == 1
    assert view.SapModel.View.refreshed == 0


@pytest.mark.unit
def test_caller_can_refresh_once_after_a_burst(view):
    for name in ('31', '32', '33'):
        view.show_frame(name, refresh=False)
    view.refresh_view()
    assert [name for name, _ in view.SapModel.FrameObj.selected] == ['31', '32', '33']
    assert view.SapModel.View.refreshed == 1


@pytest.mark.unit
def test_show_frame_with_label_forwards_the_refresh_flag(view):
    view.SapModel.FrameObj.label_map[('C1', 'Story2')] = '31'
    view.show_frame_with_lable_and_story('C1', 'Story2', refresh=False)
    assert view.SapModel.FrameObj.selected == [('31', True)]
    assert view.SapModel.View.refreshed == 0


@pytest.mark.unit
def test_show_frame_with_label_refreshes_by_default(view):
    view.SapModel.FrameObj.label_map[('C1', 'Story2')] = '31'
    view.show_frame_with_lable_and_story('C1', 'Story2')
    assert view.SapModel.View.refreshed == 1
