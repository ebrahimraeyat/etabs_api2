"""Tests for FrameObj.copy_elements_from_one_model_to_another."""
import sys
from pathlib import Path
from unittest.mock import MagicMock, call, patch
import pytest

etabs_api_path = Path(__file__).parent.parent / 'src'
sys.path.insert(0, str(etabs_api_path))

from etabs_api.frame_obj import FrameObj
from etabs_api.frame_obj import copy_elements_from_one_model_to_another


# ---------------------------------------------------------------------------
# Helpers / Fake objects
# ---------------------------------------------------------------------------

def _make_frames_data(frame_specs):
    """Build a GetAllFrames()-style tuple from a list of frame dicts.

    Each dict must have: name, sec, x1, y1, z1, x2, y2, z2
    """
    count = len(frame_specs)
    names = [f['name'] for f in frame_specs]
    secs  = [f['sec']  for f in frame_specs]
    x1s = [f['x1'] for f in frame_specs]
    y1s = [f['y1'] for f in frame_specs]
    z1s = [f['z1'] for f in frame_specs]
    x2s = [f['x2'] for f in frame_specs]
    y2s = [f['y2'] for f in frame_specs]
    z2s = [f['z2'] for f in frame_specs]
    # index: 0=count, 1=names, 2=secs, 3..5 unused, 6=x1,7=y1,8=z1,9=x2,10=y2,11=z2
    return (count, names, secs, [], [], [], x1s, y1s, z1s, x2s, y2s, z2s)


def _rect_return(sec_name, concrete='C30', height=500.0, width=300.0):
    """Mimic PropFrame.GetRectangle return value: (ret, concrete, height, width, ...)."""
    return (0, concrete, height, width)


def _rebar_column_return():
    """Return a 20-element tuple where args[8]==args[14] (no corner-bar difference)."""
    args = list(range(20))   # args[8]=8, args[14]=14 → different by default
    args[8] = 10
    args[14] = 10            # same → no flag
    args.append(0)           # ret
    return tuple(args)


def _rebar_column_return_corner_diff():
    """Return a tuple where args[8] != args[14]."""
    args = list(range(20))
    args[8]  = 10
    args[14] = 16            # different → should be flagged
    args.append(0)
    return tuple(args)


def _rebar_beam_return():
    """Mimic PropFrame.GetRebarBeam return value (last element is ret)."""
    return tuple(range(15)) + (0,)


def _make_fake_source_model(frames_data, design_orientations=None, rect_side_effect=None):
    """Build a minimal fake SapModel for the source ETABS model."""
    model = MagicMock()
    model.FrameObj.GetAllFrames.return_value = frames_data
    model.FrameObj.GetSelected.return_value = (True, 0)  # all selected by default

    # GetSection returns (sec_name, ret)
    def get_section(name):
        idx = frames_data[1].index(name)
        return (frames_data[2][idx], 0)
    model.FrameObj.GetSection.side_effect = get_section

    # GetDesignOrientation: 1=column, 2=beam
    if design_orientations is None:
        design_orientations = {n: 2 for n in frames_data[1]}  # all beams
    model.FrameObj.GetDesignOrientation.side_effect = (
        lambda name: (design_orientations.get(name, 2), 0)
    )

    # GetEndLengthOffset returns (AutoOffset, L1, L2, RigidFact, ret)
    model.FrameObj.GetEndLengthOffset.return_value = (False, 0.0, 0.0, 1.0, 0)

    # PropFrame
    if rect_side_effect:
        model.PropFrame.GetRectangle.side_effect = rect_side_effect
    else:
        model.PropFrame.GetRectangle.return_value = _rect_return('any')

    model.PropFrame.GetRebarBeam.return_value = _rebar_beam_return()
    model.PropFrame.GetRebarColumn_1.return_value = _rebar_column_return()

    return model


