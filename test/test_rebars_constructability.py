import numpy as np

from rebars import RebarOptimizer
from rebars.constructability import ConstructabilityScorer, ConstructabilityWeights


# ---------------------------------------------------------------------------
# Constructability scorer (R1..R7)
# ---------------------------------------------------------------------------

def test_r3_fewer_pieces_score_higher():
    scorer = ConstructabilityScorer()
    few = [
        {"bars": [("phi12", 2)], "length": 500, "shape": "Straight",
         "required_area": 200, "provided_area": 226.2, "start": 0, "end": 500},
    ]
    many = few + [
        {"bars": [("phi12", 2)], "length": 500, "shape": "Straight",
         "required_area": 200, "provided_area": 226.2, "start": 600, "end": 1100},
    ]
    # Isolate R3: more pieces must yield a more negative R3 contribution.
    assert scorer.breakdown(few)["R3"] > scorer.breakdown(many)["R3"]


def test_r1_penalizes_too_many_diameters():
    scorer = ConstructabilityScorer()
    two = [{"bars": [("phi12", 1), ("phi14", 1)], "length": 500, "shape": "Straight",
            "required_area": 200, "provided_area": 267, "start": 0, "end": 500}]
    four = [{"bars": [("phi10", 1), ("phi12", 1), ("phi14", 1), ("phi16", 1)],
             "length": 500, "shape": "Straight", "required_area": 200,
             "provided_area": 547, "start": 0, "end": 500}]
    assert scorer.score(two) > scorer.score(four)


def test_r6_congestion_uses_overlap():
    scorer = ConstructabilityScorer(ConstructabilityWeights(max_bars_per_point=4))
    # Two pieces of 3 bars each overlapping -> 6 bars at the overlap section.
    pieces = [
        {"bars": [("phi12", 3)], "length": 1000, "shape": "Straight",
         "required_area": 300, "provided_area": 339, "start": 0, "end": 1000},
        {"bars": [("phi12", 3)], "length": 1000, "shape": "Straight",
         "required_area": 300, "provided_area": 339, "start": 500, "end": 1500},
    ]
    assert scorer._max_bars_at_any_section(pieces) == 6
    # Non-overlapping -> max 3.
    pieces[1]["start"] = 1200
    pieces[1]["end"] = 2200
    assert scorer._max_bars_at_any_section(pieces) == 3


def test_normalized_score_in_range():
    scorer = ConstructabilityScorer()
    pieces = [{"bars": [("phi12", 2)], "length": 500, "shape": "Straight",
               "required_area": 200, "provided_area": 226.2, "start": 0, "end": 500}]
    val = scorer.normalized_score(pieces)
    assert 0.0 <= val <= 1.0


def test_breakdown_keys():
    scorer = ConstructabilityScorer()
    pieces = [{"bars": [("phi12", 2)], "length": 500, "shape": "Straight",
               "required_area": 200, "provided_area": 226.2, "start": 0, "end": 500}]
    bd = scorer.breakdown(pieces)
    for key in ["R1", "R2", "R3", "R4", "R5", "R6", "R7", "total", "normalized"]:
        assert key in bd


# ---------------------------------------------------------------------------
# Deterministic Pareto bar selection
# ---------------------------------------------------------------------------

def test_select_bars_pareto_is_nondominated_and_feasible():
    opt = RebarOptimizer(params={"max_bars_per_point": 4})
    front = opt.select_bars_pareto(420.0)
    assert front
    # Every solution must satisfy the required area.
    for sol in front:
        assert sol["provided_area"] >= 420.0
        assert sol["bar_count"] <= 4
    # No solution dominates another in the returned set.
    objs = [(s["waste"], s["bar_count"], s["diameter_penalty"]) for s in front]
    for i, a in enumerate(objs):
        for j, b in enumerate(objs):
            if i == j:
                continue
            dominates = all(x <= y for x, y in zip(b, a)) and any(x < y for x, y in zip(b, a))
            assert not dominates


