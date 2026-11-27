"""P&ID-style SVG (ISO 10628-ish symbols, orthogonal process lines).

Coordinates: Proteus Y-up; SVG Y-down. Units are millimetres in viewBox.
"""
from __future__ import annotations

import math
from pathlib import Path

from .catalog import (is_process, nozzle_spec, role_of,
                       spec as class_spec)
from .model import Drawing, Item, Pipe
from .layout import (jump_points, label_spots, lettered_pipes, open_end_lines, pipe_marks,
                     pipe_label_text, pipe_primitives, signal_lines, bubble_number, valve_bubble_spots,
                     valve_letters, note_box, note_rows, function_box, voting_box, trip_box,
                     vote_stem)
from .shapes import drawn_as, get as get_symbol, svg_markup
from .sheet import primitives as sheet_primitives


STROKE = "#111"
PAPER = "#fbfaf6"
PROCESS = "#111"

# ISO 10628 wants symbol outlines thinner than the process lines they sit on.
# The symbol library carries its own line weights (0.25-0.4 mm); these match.
PROCESS_WIDTH = 0.5
UTILITY_WIDTH = 0.35
UTILITY = {
    "CW": "#1d4ed8",
    "N2": "#0f766e",
    "VENT": "#57534e",
    "DRN": "#78716c",
    "MeOH": PROCESS,
    "P": PROCESS,
}


def _esc(s: str) -> str:
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def _g(x: float, y: float, inner: str, rotation: float = 0.0,
       mirrored: bool = False) -> str:
    # SVG's Y runs down, so a counter-clockwise model rotation is negative
    # here. The transforms read left to right and apply right to left, so
    # `rotate(...) scale(-1,1)` mirrors first and then rotates — the order
    # shapes.place_point fixes, and the one the exporter has to match.
    spin = f" rotate({-rotation:.3f})" if rotation else ""
    spin += " scale(-1,1)" if mirrored else ""
    return f'<g transform="translate({x:.2f},{y:.2f}){spin}">{inner}</g>'


def _symbol(item: Item) -> tuple[str, bool]:
    """The symbol and whether the group still has to flip it.

    A symbol carrying a letter is swapped for its mirrored variant instead,
    so the glyph stays readable — see shapes.drawn_as.
    """
    sym, flip = drawn_as(class_spec(item.dexpi_class), item.mirrored)
    return svg_markup(sym, STROKE, PAPER), flip


def _nozzles(item: Item, h: float) -> str:
    """The nozzle mark on each equipment port, pointing out of the vessel."""
    if item.kind != "equipment":
        return ""
    out = []
    for port in item.ports:
        mark = svg_markup(get_symbol(nozzle_spec(port.nozzle_class)[2]),
                          STROKE, PAPER)
        px, py = item.xy(port)
        out.append(_g(px, h - py, mark, item.port_angle(port)))
    return "".join(out)


def _label_item(item: Item, y: float, spot=None) -> str:
    """The tag, placed by openpnid.layout so it does not sit on anything."""
    if item.dexpi_class in ("PipeTee", "BlindFlange") or spot is None:
        return ""
    sym = class_spec(item.dexpi_class)
    size = 3.4 if sym.kind == "equipment" else 2.8
    weight = "bold" if sym.kind == "equipment" else "normal"
    if sym.kind == "actuator":
        size, weight = 3.2, "normal"
    sheet_h = y + item.y          # dumps() passes y = sheet height - item.y
    return (
        f'<text x="{spot.x:.1f}" y="{sheet_h - spot.y + size / 3:.1f}" '
        f'font-size="{size}" font-family="Arial, Helvetica, sans-serif" '
        f'font-weight="{weight}" text-anchor="{spot.anchor}" '
        f'fill="#111">{_esc(item.tag or item.id)}</text>'
    )


def _polyline(pts: list[tuple[float, float]], color: str, width: float,
              css: str = "") -> str:
    d = " ".join(f"{x:.2f},{y:.2f}" for x, y in pts)
    return (
        f'<polyline class="{css}" points="{d}" fill="none" stroke="{color}" '
        f'stroke-width="{width}" stroke-linejoin="miter" '
        f'stroke-linecap="square"/>'
    )


