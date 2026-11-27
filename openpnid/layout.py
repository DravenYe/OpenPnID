"""Two things that separate a diagram from a drawing: jumps and label spacing.

Crossing pipes and colliding tags are what make an otherwise correct P&ID look
amateur, and a tag hidden under a symbol is not just ugly — it cannot be read
onto a permit.

Both are rendering concerns, so they are computed once here in sheet
coordinates (millimetres, Y up) and drawn by SVG, PDF and DXF alike. The
output vocabulary is the same three primitives the symbol library uses, so
every renderer already knows how to draw it.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .catalog import is_process, nozzle_spec, spec as class_spec
from .shapes import get as get_symbol, place_point, rotate_point
from .model import Drawing, Item

JUMP_RADIUS = 1.6        # mm; ISO 10628 leaves the size open, this reads well
JUMP_CLEAR = 3.0         # keep a jump this far from a bend or an end
LABEL_GAP = 1.5          # mm of air a label wants around it

Point = tuple[float, float]


# --------------------------------------------------------------------------
# jumps
# --------------------------------------------------------------------------

def _intersect(a1: Point, a2: Point, b1: Point, b2: Point) -> Point | None:
    (x1, y1), (x2, y2) = a1, a2
    (x3, y3), (x4, y4) = b1, b2
    den = (x2 - x1) * (y4 - y3) - (y2 - y1) * (x4 - x3)
    if abs(den) < 1e-9:
        return None
    t = ((x3 - x1) * (y4 - y3) - (y3 - y1) * (x4 - x3)) / den
    u = ((x3 - x1) * (y2 - y1) - (y3 - y1) * (x2 - x1)) / den
    if not (0 < t < 1 and 0 < u < 1):
        return None
    return x1 + t * (x2 - x1), y1 + t * (y2 - y1)


def _horizontal(a: Point, b: Point) -> bool:
    return abs(a[1] - b[1]) < abs(a[0] - b[0])


def _far_enough(p: Point, a: Point, b: Point) -> bool:
    """Don't put a jump on top of a bend — it reads as a mistake."""
    return (math.dist(p, a) > JUMP_CLEAR + JUMP_RADIUS
            and math.dist(p, b) > JUMP_CLEAR + JUMP_RADIUS)


def _crossings(drawing: Drawing):
    """Every place two pipes cross, and which of them hops: (a, b, point, jumper).

    The horizontal line jumps the vertical one. That is the common P&ID
    convention and, more usefully, it is *a* convention — applied the same way
    everywhere, a reader stops having to think about it. Where the horizontal
    line has a bend right there, the vertical one hops instead: a bridge on a
    bend reads as a mistake, but no bridge at all reads as a junction, which
    is worse (FINDINGS-DEXPI D-16). `jumper` is None where neither can.
    """
    runs = {p.id: drawing.route(p) for p in drawing.pipes}
    ids = list(runs)
    for i, pa in enumerate(ids):
        for pb in ids[i + 1:]:
            for a1, a2 in zip(runs[pa], runs[pa][1:]):
                for b1, b2 in zip(runs[pb], runs[pb][1:]):
                    hit = _intersect(a1, a2, b1, b2)
                    if hit is None:
                        continue
                    a_h, b_h = _horizontal(a1, a2), _horizontal(b1, b2)
                    jumper = None
                    if a_h != b_h:        # same way (two diagonals): no clean arc
                        first, second = ((pa, (a1, a2)), (pb, (b1, b2))) if a_h \
                            else ((pb, (b1, b2)), (pa, (a1, a2)))
                        for pid, seg in (first, second):
                            if _far_enough(hit, *seg):
                                jumper = pid
                                break
                    yield pa, pb, hit, jumper


def jump_points(drawing: Drawing) -> dict[str, list[Point]]:
    """Where each pipe hops over another, keyed by pipe id."""
    out: dict[str, list[Point]] = {p.id: [] for p in drawing.pipes}
    for _, _, hit, jumper in _crossings(drawing):
        if jumper:
            out[jumper].append(hit)
    return out


def unbridged_crossings(drawing: Drawing) -> list[tuple[str, str, Point]]:
    """Crossings drawn as a plain cross because neither line can hop there.

    On paper a plain cross is a junction. The health check lists these so the
    drawer moves one of the lines, rather than a reader taking them as joined.
    """
    return [(a, b, hit) for a, b, hit, jumper in _crossings(drawing)
            if jumper is None]


def pipe_primitives(points: list[Point],
                    jumps: list[Point]) -> list[dict]:
    """The run as polylines and arcs, with a half-circle at every jump."""
    if not jumps:
        return [{"type": "polyline", "points": [list(p) for p in points]}]

    out: list[dict] = []
    for a, b in zip(points, points[1:]):
        horizontal = _horizontal(a, b)
        on_seg = sorted(
            (j for j in jumps if _on_segment(j, a, b)),
            key=lambda j: math.dist(a, j))
        cursor = a
        for j in on_seg:
            sign = 1 if (b[0] - a[0] if horizontal else b[1] - a[1]) > 0 else -1
            # The bridge always arches the same way — up for a horizontal run,
            # right for a vertical one — whichever way the flow goes. A jump
            # that flips with the flow direction reads as two different marks.
            if horizontal:
                start = (j[0] - sign * JUMP_RADIUS, j[1])
                end = (j[0] + sign * JUMP_RADIUS, j[1])
                a0, a1 = 0.0, 180.0
            else:
                start = (j[0], j[1] - sign * JUMP_RADIUS)
                end = (j[0], j[1] + sign * JUMP_RADIUS)
                a0, a1 = 270.0, 90.0
            out.append({"type": "polyline",
                        "points": [list(cursor), list(start)]})
            out.append({"type": "arc", "center": [j[0], j[1]],
                        "radius": JUMP_RADIUS, "start": a0, "end": a1})
            cursor = end
        out.append({"type": "polyline", "points": [list(cursor), list(b)]})
    return [p for p in out
            if p["type"] == "arc" or math.dist(*p["points"]) > 1e-6]


def _on_segment(p: Point, a: Point, b: Point, tol: float = 0.05) -> bool:
    d = math.dist(a, p) + math.dist(p, b) - math.dist(a, b)
    return abs(d) < tol


