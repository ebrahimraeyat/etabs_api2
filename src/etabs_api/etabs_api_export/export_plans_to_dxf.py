import math
import string
import random
from pathlib import Path
from typing import List, Iterable, Union, Optional, Sequence

import numpy as np
import matplotlib.pyplot as plt

from etabs_api.python_functions import get_temp_filepath, open_file

# try:
#     from docx.shared import Inches
# except ImportError:
#     from . import freecad_funcs
#     package = 'python-docx'
#     freecad_funcs.install_package(package)


etabs_api_path = Path(__file__).absolute().parent.parent


def _get_ezdxf():
    try:
        import ezdxf
    except ImportError as exc:
        raise ImportError(
            "Install ezdxf to enable DXF export "
            "(pip install etabs-api[dxf] or pip install ezdxf)."
        ) from exc
    return ezdxf


def add_lines_to_dxf(
        line_coords: List,
        block,
        dxfattribs: dict={},
        insertion: tuple=(0, 0),
        ):
    '''
    line_coords format : [([x1, y1], [x2, y2]), ...]
    '''
    x, y = insertion
    for p1, p2 in line_coords:
        block.add_line((p1[0] + x, p1[1] + y), (p2[0] + x, p2[1] + y), dxfattribs=dxfattribs)
    return block
               

def add_rectangles_to_dxf(
        rectangle_coords: List,
        block,
        dxfattribs: dict={},
        insertion: tuple=(0, 0),
        
        ):
    '''
    rectangle_coords format : [([x1, y1], [x2, y2], [x3, y3], [x4, y4]), ...]
    '''
    x, y = insertion
    for p1, p2 in zip(rectangle_coords[:-1], rectangle_coords[1:]):
        block.add_line((p1[0] + x, p1[1] + y), (p2[0] + x, p2[1] + y), dxfattribs=dxfattribs)
    return block

def convert_5point_to_8point(cx_, cy_, w_, h_, a_):
    theta = math.radians(-a_)
    bbox = np.array([[cx_], [cy_]]) + \
        np.matmul([[math.cos(theta), math.sin(theta)],
                   [-math.sin(theta), math.cos(theta)]],
                  [[-w_ / 2, w_/ 2, w_ / 2, -w_ / 2],
                   [-h_ / 2, -h_ / 2, h_ / 2, h_ / 2]])
    polygon = [[bbox[0][i], bbox[1][i]] for i in range(4)]
    return polygon


def draw_story_plan(
    dwg,
    etabs,
    story,
    dx=0.0,
    draw_offset_beam=False,
    story_label_layer='FLOOR_NOTE',
    add_story_note=True,
    text_style='Standard',
):
    msp = dwg.modelspace()
    beam_columns = etabs.frame_obj.get_beams_columns_on_stories()
    ret = beam_columns.get(story, None)
    if ret is None:
        return 0.0, 0.0, 0.0, 0.0

    beams, columns = ret
    frame_props = etabs.frame_obj.get_section_type_and_geometry(beams)

    for layer_name, color in (('FLOOR_BEAM', 8), ('FLOOR_BEAM_OFFSET', 2), ('FLOOR_COLUMN', 3), ('FLOOR_NOTE', 3)):
        if layer_name not in dwg.layers:
            dwg.layers.add(layer_name, color=color)
        else:
            dwg.layers.get(layer_name).dxf.color = color

    for name in beams:
        props = frame_props.get(name)
        if props:
            b = props.get('b', 0)
        else:
            b = 0
        x1, y1, x2, y2 = etabs.frame_obj.get_xy_of_frame_points(name)
        msp.add_line((x1 + dx, y1), (x2 + dx, y2), dxfattribs={'color': 8, 'layer': 'FLOOR_BEAM'})
        if draw_offset_beam and b:
            offset = b / 2
            x1_offset, y1_offset, x2_offset, y2_offset = etabs.frame_obj.offset_frame_points(x1, y1, x2, y2, offset, neg=True)
            msp.add_line((x1_offset + dx, y1_offset), (x2_offset + dx, y2_offset), dxfattribs={'color': 2, 'layer': 'FLOOR_BEAM_OFFSET'})
            x1_offset, y1_offset, x2_offset, y2_offset = etabs.frame_obj.offset_frame_points(x1, y1, x2, y2, offset, neg=False)
            msp.add_line((x1_offset + dx, y1_offset), (x2_offset + dx, y2_offset), dxfattribs={'color': 2, 'layer': 'FLOOR_BEAM_OFFSET'})
        section_name = etabs.frame_obj.get_section_name(name)
        xc = (x1 + x2) / 2
        yc = (y1 + y2) / 2
        text = msp.add_text(section_name, dxfattribs={'color': 3, 'style': text_style, 'layer': 'FLOOR_BEAM'})
        text.dxf.height = .12
        text.dxf.rotation = math.degrees(math.atan2(y2 - y1, x2 - x1))
        text.set_placement((xc + dx, yc - 0.05))

    frame_props = etabs.frame_obj.get_section_type_and_geometry(columns)
    for name in columns:
        x1, y1, x2, y2 = etabs.frame_obj.get_xy_of_frame_points(name)
        rotation = etabs.SapModel.FrameObj.GetLocalAxes(name)[0]
        props = frame_props.get(name)
        b = props.get('b', .5)
        d = props.get('d', .5)
        polygon = convert_5point_to_8point(x1, y1, b, d, a_=rotation - 90)
        for p1, p2 in zip(polygon, polygon[1:] + [polygon[0]]):
            msp.add_line((p1[0] + dx, p1[1]), (p2[0] + dx, p2[1]), dxfattribs={'color': 3, 'layer': 'FLOOR_COLUMN'})

    xmin, ymin, xmax, ymax = etabs.story.get_story_boundbox(story, len_unit='m')
    width = float(xmax) - float(xmin)
    if add_story_note:
        note = msp.add_text(f"{story} | Floor plan", dxfattribs={'height': .30, 'style': text_style, 'layer': story_label_layer})
        note.set_placement((dx + width / 2, ymin - 1))
    return dx, xmin, xmax, ymin


