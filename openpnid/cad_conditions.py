"""Process conditions read off a set's flow diagrams.

A flow diagram writes on each main line what runs in it: pressure in an oval,
temperature in a square flag, flow in a flag with a slanted side, heat duty in
an oval on the equipment. The P&IDs say none of this, and how a boundary has to
be isolated depends on it. These are design-case process values, not design
limits, so they are something to start from and for a person to confirm.

Lines are followed from the words at their ends, "to X" and "from X". The same
words stand in the off-page boxes of the P&IDs, and that is how a condition
reaches a boundary.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

NUMBER = re.compile(r"^\d+(\.\d+)?$")
WHERE = re.compile(r"[至去到自]")
REACH = 14.0            # a marker's frame is within this of its number
LONG = 15.0             # shorter than this is a marker's frame or its stem


@dataclass
class Marker:
    kind: str           # pressure, temperature, flow, duty
    value: float
    at: tuple[float, float]


@dataclass
class Line:
    """One stretch of a flow diagram, as far as it can be followed from a label."""
    label: str
    pressure: float | None = None       # MPa(abs)
    temperature: float | None = None    # degrees C
    flow: float | None = None
    sheet: str = ""

    def to_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if v not in (None, "")}


@dataclass
class _Sheet:
    texts: list = field(default_factory=list)       # (value, centre, height)
    lines: list = field(default_factory=list)       # (a, b)
    ovals: list = field(default_factory=list)       # centre


def _read(doc, window) -> _Sheet:
    x0, y0, x1, y1 = window

    def inside(p) -> bool:
        return x0 <= p[0] <= x1 and y0 <= p[1] <= y1

    def local(p) -> tuple[float, float]:
        return p[0] - x0, p[1] - y0

    out = _Sheet()
    for e in doc.modelspace():
        kind = e.dxftype()
        if kind == "TEXT" and inside(e.dxf.insert) and e.dxf.text.strip():
            value, h = e.dxf.text.strip(), e.dxf.height
            turn = math.radians(e.dxf.get("rotation", 0.0))
            run = len(value) * h * 0.6
            x, y = local(e.dxf.insert)
            out.texts.append((value, (x + math.cos(turn) * run / 2 - math.sin(turn) * h / 2,
                                      y + math.sin(turn) * run / 2 + math.cos(turn) * h / 2), h))
        elif kind == "LINE" and inside(e.dxf.start):
            out.lines.append((local(e.dxf.start), local(e.dxf.end)))
        elif kind == "LWPOLYLINE":
            points = [local(p[:2]) for p in e.get_points()]
            if points and inside(e.get_points()[0][:2]):
                out.lines += list(zip(points, points[1:] + points[:1] if e.closed else points[1:]))
        elif kind == "ELLIPSE" and inside(e.dxf.center):
            out.ovals.append(local(e.dxf.center))
    return out


def markers(sheet: _Sheet) -> list[Marker]:
    """The numbers in frames. A number in a table has no frame round it."""
    out = []
    for value, c, height in sheet.texts:
        # Table cells are smaller writing, and a stream number is one digit.
        if not NUMBER.match(value) or height < 4 or ("." not in value and float(value) < 10):
            continue
        frame = [(a, b) for a, b in sheet.lines if math.dist(a, b) < 40
                 and min(math.dist(a, c), math.dist(b, c)) <= REACH]
        oval = any(math.dist(o, c) <= 10 for o in sheet.ovals)
        if len(frame) < 3 and not oval:
            continue
        number = float(value)
        slanted = any(abs(a[0] - b[0]) > 0.5 and abs(a[1] - b[1]) > 0.5 for a, b in frame)
        # Some sheets draw the pressure oval in straight lines: a framed decimal
        # is a pressure either way, and only a duty is a whole number in an oval.
        if "." in value:
            kind = "pressure"
        elif oval:
            kind = "duty"
        else:
            kind = "flow" if slanted and number >= 1000 or number >= 1000 else "temperature"
        out.append(Marker(kind, number, c))
    return out


def _foot(p, a, b) -> tuple[float, float]:
    dx, dy = b[0] - a[0], b[1] - a[1]
    run = dx * dx + dy * dy
    t = 0.0 if run == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / run))
    return a[0] + t * dx, a[1] + t * dy


def read_lines(doc, window, title: str = "") -> list[Line]:
    """Each labelled line end, with what is written on the line behind it.
    A junction ends the walk: past it the conditions may be another stream's."""
    sheet = _read(doc, window)
    marks = markers(sheet)
    pipes = [(a, b) for a, b in sheet.lines if math.dist(a, b) >= LONG]
    tol = 1.5

    def neighbours(p, skip) -> list:
        return [k for k, seg in enumerate(pipes) if k not in skip
                and min(math.dist(p, seg[0]), math.dist(p, seg[1])) <= tol]

    on_line: dict[int, list[Marker]] = {}
    for mark in marks:
        if mark.kind == "duty":
            continue
        gaps = [(math.dist(mark.at, _foot(mark.at, *seg)), k) for k, seg in enumerate(pipes)]
        if gaps and min(gaps)[0] <= 22:
            on_line.setdefault(min(gaps)[1], []).append(mark)

    out = []
    for value, c, _ in sheet.texts:
        if not WHERE.search(value) or NUMBER.match(value):
            continue
        ends = [(min(math.dist(c, seg[0]), math.dist(c, seg[1])), k) for k, seg in enumerate(pipes)]
        if not ends or min(ends)[0] > 60:
            continue
        k = min(ends)[1]
        seg = pipes[k]
        here = seg[1] if math.dist(c, seg[0]) <= math.dist(c, seg[1]) else seg[0]
        seen, found = {k}, list(on_line.get(k, []))
        while True:
            nxt = neighbours(here, seen)
            if len(nxt) != 1:
                break
            k = nxt[0]
            seen.add(k)
            found += on_line.get(k, [])
            a, b = pipes[k]
            here = b if math.dist(here, a) <= math.dist(here, b) else a
        line = Line("".join(value.split()), sheet=title)
        for mark in found:
            if mark.kind == "pressure" and line.pressure is None:
                line.pressure = mark.value
            elif mark.kind == "temperature" and line.temperature is None:
                line.temperature = mark.value
            elif mark.kind == "flow" and line.flow is None:
                line.flow = mark.value
        out.append(line)
    return out


def _core(label: str) -> str | None:
    """"转化气自E-25101来" and "自E-25101 来" are the same end: what comes after
    to or from, up to any closing word."""
    found = re.search(r"([至去到自])(.+?)(来)?$", "".join(label.split()))
    if not found:
        return None
    return ("out" if found[1] != "自" else "in") + ":" + found[2]


def match(connector: str, lines: list[Line]) -> Line | None:
    """The flow diagram line with these words at its end, if exactly one has
    conditions. Two that disagree are not a match: that is for a person."""
    core = _core(connector)
    if core is None:
        return None
    hits = [line for line in lines if _core(line.label) == core
            and (line.pressure is not None or line.temperature is not None)]
    values = {(h.pressure, h.temperature) for h in hits}
    return hits[0] if len(values) == 1 else None
