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

## Auto-Generating Catalogs From The Current Model

Hand-writing `PropertyGroup`/`ConcreteMember` literals is tedious once a
project already has a nearly-optimal model. `etabs_api.optimization.auto_catalog`
derives them instead, by reading each beam/column's CURRENT section, rebar,
and material values and expanding them by a small, per-property tolerance:

```python
from etabs_api.optimization import (
    AutoCatalogConfig,
    StepTolerance,
    build_property_groups_from_catalog_file,
    generate_editable_catalog,
)

config = AutoCatalogConfig(
    column_width=StepTolerance(step=50.0, levels=1),   # +/- 5 cm
    column_height=StepTolerance(step=50.0, levels=2),  # +/- 5 and 10 cm
)
json_path = generate_editable_catalog(etabs, config=config)  # beam/column names optional

# Inspect/hand-edit json_path here (tweak a choice list, flip "enabled", etc.)

members, property_groups = build_property_groups_from_catalog_file(json_path)
config = GroupedConcreteOptimizationConfig(members=members, property_groups=property_groups)
```

If `beam_names`/`column_names` are omitted, every concrete beam/column in the
model is discovered via `FrameObj.get_beams_columns`. The generated JSON has
one entry per member/property: `{"enabled": bool, "choices": [...]}` — the
user (or a GUI) can freely edit `choices` or flip `enabled` before the second
call builds the final objects.

Each property has its own tolerance in `AutoCatalogConfig`:
`column_width`/`column_height`/`beam_width`/`beam_height` use `StepTolerance`
(current value snapped to the nearest multiple of `step`, then `levels`
neighbors each side — the exact current value is always kept as a choice
too). `longitudinal_bar_size`, `concrete_fc`, and `rebar_fy` use
`CatalogTolerance` (nearest entry in an ordered `catalog`, then `levels`
neighbors each side). Built-in default catalogs are provided — bar sizes
`(6,8,10,...,32)` mm (`etabs_api.optimization.rebar_sizes.STANDARD_BAR_SIZES_MM`),
concrete `fc` `(20,25,...,50)` MPa, rebar `fy` `(300,340,400,500)` MPa — and
are fully overridable. Width and height vary independently (a full
combination of both choice lists, not paired offsets).

Rebar material *names* (`"#8"`, `"8M"`, `"8d"`, `"8"`, or any project-specific
string) are not used to determine `longitudinal_bar_size`. Instead, the bar's
cross-sectional area is read from ETABS and converted to a diameter
(`rebar_sizes.diameter_from_area`), then snapped to the nearest entry in
`STANDARD_BAR_SIZES_MM` (or a custom catalog via `rebar_sizes.bar_size_from_area`).
Other national standards define different bar sizes; pass a different
`catalog` to `CatalogTolerance`/`bar_size_from_area` if this default list
does not match your project.

Every tolerance has its own `enabled` flag; `rebar_fy` defaults to
**disabled** (read as a single fixed value) since steel grade is usually a
project-wide choice, not a per-member optimization variable — pass
`rebar_fy=CatalogTolerance(enabled=True)` to opt in. `bars_2dir`/`bars_3dir`
are always read and kept fixed; they are not part of this tolerance feature.

Members that end up with identical choice sets are merged into a single
`PropertyGroup` to keep the discrete design space small.

## Connecting An Auto-Generated Catalog To A Real Run

`GroupedConcreteOptimizationConfig` and `ETABSConcreteEvaluator` still need an
`apply_design` callable that turns each decoded candidate back into ETABS
materials/sections. Because a catalog built by `auto_catalog` always decodes
to the same fixed shape (`member_type`, `width`, `height`, `concrete_fc`,
`rebar_fy`, plus `longitudinal_bar_size`/`bars_2dir`/`bars_3dir` for columns),
`make_auto_catalog_apply_design` builds that callable directly, without the
hand-written `_material_names`/`_section_name`/`apply_design` helpers shown in
the example below:

