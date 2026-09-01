import numpy as np
import pandas as pd
import pytest

from rebars import RebarOptimizer


def _sample_data():
    stations = np.array([0, 2000, 4000, 6000, 8000, 10000], dtype=float)
    req_top = np.array([120, 210, 520, 230, 180, 130], dtype=float)
    req_bot = np.array([100, 180, 280, 350, 190, 120], dtype=float)
    return stations, req_top, req_bot


def test_calculate_extra_non_negative():
    optimizer = RebarOptimizer(params={"continuous_rebar_top": 157.0})
    _, req_top, _ = _sample_data()
    extra = optimizer.calculate_extra(req_top, layer="top")
    assert np.all(extra >= 0.0)
    assert np.isclose(extra[0], 0.0)
    assert extra[2] > 300.0


def test_interpolation_and_region_detection():
    optimizer = RebarOptimizer()
    stations = np.array([0, 1000, 2000, 3000, 4000], dtype=float)
    extra = np.array([0.0, 0.0, 120.0, 0.0, 0.0], dtype=float)
    x_dense, y_dense = optimizer.interpolate(stations, extra)
    regions = optimizer.find_regions(x_dense, y_dense)

    assert len(x_dense) >= 1001
    assert len(regions) == 1
    assert regions[0]["peak_value"] > 100.0


def test_extend_merge_and_filter_regions():
    optimizer = RebarOptimizer(
        params={
            "extend_length": 500,
            "merge_gap_threshold": 600,
            "min_bar_length": 900,
            "min_area_threshold": 30,
        }
    )

    x = np.linspace(0, 6000, 1201)
    extra = np.zeros_like(x)
    extra[(x >= 1500) & (x <= 2000)] = 180
    extra[(x >= 2400) & (x <= 2800)] = 150

    regions = optimizer.find_regions(x, extra)
    assert len(regions) == 2

    extended = optimizer.extend_regions(regions, x, extra)
    merged = optimizer.merge_regions(extended)
    filtered = optimizer.filter_regions(merged)

    assert len(merged) == 1
    assert len(filtered) == 1
    assert filtered[0]["end"] - filtered[0]["start"] >= 900


def test_select_bars_constraints():
    optimizer = RebarOptimizer(params={"max_bars_per_point": 4})
    bars = optimizer.select_bars(420.0)
    assert bars
    assert sum(count for _, count in bars) <= 4
    provided = sum(optimizer.params.rebar_database[name] * count for name, count in bars)
    assert provided >= 420.0


def test_run_from_arrays_generates_schedule():
    optimizer = RebarOptimizer(params={"continuous_rebar_top": 157, "continuous_rebar_bot": 157})
    stations, req_top, req_bot = _sample_data()

    result = optimizer.run_from_arrays(
        stations=stations,
        required_top=req_top,
        required_bot=req_bot,
        strip_name="S1",
        strip_geometry={"length": 10000.0},
    )

    assert "top" in result and "bottom" in result
    assert "schedule" in result
    schedule = result["schedule"]
    assert not schedule.empty
    assert {"Strip", "Layer", "Piece_ID", "Bars", "Length_mm"}.issubset(schedule.columns)


def test_export_solution_image(tmp_path):
    pytest.importorskip("matplotlib")
    optimizer = RebarOptimizer(params={"continuous_rebar_top": 157, "continuous_rebar_bot": 157})
    stations, req_top, req_bot = _sample_data()
    result = optimizer.run_from_arrays(stations, req_top, req_bot, strip_name="S1")

    layout = result["solutions"]["knee_point"]
    written = optimizer.export_solution(layout, str(tmp_path / "strip_knee"), formats=("png",))

    assert "png" in written
    assert (tmp_path / "strip_knee.png").exists()
    assert (tmp_path / "strip_knee.png").stat().st_size > 0


def test_export_solution_dxf(tmp_path):
    pytest.importorskip("ezdxf")
    optimizer = RebarOptimizer(params={"continuous_rebar_top": 157, "continuous_rebar_bot": 157})
    stations, req_top, req_bot = _sample_data()
    result = optimizer.run_from_arrays(stations, req_top, req_bot, strip_name="S1")

    layout = result["solutions"]["min_weight"]
    written = optimizer.export_solution(layout, str(tmp_path / "strip_minw"), formats=("dxf",))

    assert "dxf" in written
    assert (tmp_path / "strip_minw.dxf").exists()