def _make_fake_target_model(existing_frames=None):
    """Build a minimal fake SapModel for the target ETABS model."""
    if existing_frames is None:
        existing_frames = []

    model = MagicMock()

    # Start with empty model; AddByCoord returns a new unique name
    _counter = {'n': 0}

    def add_by_coord(x1, y1, z1, x2, y2, z2, name, prop):
        _counter['n'] += 1
        new_name = f'new_{_counter["n"]}'
        return (new_name, 0)

    model.FrameObj.AddByCoord.side_effect = add_by_coord

    # Initially no frames in target
    empty = (0, [], [], [], [], [], [], [], [], [], [], [])
    model.FrameObj.GetAllFrames.return_value = empty

    model.FrameObj.SetSection.return_value = 0
    model.FrameObj.SetEndLengthOffset.return_value = 0
    model.PropFrame.SetRectangle.return_value = 0
    model.PropFrame.SetRebarBeam.return_value = 0
    model.PropFrame.SetRebarColumn.return_value = 0

    return model


def _make_fake_etabs(sap_model, is_column_map=None):
    """Wrap a fake SapModel in a minimal fake EtabsModel."""
    etabs = MagicMock()
    etabs.SapModel = sap_model
    etabs.set_current_unit = MagicMock()

    frame_obj = FrameObj.__new__(FrameObj)
    frame_obj.SapModel = sap_model
    frame_obj.etabs = etabs

    if is_column_map:
        frame_obj.is_column = lambda name: is_column_map.get(name, False)
        frame_obj.is_beam   = lambda name: not is_column_map.get(name, False)
    else:
        frame_obj.is_column = lambda name: False
        frame_obj.is_beam   = lambda name: True

    etabs.frame_obj = frame_obj
    return etabs


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestCopyElementsBasic:
    """Basic happy-path tests."""

    def _build(self, frame_specs, **kwargs):
        frames_data = _make_frames_data(frame_specs)
        src_model = _make_fake_source_model(frames_data, **kwargs)
        tgt_model = _make_fake_target_model()
        src_etabs = _make_fake_etabs(src_model)
        tgt_etabs = _make_fake_etabs(tgt_model)
        return src_etabs, tgt_etabs, src_model, tgt_model

    def test_single_beam_copied(self):
        specs = [dict(name='B1', sec='B30x50', x1=0, y1=0, z1=0, x2=5000, y2=0, z2=0)]
        src, tgt, src_m, tgt_m = self._build(specs)

        result = copy_elements_from_one_model_to_another(src, tgt)

        tgt_m.FrameObj.AddByCoord.assert_called_once_with(0, 0, 0, 5000, 0, 0, '', 'None')
        tgt_m.PropFrame.SetRectangle.assert_called_once()
        tgt_m.PropFrame.SetRebarBeam.assert_called_once()
        tgt_m.FrameObj.SetSection.assert_called_once()
        tgt_m.FrameObj.SetEndLengthOffset.assert_called_once()
        assert result == []  # no corner-bar differences

    def test_multiple_frames_all_copied(self):
        specs = [
            dict(name='B1', sec='S1', x1=0, y1=0, z1=0, x2=1, y2=0, z2=0),
            dict(name='B2', sec='S2', x1=1, y1=0, z1=0, x2=2, y2=0, z2=0),
            dict(name='B3', sec='S3', x1=2, y1=0, z1=0, x2=3, y2=0, z2=0),
        ]
        src, tgt, src_m, tgt_m = self._build(specs)
        copy_elements_from_one_model_to_another(src, tgt)

        assert tgt_m.FrameObj.AddByCoord.call_count == 3
        assert tgt_m.PropFrame.SetRectangle.call_count == 3
        assert tgt_m.FrameObj.SetSection.call_count == 3

    def test_units_set_on_both_models(self):
        specs = [dict(name='B1', sec='S1', x1=0, y1=0, z1=0, x2=1, y2=0, z2=0)]
        src, tgt, *_ = self._build(specs)
        copy_elements_from_one_model_to_another(src, tgt)

        src.set_current_unit.assert_called_with('N', 'mm')
        tgt.set_current_unit.assert_called_with('N', 'mm')