```python
from etabs_api.optimization import (
    AutoCatalogApplyDesignConfig,
    ETABSConcreteEvaluator,
    GroupedConcreteOptimizationConfig,
    OptimizationSettings,
    build_property_groups_from_catalog_file,
    generate_editable_catalog,
    make_auto_catalog_apply_design,
    run_concrete_optimization,
)

json_path = generate_editable_catalog(etabs)
members, property_groups = build_property_groups_from_catalog_file(json_path)
config = GroupedConcreteOptimizationConfig(members=members, property_groups=property_groups)

apply_design = make_auto_catalog_apply_design(
    AutoCatalogApplyDesignConfig(
        tie_material="OPT_TIE_FY300",   # must already exist in the model
        tie_size=10,
        tie_space=100.0,
        cover=40.0,
        rebar_fu_by_fy={300: 500, 340: 500, 400: 600, 500: 650},
    )
)
evaluator = ETABSConcreteEvaluator(etabs, apply_design, quantity_collector=...)

result = run_concrete_optimization(config, evaluator, settings=OptimizationSettings(population_size=4, max_iterations=2))
```

`AutoCatalogApplyDesignConfig` fixes the detailing inputs the catalog does not
vary: tie material/size/spacing, cover, and the `rebar_fy -> fu` mapping
needed whenever `add_rebar` must create a new steel grade. Missing mappings
use `fu = default_fu_factor * fy` (`default_fu_factor=1.25` by default), which
is sufficient for the current linear design workflow where `fu` does not
affect the analysis. Concrete and rebar
materials (`AUTO_C{fc}`, `AUTO_FY{fy}` by default) and sections
(`AUTO_B_...`/`AUTO_C_...` by default, one per unique candidate) are created
once and reused for every later occurrence; override the `*_name_prefix`
fields to avoid clashing with existing project names. Pass
`corner_bar_size_catalog`/`use_next_corner_bar_size=True` to make the corner
bar one size larger than the longitudinal bar, as
`resolve_corner_bar_size` does in the hand-written example below.

Provide a `quantity_collector` (see `ETABSMaterialCostCollector` below) or a
`collect_evaluation` callback and any `ControlSpec`s the project needs; only
section/material creation is generic.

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
    ControlSpec,
    DriftAnalysisLifecycle,
    DriftEvaluationSession,
    ETABSConcreteEvaluator,
    ETABSMaterialCostCollector,
    GroupedConcreteOptimizationConfig,
    MaterialCostConfig,
    MemberCheckExclusions,
    OptimizationSettings,
    PropertyGroup,
    design_results_control,
    make_column_pmm_control,
    make_beam_within_column_constraint,
    make_stacked_column_constraint,
    make_drift_control,
    make_joint_shear_control,
    make_torsion_control,
    run_concrete_optimization,
)


# Project input supplied by the higher-level application. FrameObj.SetSection
# expects ETABS object names, not visible labels. If labels are supplied, resolve
# them through _frame_names_from_labels before building the config.
BEAM_NAMES = ("81", "84", "87", "86", "57", "60", "62", "63")
COLUMN_NAMES = ("73", "74", "75", "76", "49", "50", "51", "52")
BEAM_LABELS = ()
COLUMN_LABELS = ()
REBAR_GRADES = {
    400: 600,  # fy: fu, MPa
    500: 650,
}
# Numeric diameters are resolved to the rebar property names available in ETABS.
BAR_SIZE_CHOICES = (20, 25)
FIXED_TIE_MATERIAL = "OPT_TIE_FY300"
FIXED_TIE_SIZE = 10
FIXED_TIE_SPACING = 100.0
FIXED_COVER = 40.0
PMM_LIMIT = 1.05
CHECK_BEAM_WITHIN_COLUMN = True
CHECK_STACKED_COLUMNS = True
# Roof columns may use a larger longitudinal bar than the column below them.
ROOF_COLUMN_NAMES = ()
USE_NEXT_CORNER_BAR_SIZE = False

