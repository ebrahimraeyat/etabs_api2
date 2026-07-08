import math
from typing import Iterable, Sequence, Tuple


def _get_ezdxf():
    try:
        import ezdxf
    except ImportError as exc:
        raise ImportError(
            "Install ezdxf to enable DXF export "
            "(pip install etabs-api[dxf] or pip install ezdxf)."
        ) from exc
    return ezdxf


def create_layers(doc, layers):
    for name, color in layers.items():
        if name not in doc.layers:
            doc.layers.add(name, color=color)
        else:
            doc.layers.get(name).dxf.color = color


def create_drawing(version: str = 'R2010'):
    ezdxf = _get_ezdxf()
    return getattr(ezdxf, 'new')(version)


def draw_line(entity, start: Tuple[float, float], end: Tuple[float, float], layer: str, color: int = 7):
    entity.add_line(start, end, dxfattribs={'color': color, 'layer': layer})


def draw_text(entity, text: str, insert: Tuple[float, float], rotation: float = 0.0,
              height: float = 0.2, layer: str = 'STEEL_LABEL'):  # type: ignore
    text_entity = entity.add_text(text, dxfattribs={'layer': layer, 'color': 3})
    text_entity.dxf.height = height
    text_entity.dxf.rotation = rotation
    text_entity.set_placement(insert)
    return text_entity


def draw_pin_symbol(entity, x: float, y: float, size: float = 0.08, layer: str = 'STEEL_CONNECTION'):
    entity.add_circle((x, y), radius=size, dxfattribs={'layer': layer, 'color': 1})
    entity.add_circle((x, y), radius=size * 0.5, dxfattribs={'layer': layer, 'color': 1})


def draw_fixed_symbol(entity, x: float, y: float, angle: float = 0.0, size: float = 0.08,
                      layer: str = 'STEEL_CONNECTION'):
    ux = math.cos(math.radians(angle))
    uy = math.sin(math.radians(angle))
    px = -ux * size * 0.8
    py = -uy * size * 0.8
    perp_x = -uy
    perp_y = ux
    p1 = (x, y)
    p2 = (x + px + perp_x * size * 0.4, y + py + perp_y * size * 0.4)
    p3 = (x + px - perp_x * size * 0.4, y + py - perp_y * size * 0.4)
    entity.add_solid([p1, p2, p3], dxfattribs={'layer': layer, 'color': 1})


def rectangle_polygon(cx: float, cy: float, width: float, height: float, angle_deg: float = 0.0):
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


def draw_hatched_beam(entity, x1: float, y1: float, x2: float, y2: float,
                      width: float = 0.15, spacing: float = 0.2,
                      layer: str = 'STEEL_MAIN_BEAM'):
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
        entity.add_line(a, b, dxfattribs={'layer': layer, 'color': 8})

    hatch = entity.add_hatch(dxfattribs={'layer': layer, 'color': 2})
    hatch.set_pattern_fill('ANSI31', color=2, angle=45.0, scale=max(0.1, spacing), double=0, style=1, pattern_type=1)
    hatch.paths.add_polyline_path([p1, p2, p3, p4], is_closed=True)