def create_floor_plan_block(doc, etabs, story, text_style='Standard'):
    """Create a named DXF block containing beams and columns for one story.

    The block is defined at the ETABS model coordinates (no x/y offset).
    Caller inserts the block at the desired DXF position via msp.add_blockref().

    ETABS unit must already be set to the target DXF drawing unit (e.g. N/mm)
    before calling, so that frame coordinates match the rebar scale.

    Args:
        doc: ezdxf document object; block is added to doc.blocks.
        etabs: Active EtabsModel instance.
        story: Story name string.
        text_style: DXF text style name (must exist in doc).

    Returns:
        block_name (str): Registered block name for INSERT references.
    """
    block_name = f"FLOORPLAN_{story}"

    for layer_name, color in (
        ('FLOOR_BEAM', 8),
        ('FLOOR_BEAM_OFFSET', 2),
        ('FLOOR_COLUMN', 3),
        ('FLOOR_NOTE', 3),
    ):
        if layer_name not in doc.layers:
            doc.layers.add(layer_name, color=color)

    blk = doc.blocks.new(block_name)

    beam_columns = etabs.frame_obj.get_beams_columns_on_stories()
    ret = beam_columns.get(story, None)
    if ret is None:
        return block_name

    beams, columns = ret
    beam_props = etabs.frame_obj.get_section_type_and_geometry(beams)

    def _offset_points(x1, y1, x2, y2, offset, neg=False):
        if hasattr(etabs.frame_obj, 'offset_frame_points'):
            return etabs.frame_obj.offset_frame_points(x1, y1, x2, y2, offset, neg=neg)
        # Fallback for test mocks: geometric parallel offset.
        dx = x2 - x1
        dy = y2 - y1
        length = math.hypot(dx, dy)
        if length <= 1e-12:
            return x1, y1, x2, y2
        nx = -dy / length
        ny = dx / length
        if neg:
            nx *= -1.0
            ny *= -1.0
        return (
            x1 + nx * offset,
            y1 + ny * offset,
            x2 + nx * offset,
            y2 + ny * offset,
        )

    for name in beams:
        props = beam_props.get(name)
        b = float(props.get('b', 0.0)) if props else 0.0
        x1, y1, x2, y2 = etabs.frame_obj.get_xy_of_frame_points(name)
        blk.add_line(
            (x1, y1), (x2, y2),
            dxfattribs={'color': 8, 'layer': 'FLOOR_BEAM'},
        )
        if b > 0:
            offset = b / 2.0
            x1_offset, y1_offset, x2_offset, y2_offset = _offset_points(x1, y1, x2, y2, offset, neg=True)
            blk.add_line(
                (x1_offset, y1_offset),
                (x2_offset, y2_offset),
                dxfattribs={'color': 2, 'layer': 'FLOOR_BEAM_OFFSET'},
            )
            x1_offset, y1_offset, x2_offset, y2_offset = _offset_points(x1, y1, x2, y2, offset, neg=False)
            blk.add_line(
                (x1_offset, y1_offset),
                (x2_offset, y2_offset),
                dxfattribs={'color': 2, 'layer': 'FLOOR_BEAM_OFFSET'},
            )

    col_props = etabs.frame_obj.get_section_type_and_geometry(columns)
    for name in columns:
        x1, y1, x2, y2 = etabs.frame_obj.get_xy_of_frame_points(name)
        rotation = etabs.SapModel.FrameObj.GetLocalAxes(name)[0]
        props = col_props.get(name)
        b = float(props.get('b', 500.0)) if props else 500.0
        d = float(props.get('d', 500.0)) if props else 500.0
        polygon = convert_5point_to_8point(x1, y1, b, d, a_=rotation - 90)
        for p1, p2 in zip(polygon, polygon[1:] + [polygon[0]]):
            blk.add_line(
                (p1[0], p1[1]),
                (p2[0], p2[1]),
                dxfattribs={'color': 3, 'layer': 'FLOOR_COLUMN'},
            )

    return block_name


def get_beam_columns_coords(etabs, story):
    beam_columns = etabs.frame_obj.get_beams_columns_on_stories()
    beams, columns = beam_columns[story]
    beam_coords = []
    for name in beams:
        x1, y1, x2, y2 = etabs.frame_obj.get_xy_of_frame_points(name)
        beam_coords.append(([x1, x2], [y1, y2]))
    polygons = []
    for name in columns:
        x1, y1, x2, y2 = etabs.frame_obj.get_xy_of_frame_points(name)
        rotation = etabs.SapModel.FrameObj.GetLocalAxes(name)[0]
        polygon = convert_5point_to_8point(x1, y1, 50, 50, a_=rotation)
        polygons.append(polygon)
    return beam_coords, polygons

# def get_beam_column_dxf(
#         etabs,
#         beam_name: str,
#         ) -> Path:
#     '''
#     Get the axes of beams and columns of story that beam_name belogs to
#     '''
#     # Get beam, columns coordinates
#     beam_coords, column_polygons = get_beam_columns_coords(etabs, beam_name)
    
#     add_lines_to_dxf(beam_coords, )
#     add_rectangles_to_dxf(column_polygons)
#     set_ax_boundbox(ax, etabs, beam_name)
#     return fig, ax


# def set_ax_boundbox(ax, etabs, story, scale=1, bb_add=120):
#     units = etabs.get_current_unit()
#     x_min, y_min, x_max, y_max = etabs.story.get_story_boundbox(story, len_unit=units[1])
#     ax.set_xlim((x_min - bb_add) * scale, (x_max + bb_add) * scale)
#     ax.set_ylim((y_min - bb_add) * scale, (y_max + bb_add) * scale)

def export_to_dxf(
        etabs,
        filename,
        Open_file: bool=False,
        draw_offset_beam: bool = False,
):
    ezdxf = _get_ezdxf()
    dxf_temp = etabs_api_path / "etabs_api_export" / "templates" / "dxf" / "TEMPLATE_PLANS_OF_STORIES.dxf"
    try:
        dwg = ezdxf.readfile(dxf_temp)
    except (FileNotFoundError, IOError):
        dwg = ezdxf.new('R2010')
    etabs.set_current_unit('kgf', 'm')
    dx = 0
    for story, level in etabs.story.storyname_and_levels().items():
        _, xmin, xmax, _ = draw_story_plan(dwg, etabs, story, dx=dx, draw_offset_beam=draw_offset_beam, text_style='Standard')
        dx += (float(xmax) - float(xmin)) * 1.2
    dwg.saveas(filename)
    if Open_file:
        open_file(filename=filename)


