from types import SimpleNamespace
import math

import pandas as pd
import pytest

from etabs_api.design import Design
from etabs_api.optimization import (
    ETABSMaterialCostCollector,
    EvaluationContext,
    MaterialCostConfig,
    design_results_control,
    make_column_pmm_control,
)


class FakeFrameObj:
    def __init__(self):
        self.length_calls = []

    def get_length_of_frame(self, name):
        self.length_calls.append(name)
        return {"B1": 1000.0, "C1": 3000.0}[name]


class FakeDesign:
    def get_summary_results_beam(self, name):
        return pd.DataFrame({
            "TopArea": [900.0, 1000.0],
            "BotArea": [500.0, 450.0],
            "ErrorSummary": ["", ""],
        })

    def get_summary_results_column(self, name):
        return pd.DataFrame({
            "Location": [0.0, 3000.0],
            "PMMCombo": ["C1", "C2"],
            "PMMArea": [1800.0, 2000.0],
            "PMMRatio": [0.85, 1.02],
            "ErrorSummary": ["", ""],
        })


class FakeBulkDesign(FakeDesign):
    def __init__(self):
        self.beam_bulk_calls = []
        self.column_bulk_calls = []
        self.individual_calls = []

    def get_summary_results_beams(self, names):
        self.beam_bulk_calls.append(tuple(names))
        return {name: super().get_summary_results_beam(name) for name in names}

    def get_summary_results_columns(self, names):
        self.column_bulk_calls.append(tuple(names))
        return {name: super().get_summary_results_column(name) for name in names}

    def get_summary_results_beam(self, name):
        self.individual_calls.append(("beam", name))
        return super().get_summary_results_beam(name)

    def get_summary_results_column(self, name):
        self.individual_calls.append(("column", name))
        return super().get_summary_results_column(name)


def _context(design=None):
    etabs = SimpleNamespace(frame_obj=FakeFrameObj(), design=design or FakeDesign())
    return EvaluationContext(
        etabs=etabs,
        design={
            "B1": {
                "member_type": "beam",
                "width": 300,
                "height": 500,
                "concrete_fc": 30,
            },
            "C1": {
                "member_type": "column",
                "width": 500,
                "height": 500,
                "concrete_fc": 30,
                "longitudinal_bar_size": 20,
                "bars_2dir": 3,
                "bars_3dir": 3,
            },
        },
    )


@pytest.mark.unit
def test_material_cost_config_supports_common_and_size_specific_rebar_prices():
    config = MaterialCostConfig(
        concrete_prices={30: 100},
        default_rebar_price=2,
        rebar_prices={20: 3},
    )

    assert config.rebar_price() == 2
    assert config.rebar_price(16) == 2
    assert config.rebar_price(20) == 3
    assert config.concrete_density == 2400


@pytest.mark.unit
def test_etabs_material_cost_collector_calculates_quantities_and_cost():
    context = _context()
    collector = ETABSMaterialCostCollector(MaterialCostConfig(
        concrete_prices={30: 100},
        default_rebar_price=2,
        rebar_prices={20: 3},
    ))

    result = collector(context)

    beam_rebar_mass = 1500 * 1000 * 1e-9 * 7850
    column_area = 8 * math.pi * 20 ** 2 / 4
    column_rebar_mass = column_area * 3000 * 1e-9 * 7850
    assert result.concrete_quantity == pytest.approx(0.9)
    assert result.details["concrete_mass_kg"] == pytest.approx(2160)
    assert result.rebar_quantity == pytest.approx(beam_rebar_mass + column_rebar_mass)
    assert result.details["concrete_cost"] == pytest.approx(90)
    assert result.details["rebar_cost"] == pytest.approx(
        beam_rebar_mass * 2 + column_rebar_mass * 3
    )
    assert result.material_cost == pytest.approx(
        90 + beam_rebar_mass * 2 + column_rebar_mass * 3
    )
    assert result.design_failures == 0
    column_details = result.details["member_costs"]["C1"]
    assert column_details["quantity_basis"] == "specified_column_bars"
    assert column_details["total_bar_count"] == 8
    assert column_details["longitudinal_area_mm2"] == pytest.approx(column_area)


@pytest.mark.unit
def test_column_cost_uses_specified_bars_instead_of_identical_pmm_area():
    sparse_context = _context()
    dense_context = _context()
    dense_context.design["C1"]["bars_2dir"] = 4
    dense_context.design["C1"]["bars_3dir"] = 4
    collector = ETABSMaterialCostCollector(MaterialCostConfig(
        concrete_prices={30: 100},
        default_rebar_price=2,
    ))

    sparse = collector(sparse_context)
    dense = collector(dense_context)

    assert sparse_context.etabs.design.get_summary_results_column("C1")["PMMArea"].max() == 2000
    assert dense_context.etabs.design.get_summary_results_column("C1")["PMMArea"].max() == 2000
    assert dense.rebar_quantity > sparse.rebar_quantity
    assert (
        dense.details["member_costs"]["C1"]["total_bar_count"]
        > sparse.details["member_costs"]["C1"]["total_bar_count"]
    )