# Prices use one project-defined currency. Concrete is priced per m3 and
# reinforcement per kg. All bar sizes currently have the same price, while
# the mapping preserves support for future size-specific prices.
MATERIAL_COSTS = MaterialCostConfig(
    concrete_prices={30: 100.0, 40: 120.0},
    default_rebar_price=1.0,
    rebar_prices={20: 1.0, 25: 1.0},
    concrete_density=2400.0,
    steel_density=7850.0,
    corner_bar_size_catalog=BAR_SIZE_CHOICES,
    use_next_corner_bar_size=USE_NEXT_CORNER_BAR_SIZE,
)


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
    _, _, bar_size_names = etabs.material.get_tie_main_rebar_all_sizes()
    try:
        tie_bar_name = bar_size_names[str(FIXED_TIE_SIZE)]
    except KeyError as error:
        raise RuntimeError(
            f"ETABS model has no rebar property for diameter {FIXED_TIE_SIZE}"
        ) from error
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
                    bar_size_names[str(properties["longitudinal_bar_size"])],
                    tie_bar_name,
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


def _frame_names_from_labels(etabs: Any, labels: tuple[str, ...]) -> tuple[str, ...]:
    wanted = {str(label) for label in labels}
    if not wanted:
        return ()
    names = etabs.SapModel.FrameObj.GetNameList()[1]
    matched = []
    found = set()
    for name in names:
        label, story, ret = etabs.SapModel.FrameObj.GetLabelFromName(name)
        if ret == 0 and str(label) in wanted:
            matched.append(str(name))
            found.add(str(label))
    missing = sorted(wanted - found)
    if missing:
        raise RuntimeError(f"Could not find ETABS frame labels: {missing}")
    return tuple(matched)


def _configured_frame_names(
    etabs: Any,
    names: tuple[str, ...],
    labels: tuple[str, ...],
) -> tuple[str, ...]:
    if names:
        return tuple(str(name) for name in names)
    return _frame_names_from_labels(etabs, labels)