def export_to_dxf_slab_rebars(
    etabs,
    filename=None,
    Open_file: bool=False,
    stories: Optional[Sequence[str]] = None,
    strip_objects: Optional[Sequence[str]] = None,
    layers: Optional[Sequence[str]] = None,
    top_bottom: str='both',
    statuses: Optional[Sequence[str]] = None,
    solution_key: str='knee_point',
    optimizer_params: Optional[dict] = None,
    top_color: int = 5,
    bot_color: int = 3,
    story_note_label: str = 'Slab reinforcement',
    draw_floor_plan: bool = True,
    strip_geometry: Optional[dict] = None,
):
    """Export slab strip rebars to DXF using ETABS design table data.

    This function reads slab flexure/shear design rebar demand from ETABS,
    runs the strip optimizer per (Story, StripObject, Layer), and writes a
    single DXF drawing. If filename is omitted, the DXF file is created in
    the system TEMP directory.
    """
    from rebars import RebarOptimizer

    if filename is None:
        filename = get_temp_filepath(suffix='dxf', filename='slab_rebars_detailing', random=True)
    filename = Path(filename)

    try:
        etabs.set_current_unit('N', 'mm')
    except Exception:
        pass

    resolved_strip_geometry = _merge_strip_geometry(
        _build_slab_rebar_story_geometry(etabs, stories=stories),
        strip_geometry,
    )

    optimizer = RebarOptimizer(params=(optimizer_params or {}))
    bridge = optimizer.run_from_etabs_slab(
        database=etabs.database,
        stories=stories,
        strip_objects=strip_objects,
        layers=layers,
        top_bottom=top_bottom,
        statuses=statuses,
        strip_geometry=resolved_strip_geometry,
    )
    optimizer.export_etabs_slab_to_dxf(
        etabs=etabs,
        bridge_result=bridge,
        output_path=str(filename),
        solution_key=solution_key,
        top_color=top_color,
        bot_color=bot_color,
        story_note_label=story_note_label,
        draw_floor_plan=draw_floor_plan,
    )
    bridge['dxf_output_path'] = filename
    if Open_file:
        open_file(filename=filename)
    return bridge


def _merge_strip_geometry(auto_geometry: dict, user_geometry: Optional[dict]) -> dict:
    merged = dict(auto_geometry or {})
    if not user_geometry:
        return merged

    user_by_story = dict(user_geometry.get('by_story') or {})
    auto_by_story = dict(merged.get('by_story') or {})
    auto_by_story.update(user_by_story)
    merged.update(user_geometry)
    merged['by_story'] = auto_by_story
    return merged


def _build_slab_rebar_story_geometry(etabs, stories: Optional[Sequence[str]] = None) -> dict:
    story_filter = set(stories) if stories else None
    by_story = {}

    try:
        beam_columns = etabs.frame_obj.get_beams_columns_on_stories()
    except Exception:
        beam_columns = {}

    for story, ret in beam_columns.items():
        if story_filter is not None and story not in story_filter:
            continue
        beams = ret[0] if ret else []
        if not beams:
            continue
        try:
            beam_props = etabs.frame_obj.get_section_type_and_geometry(beams)
        except Exception:
            beam_props = {}
        polygons = []
        for name in beams:
            props = beam_props.get(name) or {}
            width = float(props.get('b', 0.0) or 0.0)
            if width <= 0.0:
                continue
            try:
                x1, y1, x2, y2 = etabs.frame_obj.get_xy_of_frame_points(name)
            except Exception:
                continue
            length = math.hypot(float(x2) - float(x1), float(y2) - float(y1))
            if length <= 1e-9:
                continue
            cx = (float(x1) + float(x2)) / 2.0
            cy = (float(y1) + float(y2)) / 2.0
            angle = math.degrees(math.atan2(float(y2) - float(y1), float(x2) - float(x1)))
            polygons.append(convert_5point_to_8point(cx, cy, length, width, a_=angle))
        if polygons:
            by_story.setdefault(story, {})['beam_polygons'] = polygons

    area = getattr(etabs, 'area', None)
    if area is not None:
        floor_polygons = _get_area_polygons_by_story(area, 'floor', story_filter)
        explicit_openings = _get_area_polygons_by_story(area, 'opening', story_filter)
        for story, polygons in floor_polygons.items():
            by_story.setdefault(story, {})['slab_polygons'] = polygons
        for story in set(floor_polygons) | set(explicit_openings):
            story_geometry = by_story.setdefault(story, {})
            perimeter_polygon = _get_story_perimeter_polygon(etabs, story)
            if perimeter_polygon:
                story_geometry['perimeter_polygons'] = [perimeter_polygon]
            inferred = _infer_opening_polygons(
                floor_polygons.get(story, []),
                story_geometry.get('beam_polygons', []),
                story_geometry.get('perimeter_polygons'),
            )
            openings = [*explicit_openings.get(story, []), *inferred]
            if openings:
                story_geometry['opening_polygons'] = openings
    return {'by_story': by_story} if by_story else {}


def _get_area_polygons_by_story(area, area_type: str, story_filter: Optional[set] = None) -> dict:
    try:
        area_polygons = area.get_points_coordinate_of_all_areas(type_=area_type)
    except Exception:
        return {}

    by_story = {}
    for name, polygon in area_polygons.items():
        if len(polygon) < 3:
            continue
        try:
            _, story = area.get_label_from_name(name)
        except Exception:
            continue
        if story_filter is not None and story not in story_filter:
            continue
        by_story.setdefault(story, []).append(
            [(float(x), float(y)) for x, y in polygon]
        )
    return by_story


def _get_story_perimeter_polygon(etabs, story: str) -> Optional[list]:
    story_obj = getattr(etabs, 'story', None)
    if story_obj is None or not hasattr(story_obj, 'get_story_boundbox'):
        return None
    try:
        xmin, ymin, xmax, ymax = story_obj.get_story_boundbox(story, len_unit='mm')
    except Exception:
        return None
    xmin = float(xmin)
    ymin = float(ymin)
    xmax = float(xmax)
    ymax = float(ymax)
    if xmax <= xmin or ymax <= ymin:
        return None
    return [(xmin, ymin), (xmax, ymin), (xmax, ymax), (xmin, ymax)]


