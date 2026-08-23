# Plan: 3D Model Visualization from ETABS

## TL;DR
Create a new **visualization module** that exports ETABS 3D geometry (frames, areas, walls) as perspective/orthographic images. Implementation is modular:
1. **Core geometry reader**: Extract coordinates + properties from ETABS database
2. **3D renderer**: Use matplotlib 3D to create volumetric representation
3. **Color system**: Read from ETABS by default; allow user override per object type
4. **Export**: PNG/JPG images with white background
5. **View modes**: User selects perspective or orthographic (or both)

---

## Implementation Strategy (4 Phases)

### Phase 1: Core Geometry Reader (No Rendering)
**Goal**: Separate geometry retrieval from visualization — allows future reuse (DXF 3D, etc).

**Steps**:
1. Create `src/etabs_api/visualization.py` with `GeometryExtractor` class
2. Implement methods:
   - `get_frame_geometry()` → list of boxes with (start, end, width, height, angle, color)
   - `get_area_geometry()` → list of polygons with (vertices, z-elevation, color)
   - `get_wall_geometry()` → list of polygons (including inclined walls)
3. Support color sources:
   - **ETABS defaults**: Map object types to predefined hex colors
   - **User override**: Accept dict like `{'beam': '#FF0000', 'column': '#0000FF'}`
4. Use existing data sources:
   - `etabs.database.get_frame_points_xyz()` for frame endpoints
   - `etabs.frame_obj.get_section_type_and_geometry()` for dimensions
   - `etabs.points.get_point_coordinate()` for joint coordinates
   - COM API for area corner points

**Output**: Structured geometry objects (not yet rendered)

---

### Phase 2: 3D Visualization Engine
**Goal**: Render geometry as static images with perspective/orthographic support.

**Steps** (*can run parallel with Phase 1*):
1. Create `Renderer3D` class using **matplotlib.mplot3d**
   - Chosen for: native perspective/orthographic support, part of [plot] extra, simple API
2. Implement methods:
   - `set_view_mode(mode='perspective' | 'orthographic')`
   - `render_geometry(geometry_extractor) → matplotlib.Figure`
   - `render_to_image(output_path, dpi=150)`
3. Styling:
   - White background (user requirement)
   - Color bar legend showing object types
   - Axis labels/gridlines (configurable)

---

### Phase 3: Public API (Submodule Integration)
**Goal**: Wire into `EtabsModel` so users call `etabs.visualization.<method>()`.

**Steps** (*depends on 1 + 2*):
1. Modify `src/etabs_api/etabs_obj.py`:
   - Import `from .visualization import Visualization`
   - Wire in `__init__`: `self.visualization = Visualization(self, self.SapModel)`
2. Implement `Visualization` facade:
   - `export_3d_view(output_path, view_mode='perspective', colors=None, dpi=150)`
   - `export_3d_view_both(output_dir, colors=None)` → generates both perspective + orthographic
3. Color API:
   - `colors` kwarg: `{'beam': '#FF0000', 'column': '#0000FF', 'slab': '#00FF00', 'wall': '#FFFF00'}`
   - If None: use ETABS defaults
4. Future hook for DXF 3D export (skeleton method)

---

### Phase 4: Testing & Verification
**Goal**: Ensure accuracy and stability.

**Steps** (*can start parallel with later phases*):
1. **Unit tests** (no ETABS needed):
   - Create `test/test_visualization.py`
   - Mock fixtures for geometry extraction
   - Test color mapping logic
   - Verify coordinate transformations
2. **Integration tests** (requires ETABS running):
   - Use shared fixture (shayesteh.py model)
   - Export 3D view → validate file exists + size > 0
   - Manual visual inspection of output PNG
3. **Edge cases**:
   - Single-story model (Z = 0)
   - Large/small coordinate ranges
   - Mixed object types (frames + areas + walls)
   - User-provided colors

---

## Relevant Files

### Files to Create
- `src/etabs_api/visualization.py` — Core module (GeometryExtractor + Renderer3D + Visualization facade)
- `test/test_visualization.py` — Unit + integration tests

### Files to Modify
- `src/etabs_api/etabs_obj.py` — Wire in visualization submodule in `__init__` (add 2-3 lines)
- `src/etabs_api/__init__.py` — Export `Visualization` if making it public API
- `pyproject.toml` — Ensure matplotlib in `[plot]` extra (likely already there)

### Reference/Template Files
- `src/etabs_api/etabs_api_export/export_plans_to_dxf.py` — Pattern for geometry extraction + export
- `src/etabs_api/etabs_api_export/dxf_helpers.py` — Color/layer helpers (adapt for matplotlib)
- `rebars/optimizer.py` — Example of optional dependency guard pattern
- `scripts/sample_dxf_demo.py` — Minimal structure example

---

## Decisions & Scope

### ✅ Included (Phase 1)
- 3D volumetric rendering (beams as boxes, areas as filled polygons)
- Perspective + orthographic view modes (user chooses one or both)
- Color from ETABS + user override per object type
- PNG/JPG static image export
- White background
- Modular design (geometry reading decoupled from rendering)

### ❌ Excluded (Phase 1)
- Real-time 3D viewer (FreeCAD already handles this)
- Stress/displacement heatmaps (future enhancement)
- 3D DXF export (defer to Phase 2 after profiling)
- Section/elevation views
- Interactive rotation
- Custom shaders (matplotlib limitation)

### Color Defaults (ETABS object type → hex color)
- Beam: `#1F77B4` (matplotlib blue)
- Column: `#FF7F0E` (matplotlib orange)
- Slab (area): `#2CA02C` (matplotlib green)
- Wall (area type='Wall'): `#D62728` (matplotlib red)
- Diaphragm: `#9467BD` (matplotlib purple)

### Requirements Mapped to Plan
✅ Export 3D image → Phase 2 (Renderer3D)  
✅ Read colors from ETABS; user override → Phase 1 (GeometryExtractor color API)  
✅ Perspective + orthographic views → Phase 2 (set_view_mode)  
✅ White background → Phase 2 (matplotlib figure config)  
✅ Modular design (geometry ≠ rendering) → Phase 1 + Phase 2 separation  
✅ DXF support later → Phase 4 hook method added  

---

## Further Considerations

1. **3D Library Choice**
   - **Matplotlib 3D** (chosen): Part of [plot] extra; simple; native perspective/orthographic
   - **Plotly**: Adds interactivity (not required now; can migrate if requested)
   - **ezdxf 3D**: Better for DXF 3D (Phase 2); newer, less stable
   
   **Decision**: Start with matplotlib; Plotly/ezdxf available for future enhancement

2. **Complex Wall Geometry (non-rectangular)**
   - **Approach**: Read corner points from `AreaObj.GetPoints()`, render as filled polygon
   - **Fallback**: Project to XY if Z is uniform (common case)

3. **Perspective Camera Angle**
   - **Default**: Isometric-like (azimuth ~30°, elevation ~20°)
   - **Future**: User-configurable if requested
