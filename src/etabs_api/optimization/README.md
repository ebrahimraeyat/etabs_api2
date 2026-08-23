# ETABS Concrete Optimization Guide

This package optimizes decoded design variables while the calling application
owns all project-specific ETABS data: member groups, available sections,
quantity calculations, and engineering controls.

## Requirements

- Windows with ETABS installed and a model open.
- The model must already contain valid analysis cases, concrete design
    combinations, and rebar size definitions used by column choices. Candidate
    concrete/rebar materials and frame sections can be created by `apply_design`.
- Install the project and the optional DGBM dependency in the active virtual
  environment:

```powershell
python -m pip install -e ".[optimization]"
```

Always optimize a backup or copied model. Candidate evaluation changes section
assignments repeatedly.

## Property Groups

The optimization variables are discrete property groups. A member can belong
to several groups when each group controls a different property. The same
`(member, property)` pair cannot be controlled by more than one group. Each
group defines one or more property catalogs.

- With no `allowed_combinations`, all combinations of the property catalogs
    participate in optimization.
- With non-empty `allowed_combinations`, only those tuples participate.
    `allowed_combination_parameters` names their values in order and must
    contain exactly the group's property names. Invalid combinations are never
    sent to ETABS.
- Properties absent from all groups remain fixed at the value in the member's
    `defaults`. If a property is also absent from `defaults`, the applicator can
    leave the current ETABS value unchanged.
- Beam reinforcement areas and ties are not optimization variables; ETABS
    concrete design calculates required beam reinforcement.
- Column variables may include `bars_2dir`, `bars_3dir`, and
    `longitudinal_bar_size`. Tie size and spacing remain fixed project inputs.

## Complete ETABS Example

The following example attaches to the running ETABS instance, creates candidate
materials and sections when first needed, assigns them to project-defined
members, runs fresh analysis and concrete design for every uncached candidate,
reads beam and column design summaries, checks column PMM as a hard constraint,
and saves the best design to a new file.

Change the member names, material grades, bar-size names, and fixed detailing
inputs to match the open model before running it.