def _run(prims: list[dict], h: float, color: str, width: float,
         css: str) -> list[str]:
    """A pipe run, jumps included. Y is flipped on the way into SVG."""
    out = []
    for prim in prims:
        if prim["type"] == "polyline":
            out.append(_polyline([(x, h - y) for x, y in prim["points"]],
                                 color, width, css))
        else:
            cx, cy, r = prim["center"][0], prim["center"][1], prim["radius"]
            a0, a1 = math.radians(prim["start"]), math.radians(prim["end"])
            x0, y0 = cx + r * math.cos(a0), cy + r * math.sin(a0)
            x1, y1 = cx + r * math.cos(a1), cy + r * math.sin(a1)
            span = (prim["end"] - prim["start"]) % 360 or 360.0
            large = 1 if span > 180 else 0
            out.append(
                f'<path class="{css}" d="M {x0:.2f},{h - y0:.2f} '
                f'A {r:.2f},{r:.2f} 0 {large} 0 {x1:.2f},{h - y1:.2f}" '
                f'fill="none" stroke="{color}" stroke-width="{width}"/>')
    return out


def _hit(item: Item) -> str:
    """Click target: the symbol's own extent, never smaller than 8 mm."""
    minx, miny, maxx, maxy = class_spec(item.dexpi_class).bbox()
    w = max(maxx - minx, 8.0)
    h = max(maxy - miny, 8.0)
    cx = (minx + maxx) / 2
    cy = (miny + maxy) / 2
    return (f'<rect class="hit" x="{cx - w / 2:.2f}" y="{-cy - h / 2:.2f}" '
            f'width="{w:.2f}" height="{h:.2f}" fill="#000" fill-opacity="0"/>')


def _isa_bubble(x: float, y: float, first: str, succ: str, tag: str,
                symbol: str = "instrumentation_bubble_shape_field") -> str:
    """The bubble from the symbol library, not a hand-drawn circle.

    All three renderers use the same shape, so the sheet, the PDF, the DXF
    block and the ShapeCatalogue entry are one symbol rather than four
    lookalikes that drift apart.

    Which shape is the instrument's own business: ISA 5.1 puts a line across
    the balloon of anything mounted in the control room, and that line is
    how a reader tells what an operator can reach from what they cannot.
    """
    mark = svg_markup(get_symbol(symbol), STROKE, PAPER)
    font = 'font-family="Arial, Helvetica, sans-serif"'
    letters = first + succ
    # Function letters above the line, loop number below it, both inside the circle.
    size = 2.8 if len(letters) <= 3 else 2.3
    return (
        f'<g transform="translate({x:.1f},{y:.1f})">{mark}'
        f'<text y="-0.8" font-size="{size}" text-anchor="middle" {font}>'
        f'{_esc(letters)}</text>'
        f'<text y="3.0" font-size="2.8" text-anchor="middle" {font}>'
        f'{_esc(bubble_number(tag))}</text></g>'
    )


def _interlock(x: float, y: float, tag: str) -> str:
    """The ISA interlock diamond, its number written in it (IS-1, I)."""
    mark = svg_markup(get_symbol("instrumentation_interlock_shape"), STROKE, PAPER)
    size = 2.8 if len(tag or "") <= 4 else 2.3
    return (f'<g transform="translate({x:.1f},{y:.1f})">{mark}'
            f'<text y="1.0" font-size="{size}" text-anchor="middle" '
            f'font-family="Arial, Helvetica, sans-serif">{_esc(tag)}</text></g>')


def _boxed(box, text: str, h: float) -> str:
    x0, y0, x1, y1 = box
    return (f'<rect x="{x0:.2f}" y="{h - y1:.2f}" width="{x1 - x0:.2f}" height="{y1 - y0:.2f}" '
            f'fill="{PAPER}" stroke="{STROKE}" stroke-width="0.25"/>'
            f'<text x="{(x0 + x1) / 2:.2f}" y="{h - (y0 + y1) / 2 + 0.9:.2f}" font-size="2.6" '
            f'text-anchor="middle" font-family="Arial, \'PingFang SC\', \'Microsoft YaHei\', sans-serif">'
            f'{_esc(text)}</text>')