class TestCopyElementsColumnRebar:
    """Tests related to column rebar copying and corner-bar detection."""

    def test_column_rebar_copied(self):
        specs = [dict(name='C1', sec='COL30x30', x1=0, y1=0, z1=0, x2=0, y2=0, z2=3000)]
        frames_data = _make_frames_data(specs)
        src_model = _make_fake_source_model(frames_data, design_orientations={'C1': 1})
        tgt_model = _make_fake_target_model()
        src = _make_fake_etabs(src_model, is_column_map={'C1': True})
        tgt = _make_fake_etabs(tgt_model)

        copy_elements_from_one_model_to_another(src, tgt)

        src_model.PropFrame.GetRebarColumn_1.assert_called_once_with('COL30x30')
        tgt_model.PropFrame.SetRebarColumn.assert_called_once()
        tgt_model.PropFrame.SetRebarBeam.assert_not_called()

    def test_corner_bars_different_flagged(self):
        specs = [dict(name='C1', sec='COL30x30', x1=0, y1=0, z1=0, x2=0, y2=0, z2=3000)]
        frames_data = _make_frames_data(specs)
        src_model = _make_fake_source_model(frames_data, design_orientations={'C1': 1})
        src_model.PropFrame.GetRebarColumn_1.return_value = _rebar_column_return_corner_diff()
        tgt_model = _make_fake_target_model()
        src = _make_fake_etabs(src_model, is_column_map={'C1': True})
        tgt = _make_fake_etabs(tgt_model)

        result = copy_elements_from_one_model_to_another(src, tgt)

        assert 'COL30x30' in result

    def test_corner_bars_same_not_flagged(self):
        specs = [dict(name='C1', sec='COL30x30', x1=0, y1=0, z1=0, x2=0, y2=0, z2=3000)]
        frames_data = _make_frames_data(specs)
        src_model = _make_fake_source_model(frames_data, design_orientations={'C1': 1})
        src_model.PropFrame.GetRebarColumn_1.return_value = _rebar_column_return()
        tgt_model = _make_fake_target_model()
        src = _make_fake_etabs(src_model, is_column_map={'C1': True})
        tgt = _make_fake_etabs(tgt_model)

        result = copy_elements_from_one_model_to_another(src, tgt)

        assert result == []


class TestCopyElementsSkipExisting:
    """Tests for overwrite=False (default) skip behaviour."""

    def test_existing_frame_skipped_by_default(self):
        """When AddByCoord returns a name already in the target, it should be skipped."""
        specs = [dict(name='B1', sec='S1', x1=0, y1=0, z1=0, x2=1, y2=0, z2=0)]
        frames_data = _make_frames_data(specs)
        src_model = _make_fake_source_model(frames_data)

        tgt_model = _make_fake_target_model()
        # AddByCoord returns a name that is already in the target frames list
        tgt_model.FrameObj.AddByCoord.side_effect = None
        tgt_model.FrameObj.AddByCoord.return_value = ('existing_1', 0)
        tgt_model.FrameObj.GetAllFrames.return_value = (
            1, ['existing_1'], ['S1'], [], [], [], [0], [0], [0], [1], [0], [0]
        )

        src = _make_fake_etabs(src_model)
        tgt = _make_fake_etabs(tgt_model)

        copy_elements_from_one_model_to_another(src, tgt, overwrite=False)

        tgt_model.PropFrame.SetRectangle.assert_not_called()
        tgt_model.FrameObj.SetSection.assert_not_called()

    def test_existing_frame_overwritten_when_flag_set(self):
        specs = [dict(name='B1', sec='S1', x1=0, y1=0, z1=0, x2=1, y2=0, z2=0)]
        frames_data = _make_frames_data(specs)
        src_model = _make_fake_source_model(frames_data)

        tgt_model = _make_fake_target_model()
        tgt_model.FrameObj.AddByCoord.side_effect = None
        tgt_model.FrameObj.AddByCoord.return_value = ('existing_1', 0)
        tgt_model.FrameObj.GetAllFrames.return_value = (
            1, ['existing_1'], ['S1'], [], [], [], [0], [0], [0], [1], [0], [0]
        )

        src = _make_fake_etabs(src_model)
        tgt = _make_fake_etabs(tgt_model)

        copy_elements_from_one_model_to_another(src, tgt, overwrite=True)

        tgt_model.FrameObj.SetSection.assert_called_once()


