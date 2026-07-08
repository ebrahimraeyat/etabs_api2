# ETABS API DXF Export

This package module provides DXF export helpers for ETABS drawing output.

## Requirements

- `ezdxf` (recommended via `pip install etabs-api[dxf]`)
- `ETABS` model object accessible through `etabs_api` wrappers

## Export functions

### `export_plans_to_dxf`

Exports floor plans for all stories to a DXF drawing. It uses existing ETABS frame geometry and section properties to draw beams, columns, and story notes.

Example:

```python
from etabs_api.etabs_api_export import export_plans_to_dxf

export_plans_to_dxf.export_to_dxf(
    etabs=etabs,
    filename='plans.dxf',
    Open_file=False,
    draw_offset_beam=False,
)
```

### `export_steel_frame_plan_to_dxf`

Creates a steel frame plan DXF with:

- hatched main beams
- plain secondary beams
- red pin and fixed connection symbols
- section names beside beams
- trimmed beam intersections for cleaner drawing

Example:

```python
from etabs_api.etabs_api_export import export_steel_frame_plan_to_dxf

export_steel_frame_plan_to_dxf(
    etabs=etabs,
    filename='steel_frame_plan.dxf',
    Open_file=False,
    stories=['S1', 'S2'],
    trim_intersections=True,
)
```

## Notes

- This module is designed to work with the ETABS wrapper objects available in `etabs_api`.
- When the DXF template file is unavailable, exports will fall back to a blank `R2010` drawing.
- The steel frame export routine classifies main beams based on section depth.
