"""题图上的文字框：把这一题的条件写在图上。

页面每个单元只有一条题干（`unit.question`），有的题要给额外条件（比如介质类别、压力），
就写在图的左上角。文字框不受 `text=False` 隐藏：它是题目，不是图上的位号。
"""
from __future__ import annotations

import re
from html import escape


def note(svg: str, lines: list[str], width_chars: int = 26) -> str:
    """A white box with the given lines in the top-left corner of the picture's window."""
    m = re.search(r'viewBox="([\d.\-]+) ([\d.\-]+) ([\d.\-]+) ([\d.\-]+)"', svg)
    x, y, w, h = (float(v) for v in m.groups())
    size = w / (width_chars + 2)
    rows: list[str] = []
    for line in lines:                         # 汉字算一格，字母数字算半格；只在顿号、逗号、空格后断行
        row, used = "", 0.0
        for piece in re.findall(r"[^、，。 ]+[、，。 ]?|[、，。 ]", line):
            wide = sum(1.0 if ord(c) > 0x2E80 else 0.55 for c in piece)
            if row and used + wide > width_chars:
                rows.append(row)
                row, used = "", 0.0
            row, used = row + piece, used + wide
        rows.append(row)
    pad = size * 0.5
    box_h = pad * 2 + size * 1.3 * len(rows)
    out = [f'<g class="note"><rect x="{x + pad:.2f}" y="{y + pad:.2f}" width="{w - 2 * pad:.2f}" '
           f'height="{box_h:.2f}" fill="#fffbe6" fill-opacity="0.95" stroke="#8a6d00" stroke-width="{size / 12:.2f}"/>']
    for i, row in enumerate(rows):
        out.append(f'<text x="{x + pad * 2:.2f}" y="{y + pad * 1.6 + size * (1.3 * i + 0.9):.2f}" '
                   f'font-size="{size:.2f}" fill="#222" style="display:inline">{escape(row)}</text>')
    out.append("</g>")
    return svg.replace("</svg>", "".join(out) + "</svg>")


def crop_at(svg: str, full: tuple[float, float], centre: tuple[float, float], spot: tuple[float, float],
            window: tuple[float, float], ring, text: bool = True) -> str:
    """Like `common._crop`, but the window and the ring need not share a centre:
    for a question whose answer sits beside the spot (a label further up the line).
    `ring` may be a pair (rx, ry): an ellipse, for a long line of text."""
    width, height = full
    cx, cy = centre[0], height - centre[1]
    sx, sy = spot[0], height - spot[1]
    w, h = window
    box = f"{max(0, cx - w / 2):.1f} {max(0, cy - h / 2):.1f} {w:.1f} {h:.1f}"
    rx, ry = ring if isinstance(ring, tuple) else (ring, ring)
    mark = (f'<ellipse cx="{sx:.1f}" cy="{sy:.1f}" rx="{rx:.1f}" ry="{ry:.1f}" fill="none" stroke="#d81e2c" '
            f'stroke-width="0.7"/>')
    out = re.sub(r'viewBox="[^"]*"', f'viewBox="{box}"', svg, count=1)
    out = out.replace('width="100%"', 'width="100%" height="100%"', 1)
    hide = "" if text else "<style>text{display:none}</style>"
    return out.replace("</svg>", hide + mark + "</svg>")