class TestCopyElementsSelection:
    """Tests for the selection=True mode."""

    def test_only_selected_frames_copied(self):
        specs = [
            dict(name='B1', sec='S1', x1=0, y1=0, z1=0, x2=1, y2=0, z2=0),
            dict(name='B2', sec='S2', x1=1, y1=0, z1=0, x2=2, y2=0, z2=0),
        ]
        frames_data = _make_frames_data(specs)
        src_model = _make_fake_source_model(frames_data)

        # Only B1 is selected
        src_model.FrameObj.GetSelected.side_effect = (
            lambda name: (name == 'B1', 0)
        )

        tgt_model = _make_fake_target_model()
        src = _make_fake_etabs(src_model)
        tgt = _make_fake_etabs(tgt_model)

        copy_elements_from_one_model_to_another(src, tgt, selection=True)

        assert tgt_model.FrameObj.AddByCoord.call_count == 1
        # The single call should use B1's coordinates
        tgt_model.FrameObj.AddByCoord.assert_called_once_with(0, 0, 0, 1, 0, 0, '', 'None')

    def test_no_selected_frames_copies_nothing(self):
        specs = [
            dict(name='B1', sec='S1', x1=0, y1=0, z1=0, x2=1, y2=0, z2=0),
        ]
        frames_data = _make_frames_data(specs)
        src_model = _make_fake_source_model(frames_data)
        src_model.FrameObj.GetSelected.return_value = (False, 0)  # nothing selected

        tgt_model = _make_fake_target_model()
        src = _make_fake_etabs(src_model)
        tgt = _make_fake_etabs(tgt_model)

        copy_elements_from_one_model_to_another(src, tgt, selection=True)

        tgt_model.FrameObj.AddByCoord.assert_not_called()


class TestCopyElementsSectionDedup:
    """Section definitions should only be created once even if reused by many frames."""

    def test_shared_section_created_once(self):
        specs = [
            dict(name='B1', sec='SHARED_SEC', x1=0, y1=0, z1=0, x2=1, y2=0, z2=0),
            dict(name='B2', sec='SHARED_SEC', x1=1, y1=0, z1=0, x2=2, y2=0, z2=0),
            dict(name='B3', sec='SHARED_SEC', x1=2, y1=0, z1=0, x2=3, y2=0, z2=0),
        ]
        frames_data = _make_frames_data(specs)
        src_model = _make_fake_source_model(frames_data)
        tgt_model = _make_fake_target_model()
        src = _make_fake_etabs(src_model)
        tgt = _make_fake_etabs(tgt_model)

        copy_elements_from_one_model_to_another(src, tgt)

        # SetRectangle and SetRebarBeam should only be called once despite 3 frames
        assert tgt_model.PropFrame.SetRectangle.call_count == 1
        assert tgt_model.PropFrame.SetRebarBeam.call_count == 1
        # But SetSection is called for every frame
        assert tgt_model.FrameObj.SetSection.call_count == 3


class TestCopyElementsProgressCallback:
    """Tests for the optional progress_callback parameter."""

    def test_callback_called_for_each_frame(self):
        specs = [
            dict(name='B1', sec='S1', x1=0, y1=0, z1=0, x2=1, y2=0, z2=0),
            dict(name='B2', sec='S2', x1=1, y1=0, z1=0, x2=2, y2=0, z2=0),
        ]
        frames_data = _make_frames_data(specs)
        src_model = _make_fake_source_model(frames_data)
        tgt_model = _make_fake_target_model()
        src = _make_fake_etabs(src_model)
        tgt = _make_fake_etabs(tgt_model)

        callback = MagicMock()
        copy_elements_from_one_model_to_another(src, tgt, progress_callback=callback)

        assert callback.call_count == 2
        # First call: (1, 2, 'B1')
        callback.assert_any_call(1, 2, 'B1')
        callback.assert_any_call(2, 2, 'B2')

    def test_no_callback_still_works(self):
        specs = [dict(name='B1', sec='S1', x1=0, y1=0, z1=0, x2=1, y2=0, z2=0)]
        frames_data = _make_frames_data(specs)
        src_model = _make_fake_source_model(frames_data)
        tgt_model = _make_fake_target_model()
        src = _make_fake_etabs(src_model)
        tgt = _make_fake_etabs(tgt_model)

        # Should not raise
        copy_elements_from_one_model_to_another(src, tgt, progress_callback=None)


