import numpy as np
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