def _infer_opening_polygons(slab_polygons, beam_polygons, perimeter_polygons=None) -> list:
    occupied_polygons = [*slab_polygons, *beam_polygons]
    if not occupied_polygons:
        return []
    try:
        from shapely.geometry import Polygon
        from shapely.ops import unary_union
    except ImportError as exc:
        raise ImportError(
            "Install shapely to infer slab openings from floor and beam geometry "
            "(pip install etabs-api[rebars] or pip install shapely)."
        ) from exc

    shapes = _make_shapely_polygons(occupied_polygons, Polygon)
    if not shapes:
        return []

    occupied = unary_union(shapes)
    perimeters = _make_shapely_polygons(perimeter_polygons or [], Polygon)
    if perimeters:
        void_geometry = unary_union(perimeters).difference(occupied)
        return [
            [(float(x), float(y)) for x, y in polygon.exterior.coords[:-1]]
            for polygon in _iter_shapely_polygons(void_geometry)
            if polygon.area > 1e-6 and len(polygon.exterior.coords) >= 4
        ]

    openings = []
    for polygon in _iter_shapely_polygons(occupied):
        openings.extend(
            [(float(x), float(y)) for x, y in interior.coords[:-1]]
            for interior in polygon.interiors
            if len(interior.coords) >= 4
        )
    return openings


def _make_shapely_polygons(polygons, polygon_class) -> list:
    shapes = []
    for points in polygons:
        if len(points) < 3:
            continue
        shape = polygon_class(points)
        if not shape.is_valid:
            shape = shape.buffer(0)
        shapes.extend(_iter_shapely_polygons(shape))
    return [shape for shape in shapes if not shape.is_empty and shape.area > 1e-6]


def _iter_shapely_polygons(geometry):
    if geometry.is_empty:
        return
    if geometry.geom_type == 'Polygon':
        yield geometry
    elif hasattr(geometry, 'geoms'):
        for item in geometry.geoms:
            yield from _iter_shapely_polygons(item)


def _add_slab_story_note(msp, story: str, level: float, x: float, y: float, label: str = 'Slab reinforcement'):
    note = msp.add_text(f"{story} | {int(round(level * 100))} | {label}", dxfattribs={'height': 220.0, 'style': 'ROMANT', 'layer': 'FLOOR_NOTE'})
    note.set_placement((x, y))


def _add_bar_label(msp, text: str, x1: float, y1: float, x2: float, y2: float, layer_name: str):
    if not text:
        return
    angle = math.degrees(math.atan2(y2 - y1, x2 - x1))
    tx = (x1 + x2) / 2.0
    ty = (y1 + y2) / 2.0
    label = msp.add_text(text, dxfattribs={'layer': layer_name, 'height': 180.0, 'style': 'ROMANT'})
    label.dxf.rotation = angle
    label.set_placement((tx, ty), attachment_point=5)


def add_text_along_line(x1, y1, x2, y2, block, text_top, text_bottom, 
                        offset=0.02, text_height=0.013, block_dx=0, x_coeff=0.1,
                        positive_color: int=3, negative_color: int=8):
    """
    Add text parallel to a line at specified positions along the line
    
    Args:
        x1, y1: Start point coordinates
        x2, y2: End point coordinates
        block: AutoCAD block to add text to
        text_top: List of 3 text strings for top at [start, middle, end]
        text_bottom: List of 3 text strings for bottom at [start, middle, end]
        offset: Offset distance from line (as fraction of length)
        text_height: Text height (as fraction of length)
        block_dx: X offset for block
        x_coeff: Distance from start/end as fraction of length (e.g., 0.1 for 10%)
    """
    def get_color(text):
        area = float(text[2:])
        if area > 0:
            color = positive_color
        else:
            color = negative_color
        return color
    
    # Calculate line properties
    dx = x2 - x1
    dy = y2 - y1
    length = math.sqrt(dx**2 + dy**2)
    
    # Calculate unit vector along the line
    unit_dx = dx / length
    unit_dy = dy / length
    # Calculate perpendicular unit vector (rotated 90 degrees clockwise)
    # This ensures top is always on left side when viewing the plan
    perp_dx = unit_dy  # For 90-degree clockwise rotation
    perp_dy = -unit_dx
    
    # Calculate rotation angle for text (always left-to-right reading)
    rotation = math.atan2(dy, dx)
    
    # Ensure text is never upside down (always reads left-to-right)
    if abs(rotation) > math.pi / 2:
        # Reverse the perpendicular direction if line is pointing mostly left
        perp_dx = -perp_dx
        perp_dy = -perp_dy
        # Adjust rotation to be in readable range
        if rotation > 0:
            rotation = rotation - math.pi
        else:
            rotation = rotation + math.pi
    
    # Convert to degrees for AutoCAD
    text_rotation_deg = math.degrees(rotation)
    
    # Calculate actual offset distance
    abs_offset = offset * length
    
    # Calculate positions along the line
    # Start position: x_coeff * length from start
    start_factor = x_coeff
    start_x = x1 + unit_dx * start_factor * length
    start_y = y1 + unit_dy * start_factor * length
    
    # Middle position
    middle_x = (x1 + x2) / 2
    middle_y = (y1 + y2) / 2
    
    # End position: (1 - x_coeff) * length from start
    end_factor = 1 - x_coeff
    end_x = x1 + unit_dx * end_factor * length
    end_y = y1 + unit_dy * end_factor * length
    
    # Points along the line (start, middle, end)
    points = [
        (start_x, start_y),  # Start position
        (middle_x, middle_y),  # Middle position
        (end_x, end_y)  # End position
    ]
    
    # Character height
    char_height = text_height * length
    
    # For each point (start, middle, end)
    for i, (px, py) in enumerate(points):
        # Skip if text is empty
        top_text = text_top[i] if i < len(text_top) else ""
        bottom_text = text_bottom[i] if i < len(text_bottom) else ""
        
        if not top_text and not bottom_text:
            continue
        
        # Calculate positions
        # TOP text: on the "left" side when viewing the plan
        top_x = px - perp_dx * abs_offset + block_dx
        top_y = py - perp_dy * abs_offset
        
        # BOTTOM text: on the "right" side when viewing the plan
        bottom_x = px + perp_dx * abs_offset + block_dx
        bottom_y = py + perp_dy * abs_offset
        
        # Add top text if not empty
        if top_text and top_text.strip():
            color = get_color(top_text)
            mtext_top = block.add_mtext(
                top_text, 
                dxfattribs={'color': color, 'style': 'ROMANT'}
            )
            mtext_top.set_location(
                insert=(top_x, top_y), 
                attachment_point=5  # Middle center
            )
            mtext_top.dxf.rotation = text_rotation_deg
            mtext_top.dxf.char_height = char_height
        
        # Add bottom text if not empty
        if bottom_text and bottom_text.strip():
            color = get_color(bottom_text)
            mtext_bottom = block.add_mtext(
                bottom_text, 
                dxfattribs={'color': color, 'style': 'ROMANT'}
            )
            mtext_bottom.set_location(
                insert=(bottom_x, bottom_y), 
                attachment_point=5  # Middle center
            )
            mtext_bottom.dxf.rotation = text_rotation_deg
            mtext_bottom.dxf.char_height = char_height



