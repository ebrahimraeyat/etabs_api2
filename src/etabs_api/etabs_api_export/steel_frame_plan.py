import math
from pathlib import Path
from typing import Any, Dict, Iterable, Optional, Sequence, Tuple, Union

from ..python_functions import open_file

from .dxf_helpers import (
    create_drawing,
    create_layers,
    draw_text,
    draw_fixed_symbol,
    draw_hatched_beam,
    draw_line,
    draw_pin_symbol,
)


DEFAULT_STEEL_FRAME_TEMPLATE = Path(__file__).with_name('templates') / 'dxf' / 'steel_frame_template.dxf'


def _get_ezdxf():
    try:
        import ezdxf
    except ImportError as exc:
        raise ImportError(
            "Install ezdxf to enable DXF export "
            "(pip install etabs-api[dxf] or pip install ezdxf)."
        ) from exc
    return ezdxf


def _round_point(point: Tuple[float, float], tolerance: float = 1e-6) -> Tuple[float, float]:
    return (round(point[0] / tolerance) * tolerance, round(point[1] / tolerance) * tolerance)


def _shorten_line_segment(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    reduce_start: float,
    reduce_end: float,
) -> Tuple[float, float, float, float]:
    length = math.hypot(x2 - x1, y2 - y1)
    if length <= 1e-12 or reduce_start + reduce_end <= 0.0:
        return x1, y1, x2, y2
    if reduce_start + reduce_end >= length:
        return x1, y1, x2, y2
    ux = (x2 - x1) / length
    uy = (y2 - y1) / length
    return (
        x1 + ux * reduce_start,
        y1 + uy * reduce_start,
        x2 - ux * reduce_end,
        y2 - uy * reduce_end,
    )


def _trim_beam_endpoints(
    beam_positions: Dict[str, Tuple[float, float, float, float]],
    trim_size: float = 0.05,
    tolerance: float = 1e-6,
    endpoint_trim_sizes: Optional[Dict[Tuple[str, bool], float]] = None,
) -> Dict[str, Tuple[float, float, float, float]]:
    endpoint_map: Dict[Tuple[float, float], int] = {}
    for coords in beam_positions.values():
        p1 = _round_point((coords[0], coords[1]), tolerance)
        p2 = _round_point((coords[2], coords[3]), tolerance)
        endpoint_map[p1] = endpoint_map.get(p1, 0) + 1
        endpoint_map[p2] = endpoint_map.get(p2, 0) + 1

    trimmed: Dict[str, Tuple[float, float, float, float]] = {}
    for name, coords in beam_positions.items():
        x1, y1, x2, y2 = coords
        p1 = _round_point((x1, y1), tolerance)
        p2 = _round_point((x2, y2), tolerance)
        offset_start = trim_size if endpoint_map.get(p1, 0) > 1 else 0.0
        offset_end = trim_size if endpoint_map.get(p2, 0) > 1 else 0.0
        if endpoint_trim_sizes:
            offset_start = max(offset_start, endpoint_trim_sizes.get((name, True), 0.0))
            offset_end = max(offset_end, endpoint_trim_sizes.get((name, False), 0.0))
        trimmed[name] = _shorten_line_segment(x1, y1, x2, y2, offset_start, offset_end)
    return trimmed


def _normalize_angle(angle: float) -> float:
    if abs(angle) > 90.0:
        angle -= 180.0 if angle > 0.0 else -180.0
    return angle


def _section_label(entity, text: str, x1: float, y1: float, x2: float, y2: float,
                   offset: float = 0.0, text_height: float = 0.15,
                   text_style: Optional[str] = 'Details_TS') -> None:
    if not text:
        return
    mx = (x1 + x2) / 2.0
    my = (y1 + y2) / 2.0
    angle = math.degrees(math.atan2(y2 - y1, x2 - x1))
    angle = _normalize_angle(angle)
    length = math.hypot(x2 - x1, y2 - y1)
    if length > 1e-6:
        ux = (x2 - x1) / length
        uy = (y2 - y1) / length
        nx = -uy
        ny = ux
        mx += nx * offset
        my += ny * offset
    draw_text(entity, text, (mx, my), rotation=angle, height=text_height, layer='STEEL_LABEL', centered=True, style=text_style)


