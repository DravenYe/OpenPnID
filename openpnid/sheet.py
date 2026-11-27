"""The sheet itself: ISO 5457 frame and ISO 7200 title block.

What separates a diagram from a drawing is the sheet — trimmed size, filing
margin, zone grid, title block, revision table. Professional P&ID packages all
produce this; a bare rectangle around the graphics does not read as a drawing.

Built the same way as the symbols: one description, drawn by every renderer.
`primitives()` returns plain dicts in model coordinates (millimetres, Y up),
and `svg.py`, `dxf.py` and `pdf.py` each know how to draw those three shapes.

    {"type": "line", "points": [[x, y], ...], "width": 0.5}
    {"type": "text", "at": [x, y], "s": "...", "size": 3.5,
     "anchor": "start|middle|end", "bold": False}

References: ISO 5457 (sizes and layout of drawing sheets), ISO 7200 (title
block data fields), HG/T 20519 (化工工艺施工图) for the Chinese field names.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import date

# Trimmed sheet sizes, landscape, in millimetres.
SIZES = {
    "A0": (1189.0, 841.0),
    "A1": (841.0, 594.0),
    "A2": (594.0, 420.0),
    "A3": (420.0, 297.0),
    "A4": (297.0, 210.0),
}

FILING_MARGIN = 20.0   # left edge, for binding (ISO 5457)
EDGE_MARGIN = 10.0     # the other three edges
ZONE_BAND = 5.0        # width of the zone-label band inside the frame
ZONE_TARGET = 50.0     # nominal zone pitch

TB_W, TB_H = 180.0, 56.0   # title block


def size_of(width: float, height: float) -> str:
    """The ISO name of this sheet, or '' for a non-standard size."""
    for name, (w, h) in SIZES.items():
        if abs(w - width) < 1 and abs(h - height) < 1:
            return name
    return ""


@dataclass
class TitleBlock:
    """ISO 7200 data fields, named the way a Chinese P&ID package labels them."""
    owner: str = ""
    project: str = ""
    project_no: str = ""
    plant: str = ""
    title: str = "管道及仪表流程图"
    drawing_no: str = ""
    revision: str = "0"
    scale: str = "NTS"
    date: str = ""
    sheet: str = "1/1"
    designer: str = ""
    checker: str = ""
    reviewer: str = ""
    approver: str = ""
    revisions: list[dict] = field(default_factory=list)  # {rev, date, note, by}

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict | None) -> "TitleBlock":
        raw = dict(raw or {})
        known = {k: raw[k] for k in cls.__dataclass_fields__ if k in raw}
        # Until 2026-11-27 the owner could not be filled in and every sheet
        # carried the tool's name there; that is not anybody's plant.
        if known.get("owner") == "OpenPnID":
            known["owner"] = ""
        known["revisions"] = list(known.get("revisions") or [])
        return cls(**known)


def _line(points, width=0.25):
    return {"type": "line", "points": [list(p) for p in points], "width": width}


def _rect(x, y, w, h, width=0.25):
    return _line([(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)],
                 width)


def _text(x, y, s, size=2.5, anchor="start", bold=False):
    return {"type": "text", "at": [x, y], "s": str(s), "size": size,
            "anchor": anchor, "bold": bold}


def inner_frame(width: float, height: float) -> tuple[float, float, float, float]:
    """x, y, w, h of the drawing frame — the area the P&ID may occupy."""
    x = FILING_MARGIN
    y = EDGE_MARGIN
    return x, y, width - FILING_MARGIN - EDGE_MARGIN, height - 2 * EDGE_MARGIN


def title_block_box(width: float, height: float,
                    tb: TitleBlock | None = None) -> tuple[float, float, float, float]:
    """x, y, w, h of the title block with its revision table on top."""
    x, y, w, _ = inner_frame(width, height)
    revisions = len((tb.revisions if tb else [])[-5:])
    return (x + w - ZONE_BAND - TB_W, y + ZONE_BAND, TB_W,
            TB_H + (6.0 * (revisions + 1) if revisions else 0.0))


def _zones(x, y, w, h) -> list[dict]:
    """ISO 5457 zone grid: numbers left to right, letters top to bottom."""
    cols = max(2, round(w / ZONE_TARGET))
    rows = max(2, round(h / ZONE_TARGET))
    cw, ch = w / cols, h / rows
    out: list[dict] = []
    for i in range(cols):
        cx = x + (i + 0.5) * cw
        for edge_y, ty in ((y, y + ZONE_BAND / 2), (y + h, y + h - ZONE_BAND / 2)):
            out.append(_text(cx, ty - 0.9, str(i + 1), 2.5, "middle"))
        if i:
            out.append(_line([(x + i * cw, y), (x + i * cw, y + ZONE_BAND)], 0.25))
            out.append(_line([(x + i * cw, y + h - ZONE_BAND),
                              (x + i * cw, y + h)], 0.25))
    for j in range(rows):
        cy = y + h - (j + 0.5) * ch
        letter = chr(ord("A") + j)
        out.append(_text(x + ZONE_BAND / 2, cy - 0.9, letter, 2.5, "middle"))
        out.append(_text(x + w - ZONE_BAND / 2, cy - 0.9, letter, 2.5, "middle"))
        if j:
            yy = y + h - j * ch
            out.append(_line([(x, yy), (x + ZONE_BAND, yy)], 0.25))
            out.append(_line([(x + w - ZONE_BAND, yy), (x + w, yy)], 0.25))
    # the bands themselves
    out.append(_line([(x + ZONE_BAND, y + ZONE_BAND),
                      (x + w - ZONE_BAND, y + ZONE_BAND),
                      (x + w - ZONE_BAND, y + h - ZONE_BAND),
                      (x + ZONE_BAND, y + h - ZONE_BAND),
                      (x + ZONE_BAND, y + ZONE_BAND)], 0.25))
    return out


def _centring_marks(width: float, height: float) -> list[dict]:
    out = []
    for x, y0, y1 in ((width / 2, 0, EDGE_MARGIN),
                      (width / 2, height, height - EDGE_MARGIN)):
        out.append(_line([(x, y0), (x, y1)], 0.5))
    for y, x0, x1 in ((height / 2, 0, FILING_MARGIN),
                      (height / 2, width, width - EDGE_MARGIN)):
        out.append(_line([(x0, y), (x1, y)], 0.5))
    return out


def _title_block(x: float, y: float, tb: TitleBlock, size_name: str,
                 lang: str = "zh") -> list[dict]:
    """180 x 56 mm, bottom-right of the drawing frame. The captions are
    Chinese and English together, or English alone for an English sheet."""
    from .wording import caption, say
    out = [_rect(x, y, TB_W, TB_H, 0.5)]
    col = TB_W / 4

    def cell(cx, cy, cw, ch, label, value, vsize=3.0, vbold=False):
        out.append(_rect(cx, cy, cw, ch, 0.25))
        out.append(_text(cx + 1.5, cy + ch - 3.4, label, 2.1))
        out.append(_text(cx + 1.5, cy + 1.6, value or "—", vsize, bold=vbold))

    # row 1 (bottom): who signed it
    for i, (label, value) in enumerate((
            ("设计", tb.designer), ("校核", tb.checker),
            ("审核", tb.reviewer), ("批准", tb.approver))):
        cell(x + i * col, y, col, 9, caption(label, lang), value, 2.6)

    # row 2: revision / date / scale / sheet
    for i, (label, value) in enumerate((
            ("版次", tb.revision), ("日期", tb.date),
            ("比例", tb.scale), ("张次", tb.sheet))):
        cell(x + i * col, y + 9, col, 9, caption(label, lang), value, 2.6)

    # row 3: plant on the left, drawing number on the right
    cell(x, y + 18, TB_W - 80, 11, caption("装置/单元", lang), tb.plant, 2.8)
    cell(x + TB_W - 80, y + 18, 80, 11, caption("图号", lang),
         tb.drawing_no, 3.6, True)

    # row 4: the drawing's own name
    # The default title is the tool's words, so it is translated; one somebody
    # typed is theirs and is not.
    title = say(tb.title, lang) if tb.title == default_title_block("").title else tb.title
    cell(x, y + 29, TB_W, 11, caption("图名", lang), title, 3.4, True)

    # row 5 (top): project and its number, and whose plant it is. A real
    # package carries all three (业主 / 项目 / 项目号); this block used to
    # print the tool's name where the owner goes.
    cell(x, y + 40, TB_W - 100, 16, caption("项目", lang), tb.project, 3.0)
    cell(x + TB_W - 100, y + 40, 40, 16, caption("项目号", lang), tb.project_no, 3.0)
    cell(x + TB_W - 60, y + 40, 60, 16, caption("业主", lang), tb.owner, 3.4, True)
    label = f"DEXPI native{('   ' + size_name) if size_name else ''}"
    out.append(_text(x + TB_W - 1.5, y + 41.6, label, 1.8, "end"))
    return out


def _revision_table(x: float, y: float, tb: TitleBlock, lang: str = "zh") -> list[dict]:
    """Stacked on top of the title block, newest at the bottom (ISO 7200)."""
    if not tb.revisions:
        return []
    rows = tb.revisions[-5:]
    rh = 6.0
    widths = (18.0, 28.0, 104.0, 30.0)
    out = [_rect(x, y, TB_W, rh * (len(rows) + 1), 0.35)]
    from .wording import say
    header = tuple(say(w, lang) for w in ("版次", "日期", "说明", "签字"))
    for r, values in enumerate([header] + list(
            (rv.get("rev", ""), rv.get("date", ""), rv.get("note", ""),
             rv.get("by", "")) for rv in reversed(rows))):
        ry = y + rh * (len(rows) - r)
        cx = x
        for wdt, value in zip(widths, values):
            out.append(_rect(cx, ry, wdt, rh, 0.25))
            out.append(_text(cx + 1.5, ry + 1.8, value or "", 2.3,
                             bold=(r == 0)))
            cx += wdt
    return out


def primitives(width: float, height: float, tb: TitleBlock, lang: str = "zh") -> list[dict]:
    """The whole sheet, in model coordinates (mm, Y up)."""
    size_name = size_of(width, height)
    x, y, w, h = inner_frame(width, height)
    out: list[dict] = []
    out.append(_rect(0.5, 0.5, width - 1, height - 1, 0.25))   # trimmed edge
    out += _centring_marks(width, height)
    out.append(_rect(x, y, w, h, 0.7))                          # drawing frame
    out += _zones(x, y, w, h)

    tbx = x + w - ZONE_BAND - TB_W
    tby = y + ZONE_BAND
    out += _title_block(tbx, tby, tb, size_name, lang)
    out += _revision_table(tbx, tby + TB_H, tb, lang)
    return out


def zone_of(x: float, y: float, width: float, height: float) -> str:
    """Which grid zone a point falls in, e.g. "F5".

    A report that says "F5 区那台蝶阀" can be acted on; one that says
    "x=231.0 y=143.0" cannot.
    """
    fx, fy, fw, fh = inner_frame(width, height)
    cols = max(2, round(fw / ZONE_TARGET))
    rows = max(2, round(fh / ZONE_TARGET))
    col = int((x - fx) / (fw / cols)) + 1
    row = int((fy + fh - y) / (fh / rows))
    col = min(max(col, 1), cols)
    row = min(max(row, 0), rows - 1)
    return f"{chr(ord('A') + row)}{col}"


def default_title_block(drawing_no: str) -> TitleBlock:
    return TitleBlock(drawing_no=drawing_no, date=date.today().isoformat())