def export_to_dxf_beam_rebars(
        etabs,
        filename,
        Open_file: bool=False,
        top_rebars: str='3~16',
        bot_rebars: str='3~16',
        torsion_rebar: str='1~20',
        frame_names: Union[Iterable, None]=None,
        moment_redistribution_positive_coefficient: float=1.1,
        moment_redistribution_negative_coefficient: float=0.9,
        ignore_rebar_area: float=0.2, # cm

):
    ezdxf = _get_ezdxf()
    dxf_temp = etabs_api_path / "etabs_api_export" / "templates" / "dxf" / "TEMPLATE_PLANS_OF_STORIES.dxf"
    try:
        dwg = ezdxf.readfile(dxf_temp)
    except (FileNotFoundError, IOError):
        dwg = ezdxf.new('R2010')
    msp = dwg.modelspace()
    etabs.set_current_unit('kgf', 'm')
    beam_columns = etabs.frame_obj.get_beams_columns_on_stories()
    x_coeff = 0.1 # distance of text from start and end, percent of beam length
    block_dx = 0
    etabs.start_design(check_designed=True)
    top_rebars_areas = 0
    for t in top_rebars.split('+'):
        n, diameter = t.split('~')
        n, diameter = int(n), int(diameter)
        top_rebars_areas += n * math.pi * (diameter / 1000) ** 2 / 4
    bot_rebars_areas = 0
    for t in bot_rebars.split('+'):
        n, diameter = t.split('~')
        n, diameter = int(n), int(diameter)
        bot_rebars_areas += n * math.pi * (diameter / 1000) ** 2 / 4
    torsion_rebars_areas = 0
    for t in torsion_rebar.split('+'):
        n, diameter = t.split('~')
        n, diameter = int(n), int(diameter)
        torsion_rebars_areas += n * math.pi * (diameter / 1000) ** 2 / 4
    print(f"{top_rebars}={top_rebars_areas}, {bot_rebars}={bot_rebars_areas}, {torsion_rebar}={torsion_rebars_areas}")
    for story, level in etabs.story.storyname_and_levels().items():
        ret = beam_columns.get(story, None)
        if ret is None:
            continue
        beams, columns = ret
        # if frame_names is not None:
        #     beams = set(beams).intersection(frame_names)
        if len(beams) == 0:
            continue
        block_name = ''.join(random.choices(string.ascii_letters + string.digits, k=50))
        block = dwg.blocks.new(name=block_name)
        for name in beams:
            x1, y1, x2, y2 = etabs.frame_obj.get_xy_of_frame_points(name)
            
            # Draw center line
            block.add_line((x1 + block_dx, y1), (x2 + block_dx, y2), dxfattribs={'color': 8})
            
            if name in frame_names:
                try:
                    ret = etabs.SapModel.DesignConcrete.GetSummaryResultsBeam(name)
                except IndexError:
                    continue
                
                print(f"processing beam {name=}")
                
                n = ret[0]
                if n % 2:
                    i = j = int(n / 2) + 1
                else:
                    i = int(n / 2)
                    j = i + 1
                
                # start rebars
                start_ta = ret[4][0]
                start_ba = ret[6][0]
                start_lt = ret[10][0] / 2
                torsion_rebars_area = min(start_lt, torsion_rebars_areas)
                additional_start_ta = start_ta * moment_redistribution_negative_coefficient - top_rebars_areas + start_lt - torsion_rebars_area
                additional_start_ba = start_ba - bot_rebars_areas + start_lt - torsion_rebars_area
                
                # end rebars
                end_ta = ret[4][-1]
                end_ba = ret[6][-1]
                end_lt = ret[10][-1] / 2
                torsion_rebars_area = min(end_lt, torsion_rebars_areas)
                additional_end_ta = end_ta * moment_redistribution_negative_coefficient - top_rebars_areas + end_lt - torsion_rebars_area
                additional_end_ba = end_ba - bot_rebars_areas + end_lt - torsion_rebars_area
                
                # middle rebars
                if n < 3:
                    additional_mid_ta = 0
                    additional_mid_ba = 0
                else:
                    mid_ta = (ret[4][i] + ret[4][j]) / 2
                    mid_ba = (ret[6][i] + ret[6][j]) / 2
                    mid_lt = (ret[10][i] + ret[10][j]) / 2 / 2
                    torsion_rebars_area = min(mid_lt, torsion_rebars_areas)
                    additional_mid_ta = mid_ta - top_rebars_areas + mid_lt - torsion_rebars_area
                    additional_mid_ba = mid_ba * moment_redistribution_positive_coefficient - bot_rebars_areas + mid_lt - torsion_rebars_area
                
                # Ready text for top and bot
                # [start, middle, end]
                text_top = [
                    f"T={additional_start_ta*10000:.2f}" if abs(additional_start_ta*10000) > ignore_rebar_area else "",
                    f"T={additional_mid_ta*10000:.2f}" if abs(additional_mid_ta*10000) > ignore_rebar_area else "",
                    f"T={additional_end_ta*10000:.2f}" if abs(additional_end_ta*10000) > ignore_rebar_area else ""
                ]
                
                text_bottom = [
                    f"B={additional_start_ba*10000:.2f}" if abs(additional_start_ba*10000) > ignore_rebar_area else "",
                    f"B={additional_mid_ba*10000:.2f}" if abs(additional_mid_ba*10000) > ignore_rebar_area else "",
                    f"B={additional_end_ba*10000:.2f}" if abs(additional_end_ba*10000) > ignore_rebar_area else ""
                ]
                
                # adding text to dxf
                add_text_along_line(
                    x1, y1, x2, y2,
                    block=block,
                    text_top=text_top,
                    text_bottom=text_bottom,
                    offset=0.02,
                    text_height=0.013,
                    block_dx=block_dx,
                    x_coeff=x_coeff,
                )
        xmin, ymin, xmax, ymax = etabs.story.get_story_boundbox(story, len_unit='m')
        block.add_text(f"Elevation: {int(level * 100)}", dxfattribs={'height': .30, 'style': 'ROMANT'}).set_pos((block_dx + (xmax - xmin) / 2, ymin - 1))
        block_dx += xmax * 1.2
        msp.add_blockref(block_name, (0 , 0))
    dwg.saveas(filename)
    if Open_file:
        open_file(filename=filename)