def test_plot_envelope_saves_image(tmp_path):
    pytest.importorskip("matplotlib")
    optimizer = RebarOptimizer(params={"continuous_rebar_top": 157, "continuous_rebar_bot": 157})
    stations, req_top, _ = _sample_data()
    result = optimizer.run_from_arrays(stations, req_top, req_top, strip_name="S1")

    path = tmp_path / "envelope_top.png"
    optimizer.plot_envelope(stations, req_top, result["top"]["regions"], "top", save_path=str(path))
    assert path.exists() and path.stat().st_size > 0


def test_run_from_etabs_slab_with_filters():
    class _MockDatabase:
        def get_slab_rebars_for_drawing(self, **kwargs):
            story_filter = kwargs.get("stories")
            layer_filter = kwargs.get("layers")
            top_bottom = kwargs.get("top_bottom", "both")
            data = pd.DataFrame(
                {
                    "Story": ["S1", "S1", "S1", "S1", "S2", "S2"],
                    "StripObject": ["ST1", "ST1", "ST1", "ST1", "ST2", "ST2"],
                    "Layer": ["A", "A", "A", "A", "B", "B"],
                    "Station": [0.0, 4000.0, 0.0, 4000.0, 0.0, 4000.0],
                    "Face": ["TOP", "TOP", "BOT", "BOT", "TOP", "TOP"],
                    "Area": [180.0, 260.0, 150.0, 210.0, 120.0, 140.0],
                    "GlobalX": [0, 4, 0, 4, 0, 4],
                    "GlobalY": [0, 0, 0, 0, 1, 1],
                    "Status": ["OK", "OK", "OK", "OK", "OK", "OK"],
                    "VArea": [0, 0, 0, 0, 0, 0],
                }
            )
            if story_filter is not None:
                data = data[data["Story"].isin(story_filter)]
            if layer_filter is not None:
                data = data[data["Layer"].isin(layer_filter)]
            if str(top_bottom).lower() == "top":
                data = data[data["Face"] == "TOP"]
            elif str(top_bottom).lower() == "bot":
                data = data[data["Face"] == "BOT"]
            return data.reset_index(drop=True)

    optimizer = RebarOptimizer(params={"continuous_rebar_top": 157, "continuous_rebar_bot": 157})
    result = optimizer.run_from_etabs_slab(
        database=_MockDatabase(),
        stories=["S1"],
        layers=["A"],
        top_bottom="both",
    )

    assert "input" in result and "strips" in result
    assert len(result["strips"]) == 1
    key = ("S1", "ST1", "A")
    assert key in result["strips"]
    strip_res = result["strips"][key]
    assert len(strip_res["top"]["regions"]) >= 1
    assert len(strip_res["bottom"]["regions"]) >= 1