def _vote(b, h: float, drawing=None) -> str:
    """The vote between its function and its inputs, and the stroke that joins them."""
    box = voting_box(b, drawing)
    if not box:
        return ""
    (ax, ay), (zx, zy) = vote_stem(b, box)
    return (f'<line x1="{ax:.2f}" y1="{h - ay:.2f}" x2="{zx:.2f}" y2="{h - zy:.2f}" '
            f'stroke="{STROKE}" stroke-width="0.25"/>' + _boxed(box, b.voting, h))


def _data_bar(item: Item, y: float) -> str:
    """A data table under the equipment, for the editor.

    Only OpenPnID's own datasheet fields go in it — the short ones it defines
    and the property card edits. An imported object's DEXPI attributes are
    data the file carries, not a block its author drew, and their names are
    forty characters long: printing them puts an unreadable table over every
    vessel on a drawing that never had one.
    """
    rows = [(k, v) for k, v in item.attrs.items()
            if k not in ("Ident",) and v and k not in item.attr_meta][:6]
    if not rows:
        return ""
    row_h, col1, col2 = 4.4, 28, 36
    w, h = col1 + col2, row_h * (len(rows) + 1)
    _, miny, _, _ = class_spec(item.dexpi_class).bbox()
    ox, oy = item.x - w / 2, y - miny + 16
    parts = [
        f'<g class="databar" transform="translate({ox:.1f},{oy:.1f})">',
        f'<rect width="{w}" height="{h}" fill="#fff" stroke="#111" stroke-width="0.35"/>',
        f'<rect width="{w}" height="{row_h}" fill="#eee" stroke="#111" stroke-width="0.35"/>',
        f'<text x="1.2" y="{row_h - 1.2}" font-size="2.7" font-weight="bold" '
        f'font-family="Arial, Helvetica, sans-serif">{_esc(item.tag or item.id)}</text>',
        f'<line x1="{col1}" y1="0" x2="{col1}" y2="{h}" stroke="#111" stroke-width="0.3"/>',
    ]
    for i, (k, v) in enumerate(rows, 1):
        yy = (i + 1) * row_h - 1.2
        parts.append(
            f'<line x1="0" y1="{i * row_h}" x2="{w}" y2="{i * row_h}" '
            f'stroke="#111" stroke-width="0.25"/>'
        )
        parts.append(
            f'<text x="1.2" y="{yy}" font-size="2.4" '
            f'font-family="Arial, Helvetica, sans-serif">{_esc(k)}</text>'
        )
        parts.append(
            f'<text x="{col1 + 1.2}" y="{yy}" font-size="2.4" '
            f'font-family="Arial, Helvetica, sans-serif">{_esc(v)}</text>'
        )
    parts.append("</g>")
    return "\n".join(parts)


def _sheet(drawing: Drawing) -> list[str]:
    """ISO 5457 frame + ISO 7200 title block, shared with the DXF and PDF."""
    h = drawing.height
    out = []
    for prim in sheet_primitives(drawing.width, h, drawing.title_block):
        if prim["type"] == "line":
            pts = " ".join(f"{x:.2f},{h - y:.2f}" for x, y in prim["points"])
            out.append(
                f'<polyline points="{pts}" fill="none" stroke="#111" '
                f'stroke-width="{prim["width"]:.2f}" stroke-linejoin="miter"/>'
            )
        else:
            x, y = prim["at"]
            anchor = {"start": "start", "middle": "middle",
                      "end": "end"}[prim["anchor"]]
            weight = ' font-weight="bold"' if prim["bold"] else ""
            out.append(
                f'<text x="{x:.2f}" y="{h - y:.2f}" font-size="{prim["size"]:.2f}" '
                f'font-family="Arial, Helvetica, sans-serif" '
                f'text-anchor="{anchor}"{weight} fill="#111">'
                f'{_esc(prim["s"])}</text>'
            )
    return out