def export_to_image_beam_rebars(
        etabs,
        filename,
        Open_file: bool=False,
        top_rebars: str='3~16',
        bot_rebars: str='3~16',
        torsion_rebar: str='1~20',
        frame_names: Union[Iterable, None]=None,
        figsize: tuple=(12, 8),
        font_size: int=12,
):
    etabs.set_current_unit('kgf', 'm')
    beam_columns = etabs.frame_obj.get_beams_columns_on_stories()
    x_coeff = 0.1
    abs_dy = .2
    etabs.start_design(check_designed=True)
    top_rebars_areas = 0

    fig, ax = plt.subplots(figsize=(12, 8))
    colors = {'beam': 'black', 'top': 'blue', 'bot': 'red', 'text': 'green'}

    for t in top_rebars.split('+'):
        n, diameter = t.split('~')
        n, diameter = int(n), int(diameter)
        top_rebars_areas += n * math.pi * (diameter / 1000) ** 2 / 4
    bot_rebars_areas = 0
    for t in bot_rebars.split('+'):
        n, diameter = t.split('~')
        n, diameter = int(n), int(diameter)
        bot_rebars_areas += n * math.pi * (diameter / 1000) ** 2 / 4
    torsion_rebars_areas = 0
    for t in torsion_rebar.split('+'):
        n, diameter = t.split('~')
        n, diameter = int(n), int(diameter)
        torsion_rebars_areas += n * math.pi * (diameter / 1000) ** 2 / 4
    print(f"{top_rebars}={top_rebars_areas}, {bot_rebars}={bot_rebars_areas}, {torsion_rebar}={torsion_rebars_areas}")
    for story, level in etabs.story.storyname_and_levels().items():
        ret = beam_columns.get(story, None)
        if ret is None:
            continue
        beams, columns = ret
        if frame_names is not None:
            beams = set(beams).intersection(frame_names)
        if len(beams) == 0:
            continue
        for name in beams:
            x1, y1, x2, y2 = etabs.frame_obj.get_xy_of_frame_points(name)
            length = math.sqrt((x2 - x1) ** 2 + (y2 - y1) ** 2)
            if (x2 - x1) == 0:
                rotation = 90
            else:
                rotation = math.degrees(math.atan((y2 - y1) / (x2 - x1)))
            # Draw center line
            ax.plot([x1, x2], [y1, y2], color=colors['beam'], linewidth=2)
            if frame_names and name in frame_names:
                ret = etabs.SapModel.DesignConcrete.GetSummaryResultsBeam(name)
                n = ret[0]
                if n % 2:
                    i =  j = int(n / 2) + 1
                else:
                    i = int(n / 2)
                    j = i + 1
                # start rebars
                start_ta = ret[4][0]
                start_ba = ret[6][0]
                start_lt = ret[10][0] / 2
                if start_lt == 0:
                    torsion_rebars_area = 0
                else:
                    torsion_rebars_area = torsion_rebars_areas
                additional_start_ta = start_ta * 0.9 - top_rebars_areas + start_lt - torsion_rebars_area
                additional_start_ba = start_ba - bot_rebars_areas + start_lt - torsion_rebars_area
                # end rebars
                end_ta = ret[4][-1]
                end_ba = ret[6][-1]
                end_lt = ret[10][-1] / 2
                if end_lt == 0:
                    torsion_rebars_area = 0
                else:
                    torsion_rebars_area = torsion_rebars_areas
                additional_end_ta = end_ta * 0.9 - top_rebars_areas + end_lt - torsion_rebars_area
                additional_end_ba = end_ba - bot_rebars_areas + end_lt - torsion_rebars_area
                # midle rebars
                mid_ta = (ret[4][i] + ret[4][j]) / 2
                mid_ba = (ret[6][i] + ret[6][j]) / 2
                mid_lt = (ret[10][i] + ret[10][j]) / 2 / 2
                if mid_lt == 0:
                    torsion_rebars_area = 0
                else:
                    torsion_rebars_area = torsion_rebars_areas
                additional_mid_ta = mid_ta - top_rebars_areas + mid_lt - torsion_rebars_area
                additional_mid_ba = mid_ba * 1.1 - bot_rebars_areas + mid_lt - torsion_rebars_area
                xc = (x1 + x2) / 2
                yc = (y1 + y2) / 2
                alpha_start = math.degrees(math.atan(abs_dy / (x_coeff * length)))
                alpha_mid = math.degrees(math.atan(abs_dy / (0.9 * length)))
                alpha_end = math.degrees(math.atan(abs_dy / ((1 - x_coeff) * length)))
                for x, y, areas, alpha in zip((x1, xc, x2), (y1, yc, y2), 
                                    (
                                        (additional_start_ta, additional_start_ba),
                                        (additional_mid_ta, additional_mid_ba),
                                        (additional_end_ta, additional_end_ba),
                                        ),
                                        (alpha_start, alpha_mid, alpha_end),
                                        ):
                    for area, loc, sign in zip(areas, ('T', 'B'), (1, -1)):
                        area *= 10000
                        if area > 0.5 or area < -.5:
                            color = 'blue'
                            if area < 0:
                                color = 'red'
                            r = abs_dy / math.sin(alpha)
                            dx = r * math.cos(rotation + sign * alpha)
                            dy = r * math.sin(rotation + sign * alpha)
                            ax.text(x+dx, y+dy, f"{loc}:{area:.2f}", color=color, fontsize=font_size, rotation=rotation, va='center', ha='center')
        # frame_props = etabs.frame_obj.get_section_type_and_geometry(columns)
        # for name in columns:
        #     x1, y1, x2, y2 = etabs.frame_obj.get_xy_of_frame_points(name)
        #     rotation = etabs.SapModel.FrameObj.GetLocalAxes(name)[0]
        #     props = frame_props.get(name)
        #     b = props.get('b', .5)
        #     d = props.get('d', .5)
        #     polygon = convert_5point_to_8point(x1, y1, b, d, a_=rotation - 90)
        #     for p1, p2 in zip(polygon, polygon[1:] + [polygon[0]]):
        #         block.add_line((p1[0] + dx, p1[1]), (p2[0] + dx, p2[1]), dxfattribs = {'color': 3})
    ax.set_aspect('equal')
    ax.set_title("Beam Rebars Layout")
    plt.tight_layout()
    if filename:
        plt.savefig(filename, dpi=300)
    else:
        plt.show()
    if Open_file:
        open_file(filename=filename)


