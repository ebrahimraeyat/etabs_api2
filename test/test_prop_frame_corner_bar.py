import pytest

from etabs_api.prop_frame import PropFrame, resolve_corner_bar_size


@pytest.mark.unit
def test_resolve_corner_bar_size_defaults_to_longitudinal():
    assert resolve_corner_bar_size(20, (16, 20, 25)) == 20


@pytest.mark.unit
def test_resolve_corner_bar_size_uses_next_larger_catalog_size():
    assert resolve_corner_bar_size(20, (16, 20, 25), use_next_corner_bar_size=True) == 25


@pytest.mark.unit
def test_resolve_corner_bar_size_clamps_at_catalog_maximum():
    assert resolve_corner_bar_size(25, (16, 20, 25), use_next_corner_bar_size=True) == 25


@pytest.mark.unit
def test_resolve_corner_bar_size_rejects_unsorted_or_duplicate_catalog():
    with pytest.raises(ValueError, match="strictly increasing"):
        resolve_corner_bar_size(20, (20, 16, 25), use_next_corner_bar_size=True)
    with pytest.raises(ValueError, match="strictly increasing"):
        resolve_corner_bar_size(20, (16, 20, 20), use_next_corner_bar_size=True)


@pytest.mark.unit
def test_resolve_corner_bar_size_rejects_value_outside_catalog():
    with pytest.raises(ValueError, match="not part of bar_size_catalog"):
        resolve_corner_bar_size(18, (16, 20, 25), use_next_corner_bar_size=True)


@pytest.mark.unit
def test_resolve_corner_bar_size_rejects_empty_catalog():
    with pytest.raises(ValueError, match="cannot be empty"):
        resolve_corner_bar_size(20, (), use_next_corner_bar_size=True)


class _RecordingSapModel:
    def __init__(self):
        self.rectangle_calls = []
        self.rebar_calls = []

        class _PropFrameCom:
            def SetRectangle(inner_self, *args):
                self.rectangle_calls.append(args)

        class _PropFrameLower:
            def SetRebarColumn(inner_self, *args):
                self.rebar_calls.append(args)
                return 0

        self.PropFrame = _PropFrameCom()
        self.propframe = _PropFrameLower()


class _RecordingDatabase:
    def __init__(self, df):
        self.df = df
        self.write_calls = []

    def read(self, table_key, to_dataframe=True):
        return self.df.copy()

    def write(self, table_key, df):
        self.write_calls.append(df.copy())
        return 0


class _RecordingEtabs:
    def __init__(self, df, etabs_main_version=21):
        self.SapModel = _RecordingSapModel()
        self.database = _RecordingDatabase(df)
        self.etabs_main_version = etabs_main_version


def _reinforcing_table():
    import pandas as pd

    return pd.DataFrame({"Name": ["C1"], "BarSizeCorn": ["20d"]})


@pytest.mark.unit
def test_create_concrete_column_without_corner_bar_size_preserves_legacy_behavior():
    etabs = _RecordingEtabs(_reinforcing_table())
    prop_frame = PropFrame(etabs)

    result = prop_frame.create_concrete_column(
        "C1", "CONC", 500, 500, "RMAT", "RMAT-1", 40, 4, 4, "20d", "10d",
    )

    assert result is True
    assert not etabs.database.write_calls


@pytest.mark.unit
def test_create_concrete_column_skips_table_write_when_corner_equals_main():
    etabs = _RecordingEtabs(_reinforcing_table())
    prop_frame = PropFrame(etabs)

    prop_frame.create_concrete_column(
        "C1", "CONC", 500, 500, "RMAT", "RMAT-1", 40, 4, 4, "20d", "10d",
        corner_bar_size="20d",
    )

    assert not etabs.database.write_calls


@pytest.mark.unit
def test_create_concrete_column_applies_different_corner_bar_size():
    etabs = _RecordingEtabs(_reinforcing_table())
    prop_frame = PropFrame(etabs)

    prop_frame.create_concrete_column(
        "C1", "CONC", 500, 500, "RMAT", "RMAT-1", 40, 4, 4, "20d", "10d",
        corner_bar_size="25d",
    )

    assert len(etabs.database.write_calls) == 1
    written = etabs.database.write_calls[0]
    assert written.loc[written["Name"] == "C1", "BarSizeCorn"].iloc[0] == "25d"


@pytest.mark.unit
def test_create_concrete_column_maps_columns_for_legacy_etabs_version():
    etabs = _RecordingEtabs(_reinforcing_table(), etabs_main_version=19)
    prop_frame = PropFrame(etabs)

    prop_frame.create_concrete_column(
        "C1", "CONC", 500, 500, "RMAT", "RMAT-1", 40, 4, 4, "20d", "10d",
        corner_bar_size="25d",
    )

    written = etabs.database.write_calls[0]
    assert "Corner Bar Size" in written.columns


@pytest.mark.unit
def test_set_corner_bar_sizes_no_op_for_empty_mapping():
    etabs = _RecordingEtabs(_reinforcing_table())
    prop_frame = PropFrame(etabs)

    assert prop_frame.set_corner_bar_sizes({}) == 0
    assert not etabs.database.write_calls