def dumps(drawing: Drawing, editor: bool = False) -> str:
    """The sheet as SVG. The port handles and data tables are for working on
    a drawing: they are drawn with attributes rather than a stylesheet, so a
    file taken out of the editor would carry them onto paper."""
    h = drawing.height
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="100%" '
        f'viewBox="0 0 {drawing.width} {drawing.height}" '
        f'preserveAspectRatio="xMidYMid meet" data-view="all">',
        '<rect width="100%" height="100%" fill="#fbfaf6"/>',
        """<style>
          text { paint-order: stroke; stroke: #fbfaf6; stroke-width: 0.6px; stroke-linejoin: round; }
          svg[data-view="process"] .utility { opacity: 0.12; }
          svg[data-view="utility"] .process { opacity: 0.12; }
          svg[data-view="isolation"] .item:not(.role-isolatable):not(.role-energy):not(.role-control) { opacity: 0.16; }
          svg[data-view="isolation"] .pipe { opacity: 0.22; }
          svg[data-view="isolation"] .role-isolatable { filter: drop-shadow(0 0 1.2px #16a34a); }
          svg[data-view="isolation"] .role-energy { filter: drop-shadow(0 0 1.2px #dc2626); }
          svg[data-view="isolation"] .role-control { filter: drop-shadow(0 0 1.2px #ca8a04); }
          svg[data-view="instrument"] .pipe { opacity: 0.2; }
          svg[data-view="instrument"] .item:not(.role-control):not(.role-instrument) { opacity: 0.18; }
        </style>""",
    ]
    parts += _sheet(drawing)

    jumps = jump_points(drawing)
    spots = label_spots(drawing)
    lines = lettered_pipes(drawing)
    marks = pipe_marks(drawing)
    for pipe in drawing.pipes:
        route = drawing.route(pipe)
        color = UTILITY.get(pipe.fluid_code or "", PROCESS)
        width = UTILITY_WIDTH if color != PROCESS else PROCESS_WIDTH
        kind = "process" if is_process(pipe.fluid_code) else "utility"
        # The route travels with the line so the editor can work out which
        # run was grabbed without asking the server first. Model coordinates
        # (Y up), because that is what the editor posts back.
        run = " ".join(f"{x:.2f},{y:.2f}" for x, y in route)
        parts.append(f'<g class="pipeline{" manual" if pipe.route_points else ""}"'
                     f' data-pipe="{_esc(pipe.id)}" data-route="{run}">')
        # An invisible fat line under the thin one: a 0.5 mm stroke is not
        # something anyone can hit with a mouse.
        parts.append(_polyline([(x, h - y) for x, y in route], "transparent",
                               3.0, "grab"))
        parts += _run(pipe_primitives(route, jumps.get(pipe.id, [])),
                      h, color, width, f"pipe {kind}")
        for mk in marks.get(pipe.id, []):
            parts.append(_g(mk.x, h - mk.y,
                            svg_markup(get_symbol(mk.symbol), color, PAPER),
                            mk.angle))
        spot = lines.get(pipe.id)
        if spot:
            parts.append(
                f'<text x="{spot.x:.1f}" y="{h - spot.y:.1f}" font-size="2.6" '
                f'font-family="Arial, Helvetica, sans-serif" '
                f'text-anchor="{spot.anchor}" fill="#444">'
                f'{_esc(pipe_label_text(pipe))}</text>')
        parts.append("</g>")

    for end, prims, spot, text in open_end_lines(drawing):
        color = UTILITY.get(end.fluid_code or "", PROCESS)
        parts.append(f'<g class="pipeline open-end" data-open="{_esc(end.id)}">')
        parts += _run(prims, h, color, PROCESS_WIDTH, "pipe open-end")
        if text:
            parts.append(
                f'<text x="{spot[0]:.1f}" y="{h - spot[1]:.1f}" font-size="2.6" '
                f'font-family="Arial, Helvetica, sans-serif" fill="#444">{_esc(text)}</text>')
        parts.append("</g>")

    # ISA 5.1 draws these differently because they mean different things:
    # the measuring line is what is sensed, the signal line is what is driven.
    # Drawn before the symbols, so a line that starts at an orifice runs under
    # it: on top, it took the click meant for FE-6103 (pilot sheet A).
    for sig in signal_lines(drawing):
        pts = " ".join(f"{x:.1f},{h - y:.1f}" for x, y in sig.points)
        dash = "" if sig.kind == "measuring" else ' stroke-dasharray="2.5 1.5"'
        parts.append(
            f'<polyline class="signal {sig.kind}" points="{pts}" fill="none" '
            f'stroke="#111" stroke-width="0.3"{dash}/>')

    own = valve_bubble_spots(drawing)
    joined = {(p.from_item, p.from_port) for p in drawing.pipes} | {
        (p.to_item, p.to_port) for p in drawing.pipes}
    for item in drawing.items:
        sy = h - item.y
        inner, flip = _symbol(item)
        hit = _hit(item)
        role = role_of(item.dexpi_class)
        group = [f'<g class="item role-{role}" data-item="{_esc(item.id)}" '
                 f'data-role="{role}" cursor="pointer">']
        if inner:
            group.append(_g(item.x, sy, inner, item.rotation, flip))
        group.append(_nozzles(item, h))
        group.append(_g(item.x, sy, hit))
        group.append(_label_item(item, sy, spots.get(item.id)))
        if item.id in own:
            letters = valve_letters(item)
            bx, by = own[item.id]
            group.append(_isa_bubble(bx, h - by, letters[0], letters[1:], item.tag or ""))
        if editor and item.kind == "equipment" and item.attrs:
            group.append(_data_bar(item, sy))
        for port in item.ports if editor else ():
            # A valve or connector port that already has its pipe takes no
            # other; its circle would only sit over a 5 mm symbol and turn a
            # click meant to select it into the start of a new pipe (pilot sheet A
            # pilot). Free ends, and every equipment nozzle, keep theirs.
            if item.kind in ("piping_component", "off_page") and (item.id, port.name) in joined:
                continue
            px, py = item.xy(port)
            group.append(
                f'<circle class="port" data-item="{_esc(item.id)}" '
                f'data-port="{_esc(port.name)}" '
                f'cx="{px:.2f}" cy="{h-py:.2f}" r="1.6" fill="#fff" '
                f'stroke="#2563eb" stroke-width="0.45"/>'
            )
        group.append("</g>")
        parts.extend(group)

    for b in drawing.bubbles:
        sy = h - b.y
        face = (_interlock(b.x, sy, b.tag) if b.interlock else
                _isa_bubble(b.x, sy, b.first + (b.modifier or ""), b.succ, b.tag, b.symbol))
        parts.append(
            f'<g class="item role-instrument" data-item="{_esc(b.id)}" '
            f'data-role="instrument" cursor="pointer">{face}{_vote(b, h, drawing)}</g>')
    for t in drawing.trips:
        parts.append(f'<g class="item role-trip" data-item="{_esc(t.id)}" data-role="trip" '
                     f'cursor="pointer">{_boxed(trip_box(t), t.text, h)}</g>')
    parts += [_note(n, h) for n in drawing.notes]
    parts.append("</svg>")
    return "\n".join(parts)


def _note(note, h: float) -> str:
    """A note: its lines left-aligned from where it starts, and a box to pick it by."""
    x0, y0, x1, y1 = note_box(note)
    rows = "".join(
        f'<text x="{x:.2f}" y="{h - y:.2f}" font-size="{note.size:g}" '
        f'font-family="Arial, \'PingFang SC\', \'Microsoft YaHei\', sans-serif" '
        f'fill="#111">{_esc(text)}</text>' for text, x, y in note_rows(note))
    return (f'<g class="item role-note" data-item="{_esc(note.id)}" data-role="note" '
            f'cursor="pointer">{rows}<rect class="hit" x="{x0:.2f}" y="{h - y1:.2f}" '
            f'width="{x1 - x0:.2f}" height="{y1 - y0:.2f}" fill="#000" fill-opacity="0"/></g>')


def write(drawing: Drawing, path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dumps(drawing), encoding="utf-8")
    return path
