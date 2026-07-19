#!/usr/bin/env python3
import math
import sys
from pathlib import Path

# ensure package import works when running from repo root
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from etabs_api.etabs_api_export.dxf_helpers import (
    create_drawing,
    create_layers,
    draw_hatched_beam,
    draw_text,
    draw_pin_symbol,
    draw_fixed_symbol,
)

def main():
    doc = create_drawing('R2010')
    create_layers(doc, {
        'STEEL_MAIN_BEAM': 8,
        'STEEL_SECONDARY_BEAM': 7,
        'STEEL_COLUMN': 3,
        'STEEL_CONNECTION': 1,
        'STEEL_LABEL': 3,
    })
    msp = doc.modelspace()

    # Sample beam
    x1, y1 = 0.0, 0.0
    x2, y2 = 4.0, 0.0
    width = 0.2
    # Draw a hatched main beam
    draw_hatched_beam(msp, x1, y1, x2, y2, width=width, spacing=0.1, layer='STEEL_MAIN_BEAM')

    # Label (small height)
    mx = (x1 + x2) / 2.0
    my = 0.0 + width / 2.0 + 0.05
    draw_text(msp, "W300x40", (mx, my), rotation=0.0, height=0.06, layer='STEEL_LABEL')

    # Connection symbols (smaller)
    start_x, start_y = x1 - 0.15, y1
    end_x, end_y = x2 + 0.15, y2
    draw_pin_symbol(msp, start_x, start_y, size=0.03, layer='STEEL_CONNECTION')
    draw_fixed_symbol(msp, end_x, end_y, angle=0.0, size=0.04, layer='STEEL_CONNECTION')

    out = Path('sample_scaled_plan.dxf')
    doc.saveas(str(out))
    print(f"Saved sample DXF to: {out}")

if __name__ == '__main__':
    main()