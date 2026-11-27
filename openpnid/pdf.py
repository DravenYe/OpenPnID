"""Write the drawing as PDF — the issue/print copy.

Third renderer off the same geometry. The page is the sheet: an A3 drawing
comes out as a 420 x 297 mm PDF page at 1:1, so it prints to scale.

ReportLab's origin is bottom-left with Y up, which is the model's own frame,
so nothing is flipped here either — only SVG needs that.
"""
from __future__ import annotations

from pathlib import Path

from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen import canvas as rl_canvas

from .catalog import is_process, nozzle_spec, spec as class_spec
from .layout import (jump_points, label_spots, lettered_pipes, open_end_lines, pipe_marks,
                     pipe_label_text, pipe_primitives, signal_lines, bubble_number, valve_bubbles,
                     note_rows, function_box, voting_box, trip_box, vote_stem)
from .model import Drawing, Item
from .shapes import Symbol, drawn_as, get as get_symbol
from .sheet import primitives as sheet_primitives

PROCESS_WIDTH = 0.5
UTILITY_WIDTH = 0.35

UTILITY_RGB = {
    "CW": (0.11, 0.31, 0.85),
    "N2": (0.06, 0.46, 0.43),
    "VENT": (0.34, 0.33, 0.31),
    "DRN": (0.47, 0.44, 0.42),
}

_CJK = "STSong-Light"
_LATIN = "Helvetica"


def _font() -> str:
    """A CJK font for the labels; fall back to Latin if it is unavailable."""
    try:
        pdfmetrics.registerFont(UnicodeCIDFont(_CJK))
        return _CJK
    except Exception:
        return _LATIN


def _text(c, x: float, y: float, s: str, size: float, font: str,
          anchor: str = "middle") -> None:
    c.setFont(font, size)
    c.setFillColorRGB(0.07, 0.07, 0.07)
    draw = {"middle": c.drawCentredString, "start": c.drawString,
            "end": c.drawRightString}[anchor]
    draw(x * mm, y * mm, s)


def _symbol(c, sym: Symbol, x: float, y: float, rotation: float = 0.0,
            mirrored: bool = False) -> None:
    if mirrored:
        # Mirror first, then rotate: reportlab applies each call to the
        # current matrix, so translate -> rotate -> scale is exactly that.
        c.saveState()
        c.translate(x * mm, y * mm)
        c.rotate(rotation)
        c.scale(-1, 1)
        _symbol(c, sym, 0, 0)
        c.restoreState()
        return
    if rotation:
        c.saveState()
        c.translate(x * mm, y * mm)
        c.rotate(rotation)
        _symbol(c, sym, 0.0, 0.0)
        c.restoreState()
        return
    s = sym.scale
    for prim in sym.geometry:
        c.setLineWidth(prim.get("width", 0.25) * s * mm)
        c.setStrokeColorRGB(0.07, 0.07, 0.07)
        fill = prim.get("fill")
        if prim["type"] == "polyline":
            path = c.beginPath()
            pts = prim["points"]
            path.moveTo((x + pts[0][0] * s) * mm, (y + pts[0][1] * s) * mm)
            for px, py in pts[1:]:
                path.lineTo((x + px * s) * mm, (y + py * s) * mm)
            if fill == "white":
                c.setFillColorRGB(0.984, 0.980, 0.965)
            elif fill == "stroke":
                c.setFillColorRGB(0.07, 0.07, 0.07)
            c.drawPath(path, stroke=1, fill=1 if fill else 0)
        elif prim["type"] == "circle":
            cx, cy = prim["center"]
            r = prim["radius"] * s
            if fill == "white":
                c.setFillColorRGB(0.984, 0.980, 0.965)
            elif fill == "stroke":
                c.setFillColorRGB(0.07, 0.07, 0.07)
            c.circle((x + cx * s) * mm, (y + cy * s) * mm, r * mm,
                     stroke=1, fill=1 if fill else 0)
        elif prim["type"] == "text":
            tx, ty = prim["at"]
            h = prim.get("height", 3.5) * s
            c.setFillColorRGB(0.07, 0.07, 0.07)
            c.setFont(_font(), h * mm * 0.85)
            c.drawCentredString((x + tx * s) * mm,
                                (y + ty * s) * mm - h * mm * 0.3,
                                prim["text"])
        else:
            cx, cy = prim["center"]
            r = prim["radius"] * s
            path = c.beginPath()
            path.arc(((x + cx * s) - r) * mm, ((y + cy * s) - r) * mm,
                     ((x + cx * s) + r) * mm, ((y + cy * s) + r) * mm,
                     prim["start"], (prim["end"] - prim["start"]) % 360)
            c.drawPath(path, stroke=1, fill=0)