@pytest.mark.unit
def test_column_cost_applies_next_size_corner_bar_policy():
    context = _context()
    collector = ETABSMaterialCostCollector(MaterialCostConfig(
        concrete_prices={30: 100},
        default_rebar_price=2,
        corner_bar_size_catalog=(16, 20, 25),
        use_next_corner_bar_size=True,
    ))

    result = collector(context)

    column_details = result.details["member_costs"]["C1"]
    assert column_details["longitudinal_bar_diameter_mm"] == 20
    assert column_details["corner_bar_diameter_mm"] == 25
    assert column_details["longitudinal_area_mm2"] == pytest.approx(
        4 * math.pi * 25 ** 2 / 4 + 4 * math.pi * 20 ** 2 / 4
    )


@pytest.mark.unit
def test_material_cost_collector_caches_and_invalidates_member_lengths():
    context = _context()
    frame_obj = context.etabs.frame_obj
    collector = ETABSMaterialCostCollector(MaterialCostConfig(
        concrete_prices={30: 100},
        default_rebar_price=2,
    ))

    first = collector(context)
    second = collector(context)

    assert second.material_cost == pytest.approx(first.material_cost)
    assert frame_obj.length_calls == ["B1", "C1"]

    collector.clear_geometry_cache()
    collector(context)

    assert frame_obj.length_calls == ["B1", "C1", "B1", "C1"]


@pytest.mark.unit
def test_material_cost_collector_uses_bulk_design_summaries_when_available():
    design = FakeBulkDesign()
    context = _context(design)
    collector = ETABSMaterialCostCollector(MaterialCostConfig(
        concrete_prices={30: 100},
        default_rebar_price=2,
    ))

    result = collector(context)

    assert result.design_failures == 0
    assert design.beam_bulk_calls == [("B1",)]
    assert design.column_bulk_calls == [("C1",)]
    assert design.individual_calls == []


@pytest.mark.unit
def test_design_bulk_summary_readers_normalize_table_aliases():
    tables = {
        "Concrete Beam Design Summary": pd.DataFrame({
            "Unique Name": ["B1", "B2"],
            "Station": [0.0, 0.0],
            "Top Area": [1000.0, 900.0],
            "Bottom Area": [500.0, 450.0],
        }),
        "Concrete Column Design Summary": pd.DataFrame({
            "UniqueName": ["C1", "C2"],
            "Station": [0.0, 0.0],
            "PMM Area": [2000.0, 1800.0],
            "PMM Ratio": [0.9, 0.8],
        }),
    }

    class FakeDatabase:
        def table_name_that_containe_texts(self, texts):
            member_type = "Beam" if "Beam" in texts[0] else "Column"
            return f"Concrete {member_type} Design Summary"

        def read(self, table_key, to_dataframe):
            assert to_dataframe is True
            return tables[table_key]

    design = Design.__new__(Design)
    design.etabs = SimpleNamespace(database=FakeDatabase())

    beams = design.get_summary_results_beams(["B1"])
    columns = design.get_summary_results_columns(["C1"])

    assert set(beams) == {"B1"}
    assert set(columns) == {"C1"}
    assert beams["B1"].loc[0, "TopArea"] == pytest.approx(1000)
    assert beams["B1"].loc[0, "BotArea"] == pytest.approx(500)
    assert columns["C1"].loc[0, "PMMArea"] == pytest.approx(2000)
    assert columns["C1"].loc[0, "PMMRatio"] == pytest.approx(0.9)


@pytest.mark.unit
def test_standard_controls_use_configurable_maximum_pmm_and_design_failures():
    context = _context()
    ETABSMaterialCostCollector(MaterialCostConfig(
        concrete_prices={30: 100},
        default_rebar_price=2,
    ))(context)

    pmm = make_column_pmm_control(1.05)(context)
    design_results = design_results_control(context)

    assert pmm.value == pytest.approx(1.02)
    assert pmm.limit == pytest.approx(1.05)
    assert pmm.passed is True
    assert pmm.details == {
        "critical_column": "C1",
        "critical_combo": "C2",
        "critical_location": 3000.0,
        "ratio_column": "PMMRatio",
    }
    assert design_results.passed is True


@pytest.mark.unit
def test_column_pmm_control_reads_the_configured_ratio_column():
    context = _context()
    ETABSMaterialCostCollector(MaterialCostConfig(
        concrete_prices={30: 100},
        default_rebar_price=2,
    ))(context)
    context.cache["column_summaries"]["C1"]["CustomRatio"] = [0.4, 0.55]

    custom = make_column_pmm_control(1.0, ratio_column="CustomRatio")(context)
    missing = make_column_pmm_control(1.0, ratio_column="NotPresent")(context)

    assert custom.value == pytest.approx(0.55)
    assert custom.details["ratio_column"] == "CustomRatio"
    assert missing.value == 0.0

    with pytest.raises(ValueError, match="ratio_column"):
        make_column_pmm_control(1.0, ratio_column="")