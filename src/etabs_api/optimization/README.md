# ETABS Concrete Optimization Guide

This package optimizes decoded design variables while the calling application
owns all project-specific ETABS data: member groups, available sections,
quantity calculations, and engineering controls.

## Requirements

- Windows with ETABS installed and a model open.
- The model must already contain valid analysis cases, concrete design
  combinations, materials, and every candidate frame section.
- Install the project and the optional DGBM dependency in the active virtual
  environment:

```powershell
python -m pip install -e ".[optimization]"
```

Always optimize a backup or copied model. Candidate evaluation changes section
assignments repeatedly.

## Complete ETABS Example

The following example attaches to the running ETABS instance, assigns existing
sections to two project-defined member groups, runs fresh analysis and concrete
design for every uncached candidate, reads beam and column design summaries,
checks column PMM as a hard constraint, and saves the best design to a new file.

Change `GROUP_MEMBERS` and `SECTION_NAMES` to match the open model before
running it.

```python
from __future__ import annotations

from typing import Any

from etabs_api.etabs_obj import EtabsModel
from etabs_api.optimization import (
    ConcreteMemberGroup,
    ConcreteOptimizationConfig,
    ControlResult,
    ControlSpec,
    ETABSConcreteEvaluator,
    OptimizationSettings,
    QuantityResult,
    run_concrete_optimization,
)


# Project input supplied by the higher-level application.
GROUP_MEMBERS = {
    "BEAMS": ("B1", "B2", "B3"),
    "COLUMNS": ("C1", "C2", "C3"),
}

# Each section must already exist in the open ETABS model. Dimensions use the
# model's current length unit and are the optimization choices exposed to users.
SECTION_NAMES = {
    "BEAMS": {
        (500.0, 300.0): "B500X300",
        (550.0, 350.0): "B550X350",
        (600.0, 400.0): "B600X400",
    },
    "COLUMNS": {
        (500.0, 500.0): "C500X500",
        (550.0, 550.0): "C550X550",
        (600.0, 600.0): "C600X600",
    },
}


def apply_design(etabs: Any, design: dict[str, Any]) -> None:
    """Assign the decoded section choice to every member in each group."""
    for group_name, frame_names in GROUP_MEMBERS.items():
        dimensions = design[f"{group_name}.section"]
        section_name = SECTION_NAMES[group_name][dimensions]
        for frame_name in frame_names:
            result = etabs.SapModel.FrameObj.SetSection(frame_name, section_name)
            if result not in (None, 0):
                raise RuntimeError(
                    f"Could not assign section {section_name!r} to {frame_name!r}: {result}"
                )


def _has_design_error(summary) -> bool:
    if summary is None or summary.empty:
        return True
    errors = summary["ErrorSummary"].fillna("").astype(str).str.strip()
    return bool(errors.ne("").any())


def collect_quantities(context) -> QuantityResult:
    """Read fresh ETABS design summaries once and share them with controls."""
    beam_summaries = {}
    column_summaries = {}
    required_rebar_index = 0.0
    design_failures = 0

    for frame_name in GROUP_MEMBERS["BEAMS"]:
        summary = context.etabs.design.get_summary_results_beam(frame_name)
        beam_summaries[frame_name] = summary
        if _has_design_error(summary):
            design_failures += 1
            continue
        required_rebar_index += float(summary["TopArea"].astype(float).max())
        required_rebar_index += float(summary["BotArea"].astype(float).max())
        required_rebar_index += float(summary["VMajorArea"].astype(float).max())

    for frame_name in GROUP_MEMBERS["COLUMNS"]:
        summary = context.etabs.design.get_summary_results_column(frame_name)
        column_summaries[frame_name] = summary
        if _has_design_error(summary):
            design_failures += 1
            continue
        required_rebar_index += float(summary["PMMArea"].astype(float).max())

    context.cache["beam_summaries"] = beam_summaries
    context.cache["column_summaries"] = column_summaries
    context.cache["design_failures"] = design_failures

    # This example minimizes a required-area index. A production application
    # should replace it with kg, cost, or embodied carbon using member lengths,
    # selected bar layouts, and project unit conversions.
    return QuantityResult(
        rebar_quantity=required_rebar_index,
        details={"quantity_basis": "required reinforcement area envelope"},
    )


def column_pmm_control(context) -> ControlResult:
    """Return the maximum PMM demand/capacity value from fresh design results."""
    maximum_ratio = 0.0
    critical_column = None
    for frame_name, summary in context.cache["column_summaries"].items():
        if summary is None or summary.empty:
            continue
        ratios = summary["PMMRatio"].astype(float)
        frame_maximum = float(ratios.max())
        if frame_maximum > maximum_ratio:
            maximum_ratio = frame_maximum
            critical_column = frame_name
    return ControlResult(
        value=maximum_ratio,
        limit=1.0,
        details={"critical_column": critical_column},
    )


def design_results_control(context) -> ControlResult:
    """Treat missing or failed ETABS design summaries as a hard constraint."""
    failures = context.cache["design_failures"]
    return ControlResult(
        value=float(failures + 1),
        limit=1.0,
        details={"failed_members": failures},
    )


etabs = EtabsModel(attach_to_instance=True, backup=True, software="ETABS")
if not etabs.success:
    raise RuntimeError("Could not attach to a running ETABS instance")

config = ConcreteOptimizationConfig(
    member_groups=(
        ConcreteMemberGroup(
            name="BEAMS",
            member_type="beam",
            section_sizes=tuple(SECTION_NAMES["BEAMS"]),
        ),
        ConcreteMemberGroup(
            name="COLUMNS",
            member_type="column",
            section_sizes=tuple(SECTION_NAMES["COLUMNS"]),
        ),
    ),
)

cancel_requested = False


def report_progress(record) -> None:
    snapshot = record.as_dict()
    print(
        f"evaluation={len(progress) + 1}, "
        f"score={snapshot['score']:.3f}, "
        f"feasible={snapshot['feasible']}"
    )
    progress.append(snapshot)


progress = []
evaluator = ETABSConcreteEvaluator(
    etabs,
    apply_design,
    quantity_collector=collect_quantities,
    controls=(
        ControlSpec("design_results", design_results_control, policy="hard"),
        ControlSpec("column_pmm", column_pmm_control, policy="hard"),
    ),
    cancel_requested=lambda: cancel_requested,
)

# Start with a small smoke run. Increase population_size and max_iterations only
# after validating section assignments, quantities, and controls on the model.
result = run_concrete_optimization(
    config,
    evaluator,
    algorithm="SOS",
    settings=OptimizationSettings(
        population_size=4,
        max_iterations=2,
        seed=42,
    ),
    evaluation_callback=report_progress,
)

print("Best design:", result.best_design)
print("Best evaluation:", result.best_record.as_dict())

# The model is left at the last evaluated candidate. Reapply and verify the best
# design before saving it under a new filename.
best_evaluation = evaluator(result.best_design)
if any(not control.result.passed for control in best_evaluation.controls.values()):
    raise RuntimeError("The best design failed verification before saving")

_, output_path = etabs.save_in_folder_and_add_name(
    folder_name="optimization_results",
    name="best_concrete_design",
)
print("Saved optimized model:", output_path)
```