def _connection_symbol_position(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    at_start: bool,
    offset: float = 0.0,
) -> Tuple[float, float]:
    length = math.hypot(x2 - x1, y2 - y1)
    if length <= 1e-12:
        return (x1, y1)
    ux = (x2 - x1) / length
    uy = (y2 - y1) / length
    if at_start:
        return (x1 + ux * offset, y1 + uy * offset)
    return (x2 - ux * offset, y2 - uy * offset)


def _connection_type(etabs, name: str) -> Tuple[str, str]:
    try:
        releases = etabs.SapModel.FrameObj.GetReleases(name)
    except Exception:
        return 'pinned', 'pinned'

    if not releases or len(releases) < 2:
        return 'pinned', 'pinned'

    def _classify(release: Tuple[bool, ...]) -> str:
        if all(release):
            return 'pinned'
        if not any(release):
            return 'fixed'
        return 'pinned'

    return _classify(releases[0]), _classify(releases[1])


def _classify_main_beams(
    frame_props: Dict[str, Dict[str, float]],
) -> Sequence[str]:
    depths = [props.get('d', 0.0) for props in frame_props.values() if props]
    if not depths:
        return []
    min_depth = min(depths)
    max_depth = max(depths)
    if max_depth - min_depth < 1e-3:
        return list(frame_props.keys())
    threshold = (max_depth + min_depth) / 2.0
    return [name for name, props in frame_props.items() if props.get('d', 0.0) >= threshold]


def _make_names_list(value):
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    try:
        return list(value)
    except TypeError:
        return [value]


def _safe_float(value, default=0.0):
    try:
        if value is None or value == '':
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _get_section_plan_size(etabs, section_name: str, fallback_props: Optional[Dict[str, float]] = None) -> Tuple[float, float]:
    width = 0.075
    depth = 0.075
    if fallback_props is not None:
        width = _safe_float(fallback_props.get('b', width), width)
        depth = _safe_float(fallback_props.get('d', depth), depth)
        if width > 0 and depth > 0:
            return width, depth

    if not hasattr(etabs, 'prop_frame'):
        return width, depth

    rect = etabs.prop_frame.get_rectangle(section_name)
    if rect and len(rect) >= 4:
        depth = _safe_float(rect[2], depth)
        width = _safe_float(rect[3], width)
        if width > 0 and depth > 0:
            return width, depth

    isec = etabs.prop_frame.get_i_section(section_name)
    if isec and len(isec) >= 2:
        depth = _safe_float(isec[0], depth)
        width = _safe_float(isec[1], width)
        if width > 0 and depth > 0:
            return width, depth

    tube = etabs.prop_frame.get_tube(section_name)
    if tube and len(tube) >= 2:
        depth = _safe_float(tube[0], depth)
        width = _safe_float(tube[1], width)
        if width > 0 and depth > 0:
            return width, depth

    return width, depth


