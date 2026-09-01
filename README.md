### etabs_api

etabs_api is a package written with python to communicates with [CSI ETABS](https://www.csiamerica.com/products/etabs) (2018 and above versions) and [CSI SAFE](https://www.csiamerica.com/products/safe) Softwares.

## Installation
Stable Release:

`pip install etabs-api`

For getting the latest version: 
`pip install git+https://github.com/ebrahimraeyat/etabs_api.git`

## Simple example

```python
import find_etabs
etabs, filename = find_etabs.find_etabs(run=False, backup=False)
if (
    etabs is None or
    filename is None
    ):
    print('Error Occurred')
else:
    etabs.lock_and_unlock_model()
    ex, exn, exp, ey, eyn, eyp = etabs.load_patterns.get_seismic_load_patterns()

# Read Tables
table_key = 'Load Combination Definitions'
df = etabs.database.read(table_key, to_dataframe=True)
# write Tables
etabs.database.write(table_key=table_key, data=df)
```

## 3D visualization

Export a 3D view of the model (frames + areas) as a white-background PNG/JPG, in perspective or orthographic projection:

```python
etabs.visualization.export_3d_view(
    output_path='model_3d.png',
    view_mode='perspective',  # or 'orthographic'
    dpi=300,
)

# Or export both views at once
etabs.visualization.export_3d_view_both(output_dir='./visualizations/', dpi=300)
```

See [src/etabs_api/visualization/README.md](src/etabs_api/visualization/README.md) for details (color overrides, architecture).

## Concrete frame optimization

The internal optimizer uses discrete property groups for member dimensions,
material strengths, and column longitudinal reinforcement. Properties without
a choice range remain fixed at their member defaults. Beam reinforcement and
ties are not optimization variables. The optimizer does not require the
external `DGBM.py` file.

See [src/etabs_api/optimization/README.md](src/etabs_api/optimization/README.md) for a complete ETABS execution example, project callback structure, DGBM configuration, and GUI integration notes.

Install the optional LightGBM dependency to use DGBM screening:

```bash
pip install "etabs_api[optimization]"
```

```python
from etabs_api.optimization import (
    ConcreteMember,
    ControlSpec,
    DGBMSettings,
    ETABSConcreteEvaluator,
    ETABSMaterialCostCollector,
    GroupedConcreteOptimizationConfig,
    MaterialCostConfig,
    OptimizationSettings,
    PropertyGroup,
    design_results_control,
    make_column_pmm_control,
    make_drift_control,
    make_joint_shear_control,
    run_concrete_optimization,
)

config = GroupedConcreteOptimizationConfig(
    members=(
        ConcreteMember(
            "B1",
            "beam",
            defaults={"concrete_fc": 30, "rebar_fy": 400},
        ),
        ConcreteMember(
            "C1",
            "column",
            defaults={
                "concrete_fc": 30,
                "rebar_fy": 400,
                "longitudinal_bar_size": 20,
                "bars_2dir": 3,
                "bars_3dir": 3,
            },
        ),
    ),
    property_groups=(
        # No restriction: all width-height combinations are available.
        PropertyGroup(
            "beam_dimensions",
            ("B1",),
            {"width": (300, 350, 400), "height": (500, 550, 600)},
        ),
        # Only the listed column dimensions are available to the optimizer.
        PropertyGroup(
            "column_dimensions",
            ("C1",),
            {"width": (500, 550, 600), "height": (500, 550, 600)},
            allowed_combination_parameters=("width", "height"),
            allowed_combinations=(
                (500, 500),
                (550, 550),
                (600, 600),
            ),
        ),
        PropertyGroup(
            "column_rebar",
            ("C1",),
            {
                "longitudinal_bar_size": (20, 25),
                "bars_2dir": (3, 4, 5),
                "bars_3dir": (3, 4, 5),
            },
            allowed_combination_parameters=(
                "longitudinal_bar_size",
                "bars_2dir",
                "bars_3dir",
            ),
            allowed_combinations=(
                (20, 3, 3),
                (20, 4, 4),
                (25, 4, 4),
                (25, 5, 5),
            ),
        ),
    ),
)

def apply_design(etabs, design):
    # Each member receives its defaults merged with its selected properties.
    beam = design["B1"]
    column = design["C1"]
    # Lazily create/reuse sections, then assign them with etabs.prop_frame APIs.

costs = MaterialCostConfig(
    concrete_prices={30: 100.0, 40: 120.0},  # currency / m3
    default_rebar_price=1.0,                 # currency / kg
    # Sizes currently share one price; change individual values when needed.
    rebar_prices={20: 1.0, 25: 1.0},
    concrete_density=2400.0,                 # kg / m3
)

evaluator = ETABSConcreteEvaluator(
    etabs,
    apply_design,
    quantity_collector=ETABSMaterialCostCollector(costs),
    controls=(
        ControlSpec("design_results", design_results_control, policy="hard"),
        ControlSpec(
            "column_pmm",
            make_column_pmm_control(limit=1.05),
            policy="hard",
        ),
        ControlSpec("drift", make_drift_control(), policy="hard"),
        ControlSpec("joint_shear", make_joint_shear_control(), policy="hard"),
    ),
)
result = run_concrete_optimization(
    config,
    evaluator,
    settings=OptimizationSettings(
        population_size=20,
        max_iterations=50,
        seed=42,
        patience=10,
    ),
)

print(result.best_design)
print(result.best_evaluation)
```

For every new candidate, `ETABSConcreteEvaluator` sets ETABS to `N-mm`,
unlocks the model, applies the design, deletes stale results, runs a fresh
analysis and concrete design, and then collects quantities and controls.
Equivalent discrete candidates are cached by the optimizer. When
`material_cost` is available, it is the objective; hard controls such as PMM
and missing design results use feasibility-first ranking.

### Higher-level callback API

Applications can supply independent quantity and control callbacks instead of one
project-specific `collect_evaluation` function. The optimizer does not assign
special meaning to control names; limits and ETABS extraction logic belong to
the calling application.

```python
from etabs_api.optimization import (
    ControlResult,
    ControlSpec,
    ETABSConcreteEvaluator,
    QuantityResult,
)

def collect_quantities(context):
    summary = context.etabs.database.read(
        "Concrete Column Design Summary",
        to_dataframe=True,
    )
    context.cache["column_summary"] = summary
    return QuantityResult(
        rebar_quantity=calculate_rebar_quantity(summary),
        concrete_quantity=calculate_concrete_quantity(context.design),
    )

def column_stress_control(context):
    summary = context.cache["column_summary"]
    return ControlResult(
        value=float(summary["PMMRatio"].max()),
        limit=1.0,
        details={"critical_column": summary.loc[summary["PMMRatio"].idxmax(), "Label"]},
    )

cancelled = False
evaluator = ETABSConcreteEvaluator(
    etabs,
    apply_design,
    quantity_collector=collect_quantities,
    controls=(
        ControlSpec("column_stress", column_stress_control, policy="hard"),
        ControlSpec("project_drift", drift_control, policy="soft", penalty_weight=2.0),
        ControlSpec("torsional_irregularity", torsion_control, policy="hard"),
    ),
    cancel_requested=lambda: cancelled,
    progress_callback=lambda design, evaluation: update_ui(design, evaluation),
)

result = run_concrete_optimization(
    config,
    evaluator,
    evaluation_callback=lambda record: update_results_table(record.as_dict()),
)

best_snapshot = result.best_record.as_dict()
```

The evaluator runs one analysis and concrete design per uncached candidate.
Control callbacks run afterward and should only read results. Use
`context.cache` to share expensive table reads between callbacks. Hard controls
use feasibility-first ranking; soft controls add their weighted violation to
the configured objective penalty. The evaluator-level `progress_callback`
runs immediately after ETABS result collection. The optimization-level
`evaluation_callback` receives an `EvaluationRecord` after scoring, including

## Slab Rebar Optimization & Detailing

Install the detailing dependencies with `pip install "etabs_api[rebars]"`.
`rebars.optimizer` converts ETABS slab design strip demand into constructible rebar layouts, applying 2D boundary checks, 90° hook assignment, and effective depth ($d = h_{\text{slab}} - 25\text{ mm}$) rules. The DXF export unions each story's slab and beam footprints; any uncovered region inside the story perimeter is treated as an opening even when no ETABS opening object is defined.

```python
from pathlib import Path
import tempfile

from rebars import RebarOptimizer
from etabs_api.etabs_api_export.export_plans_to_dxf import export_to_dxf_slab_rebars

temp_dir = Path(tempfile.gettempdir()) / "etabs_api"
temp_dir.mkdir(exist_ok=True)

# Initialize optimizer with slab effective depth & 90° hook parameters
optimizer = RebarOptimizer(params={
    "d_effective": 225.0,            # mm (e.g. h_slab - 25 mm)
    "cover": 25.0,                  # mm cover distance
    "auto_hook_at_boundary": True,   # Detect slab boundaries & void openings
    "hook_length": 200.0,           # mm 90° hook leg length
})

# Run optimization on ETABS slab design strips & export to DXF
export_to_dxf_slab_rebars(
    etabs=etabs,
    filename=temp_dir / "slab_rebars_detailing.dxf",
    stories=["Story1"],
    top_bottom="both",
)
```
feasibility, penalties, control details, and the decoded design. Cached
candidates do not generate duplicate evaluation records.

To enable LightGBM screening while preserving periodic real ETABS evaluations:

```python
result = run_concrete_optimization(
    config,
    evaluator,
    algorithm="DGBM",
    dgbm_settings=DGBMSettings(
        optimization=OptimizationSettings(
            population_size=20,
            max_iterations=50,
            seed=42,
            patience=10,
        ),
        warmup_iterations=5,
        minimum_samples=20,
        retrain_interval=10,
        exploration_rate=0.15,
        minimum_real_evaluations_per_iteration=1,
    ),
)
```