def build_config(
    etabs: Any,
    beam_names: tuple[str, ...],
    column_names: tuple[str, ...],
) -> GroupedConcreteOptimizationConfig:
    conditional_parameters = ()
    if CHECK_BEAM_WITHIN_COLUMN:
        conditional_parameters += (make_beam_within_column_constraint(etabs, beam_names),)
    if CHECK_STACKED_COLUMNS:
        conditional_parameters += (
            make_stacked_column_constraint(
                etabs,
                column_names,
                bar_size_catalog=BAR_SIZE_CHOICES,
                use_next_corner_bar_size=USE_NEXT_CORNER_BAR_SIZE,
                exclusions=MemberCheckExclusions(
                    by_check={"longitudinal_rebar_size": frozenset(ROOF_COLUMN_NAMES)},
                ),
            ),
        )
    return GroupedConcreteOptimizationConfig(
        members=(
            *(ConcreteMember(name, "beam", defaults={"concrete_fc": 30, "rebar_fy": 400})
              for name in beam_names),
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
            ) for name in column_names),
        ),
        property_groups=(
            # Independent width and height choices create the Cartesian product.
            PropertyGroup(
                "beam_dimensions",
                beam_names,
                {
                    "width": (300, 350, 400, 450, 500),
                    "height": (450, 500, 550, 600),
                },
            ),
            PropertyGroup("beam_concrete", beam_names, {"concrete_fc": (30, 40)}),
            # Only the listed width-height pairs are permitted for columns.
            PropertyGroup(
                "column_dimensions",
                column_names,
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
            PropertyGroup("column_concrete", column_names, {"concrete_fc": (30, 40)}),
            PropertyGroup("column_rebar_fy", column_names, {"rebar_fy": (400, 500)}),
            PropertyGroup(
                "column_reinforcement",
                column_names,
                {
                    "longitudinal_bar_size": BAR_SIZE_CHOICES,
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
        conditional_parameters=conditional_parameters,
    )

def main() -> None:
    cancel_requested = False

    etabs = EtabsModel(attach_to_instance=True, backup=True, software="ETABS")
    if not etabs.success:
        raise RuntimeError("Could not attach to a running ETABS instance")

    beam_names = _configured_frame_names(etabs, BEAM_NAMES, BEAM_LABELS)
    column_names = _configured_frame_names(etabs, COLUMN_NAMES, COLUMN_LABELS)
    config = build_config(etabs, beam_names, column_names)
    drift_settings = dict(etabs.get_settings_from_model())
    drift_session = DriftEvaluationSession(period_mode="reuse_initial")
    drift_session.prepare(etabs, drift_settings)
    drift_lifecycle = DriftAnalysisLifecycle(
        session=drift_session,
        settings=drift_settings,
    )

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
        quantity_collector=ETABSMaterialCostCollector(MATERIAL_COSTS),
        controls=(
            ControlSpec("design_results", design_results_control, policy="hard"),
            ControlSpec(
                "column_pmm",
                make_column_pmm_control(PMM_LIMIT),
                policy="hard",
            ),
            ControlSpec(
                "torsion",
                make_torsion_control(drift_settings),
                policy="soft",
                penalty_weight=2.0,
            ),
            ControlSpec(
                "drift",
                make_drift_control(
                    drift_settings,
                    evaluation_session=drift_session,
                ),
                policy="hard",
            ),
            ControlSpec("joint_shear", make_joint_shear_control(), policy="hard"),
        ),
        cancel_requested=lambda: cancel_requested,
        prepare_analysis=drift_lifecycle.prepare_analysis,
        after_analysis=drift_lifecycle.after_analysis,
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


if __name__ == "__main__":
    main()
```

### Material cost basis

`ETABSMaterialCostCollector` expects ETABS dimensions in `N-mm`; the evaluator
sets those units before applying every candidate. It reports reinforcement in
kg, concrete in m3, concrete mass in kg, and cost in the project currency.
Concrete prices are per m3 and reinforcement prices are per kg.

Concrete volume is calculated from each decoded member's width, height, and
ETABS object length. Beam longitudinal reinforcement uses the ETABS design
envelope `TopArea + BotArea`. Column reinforcement uses the bars actually
specified by the candidate, not `PMMArea`. For `n2=bars_2dir`,
`n3=bars_3dir`, longitudinal-bar area `A_l`, and corner-bar area `A_c`:

```text
non_corner_count = 2 * (n2 - 2) + 2 * (n3 - 2)
total_count = 4 + non_corner_count
A_total = 4 * A_c + non_corner_count * A_l
mass_kg = A_total * length_mm * 1e-9 * steel_density_kg_m3
```

`PMMArea`, `PMMRatio`, and design messages are still read to validate the
candidate and run PMM controls. Shear reinforcement, ties, laps, anchorage,
waste, and code detailing are intentionally excluded at this stage.

`default_rebar_price` provides one common price for all sizes. A value in
`rebar_prices` overrides it when the decoded member has that exact
`longitudinal_bar_size`, so differentiated prices require no API change.
`concrete_density` defaults to `2400 kg/m3` and `steel_density` to
`7850 kg/m3`. Density affects reported mass; concrete cost remains volume
multiplied by its strength-specific unit price.

### Torsion and drift

`make_torsion_control(settings=None)` always evaluates the global maximum
diaphragm max/average ratio from **static seismic cases**. Dynamic results
never reclassify the structure. A raw ratio of exactly `1.2` remains regular
and passes; `1.2 < ratio <= 1.4` is torsional, and `ratio > 1.4` is severe.
The raw engineering ratio remains in `ControlResult.value`. A separate
normalized preference penalty is zero at `1.0`, rises linearly to `1.0` at
`1.2`, and then rises with the configurable torsional and severe factors.
Consequently all acceptable designs pass, while values closer to `1.0` rank
better.

`make_drift_control(settings=None)` reads the saved GUI settings from ETABS when
no dictionary is supplied and follows the saved static or dynamic mode, load
cases, story count, `Cd` values, structure type, and response-spectrum scale
settings. With no session it preserves the legacy per-call period workflow.
Pass a `DriftEvaluationSession` for explicit reference reuse, or a
`result_provider` callback when the GUI owns the entire period and result
workflow.

The **global static torsion assessment** governs the whole drift check:
`ratio <= 1.2` uses `Avg Drift` for every row; `ratio > 1.2` uses `Max Drift`
for every row. It compares the selected value with `Allowable Drift`.
Missing result tables fail both controls.

Evaluate `torsion` before `drift` in the `controls` tuple. A
`DriftAnalysisLifecycle` reads static torsion immediately after the candidate's
main analysis. If the building has more than three stories and is torsional,
it performs one additional dynamic analysis; drift then reads that current
candidate result without launching another analysis.

`DriftEvaluationSession(period_mode="reuse_initial")` builds T.EDB once from
the baseline model, before candidate sections are applied, and reuses its
periods, drift coefficients, case names, and scaling settings for the current
optimization run. It does **not** reuse candidate analysis results. Use
`period_mode="per_candidate"` to rebuild the T reference once for each
candidate when maximum period fidelity is required. Reuse is rejected if the
model path or relevant settings change.

`make_joint_shear_control(limit=1.0, settings=None)` checks the beam-column
joint shear ratios. By default (`source="api"`) it runs
`etabs.joint_shear` (`JointShearChecker`, ACI 318-19 §18.8 computed from the
model) and compares the maximum of its `Ratio` column with the limit; the
ductility level comes from `EtabsModel.get_x_and_y_system_ductility` —
`"intermediate"` (φ=0.75) when either direction is `"M"`, otherwise
`"high"` (φ=0.85). This is much cheaper than the ETABS path, which saves a
`js` copy of the model, changes the framing type, runs a design and reopens
the main file.

`source="etabs"` keeps that ETABS built-in behaviour for tools that still
want it: it calls `create_joint_shear_bcc_file` with the matching
`structure_type` (and optionally `ratio_columns=("BCMajRatio", "BCMinRatio")`
for a strong-column/weak-beam control) and compares the maximum of
`JSMajRatio`/`JSMinRatio` with its limit.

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

## Conditional Parameters

Use `PropertyGroup.allowed_combinations` when properties in one group must use
a prescribed catalog, such as permitted column width-height pairs. Use a
`ConditionalParameter` when a choice depends on another group or member. These
rules repair discrete candidates before optimizer caching, ETABS assignment,
analysis, or design. Post-analysis engineering checks remain `ControlSpec`
callbacks.

`make_beam_within_column_constraint(etabs, beam_names)` prepares the optional
beam-column geometry rule used in the example. It discovers every physical
column connected to the configured beams and uses the column local-axis
rotation reported by
`FrameObj.get_width_of_beams_connected_to_column_in_2_3_axis_direction`.
For a beam meeting a column face at deviation `theta`, it enforces:

```text
beam width / cos(theta) <= column face width
```

Local `+2/-2` faces use the column section height (`t3`); local `+3/-3`
faces use its width (`t2`). Candidate dimensions are used for columns included
in the optimization configuration, while other connected columns retain their
current ETABS dimensions. Invalid candidates are repaired deterministically by
the smallest catalog-index change, without increasing beam width or reducing
column dimensions. Unusable rectangular-section geometry and catalogs with no
feasible combination fail while the configuration is built.

Leave `CHECK_BEAM_WITHIN_COLUMN = False` to disable the rule and all related
topology inspection. Beam endpoints without a connected column are accepted.
Pass `exclusions=MemberCheckExclusions(members={...})` to skip a beam
entirely.

### Stacked-Column Hierarchy

`make_stacked_column_constraint(etabs, column_names)` prepares the optional
rule that keeps each column from being weaker than the column supporting it.
It discovers vertical stacks with `FrameObj.group_stacked_columns_by_points`
and forms every adjacent pair touching a configured column, including the
current section of a supporting column left out of optimization.

Every criterion from `CompareTwoColumnsEnum` is selectable through `checks`,
except `local_axes`, which is always enforced: if a column pair is not
aligned by a multiple of 90 degrees, dimension and bar-count comparisons are
meaningless, and building the rule fails immediately. The default `checks`
covers `section_area`, `corner_rebar_size`, `longitudinal_rebar_size`,
`total_rebar_area`, `section_dimension`, `rebar_number`, and `material`.
`rebar_slop` (the upper column's section may be up to 10 mm smaller than the
one below, after axis conversion) is opt-in; add it explicitly to `checks`.

Corner bar size is not an independent optimization choice: it always equals
the longitudinal bar size unless `use_next_corner_bar_size=True`, in which
case it becomes the next larger size from `bar_size_catalog`, clamped to the
catalog maximum. `PropFrame.create_concrete_column` accepts an optional
`corner_bar_size` so `apply_design` can create the matching section once
`resolve_corner_bar_size` picks the value.

Pass `exclusions=MemberCheckExclusions(...)` to skip an upper column from the
whole rule (`members={...}`) or from named checks only
(`by_check={"longitudinal_rebar_size": {...}}`), which is how a roof column
can use a larger longitudinal bar than the column below while every other
check, such as `corner_rebar_size`, still applies. Invalid candidates are
repaired deterministically by the smallest catalog-index change across the
upper and lower column, without weakening any check that was already
satisfied. Missing rebar/material data and catalogs with no feasible
combination fail while the configuration is built.

## Adding Project Controls

Every control has the same contract:

```python
from etabs_api.optimization import ControlResult


def project_control(context):
    value = read_or_calculate_from_fresh_etabs_results(context)
    return ControlResult(value=value, limit=project_limit, details={...})
```

Register the callback with any name. The optimizer has no built-in dependency
on names such as drift, torsion, joint shear, or PMM:

```python
controls=(
    ControlSpec("torsional_irregularity", torsion_control, policy="soft", penalty_weight=2.0),
    ControlSpec("project_drift", drift_control, policy="hard"),
    ControlSpec("joint_shear", joint_shear_control, policy="hard"),
)
```

Control callbacks must not modify the model or rerun analysis/design. Read
expensive ETABS tables in `collect_quantities`, place them in `context.cache`,
and reuse them from multiple controls.

## Performance behavior

- Every distinct repaired candidate receives a fresh ETABS analysis. Analysis
    results are never shared between different designs.
- Equivalent repaired candidates reuse the SOS/DGBM fitness cache.
- `reuse_initial` eliminates repeated T-file generation; `per_candidate`
    preserves the previous high-fidelity behavior.
- Frame lengths, discrete group choices, bounds, ownership lookups, and
    deterministic repair results are cached because they do not vary within a
    run.
- Concrete design summaries are read in two bulk table calls where the ETABS
    version exposes compatible schemas. Missing tables or fields automatically
    fall back to the per-member COM methods.
- `evaluation.details["timings"]` reports `apply_design`, `static_analysis`,
    optional `dynamic_analysis`, `concrete_design`, quantities, controls, and
    hook durations. Use these measurements before increasing population size.
- A raw SOS iteration can propose up to four candidates per organism. Start
    with a small smoke run, enable `patience`, and use DGBM only after collecting
    enough representative feasible samples.
- The live two-candidate regression records exactly one T-reference build and
    two main analysis calls in `reuse_initial` mode.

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