```python
from __future__ import annotations

from typing import Any

from etabs_api.etabs_obj import EtabsModel
from etabs_api.optimization import (
    ConcreteMember,
    ControlResult,
    ControlSpec,
    ETABSConcreteEvaluator,
    GroupedConcreteOptimizationConfig,
    OptimizationSettings,
    PropertyGroup,
    QuantityResult,
    run_concrete_optimization,
)


# Project input supplied by the higher-level application.
BEAM_NAMES = ("B1", "B2", "B3")
COLUMN_NAMES = ("C1", "C2", "C3")
REBAR_GRADES = {
    400: 600,  # fy: fu, MPa
    500: 650,
}
# ETABS rebar-size property names, not material names.
BAR_SIZE_NAMES = {20: "20", 25: "25"}
FIXED_TIE_MATERIAL = "OPT_TIE_FY300"
FIXED_TIE_SIZE = "10"
FIXED_TIE_SPACING = 100.0
FIXED_COVER = 40.0


def _material_names(properties):
    fc = properties["concrete_fc"]
    fy = properties["rebar_fy"]
    return f"OPT_C{fc:g}", f"OPT_REBAR_FY{fy:g}"


def _ensure_materials(etabs, properties):
    concrete_name, rebar_name = _material_names(properties)
    existing = set(etabs.material.get_name_list())
    if concrete_name not in existing:
        etabs.material.add_concrete(concrete_name, properties["concrete_fc"])
    if rebar_name not in existing:
        etabs.material.add_rebar(
            rebar_name,
            properties["rebar_fy"],
            REBAR_GRADES[properties["rebar_fy"]],
        )
    if FIXED_TIE_MATERIAL not in existing:
        etabs.material.add_rebar(FIXED_TIE_MATERIAL, 300, 500)
    return concrete_name, rebar_name


def _section_name(properties):
    prefix = "B" if properties["member_type"] == "beam" else "C"
    parts = [
        "OPT",
        prefix,
        f"W{properties['width']:g}",
        f"H{properties['height']:g}",
        f"FC{properties['concrete_fc']:g}",
        f"FY{properties['rebar_fy']:g}",
    ]
    if properties["member_type"] == "column":
        parts.extend((
            f"N2{properties['bars_2dir']}",
            f"N3{properties['bars_3dir']}",
            f"D{properties['longitudinal_bar_size']}",
        ))
    return "_".join(parts)


def apply_design(etabs: Any, design: dict[str, Any]) -> None:
    """Create each unique candidate section once, then assign it."""
    existing_sections = set(etabs.prop_frame.get_name_list())
    for frame_name, properties in design.items():
        concrete_name, rebar_name = _ensure_materials(etabs, properties)
        section_name = _section_name(properties)
        if section_name not in existing_sections:
            if properties["member_type"] == "beam":
                created = etabs.prop_frame.create_concrete_beam(
                    section_name,
                    concrete_name,
                    properties["height"],
                    properties["width"],
                    rebar_name,
                    FIXED_TIE_MATERIAL,
                    FIXED_COVER,
                )
            else:
                created = etabs.prop_frame.create_concrete_column(
                    section_name,
                    concrete_name,
                    properties["height"],
                    properties["width"],
                    rebar_name,
                    FIXED_TIE_MATERIAL,
                    FIXED_COVER,
                    properties["bars_3dir"],
                    properties["bars_2dir"],
                    BAR_SIZE_NAMES[properties["longitudinal_bar_size"]],
                    FIXED_TIE_SIZE,
                    tie_space=FIXED_TIE_SPACING,
                )
            if not created:
                raise RuntimeError(f"Could not create ETABS section {section_name!r}")
            existing_sections.add(section_name)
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

    for frame_name in BEAM_NAMES:
        summary = context.etabs.design.get_summary_results_beam(frame_name)
        beam_summaries[frame_name] = summary
        if _has_design_error(summary):
            design_failures += 1
            continue
        required_rebar_index += float(summary["TopArea"].astype(float).max())
        required_rebar_index += float(summary["BotArea"].astype(float).max())
        required_rebar_index += float(summary["VMajorArea"].astype(float).max())

    for frame_name in COLUMN_NAMES:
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

config = GroupedConcreteOptimizationConfig(
    members=(
        *(ConcreteMember(name, "beam", defaults={"concrete_fc": 30, "rebar_fy": 400})
          for name in BEAM_NAMES),
        *(ConcreteMember(
            name,
            "column",
            defaults={
                "concrete_fc": 30,
                "rebar_fy": 400,
                "longitudinal_bar_size": 20,
                "bars_2dir": 3,
                "bars_3dir": 3,
            },
        ) for name in COLUMN_NAMES),
    ),
    property_groups=(
        # Independent width and height choices create the Cartesian product.
        PropertyGroup(
            "beam_dimensions",
            BEAM_NAMES,
            {
                "width": (300, 350, 400, 450, 500),
                "height": (450, 500, 550, 600),
            },
        ),
        PropertyGroup("beam_concrete", BEAM_NAMES, {"concrete_fc": (30, 40)}),
        # Only the listed width-height pairs are permitted for columns.
        PropertyGroup(
            "column_dimensions",
            COLUMN_NAMES,
            {
                "width": (450, 500, 550, 600),
                "height": (450, 500, 550, 600),
            },
            allowed_combination_parameters=("width", "height"),
            allowed_combinations=(
                (450, 450),
                (500, 500),
                (550, 550),
                (600, 600),
            ),
        ),
        PropertyGroup("column_concrete", COLUMN_NAMES, {"concrete_fc": (30, 40)}),
        PropertyGroup("column_rebar_fy", COLUMN_NAMES, {"rebar_fy": (400, 500)}),
        PropertyGroup(
            "column_reinforcement",
            COLUMN_NAMES,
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