Save the example as a script in the higher-level application and run it with
the same environment in which `etabs_api` is installed:

```powershell
python run_etabs_optimization.py
```

## Using DGBM

After the smoke run works, enable LightGBM-assisted screening by replacing the
final call settings:

```python
from etabs_api.optimization import DGBMSettings

result = run_concrete_optimization(
    config,
    evaluator,
    algorithm="DGBM",
    dgbm_settings=DGBMSettings(
        optimization=OptimizationSettings(
            population_size=12,
            max_iterations=30,
            seed=42,
            patience=8,
        ),
        warmup_iterations=3,
        minimum_samples=20,
        retrain_interval=10,
        exploration_rate=0.15,
        minimum_real_evaluations_per_iteration=1,
    ),
    evaluation_callback=report_progress,
)
```

DGBM can reduce expensive ETABS evaluations, but only real ETABS callback
results establish feasibility. Screening remains disabled until at least one
feasible sample has been observed.

## Adding Project Controls

Every control has the same contract:

```python
def project_control(context):
    value = read_or_calculate_from_fresh_etabs_results(context)
    return ControlResult(value=value, limit=project_limit, details={...})
```

Register the callback with any name. The optimizer has no built-in dependency
on names such as drift, torsion, joint shear, or PMM:

```python
controls=(
    ControlSpec("project_drift", drift_control, policy="hard"),
    ControlSpec("torsional_irregularity", torsion_control, policy="soft", penalty_weight=2.0),
    ControlSpec("joint_shear", joint_shear_control, policy="hard"),
)
```

Control callbacks must not modify the model or rerun analysis/design. Read
expensive ETABS tables in `collect_quantities`, place them in `context.cache`,
and reuse them from multiple controls.

## GUI Integration

- Run ETABS COM work sequentially in one owning thread/process.
- Set the value used by `cancel_requested` to stop before the next real ETABS
  evaluation.
- Use `evaluation_callback` to update a results table from
  `EvaluationRecord.as_dict()`.
- Use `result.evaluation_records` for the complete scored history and
  `result.best_record` for the selected design.
- Do not save over the source model. Reapply, verify, and save the best design
  to a new path.
