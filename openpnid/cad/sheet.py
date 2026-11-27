"""Before any rebuilding: what is in the file (`scan`), where its sheets are
(`find_sheets`), and what its legend says (`read_legend`).

Part of `cad_import`, which is where the rest of the code reads it from.
"""
from __future__ import annotations

import re
from pathlib import Path

from .base import LEGEND_CLASSES, _dist, _in_window, _read


def _code_table(words: list, name_head: str, code_head: str,
                until: float | None = None) -> dict[str, str]:
    """A legend's table of codes: a column of names beside a column of codes,
    under two headings. Rows do not line up exactly, so each code takes the
    nearest name. The same code can mean different things in different tables,
    which is why each table is read on its own."""
    code_at = next((p for p, t in words if t == code_head), None)
    name_at = next((p for p, t in words if t == name_head), None)
    if code_at is None or name_at is None:
        return {}

    def under(p, head) -> bool:
        return abs(p[0] - head[0]) <= 15 and p[1] < head[1] and (until is None or p[1] > until)

    names = [(p, "".join(t.split())) for p, t in words
             if under(p, name_at) and not t.isascii() and "(" not in t]
    out = {}
    for p, code in words:
        if under(p, code_at) and re.fullmatch(r"[A-Z]{1,4}", code) and names:
            gap, name = min(((abs(q[1] - p[1]), n) for q, n in names), key=lambda r: r[0])
            if gap <= 4:
                out[code] = name
    return out