def test_export_etabs_slab_to_dxf(tmp_path):
    pytest.importorskip("ezdxf")
    from collections import Counter
    import ezdxf

    class _MockStory:
        def storyname_and_levels(self):
            return {"S1": 0.0}

        def get_story_boundbox(self, story_name, len_unit='m'):
            return (0.0, 0.0, 4.0, 0.0)

    class _MockFrameObj:
        def get_beams_columns_on_stories(self):
            return {"S1": (["B1"], ["C1"])}

        def get_xy_of_frame_points(self, name):
            if name == "B1":
                return (0.0, 0.0, 4.0, 0.0)
            return (2.0, -0.5, 2.0, 0.5)

        def get_section_type_and_geometry(self, names):
            return {name: {"b": 0.3, "d": 0.5} for name in names}

        def get_section_name(self, name):
            return "RECT"

    class _MockSapFrameObj:
        def GetLocalAxes(self, name):
            return (0.0,)

    class _MockEtabs:
        def __init__(self):
            self.story = _MockStory()
            self.frame_obj = _MockFrameObj()
            self.SapModel = type("_Sap", (), {"FrameObj": _MockSapFrameObj()})()

    class _MockDatabase:
        def get_slab_rebars_for_drawing(self, **kwargs):
            return pd.DataFrame(
                {
                    "Story": ["S1", "S1", "S1", "S1"],
                    "StripObject": ["ST1", "ST1", "ST1", "ST1"],
                    "Layer": ["A", "A", "A", "A"],
                    "Station": [0.0, 4000.0, 0.0, 4000.0],
                    "Face": ["TOP", "TOP", "BOT", "BOT"],
                    "Area": [190.0, 260.0, 170.0, 240.0],
                    "GlobalX": [0.0, 4.0, 0.0, 4.0],
                    "GlobalY": [0.0, 0.0, 0.0, 0.0],
                    "Status": ["OK", "OK", "OK", "OK"],
                    "VArea": [0.0, 0.0, 0.0, 0.0],
                }
            )

    optimizer = RebarOptimizer(params={"continuous_rebar_top": 157, "continuous_rebar_bot": 157})
    bridge = optimizer.run_from_etabs_slab(database=_MockDatabase(), top_bottom="both")
    etabs = _MockEtabs()

    out = tmp_path / "slab_rebars_layout.dxf"
    optimizer.export_etabs_slab_to_dxf(etabs, bridge, str(out), solution_key="knee_point")

    assert out.exists()
    assert out.stat().st_size > 0

    doc = ezdxf.readfile(out)
    layer_names = {layer.dxf.name for layer in doc.layers}
    assert {"FLOOR_BEAM", "FLOOR_COLUMN", "FLOOR_NOTE", "REBAR_TOP", "REBAR_BOT"}.issubset(layer_names)

    counts = Counter(entity.dxf.layer for entity in doc.modelspace() if hasattr(entity.dxf, "layer"))
    assert counts["FLOOR_NOTE"] == 1
    assert counts["REBAR_TOP"] >= 1
    assert counts["REBAR_BOT"] >= 1


def test_2d_slab_boundary_and_hook_shape_assignment():
    from rebars.optimizer import is_point_outside_slab, RebarOptimizer

    # Define a 10m x 6m outer slab rectangle with a 2m x 2m central void / opening
    outer_slab = [(0.0, 0.0), (10000.0, 0.0), (10000.0, 6000.0), (0.0, 6000.0)]
    opening_void = [(4000.0, 2000.0), (6000.0, 2000.0), (6000.0, 4000.0), (4000.0, 4000.0)]

    # Points inside solid slab
    assert not is_point_outside_slab((2000.0, 3000.0), [outer_slab], [opening_void])
    assert not is_point_outside_slab((0.0, 3000.0), [outer_slab], [opening_void])
    assert not is_point_outside_slab((5000.0, 0.0), [outer_slab], [opening_void])
    # Point outside outer slab
    assert is_point_outside_slab((-500.0, 3000.0), [outer_slab], [opening_void])
    assert is_point_outside_slab((10500.0, 3000.0), [outer_slab], [opening_void])
    # Point inside opening void
    assert is_point_outside_slab((5000.0, 3000.0), [outer_slab], [opening_void])

    # Test assign_shapes with 2D boundary function
    optimizer = RebarOptimizer(params={"auto_hook_at_boundary": True})
    regions = [
        {"start": 0.0, "end": 1500.0, "length": 1500.0, "peak_value": 200.0},
        {"start": 2000.0, "end": 4500.0, "length": 2500.0, "peak_value": 250.0},
    ]

    def _mock_xy(station: float):
        # Strip running along y = 3000 from x = -200 to x = 8000
        return (station - 200.0, 3000.0)

    strip_geom = {
        "length": 8000.0,
        "slab_polygons": [outer_slab],
        "opening_polygons": [opening_void],
        "xy_func": _mock_xy,
    }

    assigned = optimizer.assign_shapes(regions, strip_geom)
    # Region 0: station 0.0 (x = -200.0, outside slab -> hook_start=True), station 1500 (x = 1300.0, inside -> hook_end=False) -> L-shape
    assert assigned[0]["shape"] == "L-shape"
    assert assigned[0]["hook_start"] is True
    assert assigned[0]["hook_end"] is False

    # Region 1: station 2000.0 (x = 1800.0, inside -> hook_start=False), station 4500.0 (x = 4300.0, inside opening -> hook_end=True) -> L-shape
    assert assigned[1]["shape"] == "L-shape"
    assert assigned[1]["hook_end"] is True