def export_to_image_beam_rebars_pyqtgraph(
        etabs,
        filename,
        Open_file: bool=False,
        top_rebars: str='3~16',
        bot_rebars: str='3~16',
        torsion_rebar: str='1~20',
        frame_names: Union[Iterable, None]=None,
        figsize: tuple=(12, 8),
        font_size: int=12,
):
    import pyqtgraph as pg
    from pyqtgraph.Qt import QtWidgets
    import numpy as np
    
    # Create application and window
    app = QtWidgets.QApplication([])
    win = pg.GraphicsLayoutWidget(size=figsize)
    win.setWindowTitle("Beam Rebars Layout")
    
    # Create plot item
    plot = win.addPlot(title="Beam Rebars Layout")
    plot.setAspectLocked(True)  # Equivalent to ax.set_aspect('equal')
    etabs.set_current_unit('kgf', 'm')
    beam_columns = etabs.frame_obj.get_beams_columns_on_stories()
    x_coeff = 0.1
    abs_dy = .2
    etabs.start_design(check_designed=True)
    top_rebars_areas = 0

    colors = {'beam': 'yellow', 'top': 'blue', 'bot': 'red', 'text': 'green'}

    for t in top_rebars.split('+'):
        n, diameter = t.split('~')
        n, diameter = int(n), int(diameter)
        top_rebars_areas += n * math.pi * (diameter / 1000) ** 2 / 4
    bot_rebars_areas = 0
    for t in bot_rebars.split('+'):
        n, diameter = t.split('~')
        n, diameter = int(n), int(diameter)
        bot_rebars_areas += n * math.pi * (diameter / 1000) ** 2 / 4
    torsion_rebars_areas = 0
    for t in torsion_rebar.split('+'):
        n, diameter = t.split('~')
        n, diameter = int(n), int(diameter)
        torsion_rebars_areas += n * math.pi * (diameter / 1000) ** 2 / 4
    print(f"{top_rebars}={top_rebars_areas}, {bot_rebars}={bot_rebars_areas}, {torsion_rebar}={torsion_rebars_areas}")
    for story, level in etabs.story.storyname_and_levels().items():
        ret = beam_columns.get(story, None)
        if ret is None:
            continue
        beams, columns = ret
        if frame_names is not None:
            beams = set(beams).intersection(frame_names)
        if len(beams) == 0:
            continue
        for name in beams:
            x1, y1, x2, y2 = etabs.frame_obj.get_xy_of_frame_points(name)
            length = math.sqrt((x2 - x1) ** 2 + (y2 - y1) ** 2)
            if (x2 - x1) == 0:
                rotation = 90
            else:
                rotation = math.degrees(math.atan((y2 - y1) / (x2 - x1)))
            # Draw center line
            plot.plot([x1, x2], [y1, y2], pen=pg.mkPen(color=colors['beam'], width=2))
            # ax.plot([x1, x2], [y1, y2], color=colors['beam'], linewidth=2)
            if frame_names and name in frame_names:
                ret = etabs.SapModel.DesignConcrete.GetSummaryResultsBeam(name)
                n = ret[0]
                if n % 2:
                    i =  j = int(n / 2) + 1
                else:
                    i = int(n / 2)
                    j = i + 1
                # start rebars
                start_ta = ret[4][0]
                start_ba = ret[6][0]
                start_lt = ret[10][0] / 2
                if start_lt == 0:
                    torsion_rebars_area = 0
                else:
                    torsion_rebars_area = torsion_rebars_areas
                additional_start_ta = start_ta * 0.9 - top_rebars_areas + start_lt - torsion_rebars_area
                additional_start_ba = start_ba - bot_rebars_areas + start_lt - torsion_rebars_area
                # end rebars
                end_ta = ret[4][-1]
                end_ba = ret[6][-1]
                end_lt = ret[10][-1] / 2
                if end_lt == 0:
                    torsion_rebars_area = 0
                else:
                    torsion_rebars_area = torsion_rebars_areas
                additional_end_ta = end_ta * 0.9 - top_rebars_areas + end_lt - torsion_rebars_area
                additional_end_ba = end_ba - bot_rebars_areas + end_lt - torsion_rebars_area
                # midle rebars
                mid_ta = (ret[4][i] + ret[4][j]) / 2
                mid_ba = (ret[6][i] + ret[6][j]) / 2
                mid_lt = (ret[10][i] + ret[10][j]) / 2 / 2
                if mid_lt == 0:
                    torsion_rebars_area = 0
                else:
                    torsion_rebars_area = torsion_rebars_areas
                additional_mid_ta = mid_ta - top_rebars_areas + mid_lt - torsion_rebars_area
                additional_mid_ba = mid_ba * 1.1 - bot_rebars_areas + mid_lt - torsion_rebars_area
                xc = (x1 + x2) / 2
                yc = (y1 + y2) / 2
                alpha_start = math.degrees(math.atan(abs_dy / (x_coeff * length)))
                alpha_mid = math.degrees(math.atan(abs_dy / (0.9 * length)))
                alpha_end = math.degrees(math.atan(abs_dy / ((1 - x_coeff) * length)))
                for x, y, areas, alpha, x_loc in zip((x1, xc, x2), (y1, yc, y2), 
                                    (
                                        (additional_start_ta, additional_start_ba),
                                        (additional_mid_ta, additional_mid_ba),
                                        (additional_end_ta, additional_end_ba),
                                        ),
                                        (alpha_start, alpha_mid, alpha_end),
                                        ('S', 'M', 'E')
                                        ):
                    for area, loc, sign in zip(areas, ('T', 'B'), (1, -1)):
                        area *= 10000
                        if area > 0.5 or area < -.5:
                            color = 'blue'
                            if area < 0:
                                color = 'red'
                            r = abs_dy / math.sin(alpha)
                            dx = r * math.cos(rotation + sign * alpha)
                            dy = r * math.sin(rotation + sign * alpha)
                            # Add text item in pyqtgraph
                            text = pg.TextItem(f"{loc}{x_loc}:{area:.2f}", color=color)
                            # text.setFont(QtWidgets.QFont('Arial', font_size))
                            plot.addItem(text)
                            text.setPos(x+dx, y+dy)
    
        # frame_props = etabs.frame_obj.get_section_type_and_geometry(columns)
        # for name in columns:
        #     x1, y1, x2, y2 = etabs.frame_obj.get_xy_of_frame_points(name)
        #     rotation = etabs.SapModel.FrameObj.GetLocalAxes(name)[0]
        #     props = frame_props.get(name)
        #     b = props.get('b', .5)
        #     d = props.get('d', .5)
        #     polygon = convert_5point_to_8point(x1, y1, b, d, a_=rotation - 90)
        #     for p1, p2 in zip(polygon, polygon[1:] + [polygon[0]]):
        #         block.add_line((p1[0] + dx, p1[1]), (p2[0] + dx, p2[1]), dxfattribs = {'color': 3})
    plot.setMouseEnabled(x=True, y=True)  # Ensure both axes can be zoomed
    
    win.show()
    
    # if filename:
    #     # Export to image file
    #     exporter = pg.exporters.ImageExporter(plot)
    #     exporter.export(filename)
    
    # Start the Qt event loop
    QtWidgets.QApplication.instance().exec_()

