"""The two instrument bubbles, drawn as ISA 5.1 draws them and as Chinese
design institutes draw them: a plain circle, function letters in the top half
and the loop number in the bottom half. A bubble mounted in the control room
has a line across it.

They used to be DEXPI C01's long ovals with the tag written beside them. The
text is not part of the symbol — svg.py, pdf.py and dxf.py write it — so this
only draws the outline.

Safe to re-run. `extract_c01_shapes.py` skips these two keys for the same
reason: the C01 geometry must not come back.

    python tools/make_bubble_symbols.py
"""
from __future__ import annotations

import json
from pathlib import Path

SYMBOLS = Path(__file__).resolve().parent.parent / "openpnid" / "symbols"
RADIUS = 5.0
WIDTH = 0.25
SOURCE = ("OpenPnID 自绘。正圆，上半写功能字母、下半写回路号（ISA 5.1，国内设计院同此画法）；"
          "控制室安装的加一横线。DEXPI C01 的椭圆形不再使用。")

OWN = {
    "instrumentation_bubble_shape_field": False,
    "instrumentation_bubble_shape_central": True,
}


def geometry(central: bool) -> list[dict]:
    out = [{"type": "circle", "center": [0, 0], "radius": RADIUS, "width": WIDTH}]
    if central:
        out.append({"type": "polyline", "points": [[-RADIUS, 0], [RADIUS, 0]],
                    "width": WIDTH})
    return out


def main() -> int:
    for key, central in OWN.items():
        path = SYMBOLS / f"{key}.json"
        doc = json.loads(path.read_text(encoding="utf-8"))
        doc["geometry"] = geometry(central)
        doc["source"] = SOURCE
        path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")
        print(f"  {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
