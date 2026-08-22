# visualization

3D visualization module for ETABS models. Extracts frame/area geometry from ETABS via COM API and renders it with matplotlib, exporting white-background PNG/JPG images in perspective or orthographic projection.

Wired into `EtabsModel` as `etabs.visualization`.

## Usage

```python
from etabs_api import EtabsModel

etabs = EtabsModel()

# Export a single view
etabs.visualization.export_3d_view(
    output_path='model_3d.png',
    view_mode='perspective',  # or 'orthographic'
    dpi=300,
)

# Export both perspective and orthographic views at once
etabs.visualization.export_3d_view_both(
    output_dir='./visualizations/',
    dpi=300,
)
# Creates: ./visualizations/<model_name>_perspective.png
#          ./visualizations/<model_name>_orthographic.png
```

### Custom colors

Override default colors per object type (`beam`, `column`, `brace`, `floor`, `wall`, `opening`) with RGB tuples in the 0-1 range:

```python
etabs.visualization.export_3d_view(
    'model_3d.png',
    colors={'beam': (1.0, 0.0, 0.0), 'column': (0.0, 0.0, 1.0)},
)
```

## Architecture

- `geometry_extractor.py` — `GeometryExtractor`: batch COM calls (`GetAllFrames`, `GetAllAreas`) to build `Box3D` (frames) and `Polygon3D` (areas) objects with colors.
- `renderer_3d.py` — `Renderer3D`: matplotlib 3D rendering (`mpl_toolkits.mplot3d`), perspective/orthographic projection, PNG/JPG export. Uses the `Agg` backend so it works without a display.
- `visualization.py` — `Visualization`: public facade exposed as `etabs.visualization`.

## Notes

- Requires ETABS to be open with a model loaded (`etabs.SapModel`).
- `matplotlib` is a core dependency of this module (not optional).
