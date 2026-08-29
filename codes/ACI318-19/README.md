# ACI 318M-19 Standard Hook Development

This folder contains an ETABS-independent calculator for the development
length of a deformed bar terminating in a standard hook in tension. All input
lengths are in millimetres and stresses are in MPa.

`ldh` is measured from the critical section to the outside end or edge of the
hook. The same development-length calculation applies to qualifying 90-degree
and 180-degree standard hooks; bend diameter, tail extension, and fabrication
cut length are not calculated here.

## Calculation

ACI 318M-19 Section 25.4.3.1 requires:

```text
ldh = max(
    fy * psi_e * psi_r * psi_o * psi_c / (23 * lambda * sqrt(fc)) * db^1.5,
    8 * db,
    150 mm,
)
```

The value of `sqrt(fc)` is limited to `8.3` by Section 25.4.1.4. Factors are
derived from Table 25.4.3.2:

- `psi_e`: coating factor.
- `psi_r`: confining reinforcement or hooked-bar spacing factor.
- `psi_o`: hook location and side-cover factor.
- `psi_c`: concrete-strength factor.
- `lambda`: lightweight-concrete factor.

No strength-reduction factor is applied. The excess-reinforcement reduction
is not permitted for hooked bars by Section 25.4.10.2(d).

## Usage

Run Python with this folder as the current directory, or add this folder to
the application's module search path:

```python
from standard_hook import (
    StandardHookDevelopmentInputs,
    calculate_standard_hook_development_length,
)

inputs = StandardHookDevelopmentInputs(
    bar_diameter_mm=20,
    yield_strength_mpa=420,
    concrete_strength_mpa=28,
    coating="uncoated",
    concrete_type="normalweight",
    hook_spacing_mm=120,
    side_cover_mm=120,
)

result = calculate_standard_hook_development_length(inputs)

print(result.required_length_mm)       # 267.5 mm, approximately
print(result.governing_requirements)   # ('equation_25_4_3_1a',)
print(result.psi_r, result.psi_o)      # 1.0 1.0
```

The function does not round its result. Apply any project-specific detailing
increment after the calculation.

## Conservative Inputs

Favourable factors are used only when the corresponding physical condition is
provided:

- If neither `hook_spacing_mm >= 6db` nor
  `confining_reinforcement_area_mm2 >= 0.4 * hooked_bar_area_mm2` is
  demonstrated, `psi_r = 1.6`.
- If qualifying side cover is not provided, `psi_o = 1.25`.
- Bars with nominal diameter greater than 36 mm use `psi_r = 1.6` and
  `psi_o = 1.25`.

For confining reinforcement, provide both
`confining_reinforcement_area_mm2` (`Ath`) and `hooked_bar_area_mm2` (`Ahs`).

## Discontinuous Ends

Section 25.4.3.4 is evaluated independently from the numeric `ldh`. When a hook
is at a discontinuous member end and both relevant covers are less than 65 mm,
provide the enclosing-tie conditions, tie spacing, and first-tie distance. The
result reports one of:

- `not_applicable`
- `not_evaluated`
- `compliant`
- `noncompliant`

The slab-end commentary exception is applied only when
`discontinuous_slab_confined_both_sides=True` is explicitly supplied.

## Scope

The implementation covers ACI 318M-19 Sections 25.4.1.4, 25.4.3.1 through
25.4.3.4, and 25.4.10.2(d). It does not implement hook geometry from Table
25.3.1, Chapter 18 seismic overlays, bundled-bar provisions, compression
development, or lap splices.

## Tests

From the repository root:

```powershell
.\.venv\Scripts\python.exe -m pytest -c test\pytest.ini "codes\ACI318-19\test_standard_hook.py"
```