# --------------------------------------------------------------------------
# labels
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class LabelSpot:
    x: float
    y: float                 # sheet coordinates, Y up; the text baseline row
    anchor: str = "middle"   # start | middle | end


def _box(x, y, w, h):
    return (x - w / 2, y - h / 2, x + w / 2, y + h / 2)


def _overlap(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def text_width(text: str, size: float) -> float:
    """About how wide a line prints: a CJK character is square, Latin about 0.6 of its height."""
    return sum(size if ord(ch) >= 0x2E80 else size * 0.6 for ch in text)


def note_rows(note, lang: str = "zh") -> list[tuple[str, float, float]]:
    """A note's lines as (text, x, baseline y), sheet millimetres, Y up.
    Every output draws it from this, so screen, PDF and DXF agree."""
    step = note.size * note.LINE_SPACING
    return [(row, note.x, note.y - k * step) for k, row in enumerate(note.lines(lang))]


def note_box(note) -> tuple[float, float, float, float]:
    """What a note covers: from above its first line to below its last."""
    rows = note_rows(note)
    width = max((text_width(t, note.size) for t, _, _ in rows), default=0.0)
    return (note.x, rows[-1][2] - note.size * 0.3, note.x + width, note.y + note.size)


def turned_bbox(sym, it) -> tuple[float, float, float, float]:
    """A symbol's box as placed: turned and mirrored with it. A connector
    turned to point left sits on the other side of its point; the box it
    had at 0 degrees put its tag on top of its own arrow."""
    x0, y0, x1, y1 = sym.bbox()
    corners = [place_point(x, y, it.rotation, it.mirrored) for x in (x0, x1) for y in (y0, y1)]
    return (min(c[0] for c in corners), min(c[1] for c in corners),
            max(c[0] for c in corners), max(c[1] for c in corners))


def _nozzle_boxes(drawing: Drawing) -> list[tuple]:
    """The nozzle marks, which stick out past the symbol's own outline.

    A tag sits just clear of the bounding box, and the mark on the top
    nozzle reaches right into that gap — nine tags in the two demos had a
    nozzle stub through them while every bounding box was clear.
    """
    out = []
    for it in drawing.items:
        if it.kind != "equipment":
            continue
        for port in it.ports:
            try:
                sym = get_symbol(nozzle_spec(port.nozzle_class)[2])
            except KeyError:
                continue
            mnx, mny, mxx, mxy = sym.bbox()
            px, py = it.xy(port)
            angle = it.port_angle(port)
            # The mark is a short stroke, not a blob: taking a square big
            # enough to hold it in any orientation blocks positions it never
            # reaches, and a tag with nowhere left to go stays where it is.
            xs, ys = [], []
            for cx, cy in ((mnx, mny), (mxx, mny), (mxx, mxy), (mnx, mxy)):
                rx, ry = rotate_point(cx, cy, angle)
                xs.append(px + rx)
                ys.append(py + ry)
            out.append((min(xs), min(ys), max(xs), max(ys)))
    return out


def label_spots(drawing: Drawing, size_of=None) -> dict[str, LabelSpot]:
    """Where each item's tag goes, nudged off whatever it would cover.

    Deterministic: items are considered in drawing order and each placed label
    becomes an obstacle for the next, so two renders of the same drawing agree.

    Pipes count too, and that is not a nicety: a tag sits directly under its
    symbol, so the line leaving the bottom nozzle runs straight down through
    it. Twenty-two of the two demos' tags were crossed that way. Crossing a
    pipe scores far below covering a symbol or another tag, though — a tag
    with a line through it is hard to read, one on top of a vessel is worse.
    """
    size_of = size_of or (lambda it, sym: 3.4 if sym.kind == "equipment" else 2.8)

    obstacles: list[tuple] = []
    specs: dict[str, object] = {}
    for it in drawing.items:
        try:
            sym = class_spec(it.dexpi_class)
        except KeyError:
            continue
        specs[it.id] = sym
        if it.dexpi_class == "PipeTee":
            # A tee draws nothing: it is where lines meet. Its 16 mm box kept
            # every tag of a control valve station off the valves either side.
            obstacles.append((it.x - 1.0, it.y - 1.0, it.x + 1.0, it.y + 1.0))
            continue
        mnx, mny, mxx, mxy = turned_bbox(sym, it)
        obstacles.append((it.x + mnx, it.y + mny, it.x + mxx, it.y + mxy))
    symbols = list(obstacles)                               # what a tag must not hide behind
    obstacles += _nozzle_boxes(drawing)
    obstacles += [note_box(n) for n in drawing.notes]      # a tag does not go on a note

    pipes = [(a, b) for pipe in drawing.pipes
             for a, b in zip(drawing.route(pipe), drawing.route(pipe)[1:])]
    # Instrument lines are lines too, and a bubble with its tag is a symbol.
    pipes += [seg for sig in signal_lines(drawing)
              for seg in zip(sig.points, sig.points[1:])]
    for b in drawing.bubbles:
        obstacles.append((b.x - BUBBLE_R, b.y - BUBBLE_R, b.x + BUBBLE_R, b.y + BUBBLE_R))
    obstacles += [box for _, box in _own_bubble_boxes(drawing)]

    # An actuator on a control valve gets no tag of its own on the sheet: the
    # valve's bubble already says which loop it is, and a third label for the
    # same valve (FV-6103, FCV 6103, FV-6103-YC) is what crowded the pilot's
    # control valve station. It keeps its tag in the data and every export.
    marked = {it.id for it in _control_valves(drawing)}
    silent = {act for act, valve in drawing.actuations if valve in marked}
    spots: dict[str, LabelSpot] = {}
    for it in drawing.items:
        sym = specs.get(it.id)
        if sym is None or not it.tag or sym.kind == "annotation" or it.id in silent:
            continue
        size = size_of(it, sym)
        # Chinese characters are square: a connector called 泵本身联锁信号来
        # is twice as wide as its letter count says.
        w = max(len(it.tag) * size * 0.62, text_width(it.tag, size)) + LABEL_GAP
        h = size + LABEL_GAP
        mnx, mny, mxx, mxy = turned_bbox(sym, it)

        # Far enough sideways to clear a nozzle on the symbol's centreline,
        # which means clearing the symbol's own half-width, not the label's:
        # a heat exchanger's shell nozzle sits at the middle of its bottom
        # edge and a label stepped aside by its own half-width still caught
        # it by a millimetre.
        aside = max(w / 2, mxx, -mnx) + 2.0
        reach = max(mxx, -mnx, mxy, -mny) + 0.5      # a pipe this close is the symbol's own
        below = sym.kind == "equipment" and not sym.label_above
        first = (it.x, it.y + (mny - h / 2 - 1.5)) if below else \
                (it.x, it.y + (mxy + h / 2 + 1.0))
        second = (it.x, it.y + (mxy + h / 2 + 1.0)) if below else \
                 (it.x, it.y + (mny - h / 2 - 1.5))
        candidates = [
            (first, "middle"),
            (second, "middle"),
            ((it.x + mxx + w / 2 + 1.5, it.y), "middle"),
            ((it.x + mnx - w / 2 - 1.5, it.y), "middle"),
            # Pushed sideways on the same row. A tag is centred on the
            # symbol, but a nozzle need not be: TEE-101's north nozzle sits
            # 5 mm left of centre, so the pipe leaving it grazed the left
            # edge of a tag that was otherwise perfectly placed. Stepping
            # further out does not help — stepping aside does.
            ((it.x + aside, first[1]), "middle"),
            ((it.x - aside, first[1]), "middle"),
            ((it.x + aside, second[1]), "middle"),
            ((it.x - aside, second[1]), "middle"),
            # One row further out. Valves a hand's width apart along a line
            # (an orifice, a shut-off valve, a control valve in a row) have
            # tags wider than the gap between them; the second tag steps
            # down a row instead of lying across the first.
            *(((it.x, row[1] + (k * h if row[1] > it.y else -k * h)), "middle")
              for k in (1, 2) for row in (first, second)),
            # Last, beside the symbol but past whatever sits next to it. A
            # control valve on a vertical pipe has a block valve above, a
            # class break below, its actuator on one side and the break's
            # flag on the other: pilot sheet A's TV-6330 had no clear place
            # among the ones above and its tag lay across GV-6330-1. Past
            # the actuator it reads as the valve's, and covers nothing.
            *(((it.x + side * (reach + w / 2 + 1.5 + step), it.y), "middle")
              for step in (2.5, 5.0, 7.5, 10.0, 12.5, 15.0, 20.0, 25.0)
              for side, reach in ((-1, -mnx), (1, mxx))),
        ]
        chosen, best = candidates[0], None
        for (cx, cy), anchor in candidates:
            box = _box(cx, cy, w, h)
            score = sum(1000 for o in obstacles if _overlap(box, o))
            score += sum(60 for a, b in pipes if _seg_in_box(a, b, box))
            # A pipe between the symbol and its tag: the tag reads as the
            # next thing's. TV-6119's tag, pushed past its station's bypass,
            # sat on the bypass valve's row and looked like its name.
            score += sum(60 for a, b in pipes
                         if _cuts((it.x, it.y), (cx, cy), a, b, reach))
            # …and so does another symbol between them (a pipe's own valve
            # leaves no pipe to cross, only the valve).
            score += sum(200 for o in symbols if _through((it.x, it.y), (cx, cy), o))
            if best is None or score < best:
                chosen, best = ((cx, cy), anchor), score
            if score == 0:
                break            # nothing beats clear
        (cx, cy), anchor = chosen
        spots[it.id] = LabelSpot(cx, cy, anchor)
        obstacles.append(_box(cx, cy, w, h))
    return spots


LABEL_SIZE = 2.6          # line-number text height, mm
LABEL_GAP = 1.6           # clear of the pipe it belongs to
# Where along the run to try, as a fraction. The middle first, so a drawing
# with room keeps the placement it has always had.
ALONG = (0.5, 0.35, 0.65, 0.22, 0.78)


def _longest_run(points):
    """The straight a label or a mark goes on, and which way it runs.

    One copy: this loop existed twice with different signatures, and the
    later definition silently shadowed the earlier one.
    """
    best, seg = -1.0, None
    for a, b in zip(points, points[1:]):
        length = abs(a[0] - b[0]) + abs(a[1] - b[1])
        if length > best:
            best, seg = length, (a, b)
    return best, seg


def pipe_label_spot(drawing: Drawing, pipe) -> LabelSpot | None:
    """Where a line number goes, ignoring everything else on the sheet.

    Kept for callers that want the unadjusted position; `lettered_pipes`
    is the one that also keeps labels off each other.
    """
    length, seg = _longest_run(drawing.route(pipe))
    if seg is None or length < 18:
        return None          # too short to letter without it looking crowded
    return _candidates(seg)[0]


def _candidates(seg) -> list[LabelSpot]:
    """Places to try, best first.

    The offset is perpendicular to the run, which is the part that was
    wrong: a fixed upward offset reads correctly on a horizontal pipe and
    puts the text straight through a vertical one. Thirteen of the demos'
    twenty-nine line numbers sat on their own pipe because of it.
    """
    (ax, ay), (bx, by) = seg
    vertical = abs(ax - bx) < 1e-6
    out = []
    for frac in ALONG:
        px, py = ax + (bx - ax) * frac, ay + (by - ay) * frac
        if vertical:
            # Beside the line, reading outward from it, so the text never
            # crosses the pipe however long the line number is.
            out.append(LabelSpot(px + LABEL_GAP, py, "start"))
            out.append(LabelSpot(px - LABEL_GAP, py, "end"))
        else:
            out.append(LabelSpot(px, py + LABEL_GAP, "middle"))
            out.append(LabelSpot(px, py - LABEL_GAP - LABEL_SIZE, "middle"))
    return out


def _label_box(spot: LabelSpot, text: str, size: float = LABEL_SIZE):
    """The rectangle the text actually covers, anchor included."""
    width = len(text) * size * 0.60
    if spot.anchor == "start":
        x0, x1 = spot.x, spot.x + width
    elif spot.anchor == "end":
        x0, x1 = spot.x - width, spot.x
    else:
        x0, x1 = spot.x - width / 2, spot.x + width / 2
    return (x0, spot.y - size / 2, x1, spot.y + size / 2)


def open_end_lines(drawing: Drawing) -> list[tuple]:
    """Each open line as (end, primitives, label spot, label).

    A cross on the free end: the line has to read as stopping there, not as a
    pipe somebody forgot to finish drawing past the edge of the symbol.
    """
    out = []
    for end in drawing.open_ends:
        route = drawing.open_route(end)
        if len(route) < 2:
            continue
        x, y = route[0] if end.side == "source" else route[-1]
        marks = [{"type": "polyline", "points": [(x - 1.5, y - 1.5), (x + 1.5, y + 1.5)]},
                 {"type": "polyline", "points": [(x - 1.5, y + 1.5), (x + 1.5, y - 1.5)]}]
        a, b = max(zip(route, route[1:]),
                   key=lambda s: abs(s[0][0] - s[1][0]) + abs(s[0][1] - s[1][1]))
        spot = ((a[0] + b[0]) / 2 + 1.5, (a[1] + b[1]) / 2 + 1.5)
        out.append((end, [{"type": "polyline", "points": route}, *marks], spot,
                    pipe_label_text(end)))
    return out


def pipe_label_text(pipe) -> str:
    """物料-管道号-DN. A line number usually already carries the fluid code
    (HG/T 20519 writes it first), so do not print it twice."""
    line = pipe.line_number or ""
    fluid = pipe.fluid_code or ""
    bits = [] if (fluid and line.startswith(fluid)) else [fluid]
    bits.append(line)
    if pipe.dn:
        bits.append(f"DN{pipe.dn}")
    return "-".join(b for b in bits if b)


def _obstacle_boxes(drawing: Drawing) -> list[tuple]:
    """What a line number must not land on: symbols, tags and bubbles.

    Not the pipes themselves — a label sits beside its own pipe by design,
    and crossing pipes are handled separately because a label may legibly
    bridge a line it does not belong to if there is nowhere better.
    """
    out = []
    for it in drawing.items:
        try:
            sym = class_spec(it.dexpi_class)
        except KeyError:
            continue
        mnx, mny, mxx, mxy = sym.bbox()
        out.append((it.x + mnx, it.y + mny, it.x + mxx, it.y + mxy))
    tags = label_spots(drawing)
    for it in drawing.items:
        spot = tags.get(it.id)
        if spot is None or not it.tag:
            continue
        size = 3.4 if class_spec(it.dexpi_class).kind == "equipment" else 2.8
        out.append(_box(spot.x, spot.y, len(it.tag) * size * 0.62, size))
    for b in drawing.bubbles:
        out.append((b.x - 6.0, b.y - 6.0, b.x + 6.0, b.y + 6.0))
    return out + _nozzle_boxes(drawing)


def lettered_pipes(drawing: Drawing) -> dict[str, LabelSpot]:
    """One label per line number, on its longest run — not once per segment.

    Connecting two ports makes one PipingNetworkSystem, so a single physical
    line becomes several of them. Lettering every one prints the same line
    number three or four times along the same pipe.

    Labels are placed together rather than one at a time, because keeping
    two of them apart means knowing where the first one went. The first
    candidate is the middle of the run, so a drawing with room keeps the
    placement it has always had and the exported file does not churn.
    """
    chosen: dict[str, tuple[float, str, LabelSpot]] = {}
    for pipe in drawing.pipes:
        points = drawing.route(pipe)
        length, seg = _longest_run(points)
        if seg is None or length < 18:
            continue
        key = pipe.line_number or pipe.id
        if key not in chosen or length > chosen[key][0]:
            chosen[key] = (length, pipe.id, seg)

    obstacles = _obstacle_boxes(drawing)
    crossings = [(q.id, a, b) for q in drawing.pipes
                 for a, b in zip(drawing.route(q), drawing.route(q)[1:])]
    out: dict[str, LabelSpot] = {}
    taken: list[tuple] = []
    for _length, pid, seg in sorted(chosen.values(), key=lambda c: c[1]):
        pipe = next(p for p in drawing.pipes if p.id == pid)
        text = pipe_label_text(pipe)
        best, best_score = None, None
        for spot in _candidates(seg):
            box = _label_box(spot, text)
            score = sum(1000 for b in obstacles if _overlap(box, b))
            score += sum(400 for b in taken if _overlap(box, b))
            score += sum(60 for qid, a, b in crossings
                         if qid != pid and _seg_in_box(a, b, box))
            if best_score is None or score < best_score:
                best, best_score = spot, score
            if score == 0:
                break            # nothing beats clear
        out[pid] = best
        taken.append(_label_box(best, text))
    return out


def _cuts(p, q, a, b, near: float) -> bool:
    """Whether the straight p → q crosses the straight pipe a → b further
    than `near` from p. p is a symbol, q is where its tag would go: a line
    between them puts the tag on the far side of somebody else's pipe."""
    (px, py), (qx, qy) = p, q
    horizontal = abs(a[1] - b[1]) < 1e-6
    if not horizontal and abs(a[0] - b[0]) > 1e-6:
        return False                       # routed pipes are orthogonal
    lo, hi = (a[0], b[0]) if horizontal else (a[1], b[1])
    lo, hi = min(lo, hi), max(lo, hi)
    at, start, end = (a[1], py, qy) if horizontal else (a[0], px, qx)
    if (start - at) * (end - at) >= 0:
        return False                       # both ends on one side, or parallel
    t = (at - start) / (end - start)
    along = (px + t * (qx - px)) if horizontal else (py + t * (qy - py))
    if not lo < along < hi:
        return False
    return math.hypot(t * (qx - px), t * (qy - py)) > near


def _through(p, q, box) -> bool:
    """Whether the straight p → q passes through a box p is not in."""
    x0, y0, x1, y1 = box
    if x0 <= p[0] <= x1 and y0 <= p[1] <= y1:
        return False
    lo, hi = 0.0, 1.0
    for start, delta, a, b in ((p[0], q[0] - p[0], x0, x1), (p[1], q[1] - p[1], y0, y1)):
        if abs(delta) < 1e-9:
            if not a < start < b:
                return False
            continue
        t0, t1 = sorted(((a - start) / delta, (b - start) / delta))
        lo, hi = max(lo, t0), min(hi, t1)
    return lo < hi


def _seg_in_box(a, b, box) -> bool:
    x0, y0, x1, y1 = box
    if abs(a[1] - b[1]) < 1e-6:
        return y0 < a[1] < y1 and max(a[0], b[0]) > x0 and min(a[0], b[0]) < x1
    if abs(a[0] - b[0]) < 1e-6:
        return x0 < a[0] < x1 and max(a[1], b[1]) > y0 and min(a[1], b[1]) < y1
    return False


@dataclass(frozen=True)
class PipeMark:
    """A thing drawn *on* a pipe: a flow arrow, an insulation band, a slope."""
    kind: str        # flow | insulation | slope
    symbol: str      # key in the symbol library
    x: float
    y: float
    angle: float     # degrees, along the run
    primary: bool = True


def _at(seg, frac: float):
    (x1, y1), (x2, y2) = seg
    return (x1 + (x2 - x1) * frac, y1 + (y2 - y1) * frac,
            math.degrees(math.atan2(y2 - y1, x2 - x1)) % 360)


def pipe_marks(drawing: Drawing) -> dict[str, list[PipeMark]]:
    """Flow arrows, insulation bands and slope marks, placed along each run.

    One flow arrow per line number, not per segment — the same reason the
    line number is lettered once. Insulation and slope are drawn only where
    the pipe actually says it has them.
    """
    lettered = lettered_pipes(drawing)
    out: dict[str, list[PipeMark]] = {}
    for pipe in drawing.pipes:
        length, seg = _longest_run(drawing.route(pipe))
        if seg is None or length < 18:
            continue
        marks: list[PipeMark] = []
        if pipe.id in lettered:
            x, y, ang = _at(seg, 0.32)
            # "primary" is read here as the process line; utilities get the
            # secondary arrow. DEXPI leaves the distinction to the author.
            primary = is_process(pipe.fluid_code)
            marks.append(PipeMark(
                "flow",
                "direction_of_flow_shape_for_primary_segment" if primary
                else "direction_of_flow_shape_for_secondary_segment",
                x, y, ang, primary))
        if pipe.insulation:
            x, y, ang = _at(seg, 0.66)
            marks.append(PipeMark("insulation", "piping_insulated", x, y, ang))
        if pipe.slope:
            x, y, ang = _at(seg, 0.82)
            marks.append(PipeMark("slope", "slope", x, y, ang))
        if marks:
            out[pipe.id] = marks
    return out


@dataclass(frozen=True)
class SignalLine:
    """A line between an instrument bubble and the plant.

    DEXPI splits these in two and so does ISA 5.1: the measuring line runs
    from what is sensed to the bubble, the signal line from the bubble to
    what it drives. They are drawn differently because they mean different
    things.
    """
    kind: str            # measuring | signal
    bubble: str          # where it starts: a balloon, or an incoming signal connector
    other: str
    points: list[Point]
    link: str | None = None   # the signal it draws: "drive:<balloon>" or a Signal's id


# The instrument bubble is a 10 mm circle with its writing inside, so a line
# can meet it on any of its four sides.
BUBBLE_R = 5.0
INTERLOCK_R = 6.5                     # half the diamond's diagonal
VOTE_GAP, VOTE_H = 3.0, 6.0           # the voting box: below its function, this tall
TRIP_H = 6.0


def function_box(b) -> tuple[float, float, float, float]:
    r = INTERLOCK_R if getattr(b, "interlock", False) else BUBBLE_R
    return (b.x - r, b.y - r, b.x + r, b.y + r)


def vote_side(drawing, b) -> str:
    """Which side of its function a vote is drawn on: the side its inputs come
    from, so they land on the box's far edge and none crosses it. pilot sheet A has
    FIA-6103A/B/C above 三取二 and FAS-6103 below it; inputs from below put the
    box below. With no inputs yet, below."""
    if drawing is None:
        return "below"
    at = {o.id: o.y for o in (*drawing.bubbles, *drawing.items, *drawing.trips)}
    ys = [at[s.source] for s in drawing.signals if s.target == b.id and s.source in at]
    return "above" if ys and sum(ys) / len(ys) > b.y else "below"


def voting_box(b, drawing=None) -> tuple[float, float, float, float] | None:
    """The box a vote is drawn in, between its function and its inputs."""
    if not getattr(b, "voting", None):
        return None
    w = max(16.0, text_width(b.voting, 2.6) + 4.0)
    x0, y0, x1, y1 = function_box(b)
    if vote_side(drawing, b) == "above":
        return (b.x - w / 2, y1 + VOTE_GAP, b.x + w / 2, y1 + VOTE_GAP + VOTE_H)
    return (b.x - w / 2, y0 - VOTE_GAP - VOTE_H, b.x + w / 2, y0 - VOTE_GAP)


def vote_stem(b, box) -> tuple[Point, Point]:
    """The short stroke between a vote and its function."""
    fx0, fy0, fx1, fy1 = function_box(b)
    return ((b.x, box[1]), (b.x, fy1)) if box[1] > b.y else ((b.x, box[3]), (b.x, fy0))


def trip_box(t) -> tuple[float, float, float, float]:
    w = text_width(t.text, 2.6) + 4.0
    return (t.x - w / 2, t.y - TRIP_H / 2, t.x + w / 2, t.y + TRIP_H / 2)
ACTUATOR_R = 4.5                      # the diaphragm circle; below it is the stem
LINE_GRID = 2.5
VALVE_BUBBLE_AT = (18.0, 16.0)        # where a control valve's own FCV bubble goes when it is free
# Where else it may go, tried in this order, when that spot is taken: the other
# side, a little higher (clear of a class break's flag just past the valve),
# below, further out, higher. Sheet millimetres from the valve, Y up.
VALVE_BUBBLE_TRIES = ((18.0, 16.0), (-18.0, 16.0), (18.0, 21.0),
                      (18.0, -16.0), (-18.0, -16.0),
                      (28.0, 16.0), (-28.0, 16.0), (0.0, 28.0), (18.0, 28.0),
                      (-18.0, 28.0), (0.0, -18.0))


def bubble_number(tag: str) -> str:
    """The loop number written in the bottom half: FC-201 -> 201."""
    import re
    return re.sub(r"^[A-Za-z]+[-\s]?", "", tag or "") or (tag or "")


def _control_valves(drawing: Drawing):
    """Globe valves with an actuator: the control valves. A globe valve
    without one is a hand valve and carries no balloon."""
    driven = {valve for _, valve in drawing.actuations}
    return [it for it in drawing.items if it.dexpi_class == "GlobeValve" and it.id in driven]


def valve_letters(item) -> str:
    """FCV for FV-101, TCV for TV-201, LCV for LV-301; CV when the tag says nothing."""
    import re
    first = re.match(r"\s*([A-Za-z])", item.tag or "")
    return (first.group(1).upper() if first else "") + "CV"


def valve_bubble_spots(drawing: Drawing) -> dict[str, Point]:
    """Where each control valve's own bubble goes, clear of what is around it.

    A fixed offset was fine for a valve standing alone; in a control valve
    station (pilot sheet A: an emergency shut-off valve and a control valve 28 mm
    apart, block valves either side) it landed on the next valve and on its
    actuator. Placed in drawing order, each placed bubble an obstacle for the
    next, so every output gets the same answer.
    """
    obstacles = []
    for it in drawing.items:
        try:
            sym = class_spec(it.dexpi_class)
        except KeyError:
            continue
        if it.dexpi_class == "PipeTee":
            continue                     # draws nothing; see label_spots
        # Turned with the symbol: a class break on a vertical pipe flies its
        # flag sideways, and the unturned box let TV-6119's bubble sit on it.
        mnx, mny, mxx, mxy = turned_bbox(sym, it)
        obstacles.append((it.x + mnx, it.y + mny, it.x + mxx, it.y + mxy))
    obstacles += [(b.x - BUBBLE_R, b.y - BUBBLE_R, b.x + BUBBLE_R, b.y + BUBBLE_R)
                  for b in drawing.bubbles]
    segments = [seg for pts in drawing.routes().values() for seg in zip(pts, pts[1:])]
    spots: dict[str, Point] = {}
    for it in _control_valves(drawing):
        best = None
        for dx, dy in VALVE_BUBBLE_TRIES:
            x, y = it.x + dx, it.y + dy
            box = (x - BUBBLE_R, y - BUBBLE_R, x + BUBBLE_R, y + BUBBLE_R)
            score = sum(1000 for o in obstacles if _overlap(box, o))
            score += sum(60 for a, b in segments if _seg_in_box(a, b, box))
            if best is None or score < best[0]:
                best = (score, (x, y))
            if score == 0:
                break
        spots[it.id] = best[1]
        x, y = best[1]
        obstacles.append((x - BUBBLE_R, y - BUBBLE_R, x + BUBBLE_R, y + BUBBLE_R))
    return spots


def valve_bubbles(drawing: Drawing) -> list[tuple[float, float, str, str, str]]:
    """The bubble each control valve carries: (x, y, letters, number, valve id), model
    coordinates. One list for every output, so screen, PDF and DXF agree."""
    spots = valve_bubble_spots(drawing)
    return [(*spots[it.id], valve_letters(it), bubble_number(it.tag or ""), it.id)
            for it in _control_valves(drawing)]


def _own_bubble_boxes(drawing: Drawing) -> list[tuple[str, tuple[float, float, float, float]]]:
    """The bubble a control valve carries with it."""
    return [(valve, (x - BUBBLE_R, y - BUBBLE_R, x + BUBBLE_R, y + BUBBLE_R))
            for valve, (x, y) in valve_bubble_spots(drawing).items()]

_UP, _DOWN, _LEFT, _RIGHT = (0, 1), (0, -1), (-1, 0), (1, 0)


def _sides(box, toward: Point):
    """The four places a line can meet a box, each with the direction pointing
    away from the box. Where the bubble is level with, or square above, a
    side the point is aligned to it so the line can be one straight stroke."""
    x0, y0, x1, y1 = box
    bx, by = toward
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    ax = bx if x0 <= bx <= x1 else cx
    ay = by if y0 <= by <= y1 else cy
    return [((ax, y1), _UP), ((ax, y0), _DOWN), ((x0, ay), _LEFT), ((x1, ay), _RIGHT)]


def _snap(v: float, lo: float, hi: float) -> float:
    """A grid value strictly between lo and hi if there is one, else the middle."""
    lo, hi = min(lo, hi), max(lo, hi)
    g = round(((lo + hi) / 2) / LINE_GRID) * LINE_GRID
    return g if lo + 0.5 < g < hi - 0.5 else (lo + hi) / 2


SHIFTS = (0.0, 5.0, -5.0, 10.0, -10.0, 15.0, -15.0, 20.0, -20.0)
PARALLEL_GAP = 8.0       # a leg this close alongside a pipe reads as part of it


def _square_paths(p0: Point, d0, p1: Point, d1):
    """The tidy ways from p0 to p1 when each end must leave along its own
    direction: straight, one corner, or a Z whose middle leg starts halfway
    and is then slid to either side. Nothing when the only way would double back."""
    def toward(frm, to, d):                 # moving from `frm` to `to` goes along d
        return (to[0] - frm[0]) * d[0] + (to[1] - frm[1]) * d[1] > 1e-9

    v0, v1 = d0[0] == 0, d1[0] == 0
    if v0 and v1:
        if abs(p0[0] - p1[0]) < 1e-9:
            if toward(p0, p1, d0) and d1 == (0, -d0[1]):
                yield [p0, p1]
            return
        lo, hi = (p1[1], p0[1]) if d0[1] < 0 else (p0[1], p1[1])
        if d1[1] == d0[1] or not lo < hi:
            return
        mid = _snap(0, lo, hi)
        for shift in SHIFTS:
            ym = mid + shift
            if toward(p0, (0, ym), d0) and toward(p1, (0, ym), d1):
                yield [p0, (p0[0], ym), (p1[0], ym), p1]
        return
    if not v0 and not v1:
        if abs(p0[1] - p1[1]) < 1e-9:
            if toward(p0, p1, d0) and d1 == (-d0[0], 0):
                yield [p0, p1]
            return
        lo, hi = (p1[0], p0[0]) if d0[0] < 0 else (p0[0], p1[0])
        if d1[0] == d0[0] or not lo < hi:
            return
        mid = _snap(0, lo, hi)
        for shift in SHIFTS:
            xm = mid + shift
            if toward(p0, (xm, 0), d0) and toward(p1, (xm, 0), d1):
                yield [p0, (xm, p0[1]), (xm, p1[1]), p1]
        return
    corner = (p0[0], p1[1]) if v0 else (p1[0], p0[1])
    if toward(p0, corner, d0) and toward(p1, corner, d1):
        yield [p0, corner, p1]


def _alongside(a: Point, b: Point, c: Point, e: Point) -> bool:
    """Two legs running the same way, close, and sharing some length."""
    if abs(a[1] - b[1]) < 1e-9 and abs(c[1] - e[1]) < 1e-9:
        return (abs(a[1] - c[1]) < PARALLEL_GAP
                and min(max(a[0], b[0]), max(c[0], e[0]))
                - max(min(a[0], b[0]), min(c[0], e[0])) > 1e-9)
    if abs(a[0] - b[0]) < 1e-9 and abs(c[0] - e[0]) < 1e-9:
        return (abs(a[0] - c[0]) < PARALLEL_GAP
                and min(max(a[1], b[1]), max(c[1], e[1]))
                - max(min(a[1], b[1]), min(c[1], e[1])) > 1e-9)
    return False


def _clear(points: list[Point], obstacles, taken) -> bool:
    for a, b in zip(points, points[1:]):
        if any(o.hit_by(a, b) for o in obstacles):
            return False
        if any(_alongside(a, b, c, e) for c, e in taken):
            return False
    return True


def _off_pipe(tap: tuple[float, float], b) -> list[tuple[float, float]]:
    """From a tapping point on a pipe to the balloon's edge, square to the sheet:
    straight up or down when the balloon is over the tap, else up or down and
    then across into its side."""
    tx, ty = tap
    if abs(tx - b.x) <= BUBBLE_R * 0.5:
        return [(b.x, ty), (b.x, b.y - BUBBLE_R if ty < b.y else b.y + BUBBLE_R)]
    side = b.x - BUBBLE_R if tx < b.x else b.x + BUBBLE_R
    if abs(ty - b.y) < 1e-6:                     # level with it: straight across
        return [(tx, ty), (side, b.y)]
    return [(tx, ty), (tx, b.y), (side, b.y)]


def signal_lines(drawing: Drawing) -> list[SignalLine]:
    """Instrument lines, drawn the way a drawing office draws them.

    Square to the sheet; leaving the bubble from any of its four sides (the
    writing is inside it); meeting equipment at its edge, not its centre; on a
    control valve the signal lands on the actuator, which is where it goes.
    A line is a straight stroke where it can be, then one corner, then a Z.
    It keeps clear of equipment and tags and does not run along a pipe or
    another instrument line; crossing a pipe is allowed, as it is on paper.
    When none of that fits it is handed to the pipe router.
    """
    from .routing import Obstacle, route

    boxes = {o.owner: (o.x0, o.y0, o.x1, o.y1) for o in drawing._obstacles()}
    for act, _ in drawing.actuations:        # the circle, not the stem below it
        it = drawing.get(act)
        boxes[act] = (it.x - ACTUATOR_R, it.y - ACTUATOR_R,
                      it.x + ACTUATOR_R, it.y + ACTUATOR_R)
    actuator_of = {valve: act for act, valve in drawing.actuations}
    at = {i.id: (i.x, i.y) for i in drawing.items}
    at.update({b.id: (b.x, b.y) for b in drawing.bubbles})
    # A measurement on a pipe: the line starts where it is tapped, or at
    # the middle of the pipe's longest run when the file did not say.
    # A measurement on a pipe: the line starts where it is tapped, or, when the
    # file did not say, at the foot of the balloon on the pipe — so a balloon
    # drawn over a run gets a straight drop.
    tapped = {}
    for b in drawing.bubbles:
        pipe = next((p for p in drawing.pipes if p.id == b.attached_to), None)
        if pipe is not None:
            tapped[b.id] = b.tap or drawing.point_on(pipe, b.x, b.y)
            at[pipe.id] = tapped[b.id]
        elif b.attached_port and b.attached_to in at:     # at a named nozzle: from it
            item = drawing.get(b.attached_to)
            port = next((p for p in item.ports if p.name == b.attached_port), None)
            if port is not None:
                tapped[b.id] = item.xy(port)

    obstacles = drawing._obstacles()
    obstacles += [Obstacle("fcv:" + owner, *box) for owner, box in _own_bubble_boxes(drawing)]
    taken = [seg for pts in drawing.routes().values() for seg in zip(pts, pts[1:])]
    out: list[SignalLine] = []
    for b in drawing.bubbles:
        ports = [((b.x, b.y - BUBBLE_R), _DOWN), ((b.x, b.y + BUBBLE_R), _UP),
                 ((b.x - BUBBLE_R, b.y), _LEFT), ((b.x + BUBBLE_R, b.y), _RIGHT)]
        for other, kind in ((b.attached_to, "measuring"),
                            (b.signal_to, "signal")):
            if not other or other not in at:
                continue
            target = actuator_of.get(other, other) if kind == "signal" else other
            if kind == "measuring" and b.id in tapped:       # off a pipe, square to it
                out.append(SignalLine(kind, b.id, other, _off_pipe(tapped[b.id], b)))
                continue
            if target not in boxes:                # nothing to land on
                a, z = at[other], (b.x, b.y)
                out.append(SignalLine(kind, b.id, other,
                                      [z, a] if kind == "signal" else [a, z]))
                continue
            own = {b.id, target, other}
            here = [o for o in obstacles if o.owner not in own]
            best = None
            # Only by a side that faces the other end: a line that leaves the
            # balloon's far side runs back through it (FT-6103B on pilot sheet A).
            tx = (boxes[target][0] + boxes[target][2]) / 2
            ty = (boxes[target][1] + boxes[target][3]) / 2
            facing = [(bp, bd) for bp, bd in ports
                      if (tx - bp[0]) * bd[0] + (ty - bp[1]) * bd[1] >= 0] or ports
            for bp, bd in facing:
                for ap, ad in _sides(boxes[target], (b.x, b.y)):
                    # A line leaves what it starts at and arrives at what it ends at.
                    tries = (_square_paths(bp, bd, ap, ad) if kind == "signal"
                             else _square_paths(ap, ad, bp, bd))
                    for pts in tries:
                        if not _clear(pts, here, taken):
                            continue
                        length = sum(abs(q[0] - r[0]) + abs(q[1] - r[1])
                                     for q, r in zip(pts, pts[1:]))
                        score = (len(pts), length)
                        if best is None or score < best[0]:
                            best = (score, pts)
                        break        # the first clear shift is the one closest to the middle
            if best:
                pts = best[1]
            else:
                # Nothing tidy fits: let the router find a way, from clear of the
                # bubble to clear of the equipment.
                toward = [(ap, ad) for ap, ad in _sides(boxes[target], (b.x, b.y))
                          if (b.x - ap[0]) * ad[0] + (b.y - ap[1]) * ad[1] >= 0] \
                    or _sides(boxes[target], (b.x, b.y))
                (bp, bd), (ap, ad) = facing[0], toward[0]
                mid = route((bp[0] + 3 * bd[0], bp[1] + 3 * bd[1]),
                            (ap[0] + 3 * ad[0], ap[1] + 3 * ad[1]), here, taken)
                pts = ([bp, *mid, ap] if kind == "signal" else [ap, *reversed(mid), bp])
            taken.extend(zip(pts, pts[1:]))
            out.append(SignalLine(kind, b.id, other, pts,
                                  f"drive:{b.id}" if kind == "signal" else None))
    out += _link_lines(drawing, boxes, actuator_of, obstacles, taken)
    return out


def _link_lines(drawing: Drawing, boxes, actuator_of, obstacles, taken) -> list[SignalLine]:
    """The signals between functions (`Drawing.signals`): from a balloon, an
    interlock or an incoming connector, to a balloon, an interlock, a trip, a
    valve's actuator or an outgoing connector. Into a function that votes they
    land on the bottom of its voting box, spread along it, never through it."""
    from .routing import route

    bubbles = {b.id: b for b in drawing.bubbles}
    trips = {t.id: t for t in drawing.trips}

    def box(ref):
        if ref in bubbles:
            return function_box(bubbles[ref])
        if ref in trips:
            return trip_box(trips[ref])
        return boxes.get(actuator_of.get(ref, ref))

    into: dict[str, list[str]] = {}
    for s in drawing.signals:
        into.setdefault(s.target, []).append(s.id)
    out = []
    for s in drawing.signals:
        a, z = box(s.source), box(s.target)
        if a is None or z is None:
            continue
        ax, ay = (a[0] + a[2]) / 2, (a[1] + a[3]) / 2
        zx, zy = (z[0] + z[2]) / 2, (z[1] + z[3]) / 2
        vote = voting_box(bubbles[s.target], drawing) if s.target in bubbles else None
        above = bool(vote) and vote[1] > bubbles[s.target].y
        if vote:
            zx, zy = (vote[0] + vote[2]) / 2, (vote[3] + 5.0) if above else (vote[1] - 5.0)
        # Leave by a side that faces where it is going: out of the bottom
        # and back up through its own balloon is not a line anyone draws.
        starts = [(pt, d) for pt, d in _sides(a, (zx, zy))
                  if (zx - pt[0]) * d[0] + (zy - pt[1]) * d[1] >= 0] or _sides(a, (zx, zy))
        if vote:
            ins = into[s.target]
            step = (vote[2] - vote[0]) / (len(ins) + 1)
            ends = [((vote[0] + step * (ins.index(s.id) + 1), vote[3] if above else vote[1]),
                     _UP if above else _DOWN)]
        else:
            ends = _sides(z, (ax, ay))
        own = {s.source, s.target, actuator_of.get(s.target, s.target)}
        here = [o for o in obstacles if o.owner not in own and o.owner != "vote:" + s.target]
        best = None
        for bp, bd in starts:
            for ep, ed in ends:
                for pts in _square_paths(bp, bd, ep, ed):
                    if not _clear(pts, here, taken):
                        continue
                    length = sum(abs(q[0] - r[0]) + abs(q[1] - r[1]) for q, r in zip(pts, pts[1:]))
                    if best is None or (len(pts), length) < best[0]:
                        best = ((len(pts), length), pts)
                    break
        if best:
            pts = best[1]
        else:
            (bp, bd), (ep, ed) = starts[0], ends[0]
            mid = route((bp[0] + 3 * bd[0], bp[1] + 3 * bd[1]),
                        (ep[0] + 3 * ed[0], ep[1] + 3 * ed[1]), here, taken)
            pts = [bp, *mid, ep]
        taken.extend(zip(pts, pts[1:]))
        out.append(SignalLine("signal", s.source, s.target, pts, s.id))
    return out


def label_collisions(drawing: Drawing) -> int:
    """How many tags still sit on something. Zero is the goal; report the rest."""
    spots = label_spots(drawing)
    boxes = []
    for it in drawing.items:
        try:
            sym = class_spec(it.dexpi_class)
        except KeyError:
            continue
        if it.dexpi_class == "PipeTee":
            continue                     # draws nothing; see label_spots
        mnx, mny, mxx, mxy = turned_bbox(sym, it)
        boxes.append((it.id, (it.x + mnx, it.y + mny, it.x + mxx, it.y + mxy)))
    hits = 0
    for it in drawing.items:
        spot = spots.get(it.id)
        if spot is None:
            continue
        sym = class_spec(it.dexpi_class)
        size = 3.4 if sym.kind == "equipment" else 2.8
        box = _box(spot.x, spot.y, max(len(it.tag) * size * 0.62, text_width(it.tag, size)), size)
        if any(oid != it.id and _overlap(box, b) for oid, b in boxes):
            hits += 1
    return hits
