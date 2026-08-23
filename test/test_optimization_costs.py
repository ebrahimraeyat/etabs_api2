from types import SimpleNamespace

import pandas as pd
import pytest

from etabs_api.optimization import (
    ETABSMaterialCostCollector,
    EvaluationContext,
    MaterialCostConfig,
    design_results_control,
    make_column_pmm_control,
)


class FakeFrameObj:
    def get_length_of_frame(self, name):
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


def _context():
    etabs = SimpleNamespace(frame_obj=FakeFrameObj(), design=FakeDesign())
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

    assert result.concrete_quantity == pytest.approx(0.9)
    assert result.details["concrete_mass_kg"] == pytest.approx(2160)
    assert result.rebar_quantity == pytest.approx(58.875)
    assert result.details["concrete_cost"] == pytest.approx(90)
    assert result.details["rebar_cost"] == pytest.approx(164.85)
    assert result.material_cost == pytest.approx(254.85)
    assert result.design_failures == 0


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
    }
    assert design_results.passed is True