def plot_beam_rebars(
    etabs,
    frame_names=None,
    top_rebars='3~16',
    bot_rebars='3~16',
    torsion_rebar='1~20',
    save_path=None
):
    etabs.set_current_unit('kgf', 'm')
    beam_columns = etabs.frame_obj.get_beams_columns_on_stories()
    fig, ax = plt.subplots(figsize=(12, 8))
    colors = {'beam': 'black', 'top': 'blue', 'bot': 'red', 'text': 'green'}
    abs_dy = .2
    x_coeff = 0.1

    top_rebars_areas = sum(int(n) * math.pi * (int(d)/1000)**2 / 4 for n, d in (t.split('~') for t in top_rebars.split('+')))
    bot_rebars_areas = sum(int(n) * math.pi * (int(d)/1000)**2 / 4 for n, d in (t.split('~') for t in bot_rebars.split('+')))
    torsion_rebars_areas = sum(int(n) * math.pi * (int(d)/1000)**2 / 4 for n, d in (t.split('~') for t in torsion_rebar.split('+')))

    for story, level in etabs.story.storyname_and_levels().items():
        ret = beam_columns.get(story, None)
        if ret is None:
            continue
        beams, columns = ret
        if frame_names is not None:
            beams = set(beams).intersection(frame_names)
        if len(beams) == 0:
            continue
        for name in beams:
            x1, y1, x2, y2 = etabs.frame_obj.get_xy_of_frame_points(name)
            ax.plot([x1, x2], [y1, y2], color=colors['beam'], linewidth=2)
            ret = etabs.SapModel.DesignConcrete.GetSummaryResultsBeam(name)
            n = ret[0]
            if n % 2:
                i = j = int(n / 2) + 1
            else:
                i = int(n / 2)
                j = i + 1
            # start rebars
            start_ta = ret[4][0]
            start_ba = ret[6][0]
            start_lt = ret[10][0] / 2
            additional_start_ta = start_ta * 0.9 - top_rebars_areas + start_lt - torsion_rebars_areas
            additional_start_ba = start_ba - bot_rebars_areas + start_lt - torsion_rebars_areas
            # end rebars
            end_ta = ret[4][-1]
            end_ba = ret[6][-1]
            end_lt = ret[10][-1] / 2
            additional_end_ta = end_ta * 0.9 - top_rebars_areas + end_lt - torsion_rebars_areas
            additional_end_ba = end_ba - bot_rebars_areas + end_lt - torsion_rebars_areas
            # middle rebars
            mid_ta = (ret[4][i] + ret[4][j]) / 2
            mid_ba = (ret[6][i] + ret[6][j]) / 2
            mid_lt = (ret[10][i] + ret[10][j]) / 2 / 2
            additional_mid_ta = mid_ta - top_rebars_areas + mid_lt - torsion_rebars_areas
            additional_mid_ba = mid_ba * 1.1 - bot_rebars_areas + mid_lt - torsion_rebars_areas
            xc = (x1 + x2) / 2
            yc = (y1 + y2) / 2
            length = math.sqrt((x2 - x1) ** 2 + (y2 - y1) ** 2)
            if (x2 - x1) == 0:
                rotation = math.pi / 2
            else:
                rotation = math.atan((y2 - y1) / (x2 - x1))
            alpha_start = math.atan(abs_dy / (x_coeff * length))
            alpha_mid = math.atan(abs_dy / (0.9 * length))
            alpha_end = math.atan(abs_dy / ((1 - x_coeff) * length))
            for (x, y, areas, alpha) in zip(
                (x1, xc, x2), (y1, yc, y2),
                (
                    (additional_start_ta, additional_start_ba),
                    (additional_mid_ta, additional_mid_ba),
                    (additional_end_ta, additional_end_ba),
                ),
                (alpha_start, alpha_mid, alpha_end),
            ):
                for area, loc, sign, color in zip(
                    areas, ('top', 'bot'), (1, -1), (colors['top'], colors['bot'])
                ):
                    area_val = area * 10000
                    if abs(area_val) > 0.5:
                        # Use a fraction of beam length for offset
                        offset = 0.05 * length
                        angle = math.atan2(y2 - y1, x2 - x1)
                        # Position text above/below beam
                        tx = x + offset * math.cos(angle + sign * math.pi/2)
                        ty = y + offset * math.sin(angle + sign * math.pi/2)
                        ax.text(tx, ty, f"{loc}={area_val:.2f}", color=color, fontsize=8, rotation=math.degrees(angle), va='center', ha='center')
    ax.set_aspect('equal')
    ax.set_title("Beam Rebars Layout")
    plt.tight_layout()
    if save_path:
        plt.savefig(save_path, dpi=300)
    else:
        plt.show()