def test_select_bars_pareto_deterministic():
    opt = RebarOptimizer()
    a = opt.select_bars_pareto(500.0)
    b = opt.select_bars_pareto(500.0)
    assert [s["bars"] for s in a] == [s["bars"] for s in b]


def test_score_constructability_from_run():
    opt = RebarOptimizer(params={"continuous_rebar_top": 157, "continuous_rebar_bot": 157})
    stations = np.array([0, 2000, 4000, 6000, 8000, 10000], dtype=float)
    req_top = np.array([120, 210, 520, 230, 180, 130], dtype=float)
    req_bot = np.array([100, 180, 280, 350, 190, 120], dtype=float)
    result = opt.run_from_arrays(stations, req_top, req_bot, strip_name="S1",
                                 strip_geometry={"length": 10000.0})
    designs = result["top"]["regions"] + result["bottom"]["regions"]
    bd = opt.score_constructability(designs)
    assert "total" in bd
    assert 0.0 <= bd["normalized"] <= 1.0


# ---------------------------------------------------------------------------
# Multi-solution generation + knee point
# ---------------------------------------------------------------------------

def _run_sample():
    opt = RebarOptimizer(params={"continuous_rebar_top": 157, "continuous_rebar_bot": 157})
    stations = np.array([0, 2000, 4000, 6000, 8000, 10000], dtype=float)
    req_top = np.array([120, 210, 520, 230, 180, 130], dtype=float)
    req_bot = np.array([100, 180, 280, 350, 190, 120], dtype=float)
    result = opt.run_from_arrays(stations, req_top, req_bot, strip_name="S1",
                                 strip_geometry={"length": 10000.0})
    return opt, result


def test_run_attaches_solutions():
    _, result = _run_sample()
    assert "solutions" in result
    sols = result["solutions"]
    for key in ["pareto", "min_weight", "min_waste", "max_constructability", "knee_point"]:
        assert key in sols


def test_special_solutions_are_consistent():
    _, result = _run_sample()
    sols = result["solutions"]
    pareto = sols["pareto"]
    assert pareto

    # Min-weight solution must have the lowest weight in the Pareto set.
    min_w = min(p["weight"] for p in pareto)
    assert abs(sols["min_weight"]["weight"] - min_w) < 1e-6

    # Min-waste solution must have the lowest waste in the Pareto set.
    min_waste = min(p["waste"] for p in pareto)
    assert abs(sols["min_waste"]["waste"] - min_waste) < 1e-6

    # Max-constructability must have the highest constructability.
    max_c = max(p["constructability"] for p in pareto)
    assert abs(sols["max_constructability"]["constructability"] - max_c) < 1e-6


def test_knee_point_is_in_pareto():
    _, result = _run_sample()
    sols = result["solutions"]
    knee = sols["knee_point"]
    assert knee is not None
    assert any(knee is p for p in sols["pareto"])
    assert not knee["schedule"].empty


def test_solutions_are_deterministic():
    opt1, r1 = _run_sample()
    opt2, r2 = _run_sample()
    assert r1["solutions"]["knee_point"]["weight"] == r2["solutions"]["knee_point"]["weight"]
    assert r1["solutions"]["min_waste"]["waste"] == r2["solutions"]["min_waste"]["waste"]


def test_compare_solutions_table():
    opt, result = _run_sample()
    table = opt.compare_solutions(result["solutions"])
    assert list(table.columns) == [
        "Strategy",
        "Weight_kg",
        "Waste_mm2",
        "Constructability",
        "Norm_Constructability",
        "Piece_Count",
        "Diameters",
    ]
    assert set(table["Strategy"]) == {
        "Min-Weight",
        "Min-Waste",
        "Max-Constructability",
        "Knee-Point",
    }
    # Min-weight row must not exceed any other strategy's weight.
    weights = dict(zip(table["Strategy"], table["Weight_kg"]))
    assert weights["Min-Weight"] <= min(weights.values()) + 1e-6
    assert (table["Norm_Constructability"].between(0.0, 1.0)).all()