def test_beam_keepout_hook_uses_cover_before_beam_after_development_extension():
    from rebars.optimizer import RebarOptimizer

    optimizer = RebarOptimizer(params={"auto_hook_at_boundary": True, "d_effective": 400.0, "cover": 25.0})
    regions = [{"start": 1000.0, "end": 4800.0, "length": 3800.0, "peak_value": 200.0}]
    beam_polygon = [(5000.0, -500.0), (5600.0, -500.0), (5600.0, 500.0), (5000.0, 500.0)]

    assigned = optimizer.assign_shapes(
        regions,
        {
            "length": 7000.0,
            "beam_polygons": [beam_polygon],
            "xy_func": lambda station: (float(station), 0.0),
        },
    )

    assert assigned[0]["shape"] == "L-shape"
    assert assigned[0]["hook_start"] is False
    assert assigned[0]["hook_end"] is True
    assert assigned[0]["end"] == pytest.approx(4975.0, abs=1e-3)
    assert assigned[0]["length"] == pytest.approx(3975.0, abs=1e-3)


def test_rebar_crossing_opening_is_split_at_both_opening_edges():
    from rebars.optimizer import RebarOptimizer

    optimizer = RebarOptimizer(params={"auto_hook_at_boundary": True, "d_effective": 400.0, "cover": 25.0})
    regions = [{"start": 1000.0, "end": 9000.0, "length": 8000.0, "peak_value": 200.0}]
    opening = [(4000.0, -500.0), (6000.0, -500.0), (6000.0, 500.0), (4000.0, 500.0)]

    assigned = optimizer.assign_shapes(
        regions,
        {
            "length": 10000.0,
            "opening_polygons": [opening],
            "xy_func": lambda station: (float(station), 0.0),
        },
    )

    assert len(assigned) == 2
    assert assigned[0]["start"] == pytest.approx(1000.0)
    assert assigned[0]["end"] == pytest.approx(3975.0, abs=1e-3)
    assert assigned[0]["hook_end"] is True
    assert assigned[1]["start"] == pytest.approx(6025.0, abs=1e-3)
    assert assigned[1]["end"] == pytest.approx(9000.0)
    assert assigned[1]["hook_start"] is True


def test_hook_length_calculated_from_max_bar_diameter():
    optimizer = RebarOptimizer()
    # Single bar diameter phi16 -> 12 * 16 = 192 mm
    bars_16 = [("phi16", 2)]
    assert optimizer._get_max_bar_diameter(bars_16) == 16.0

    # Mixed bar diameters phi16 and phi20 -> max is 20 -> 12 * 20 = 240 mm
    bars_mixed = [("phi16", 2), ("phi20", 1)]
    assert optimizer._get_max_bar_diameter(bars_mixed) == 20.0


def test_generate_etabs_slab_summary_table():
    class _MockDatabase:
        def get_slab_rebars_for_drawing(self, **kwargs):
            return pd.DataFrame(
                {
                    "Story": ["S1", "S1", "S1", "S1"],
                    "StripObject": ["ST1", "ST1", "ST1", "ST1"],
                    "Layer": ["A", "A", "A", "A"],
                    "Station": [0.0, 4000.0, 0.0, 4000.0],
                    "Face": ["TOP", "TOP", "BOT", "BOT"],
                    "Area": [190.0, 260.0, 170.0, 240.0],
                    "GlobalX": [0.0, 4.0, 0.0, 4.0],
                    "GlobalY": [0.0, 0.0, 0.0, 0.0],
                    "Status": ["OK", "OK", "OK", "OK"],
                    "VArea": [0.0, 0.0, 0.0, 0.0],
                }
            )

    optimizer = RebarOptimizer(params={"continuous_rebar_top": 157, "continuous_rebar_bot": 157})
    bridge = optimizer.run_from_etabs_slab(database=_MockDatabase(), top_bottom="both")
    summary_df = optimizer.generate_etabs_slab_summary_table(bridge)

    assert not summary_df.empty
    expected_cols = {
        "Story", "StripObject", "Layer", "Station", "GlobalX", "GlobalY",
        "As_req_TOP", "As_1.33_TOP", "As_cont_TOP", "As_drawn_TOP",
        "As_req_BOT", "As_1.33_BOT", "As_cont_BOT", "As_drawn_BOT"
    }
    assert expected_cols.issubset(summary_df.columns)
    assert np.isclose(summary_df.loc[0, "As_1.33_TOP"], round(190.0 * 1.33, 2))
    assert summary_df.loc[0, "As_drawn_TOP"] >= 157.0