def _sheet(c, drawing: Drawing, font: str, lang: str = "zh") -> None:
    """ISO 5457 frame + ISO 7200 title block, shared with the SVG and DXF."""
    c.setStrokeColorRGB(0.07, 0.07, 0.07)
    for prim in sheet_primitives(drawing.width, drawing.height,
                                 drawing.title_block, lang):
        if prim["type"] == "line":
            c.setLineWidth(prim["width"] * mm)
            path = c.beginPath()
            pts = prim["points"]
            path.moveTo(pts[0][0] * mm, pts[0][1] * mm)
            for px, py in pts[1:]:
                path.lineTo(px * mm, py * mm)
            c.drawPath(path, stroke=1, fill=0)
        else:
            x, y = prim["at"]
            _text(c, x, y, prim["s"], prim["size"] * 72 / 25.4, font,
                  prim["anchor"])


def _item(c, item: Item, font: str, spot=None) -> None:
    sym = class_spec(item.dexpi_class)
    sym, flip = drawn_as(sym, item.mirrored)
    _symbol(c, sym, item.x, item.y, item.rotation, flip)
    if sym.kind == "equipment":
        for port in item.ports:
            px, py = item.xy(port)
            _symbol(c, get_symbol(nozzle_spec(port.nozzle_class)[2]),
                    px, py, item.port_angle(port))
    if not item.tag or sym.kind == "annotation" or spot is None:
        return
    size = 3.4 if sym.kind == "equipment" else 2.8
    _text(c, spot.x, spot.y - size / 3, item.tag, size * 72 / 25.4, font,
          spot.anchor)


def _pipes(c, drawing: Drawing, font: str) -> None:
    jumps = jump_points(drawing)
    lines = lettered_pipes(drawing)
    marks = pipe_marks(drawing)
    for end, prims, spot, text in open_end_lines(drawing):
        c.setStrokeColorRGB(*UTILITY_RGB.get(end.fluid_code or "", (0.07, 0.07, 0.07)))
        c.setLineWidth(PROCESS_WIDTH * mm)
        for prim in prims:
            path = c.beginPath()
            q = prim["points"]
            path.moveTo(q[0][0] * mm, q[0][1] * mm)
            for px, py in q[1:]:
                path.lineTo(px * mm, py * mm)
            c.drawPath(path, stroke=1, fill=0)
        if text:
            _text(c, spot[0], spot[1], text, 2.6 * 72 / 25.4, font, "start")
    for pipe in drawing.pipes:
        pts = drawing.route(pipe)
        utility = not is_process(pipe.fluid_code)
        rgb = UTILITY_RGB.get(pipe.fluid_code or "", (0.07, 0.07, 0.07))
        c.setStrokeColorRGB(*rgb)
        c.setLineWidth((UTILITY_WIDTH if utility else PROCESS_WIDTH) * mm)
        for prim in pipe_primitives(pts, jumps.get(pipe.id, [])):
            path = c.beginPath()
            if prim["type"] == "polyline":
                q = prim["points"]
                path.moveTo(q[0][0] * mm, q[0][1] * mm)
                for px, py in q[1:]:
                    path.lineTo(px * mm, py * mm)
            else:
                cx, cy = prim["center"]
                r = prim["radius"]
                path.arc((cx - r) * mm, (cy - r) * mm, (cx + r) * mm,
                         (cy + r) * mm, prim["start"],
                         (prim["end"] - prim["start"]) % 360)
            c.drawPath(path, stroke=1, fill=0)

        for mk in marks.get(pipe.id, []):
            _symbol(c, get_symbol(mk.symbol), mk.x, mk.y, mk.angle)
        spot = lines.get(pipe.id)
        if spot:
            _text(c, spot.x, spot.y, pipe_label_text(pipe),
                  2.6 * 72 / 25.4, font, spot.anchor)


