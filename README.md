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

The internal optimizer uses discrete catalogs for section and reinforcement choices. It does not require the external `DGBM.py` file.

See [src/etabs_api/optimization/README.md](src/etabs_api/optimization/README.md) for a complete ETABS execution example, project callback structure, DGBM configuration, and GUI integration notes.

Install the optional LightGBM dependency to use DGBM screening:

```bash
pip install "etabs_api[optimization]"
```

```python
from etabs_api.optimization import (
    ConcreteEvaluation,
    ConcreteMemberGroup,
    ConcreteOptimizationConfig,
    DGBMSettings,
    ETABSConcreteEvaluator,
    OptimizationSettings,
    run_concrete_optimization,
)

config = ConcreteOptimizationConfig(
    member_groups=(
        ConcreteMemberGroup(
            name="B1",
            member_type="beam",
            section_sizes=((500, 300), (550, 350), (600, 400)),
            longitudinal_diameters=(16, 18, 20),
            tie_diameters=(10, 12),
        ),
        ConcreteMemberGroup(
            name="C1",
            member_type="column",
            section_sizes=((500, 500), (550, 550), (600, 600)),
            longitudinal_diameters=(20, 25),
            tie_diameters=(10, 12),
        ),
    ),
)

def apply_design(etabs, design):
    # Map decoded group choices to model sections and reinforcement properties.
    beam_depth, beam_width = design["B1.section"]
    beam_bar_diameter = design["B1.longitudinal_diameter"]
    # Apply values with etabs.prop_frame / etabs.SapModel APIs.

def collect_evaluation(etabs, design):
    # Read design summaries and project-specific control results here.
    return ConcreteEvaluation(
        rebar_quantity=12500,
        concrete_quantity=240000,
        design_failures=0,
        control_ratios={
            "drift": 0.92,
            "torsion": 1.08,
            "joint_shear": 0.84,
            "column_pmm": 0.95,
        },
    )

evaluator = ETABSConcreteEvaluator(etabs, apply_design, collect_evaluation)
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

For every new candidate, `ETABSConcreteEvaluator` unlocks the model, applies the design, deletes stale results, runs a fresh analysis and concrete design, and then calls `collect_evaluation`. Equivalent discrete candidates are cached by the optimizer.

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