def read_legend(doc, window) -> tuple[list[dict], dict[str, str], dict[str, str]]:
    """What a drawing set defines for itself: symbols, equipment codes, fluids.

    A symbol is a block with a caption on its left, in the same row. Its lines
    are kept relative to the insertion point, at the size it is drawn. One block
    can stand under several captions, as a base for variants: the first decides.
    """
    msp = doc.modelspace()
    words = [(e.dxf.insert, e.dxf.text.strip()) for e in msp
             if e.dxftype() == "TEXT" and _in_window(e.dxf.insert, window) and e.dxf.text.strip()]
    inserts = [e for e in msp if e.dxftype() == "INSERT" and _in_window(e.dxf.insert, window)]
    inserts.sort(key=lambda e: (e.dxf.insert[0] // 150, -e.dxf.insert[1]))
    symbols, seen = [], set()
    for e in inserts:
        at = e.dxf.insert
        beside = [(abs(p[1] - at[1]), t) for p, t in words
                  if 20 < at[0] - p[0] < 110 and abs(p[1] - at[1]) < 7 and len(t) > 1]
        if not beside or e.dxf.name in seen:
            continue
        caption = min(beside)[1].replace(" ", "")
        if caption not in LEGEND_CLASSES:
            continue
        seen.add(e.dxf.name)
        lines, rounds = [], []
        for part in e.virtual_entities():
            if part.dxftype() == "CIRCLE":
                rounds.append((part.dxf.center[0] - at[0], part.dxf.center[1] - at[1]))
            if part.dxftype() == "LINE":
                ends = [tuple(part.dxf.start)[:2], tuple(part.dxf.end)[:2]]
            elif part.dxftype() == "LWPOLYLINE":
                ends = [tuple(p[:2]) for p in part.get_points()]
            else:
                continue
            lines += [((a[0] - at[0], a[1] - at[1]), (b[0] - at[0], b[1] - at[1]))
                      for a, b in zip(ends, ends[1:]) if _dist(a, b) > 1e-6]
        if len(lines) >= 3:         # fewer than that looks like too many things
            symbols.append({"caption": caption, "cls": LEGEND_CLASSES[caption], "lines": lines,
                            "rounds": rounds})
    symbols.sort(key=lambda t: -len(t["lines"]))     # variants before their base
    fluids_start = next((p[1] for p, t in words if t == "介质代号"), None)
    return (symbols, _code_table(words, "设备名称", "设备代号", fluids_start),
            _code_table(words, "介质名称", "介质代号"))


def legend_doc(path, mapping: "Mapping", doc=None):
    """The drawing the legend is on: this one, or the file the mapping names."""
    if not mapping.legend_file:
        return doc if doc is not None else _read(path)
    return _read(Path(path).parent / mapping.legend_file)


def equipment_code(tag: str) -> str:
    """What kind of equipment a tag says it is: its leading letters.
    P-101 and P6009 are both pumps."""
    found = re.match(r"[A-Z]+", tag)
    return found[0] if found else tag


def _block_entities(doc) -> dict:
    return {b.name: b for b in doc.blocks
            if not b.name.startswith("*") and not b.is_any_layout}


def scan(path: str | Path) -> dict:
    """What is in the file, for writing a mapping. Decides nothing."""
    doc = _read(path)
    blocks: dict[str, int] = {}
    layers: dict[str, dict[str, int]] = {}
    for e in doc.modelspace():
        kinds = layers.setdefault(e.dxf.layer, {})
        kinds[e.dxftype()] = kinds.get(e.dxftype(), 0) + 1
        if e.dxftype() == "INSERT":
            blocks[e.dxf.name] = blocks.get(e.dxf.name, 0) + 1
    return {"blocks": dict(sorted(blocks.items())),
            "unused_blocks": sorted(set(_block_entities(doc)) - set(blocks)),
            "layers": dict(sorted(layers.items())),
            "linetypes": _linetypes(doc),
            "sheets": find_sheets(doc)}


def _linetypes(doc) -> dict[str, dict]:
    """Which line styles are used, and what the file says each one looks like.
    A signal line is often told from a pipe by nothing else."""
    used: dict[str, int] = {}
    for e in doc.modelspace():
        if e.dxftype() in ("LINE", "LWPOLYLINE"):
            name = e.dxf.get("linetype", "BYLAYER")
            used[name] = used.get(name, 0) + 1
    out = {}
    for name, count in sorted(used.items(), key=lambda kv: -kv[1]):
        look = doc.linetypes.get(name).dxf.description if name in doc.linetypes else ""
        out[name] = {"count": count, "look": look,
                     "plain": name.lower() in ("bylayer", "byblock", "continuous")}
    return out


def find_sheets(doc) -> list[dict]:
    """Frames drawn in the model. One file often holds a whole set side by side.

    A frame is four long lines or one long rectangle, sheet shaped. Where two
    are nested, the inner one is the frame and the outer the trim line. Each
    window sits just inside its frame, so the frame is not read as a pipe.
    """
    flat, tall = [], []
    for e in doc.modelspace():
        if e.dxftype() == "LINE":
            sides = [(e.dxf.start, e.dxf.end)]
        elif e.dxftype() == "LWPOLYLINE":
            points = [p[:2] for p in e.get_points()]
            sides = list(zip(points, points[1:] + points[:1] if e.closed else points[1:]))
        else:
            continue
        for a, b in sides:
            if abs(a[1] - b[1]) < 0.5 and abs(a[0] - b[0]) >= 200:
                flat.append((min(a[0], b[0]), max(a[0], b[0]), a[1]))
            elif abs(a[0] - b[0]) < 0.5 and abs(a[1] - b[1]) >= 150:
                tall.append((a[0], min(a[1], b[1]), max(a[1], b[1])))
    found = set()
    for x0, x1, y in flat:
        for x, y0, y1 in tall:
            if abs(x - x0) > 1 or abs(y - y0) > 1 or not 1.2 < (x1 - x0) / (y1 - y0) < 1.6:
                continue
            top = any(abs(p - x0) <= 1 and abs(q - x1) <= 1 and abs(h - y1) <= 1
                      for p, q, h in flat)
            right = any(abs(h - x1) <= 1 and abs(p - y0) <= 1 and abs(q - y1) <= 1
                        for h, p, q in tall)
            if top and right:
                found.add((round(x0), round(y0), round(x1), round(y1)))
    inner = [b for b in found if not any(
        o != b and b[0] <= o[0] and b[1] <= o[1] and o[2] <= b[2] and o[3] <= b[3]
        for o in found)]
    inner.sort(key=lambda b: (-b[1], b[0]))
    texts = [(e.dxf.insert, e.plain_text() if e.dxftype() == "MTEXT" else e.dxf.text,
              e.dxf.char_height if e.dxftype() == "MTEXT" else e.dxf.height)
             for e in doc.modelspace() if e.dxftype() in ("TEXT", "MTEXT")]
    out = []
    for x0, y0, x1, y1 in inner:
        # The sheet's name is in the title block corner, and it says what it is.
        corner = [" ".join(t.split()) for p, t, _ in texts if t.strip()
                  and x1 - (x1 - x0) * 0.3 <= p[0] <= x1
                  and y0 <= p[1] <= y0 + (y1 - y0) * 0.15]
        names = [t for t in corner if t.endswith("图") or "图例" in t]
        out.append({"window": [x0 + 1, y0 + 1, x1 - 1, y1 - 1],
                    "title": max(names, key=len)[:40] if names else f"{x0},{y0}"})
    return out