def _bubbles(c, drawing: Drawing, font: str, lang: str = "zh") -> None:
    c.setStrokeColorRGB(0.07, 0.07, 0.07)
    c.setLineWidth(0.3 * mm)
    for sig in signal_lines(drawing):
        c.setDash([] if sig.kind == "measuring" else [2.5 * mm, 1.5 * mm])
        path = c.beginPath()
        path.moveTo(sig.points[0][0] * mm, sig.points[0][1] * mm)
        for x, y in sig.points[1:]:
            path.lineTo(x * mm, y * mm)
        c.drawPath(path, stroke=1, fill=0)
    c.setDash([])

    field = get_symbol("instrumentation_bubble_shape_field")
    for x, y, letters, number, _ in valve_bubbles(drawing):
        _symbol(c, field, x, y)
        _text(c, x, y + 0.8, letters, 2.3 * 72 / 25.4, font)
        _text(c, x, y - 3.0, number, 2.8 * 72 / 25.4, font)

    for b in drawing.bubbles:
        _symbol(c, get_symbol(b.symbol), b.x, b.y)
        if b.interlock:                      # the diamond carries its number only
            _text(c, b.x, b.y - 1.0, b.tag, (2.8 if len(b.tag) <= 4 else 2.3) * 72 / 25.4, font)
        else:
            letters = b.letters
            _text(c, b.x, b.y + 0.8, letters, (2.8 if len(letters) <= 3 else 2.3) * 72 / 25.4, font)
            _text(c, b.x, b.y - 3.0, bubble_number(b.tag), 2.8 * 72 / 25.4, font)
        box = voting_box(b, drawing)
        if box:
            (ax, ay), (zx, zy) = vote_stem(b, box)
            c.line(ax * mm, ay * mm, zx * mm, zy * mm)
            _boxed(c, box, b.voting, font)
    for t in drawing.trips:
        _boxed(c, trip_box(t), t.text, font)

    for note in drawing.notes:
        for text, x, y in note_rows(note, lang):
            _text(c, x, y, text, note.size * 72 / 25.4, font, anchor="start")


def _boxed(c, box, text: str, font: str) -> None:
    x0, y0, x1, y1 = box
    c.setLineWidth(0.25 * mm)
    c.rect(x0 * mm, y0 * mm, (x1 - x0) * mm, (y1 - y0) * mm, stroke=1, fill=0)
    _text(c, (x0 + x1) / 2, (y0 + y1) / 2 - 0.9, text, 2.6 * 72 / 25.4, font)


def write(drawing: Drawing, path: str | Path, lang: str = "zh") -> Path:
    """One page, sized to the sheet, drawn 1:1 in millimetres. `lang` is the
    language of the tool's own words on it; what was typed stays as typed."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    font = _font()
    c = rl_canvas.Canvas(str(path),
                         pagesize=(drawing.width * mm, drawing.height * mm))
    c.setTitle(f"OpenPnID {drawing.drawing_no}")
    c.setSubject("Piping & Instrumentation Diagram (DEXPI)")
    c.setCreator("OpenPnID")

    draw_sheet(c, drawing, font, lang)
    c.showPage()
    c.save()
    return path


def draw_sheet(c, drawing: Drawing, font: str | None = None, lang: str = "zh") -> None:
    """Everything on one sheet, onto the current page. Shared with packages."""
    font = font or _font()
    c.setFillColorRGB(0.984, 0.980, 0.965)
    c.rect(0, 0, drawing.width * mm, drawing.height * mm, stroke=0, fill=1)
    _sheet(c, drawing, font, lang)
    _pipes(c, drawing, font)
    spots = label_spots(drawing)
    for item in drawing.items:
        _item(c, item, font, spots.get(item.id))
    _bubbles(c, drawing, font, lang)