def _get_column_section_plan_info(
    etabs,
    section_name: str,
    fallback_props: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    width = 0.075
    depth = 0.075
    web_thickness = 0.0
    flange_thickness = 0.0
    bottom_width = 0.0
    bottom_flange_thickness = 0.0
    kind = 'rectangle'

    if fallback_props is not None:
        width = _safe_float(fallback_props.get('b', width), width)
        depth = _safe_float(fallback_props.get('d', depth), depth)
        web_thickness = _safe_float(fallback_props.get('t_w', web_thickness), web_thickness)
        flange_thickness = _safe_float(fallback_props.get('t_f', flange_thickness), flange_thickness)
        sec_type = str(fallback_props.get('sec_type', '')).upper()
        if 'RHS' in sec_type or 'BOX' in sec_type:
            kind = 'tube'
        elif sec_type.startswith('W') or sec_type.startswith('IPE') or sec_type.startswith('I'):
            kind = 'i'

    if hasattr(etabs, 'prop_frame'):
        sec_type_oapi = etabs.prop_frame.get_type_oapi(section_name)

        # 1: I-section (wide flange)
        if sec_type_oapi == 1 or kind == 'i':
            isec = etabs.prop_frame.get_i_section(section_name)
            if isec and len(isec) >= 4:
                depth = _safe_float(isec[0], depth)
                width = _safe_float(isec[1], width)
                flange_thickness = _safe_float(isec[2], flange_thickness)
                web_thickness = _safe_float(isec[3], web_thickness)
                bottom_width = _safe_float(isec[4], 0.0) if len(isec) >= 5 else 0.0
                bottom_flange_thickness = _safe_float(isec[5], 0.0) if len(isec) >= 6 else 0.0
                kind = 'i'

        # 6: Box (Tube/HSS)
        elif sec_type_oapi == 6 or kind == 'tube':
            tube = etabs.prop_frame.get_tube(section_name)
            if tube and len(tube) >= 4:
                depth = _safe_float(tube[0], depth)
                width = _safe_float(tube[1], width)
                flange_thickness = _safe_float(tube[2], flange_thickness)
                web_thickness = _safe_float(tube[3], web_thickness)
                kind = 'tube'

    # For symmetric I-sections ETABS may return 0 for bottom flange dimensions,
    # meaning "same as top". Fill in the missing values here so the drawing
    # functions do not fall back to a plain rectangle.
    if kind == 'i':
        if bottom_width <= 0.0:
            bottom_width = width
        if bottom_flange_thickness <= 0.0:
            bottom_flange_thickness = flange_thickness

    return {
        'kind': kind,
        'width': width,
        'depth': depth,
        'web_thickness': web_thickness,
        'flange_thickness': flange_thickness,
        'bottom_width': bottom_width,
        'bottom_flange_thickness': bottom_flange_thickness,
    }


def _section_extent_along_direction(
    width: float,
    depth: float,
    rotation: float,
    ux: float,
    uy: float,
) -> float:
    theta = math.radians(rotation)
    local_x = (math.cos(theta), math.sin(theta))
    local_y = (-math.sin(theta), math.cos(theta))
    return (
        abs(ux * local_x[0] + uy * local_x[1]) * width / 2.0
        + abs(ux * local_y[0] + uy * local_y[1]) * depth / 2.0
    )


def _column_beam_trim_sizes(
    etabs,
    story_columns: Sequence[str],
    column_props: Dict[str, Dict[str, float]],
    beam_positions: Dict[str, Tuple[float, float, float, float]],
    clearance: float = 0.03,
    tolerance: float = 1e-6,
) -> Dict[Tuple[str, bool], float]:
    columns_by_point = {}
    for name in story_columns:
        x1, y1, x2, y2 = etabs.frame_obj.get_xy_of_frame_points(name)
        section_name = etabs.frame_obj.get_section_name(name)
        width, depth = _get_section_plan_size(etabs, section_name, fallback_props=column_props.get(name))
        angle = math.degrees(math.atan2(y2 - y1, x2 - x1))
        cx = (x1 + x2) / 2.0
        cy = (y1 + y2) / 2.0
        point = _round_point((cx, cy), tolerance)
        columns_by_point.setdefault(point, []).append((width, depth, angle))

    trim_sizes: Dict[Tuple[str, bool], float] = {}
    for name, coords in beam_positions.items():
        x1, y1, x2, y2 = coords
        length = math.hypot(x2 - x1, y2 - y1)
        if length <= 1e-12:
            continue
        ux = (x2 - x1) / length
        uy = (y2 - y1) / length
        for at_start, point in (
            (True, _round_point((x1, y1), tolerance)),
            (False, _round_point((x2, y2), tolerance)),
        ):
            columns = columns_by_point.get(point)
            if not columns:
                continue
            trim_sizes[(name, at_start)] = max(
                _section_extent_along_direction(width, depth, angle, ux, uy) + clearance
                for width, depth, angle in columns
            )
    return trim_sizes


def _rectangle_polygon(cx: float, cy: float, width: float, height: float, angle_deg: float = 0.0):
    theta = math.radians(angle_deg)
    dx = width / 2
    dy = height / 2
    corners = [(-dx, -dy), (dx, -dy), (dx, dy), (-dx, dy)]
    result = []
    for px, py in corners:
        x = cx + px * math.cos(theta) - py * math.sin(theta)
        y = cy + px * math.sin(theta) + py * math.cos(theta)
        result.append((x, y))
    return result


def _transform_section_point(cx: float, cy: float, x: float, y: float, angle_deg: float = 0.0):
    theta = math.radians(angle_deg)
    return (
        cx + x * math.cos(theta) - y * math.sin(theta),
        cy + x * math.sin(theta) + y * math.cos(theta),
    )


def _draw_polygon_outline(entity, points, layer: str = 'STEEL_COLUMN', color: int = 3):
    for p1, p2 in zip(points, points[1:] + [points[0]]):
        entity.add_line(p1, p2, dxfattribs={'layer': layer, 'color': color})


def _draw_section_outline(entity, cx: float, cy: float, width: float, height: float,
                          rotation: float = 0.0, layer: str = 'STEEL_COLUMN', color: int = 3):
    polygon = _rectangle_polygon(cx, cy, width, height, rotation)
    _draw_polygon_outline(entity, polygon, layer=layer, color=color)


def _draw_i_section_outline(
    entity,
    cx: float,
    cy: float,
    width: float,
    depth: float,
    web_thickness: float,
    flange_thickness: float,
    bottom_width: float,
    bottom_flange_thickness: float,
    rotation: float = 0.0,
    layer: str = 'STEEL_COLUMN',
    color: int = 3,
):
    # Zero bottom dimensions mean "same as top" (symmetric section).  Resolve
    # them before the validity check so we don't accidentally draw a rectangle.
    effective_bottom_width = bottom_width if bottom_width > 0.0 else width
    effective_bottom_flange_thickness = bottom_flange_thickness if bottom_flange_thickness > 0.0 else flange_thickness
    if min(width, depth, web_thickness, flange_thickness,
           effective_bottom_width, effective_bottom_flange_thickness) <= 0.0:
        _draw_section_outline(entity, cx, cy, width, depth, rotation=rotation, layer=layer, color=color)
        return
    bottom_width = effective_bottom_width
    bottom_flange_thickness = effective_bottom_flange_thickness

    top_y = depth / 2.0
    bottom_y = -depth / 2.0
    top_flange_bottom = top_y - flange_thickness
    bottom_flange_top = bottom_y + bottom_flange_thickness
    half_top = width / 2.0
    half_bottom = bottom_width / 2.0
    half_web = web_thickness / 2.0
    local_points = [
        (-half_top, top_y),
        (half_top, top_y),
        (half_top, top_flange_bottom),
        (half_web, top_flange_bottom),
        (half_web, bottom_flange_top),
        (half_bottom, bottom_flange_top),
        (half_bottom, bottom_y),
        (-half_bottom, bottom_y),
        (-half_bottom, bottom_flange_top),
        (-half_web, bottom_flange_top),
        (-half_web, top_flange_bottom),
        (-half_top, top_flange_bottom),
    ]
    points = [_transform_section_point(cx, cy, x, y, rotation) for x, y in local_points]
    _draw_polygon_outline(entity, points, layer=layer, color=color)


def _draw_tube_section_outline(
    entity,
    cx: float,
    cy: float,
    width: float,
    depth: float,
    web_thickness: float,
    flange_thickness: float,
    rotation: float = 0.0,
    layer: str = 'STEEL_COLUMN',
    color: int = 3,
):
    if min(width, depth, web_thickness, flange_thickness) <= 0.0:
        _draw_section_outline(entity, cx, cy, width, depth, rotation=rotation, layer=layer, color=color)
        return
    _draw_section_outline(entity, cx, cy, width, depth, rotation=rotation, layer=layer, color=color)
    inner_width = width - 2.0 * web_thickness
    inner_depth = depth - 2.0 * flange_thickness
    if inner_width > 1e-6 and inner_depth > 1e-6:
        _draw_section_outline(entity, cx, cy, inner_width, inner_depth, rotation=rotation, layer=layer, color=color)


def _draw_channel_section_outline(
    entity,
    cx: float,
    cy: float,
    width: float,
    depth: float,
    web_thickness: float,
    flange_thickness: float,
    rotation: float = 0.0,
    layer: str = 'STEEL_COLUMN',
    color: int = 3,
):
    if min(width, depth, web_thickness, flange_thickness) <= 0.0:
        _draw_section_outline(entity, cx, cy, width, depth, rotation=rotation, layer=layer, color=color)
        return
    left = -width / 2.0
    right = width / 2.0
    top = depth / 2.0
    bottom = -depth / 2.0
    local_points = [
        (left, top),
        (right, top),
        (right, top - flange_thickness),
        (left + web_thickness, top - flange_thickness),
        (left + web_thickness, bottom + flange_thickness),
        (right, bottom + flange_thickness),
        (right, bottom),
        (left, bottom),
    ]
    points = [_transform_section_point(cx, cy, x, y, rotation) for x, y in local_points]
    _draw_polygon_outline(entity, points, layer=layer, color=color)


def _draw_tee_section_outline(
    entity,
    cx: float,
    cy: float,
    width: float,
    depth: float,
    web_thickness: float,
    flange_thickness: float,
    rotation: float = 0.0,
    layer: str = 'STEEL_COLUMN',
    color: int = 3,
):
    if min(width, depth, web_thickness, flange_thickness) <= 0.0:
        _draw_section_outline(entity, cx, cy, width, depth, rotation=rotation, layer=layer, color=color)
        return
    top = depth / 2.0
    bottom = -depth / 2.0
    half_width = width / 2.0
    half_web = web_thickness / 2.0
    local_points = [
        (-half_width, top),
        (half_width, top),
        (half_width, top - flange_thickness),
        (half_web, top - flange_thickness),
        (half_web, bottom),
        (-half_web, bottom),
        (-half_web, top - flange_thickness),
        (-half_width, top - flange_thickness),
    ]
    points = [_transform_section_point(cx, cy, x, y, rotation) for x, y in local_points]
    _draw_polygon_outline(entity, points, layer=layer, color=color)


def _draw_angle_section_outline(
    entity,
    cx: float,
    cy: float,
    width: float,
    depth: float,
    web_thickness: float,
    flange_thickness: float,
    rotation: float = 0.0,
    layer: str = 'STEEL_COLUMN',
    color: int = 3,
):
    if min(width, depth, web_thickness, flange_thickness) <= 0.0:
        _draw_section_outline(entity, cx, cy, width, depth, rotation=rotation, layer=layer, color=color)
        return
    left = -width / 2.0
    right = width / 2.0
    top = depth / 2.0
    bottom = -depth / 2.0
    local_points = [
        (left, top),
        (left + web_thickness, top),
        (left + web_thickness, bottom + flange_thickness),
        (right, bottom + flange_thickness),
        (right, bottom),
        (left, bottom),
    ]
    points = [_transform_section_point(cx, cy, x, y, rotation) for x, y in local_points]
    _draw_polygon_outline(entity, points, layer=layer, color=color)


def _draw_column_section(
    entity,
    cx: float,
    cy: float,
    section_info: Dict[str, Any],
    rotation: float = 0.0,
    layer: str = 'STEEL_COLUMN',
    color: int = 3,
):
    kind = section_info['kind']
    width = section_info['width']
    depth = section_info['depth']
    if kind == 'i':
        _draw_i_section_outline(
            entity,
            cx,
            cy,
            width,
            depth,
            section_info['web_thickness'],
            section_info['flange_thickness'],
            section_info['bottom_width'],
            section_info['bottom_flange_thickness'],
            rotation=rotation,
            layer=layer,
            color=color,
        )
    elif kind == 'tube':
        _draw_tube_section_outline(
            entity,
            cx,
            cy,
            width,
            depth,
            section_info['web_thickness'],
            section_info['flange_thickness'],
            rotation=rotation,
            layer=layer,
            color=color,
        )
    elif kind == 'pipe':
        entity.add_circle((cx, cy), radius=depth / 2.0, dxfattribs={'layer': layer, 'color': color})
        inner_radius = depth / 2.0 - section_info['web_thickness']
        if inner_radius > 1e-6:
            entity.add_circle((cx, cy), radius=inner_radius, dxfattribs={'layer': layer, 'color': color})
    elif kind == 'circle':
        entity.add_circle((cx, cy), radius=depth / 2.0, dxfattribs={'layer': layer, 'color': color})
    elif kind == 'channel':
        _draw_channel_section_outline(
            entity,
            cx,
            cy,
            width,
            depth,
            section_info['web_thickness'],
            section_info['flange_thickness'],
            rotation=rotation,
            layer=layer,
            color=color,
        )
    elif kind == 'tee':
        _draw_tee_section_outline(
            entity,
            cx,
            cy,
            width,
            depth,
            section_info['web_thickness'],
            section_info['flange_thickness'],
            rotation=rotation,
            layer=layer,
            color=color,
        )
    elif kind == 'angle':
        _draw_angle_section_outline(
            entity,
            cx,
            cy,
            width,
            depth,
            section_info['web_thickness'],
            section_info['flange_thickness'],
            rotation=rotation,
            layer=layer,
            color=color,
        )
    else:
        _draw_section_outline(entity, cx, cy, width, depth, rotation=rotation, layer=layer, color=color)


def _sanitize_block_name(value: str) -> str:
    return ''.join(ch if ch.isalnum() or ch == '_' else '_' for ch in value)


def _column_section_block_name(section_name: str, section_info: Dict[str, Any]) -> str:
    kind = str(section_info.get('kind', 'rectangle'))
    width = _safe_float(section_info.get('width', 0.0), 0.0)
    depth = _safe_float(section_info.get('depth', 0.0), 0.0)
    web = _safe_float(section_info.get('web_thickness', 0.0), 0.0)
    flange = _safe_float(section_info.get('flange_thickness', 0.0), 0.0)
    bottom_width = _safe_float(section_info.get('bottom_width', width), width)
    bottom_flange = _safe_float(section_info.get('bottom_flange_thickness', flange), flange)
    geom_token = (
        f"{kind}_"
        f"w{width:.6f}_d{depth:.6f}_"
        f"tw{web:.6f}_tf{flange:.6f}_"
        f"bw{bottom_width:.6f}_bf{bottom_flange:.6f}"
    )
    return f"STEEL_COLUMN_{_sanitize_block_name(section_name)}_{_sanitize_block_name(geom_token)}"


def _get_or_create_column_section_block(
    doc,
    section_name: str,
    section_info: Dict[str, Any],
    layer: str = 'STEEL_COLUMN',
    color: int = 3,
) -> str:
    block_name = _column_section_block_name(section_name, section_info)
    if block_name in doc.blocks:
        return block_name
    block = doc.blocks.new(name=block_name)
    _draw_column_section(block, 0.0, 0.0, section_info, layer=layer, color=color)
    return block_name


def _draw_column_section_block(
    entity,
    cx: float,
    cy: float,
    section_name: str,
    section_info: Dict[str, Any],
    rotation: float = 0.0,
    layer: str = 'STEEL_COLUMN',
    color: int = 3,
):
    block_name = _get_or_create_column_section_block(entity.doc, section_name, section_info, layer=layer, color=color)
    entity.add_blockref(block_name, (cx, cy), dxfattribs={'rotation': rotation, 'layer': layer, 'color': color})


def _draw_beam_outline(entity, x1: float, y1: float, x2: float, y2: float,
                       width: float, layer: str = 'STEEL_SECONDARY_BEAM',
                       color: int = 7, draw_centerline: bool = False):
    length = math.hypot(x2 - x1, y2 - y1)
    if length < 1e-6:
        return
    ux = (x2 - x1) / length
    uy = (y2 - y1) / length
    nx = -uy
    ny = ux
    offset = width / 2
    p1 = (x1 + nx * offset, y1 + ny * offset)
    p2 = (x2 + nx * offset, y2 + ny * offset)
    p3 = (x2 - nx * offset, y2 - ny * offset)
    p4 = (x1 - nx * offset, y1 - ny * offset)
    for a, b in ((p1, p2), (p2, p3), (p3, p4), (p4, p1)):
        entity.add_line(a, b, dxfattribs={'layer': layer, 'color': color})
    if draw_centerline:
        entity.add_line((x1, y1), (x2, y2), dxfattribs={'layer': layer, 'color': color})


def export_steel_frame_plan_to_dxf(
    etabs,
    filename,
    Open_file: bool = False,
    stories: Optional[Sequence[str]] = None,
    trim_intersections: bool = True,
    draw_centerline: bool = False,
    text_height: float = 0.15,
    text_style: Optional[str] = 'Details_TS',
    symbol_size: float = 0.06,
    fixed_symbol_size: float = 0.1,
    fixed_symbol_tip_offset: float = 0.08,
    column_gap: float = 0.03,
    draw_column_labels: bool = False,
    template: Optional[Union[str, Path]] = None,
) -> None:
    etabs.set_current_unit('kgf', 'm')
    ezdxf = _get_ezdxf()
    template_path = Path(template) if template is not None else DEFAULT_STEEL_FRAME_TEMPLATE
    doc = create_drawing('R2010', template=template_path if template_path.exists() else None)
    create_layers(doc, {
        'STEEL_MAIN_BEAM': 8,
        'STEEL_SECONDARY_BEAM': 7,
        'STEEL_COLUMN': 3,
        'STEEL_CONNECTION': 1,
        'STEEL_LABEL': 3,
    })
    msp = doc.modelspace()

    story_levels = etabs.story.storyname_and_levels()
    story_names = list(stories) if stories is not None else list(story_levels.keys())
    dx_offset = 0.0

    for story_name in story_names:
        if story_name not in story_levels:
            continue
        story_beams, story_columns = etabs.frame_obj.get_beams_columns_on_stories().get(story_name, ([], []))
        story_beams = _make_names_list(story_beams)
        story_columns = _make_names_list(story_columns)
        if len(story_beams) == 0 and len(story_columns) == 0:
            continue

        beam_positions = {
            name: etabs.frame_obj.get_xy_of_frame_points(name)
            for name in story_beams
        }
        frame_props = etabs.frame_obj.get_section_type_and_geometry(story_beams)
        column_props = etabs.frame_obj.get_section_type_and_geometry(story_columns)
        if trim_intersections:
            beam_positions = _trim_beam_endpoints(
                beam_positions,
                endpoint_trim_sizes=_column_beam_trim_sizes(
                    etabs,
                    story_columns,
                    column_props,
                    beam_positions,
                    clearance=column_gap,
                ),
            )
        main_beams = set(_classify_main_beams(frame_props))

        for name, coords in beam_positions.items():
            x1, y1, x2, y2 = coords
            section_name = etabs.frame_obj.get_section_name(name)
            props = frame_props.get(name)
            width, depth = _get_section_plan_size(etabs, section_name, fallback_props=props)
            angle = math.degrees(math.atan2(y2 - y1, x2 - x1))
            if name in main_beams:
                draw_hatched_beam(
                    msp,
                    x1 + dx_offset,
                    y1,
                    x2 + dx_offset,
                    y2,
                    width=width,
                    spacing=max(0.1, width / 2.0),
                    layer='STEEL_MAIN_BEAM',
                    hatch_color=2,
                )
            else:
                _draw_beam_outline(
                    msp,
                    x1 + dx_offset,
                    y1,
                    x2 + dx_offset,
                    y2,
                    width=width,
                    layer='STEEL_SECONDARY_BEAM',
                    color=7,
                    draw_centerline=draw_centerline,
                )

            label_offset = max(width, depth) / 2.0 + 0.05
            _section_label(
                msp,
                section_name,
                x1 + dx_offset,
                y1,
                x2 + dx_offset,
                y2,
                offset=label_offset,
                text_height=text_height,
                text_style=text_style,
            )

            start_type, end_type = _connection_type(etabs, name)
            symbol_offset = max(width, depth) / 2.0 + 0.08
            start_x, start_y = _connection_symbol_position(
                x1 + dx_offset,
                y1,
                x2 + dx_offset,
                y2,
                True,
                offset=symbol_offset,
            )
            end_x, end_y = _connection_symbol_position(
                x1 + dx_offset,
                y1,
                x2 + dx_offset,
                y2,
                False,
                offset=symbol_offset,
            )
            if start_type == 'fixed':
                draw_fixed_symbol(msp, start_x, start_y, angle=angle, size=fixed_symbol_size, tip_offset=fixed_symbol_tip_offset)
            elif start_type == 'pinned':
                draw_pin_symbol(msp, start_x, start_y, size=symbol_size)
            if end_type == 'fixed':
                draw_fixed_symbol(msp, end_x, end_y, angle=angle + 180.0, size=fixed_symbol_size, tip_offset=fixed_symbol_tip_offset)
            elif end_type == 'pinned':
                draw_pin_symbol(msp, end_x, end_y, size=symbol_size)

        for name in story_columns:
            x1, y1, x2, y2 = etabs.frame_obj.get_xy_of_frame_points(name)
            section_name = etabs.frame_obj.get_section_name(name)
            props = column_props.get(name)
            section_info = _get_column_section_plan_info(etabs, section_name, fallback_props=props)
            angle = math.degrees(math.atan2(y2 - y1, x2 - x1))
            cx = (x1 + x2) / 2.0 + dx_offset
            cy = (y1 + y2) / 2.0
            _draw_column_section_block(
                msp,
                cx,
                cy,
                section_name,
                section_info,
                rotation=angle,
                layer='STEEL_COLUMN',
                color=3,
            )
            if draw_column_labels:
                _section_label(
                    msp,
                    section_name,
                    x1 + dx_offset,
                    y1,
                    x2 + dx_offset,
                    y2,
                    text_height=text_height,
                    text_style=text_style,
                )

        xmin, ymin, xmax, ymax = etabs.story.get_story_boundbox(story_name, len_unit='m')
        story_width = float(xmax) - float(xmin)
        dx_offset += max(story_width * 1.2, 4.0)

    output_path = Path(filename)
    doc.saveas(str(output_path))
    if Open_file:
        open_file(filename=output_path)