class TestCopyElementsErrorHandling:
    """Tests that errors in individual frames do not abort the whole operation."""

    def test_section_copy_failure_does_not_abort(self):
        """If GetRectangle raises for one frame, the rest should still be processed."""
        specs = [
            dict(name='B1', sec='S1', x1=0, y1=0, z1=0, x2=1, y2=0, z2=0),
            dict(name='B2', sec='S2', x1=1, y1=0, z1=0, x2=2, y2=0, z2=0),
        ]
        frames_data = _make_frames_data(specs)
        src_model = _make_fake_source_model(frames_data)

        call_count = {'n': 0}
        def rect_side_effect(sec_name):
            call_count['n'] += 1
            if sec_name == 'S1':
                raise RuntimeError("Simulated section read failure")
            return _rect_return(sec_name)

        src_model.PropFrame.GetRectangle.side_effect = rect_side_effect

        tgt_model = _make_fake_target_model()
        src = _make_fake_etabs(src_model)
        tgt = _make_fake_etabs(tgt_model)

        # Should not raise
        result = copy_elements_from_one_model_to_another(src, tgt)

        # B2's section should still have been processed
        assert call_count['n'] == 2

    def test_invalid_source_raises_value_error(self):
        specs = [dict(name='B1', sec='S1', x1=0, y1=0, z1=0, x2=1, y2=0, z2=0)]
        frames_data = _make_frames_data(specs)
        src_model = _make_fake_source_model(frames_data)
        src = _make_fake_etabs(src_model)

        with pytest.raises((ValueError, AttributeError)):
            copy_elements_from_one_model_to_another(src, None)

    def test_empty_source_model(self):
        """Copying from a model with no frames returns an empty list."""
        frames_data = (0, [], [], [], [], [], [], [], [], [], [], [])
        src_model = _make_fake_source_model(frames_data)
        tgt_model = _make_fake_target_model()
        src = _make_fake_etabs(src_model)
        tgt = _make_fake_etabs(tgt_model)

        result = copy_elements_from_one_model_to_another(src, tgt)

        assert result == []
        tgt_model.FrameObj.AddByCoord.assert_not_called()


class TestCopyElementsEndOffsets:
    """End-length offsets should be transferred to the target model."""

    def test_end_offsets_applied(self):
        specs = [dict(name='B1', sec='S1', x1=0, y1=0, z1=0, x2=1, y2=0, z2=0)]
        frames_data = _make_frames_data(specs)
        src_model = _make_fake_source_model(frames_data)
        src_model.FrameObj.GetEndLengthOffset.return_value = (True, 250.0, 300.0, 0.5, 0)

        tgt_model = _make_fake_target_model()
        src = _make_fake_etabs(src_model)
        tgt = _make_fake_etabs(tgt_model)

        copy_elements_from_one_model_to_another(src, tgt)

        tgt_model.FrameObj.SetEndLengthOffset.assert_called_once_with(
            'new_1', True, 250.0, 300.0, 0.5
        )

    def test_offset_failure_does_not_abort(self):
        specs = [dict(name='B1', sec='S1', x1=0, y1=0, z1=0, x2=1, y2=0, z2=0)]
        frames_data = _make_frames_data(specs)
        src_model = _make_fake_source_model(frames_data)
        src_model.FrameObj.GetEndLengthOffset.side_effect = RuntimeError("offset error")

        tgt_model = _make_fake_target_model()
        src = _make_fake_etabs(src_model)
        tgt = _make_fake_etabs(tgt_model)

        # Should not raise; section assignment should still happen
        copy_elements_from_one_model_to_another(src, tgt)
        tgt_model.FrameObj.SetSection.assert_called_once()
