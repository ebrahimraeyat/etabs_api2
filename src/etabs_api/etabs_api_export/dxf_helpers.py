import math
from pathlib import Path
from typing import Iterable, Optional, Sequence, Tuple, Union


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


def create_drawing(version: str = 'R2010', template: Optional[Union[str, Path]] = None):
    ezdxf = _get_ezdxf()
    if template is not None:
        return ezdxf.readfile(str(template))
    return getattr(ezdxf, 'new')(version)


def draw_line(entity, start: Tuple[float, float], end: Tuple[float, float], layer: str, color: int = 7):
    entity.add_line(start, end, dxfattribs={'color': color, 'layer': layer})


def draw_text(entity, text: str, insert: Tuple[float, float], rotation: float = 0.0,
              height: float = 0.2, layer: str = 'STEEL_LABEL',
              centered: bool = False, style: Optional[str] = None):  # type: ignore
    dxfattribs = {'layer': layer, 'color': 3}
    if style and style in entity.doc.styles:
        dxfattribs['style'] = style
    text_entity = entity.add_text(text, dxfattribs=dxfattribs)
    text_entity.dxf.height = height
    text_entity.dxf.rotation = rotation
    if centered:
        ezdxf = _get_ezdxf()
        text_entity.set_placement(insert, align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER)
    else:
        text_entity.set_placement(insert)
    return text_entity


def _create_pin_block(doc, radius: float = 0.12, color: int = 1):
    template_block_name = 'STEEL_PIN_SYMBOL'
    if template_block_name in doc.blocks:
        return template_block_name
    block_name = f'STEEL_PIN_SYMBOL_{radius:.3f}'
    if block_name in doc.blocks:
        return block_name
    block = doc.blocks.new(name=block_name)
    block.add_circle((0.0, 0.0), radius=radius, dxfattribs={'color': color})
    segments = 32
    points = [
        (radius * math.cos(2.0 * math.pi * i / segments),
         radius * math.sin(2.0 * math.pi * i / segments))
        for i in range(segments)
    ]
    for p1, p2 in zip(points, points[1:] + [points[0]]):
        block.add_solid([(0.0, 0.0), p1, p2], dxfattribs={'color': color})
    return block_name


def draw_pin_symbol(entity, x: float, y: float, size: float = 0.12, layer: str = 'STEEL_CONNECTION'):
    doc = entity.doc
    block_name = _create_pin_block(doc, radius=size, color=1)
    entity.add_blockref(block_name, (x, y), dxfattribs={'layer': layer, 'color': 1})


def _create_fixed_symbol_block(doc, size: float = 0.08, color: int = 1, tip_offset: float = 0.08):
    template_block_name = 'STEEL_FIXED_SYMBOL'
    if template_block_name in doc.blocks:
        return template_block_name
    block_name = f'STEEL_FIXED_SYMBOL_{size:.3f}'
    if block_name in doc.blocks:
        return block_name
    block = doc.blocks.new(name=block_name)
    p1 = (tip_offset, 0.0)
    p2 = (tip_offset - size * 1.35, size * 0.6)
    p3 = (tip_offset - size * 1.35, -size * 0.6)
    block.add_solid([p1, p2, p3], dxfattribs={'color': color})
    return block_name


def draw_fixed_symbol(entity, x: float, y: float, angle: float = 0.0, size: float = 1.0,
                      layer: str = 'STEEL_CONNECTION', tip_offset: float = 0.08):
    doc = entity.doc
    block_name = _create_fixed_symbol_block(doc, size=size, color=1, tip_offset=tip_offset)
    ux = math.cos(math.radians(angle))
    uy = math.sin(math.radians(angle))
    insert = (x - ux * tip_offset, y - uy * tip_offset)
    entity.add_blockref(block_name, insert, dxfattribs={'rotation': angle, 'layer': layer, 'color': 1})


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
                      layer: str = 'STEEL_MAIN_BEAM',
                      color: int = 3,
                      angle: float = 0.0,
                      hatch_color: int = 2,
                      ):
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

    hatch = entity.add_hatch(dxfattribs={'layer': layer, 'color': hatch_color})
    hatch.set_pattern_fill('ANSI31', color=hatch_color, angle=angle, scale=max(0.1, spacing), double=0, style=1, pattern_type=1)
    hatch.paths.add_polyline_path([p1, p2, p3, p4], is_closed=True)
