#!/usr/bin/env python
"""Redraw symbols to ISO 10628-2:2012 Table 2, and give them its numbers.

A registration number on a Shape says "this is the symbol ISO 10628-2 draws
under that number". It is only true if the drawing is that symbol. Most of
the library was drawn by OpenPnID from common P&ID practice, and set side by
side with Table 2 most of it is recognisably the same *kind* of thing and
not the same symbol: the gate valve was ISO's general valve without the
gate, the compensator was a zigzag where ISO draws a lens, the hose one
S-curve where ISO draws three waves. Writing Table 2's numbers onto those
drawings would cite the standard for something it does not show.

So each symbol here is redrawn to Table 2 first, and numbered second.

**How.** Table 2 draws every symbol on a dot grid. Calibrated against the
DEXPI C01 reference P&ID, whose shapes are drawn to the standard, one grid
step is 2.5 mm — the globe valve is 4 x 2 steps (C01: 10 x 5 mm), the pump
circle a 3-step radius (C01: 7.5 mm). So every coordinate below is written
in grid steps and multiplied by `G`. That is also why the file reads the
way it does: a reviewer holding Table 2 can check a symbol by counting dots.

**What is and is not taken from the standard.** The *designs* are ISO's —
that is what a symbol standard is for, and what DEXPI's
SymbolRegistrationNumber refers to. The *vectors* are OpenPnID's, written
here by hand on the grid; nothing is traced from the standard's artwork,
and the standard's pages are not in this repository (see .gitignore).

**What does not get a number.** Symbols Table 2 does not contain — the
instrument bubbles, flow meters, the thermowell and the off-page connectors
belong to ISA 5.1 / ISO 14617, and DEXPI classes such as the plug valve
have no ISO 10628-2 symbol at all. Those stay `iso_symbol: null`.

    python tools/make_iso_symbols.py            # show what would change
    python tools/make_iso_symbols.py --write    # write it
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SYMBOLS = ROOT / "openpnid" / "symbols"

G = 2.5                     # one grid step of Table 2, in mm
THIN, OUTLINE = 0.25, 0.35  # the library's two line weights
EDITION = "ISO10628:2012"   # DEXPI 2.0.1's form: [standard]:[version]-[id]-[t]

SOURCE = ("几何按 ISO 10628-2:2012 表 2 的图样在 2.5 mm 网格上重绘（OpenPnID "
          "手写矢量，逐格对照标准图样，不含标准原图）；登记号 {reg} 取自同表。")


# --- primitives, in grid steps -----------------------------------------------

def _r(v: float):
    """mm, rounded the way the rest of the library writes them: whole
    numbers as integers, so a regenerated file does not churn."""
    v = round(v, 4)
    return int(v) if v == int(v) else v


def _pts(pts):
    return [[_r(x * G), _r(y * G)] for x, y in pts]


def line(*pts, w: float = THIN) -> dict:
    return {"type": "polyline", "points": _pts(pts), "width": w}


def solid(*pts, w: float = THIN) -> dict:
    """A closed, filled outline — an arrowhead, a needle, a flap."""
    pts = list(pts)
    if pts[0] != pts[-1]:
        pts.append(pts[0])
    return {"type": "polyline", "points": _pts(pts), "width": w,
            "fill": "stroke"}


def circle(x, y, r, w: float = THIN, fill: str | None = None) -> dict:
    out = {"type": "circle", "center": [_r(x * G), _r(y * G)],
           "radius": _r(r * G), "width": w}
    if fill:
        out["fill"] = fill
    return out


def dot(x, y, r=0.5) -> dict:
    return circle(x, y, r, fill="stroke")


def ring(x, y, r, w: float = THIN) -> dict:
    """An open circle drawn over whatever is behind it."""
    return circle(x, y, r, w, fill="white")


def arc(x, y, r, start, end, w: float = THIN) -> dict:
    return {"type": "arc", "center": [_r(x * G), _r(y * G)],
            "radius": _r(r * G), "start": _r(start), "end": _r(end),
            "width": w}


def arc3(p1, p2, p3, w: float = THIN) -> dict:
    """The circular arc from p1 through p2 to p3.

    Table 2 draws some curves — an ejector's jet, a fan blade — that sit on
    no grid point but their ends and their deepest point. Three points read
    off the dots define the circle exactly, so the file records what was
    read rather than a radius nobody could check.
    """
    (ax, ay), (bx, by), (cx, cy) = p1, p2, p3
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay)
          + (cx * cx + cy * cy) * (ay - by)) / d
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx)
          + (cx * cx + cy * cy) * (bx - ax)) / d
    r = math.hypot(ax - ux, ay - uy)
    ang = lambda x, y: math.degrees(math.atan2(y - uy, x - ux)) % 360
    a1, a2, a3 = ang(ax, ay), ang(bx, by), ang(cx, cy)
    # counter-clockwise from p1 to p3 must pass p2; otherwise go the other way
    ccw = (a2 - a1) % 360 < (a3 - a1) % 360
    start, end = (a1, a3) if ccw else (a3, a1)
    if end < start:
        end += 360
    return arc(ux, uy, r, round(start, 3), round(end, 3), w=w)


def polyfn(f, x0, x1, n=16, w: float = THIN) -> dict:
    """A smooth curve y = f(x) as a polyline — the AC tilde."""
    return line(*[(x0 + (x1 - x0) * i / n, f(x0 + (x1 - x0) * i / n))
                  for i in range(n + 1)], w=w)


def box(x0, y0, x1, y1, w: float = THIN) -> dict:
    return line((x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0), w=w)


def dashed(a, b, spans, w: float = THIN) -> list[dict]:
    """A dashed line from a to b. Each span is (t0, t1) along it, 0..1 — the
    dashes are where Table 2 draws them, not a regular pattern."""
    (ax, ay), (bx, by) = a, b
    return [line((ax + (bx - ax) * t0, ay + (by - ay) * t0),
                 (ax + (bx - ax) * t1, ay + (by - ay) * t1), w=w)
            for t0, t1 in spans]


def text(s, x=0.0, y=0.0, h=1.4) -> dict:
    return {"type": "text", "at": [_r(x * G), _r(y * G)],
            "text": s, "height": _r(h * G)}


# --- recurring parts -----------------------------------------------------------

def bowtie(w: float = THIN) -> dict:
    """The straight-through valve body: two triangles meeting at the centre,
    4 x 2 steps. Drawn as one crossing outline, the way C01 draws it."""
    return line((-2, 1), (2, -1), (2, 1), (-2, -1), (-2, 1), w=w)


def angle_body(w: float = THIN) -> dict:
    """The angle valve body: inlet triangle from the west, outlet triangle
    to the south, meeting at the origin (Table 2, 21.2)."""
    return line((0, 0), (-2, 1), (-2, -1), (0, 0), (-1, -2), (1, -2), (0, 0),
                w=w)


def seat() -> dict:
    """The seat bar inside the outlet triangle of a safety valve, as C01
    draws it on its angle safety valve: a narrow rectangle, 0.1 step wide."""
    return line((1.41, 1), (1.41, -1), (1.51, -1), (1.51, 1), (1.41, 1))


def spring() -> dict:
    """The load spring of a spring-loaded safety valve, rising from the
    body's centre — the same zigzag C01 draws on its angle safety valve."""
    return line((0, 0), (0, 1), (-1, 1.5), (1, 2.3333), (-1, 3.1667),
                (1, 4), (0, 4.5), (0, 5))


# The machines of sections 15-17 share a circle of radius 3 and, for gases,
# two chords converging on the outlet side: from 120 deg on the circle down
# to 29 deg, and mirrored below.
R_MACHINE = 3
_C1 = (3 * math.cos(math.radians(120)), 3 * math.sin(math.radians(120)))
_C2 = (3 * math.cos(math.radians(29)), 3 * math.sin(math.radians(29)))


def casing(w: float = OUTLINE) -> dict:
    return circle(0, 0, R_MACHINE, w=w)


def chords() -> list[dict]:
    """The converging lines that mark a compressor, fan or ejector."""
    return [line(_C1, _C2), line((_C1[0], -_C1[1]), (_C2[0], -_C2[1]))]


def chevron() -> dict:
    """The liquid pump's lines, meeting at the discharge."""
    return line((0, 3), (3, 0), (0, -3))


def jets(end_x=1.35, end_y=1.75) -> list[dict]:
    """The two jet arcs of an ejector (16.10, 15.8), each from the casing to
    the line it meets, sagging toward the axis."""
    top = arc3((-2.5, 1.55), (-0.7, 0.85), (end_x, end_y))
    bottom = arc3((-2.5, -1.55), (-0.7, -0.85), (end_x, -end_y))
    return [top, bottom]


def blade(angle, length=2.0, bulge=0.3) -> list[dict]:
    """One lens-shaped fan blade from the centre, at `angle` degrees."""
    c, s_ = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    rot = lambda x, y: (x * c - y * s_, x * s_ + y * c)
    tip, mid_a, mid_b = rot(length, 0), rot(length / 2, bulge), \
        rot(length / 2, -bulge)
    return [arc3((0, 0), mid_a, tip), arc3((0, 0), mid_b, tip)]


def driver(letter: str, current: str) -> list[dict]:
    """20.4-20.8: a circle of radius 2, the letter, and the current's mark
    under it — a tilde for AC, a bar for DC. The letter stays text so a
    mirrored motor still reads the right way round."""
    out = [circle(0, 0, 2, w=OUTLINE), text(letter, 0, 0.05, 2.8)]
    if current == "AC":
        out.append(polyfn(lambda x: -1.4 + 0.22 * math.sin(math.pi * (x + 1)),
                          -1, 1))
    else:
        out.append(line((-1, -1.5), (1, -1.5), w=OUTLINE))
    return out


def turbine() -> list[dict]:
    """20.1: the widening trapezoid and the shaft on the wide side."""
    return [line((-2, -1), (-2, 1), (2, 3), (2, -3), (-2, -1), w=OUTLINE),
            line((2, 0), (3, 0))]


# --- the table -----------------------------------------------------------------

@dataclass
class Iso:
    cls: str                    # our DEXPI class (or symbol key)
    reg: str                    # Table 2 registration number
    geometry: list[dict]
    # port name -> (side, x, y) in grid steps. Names must already exist on
    # the symbol: drawings connect by name, and renaming a port would
    # quietly disconnect every drawing that uses it.
    ports: dict[str, tuple[str, float, float]] = field(default_factory=dict)
    transform: str = "A"

    @property
    def number(self) -> str:
        return f"{EDITION}-{self.reg}-{self.transform}"


INLINE = {"in": ("west", -2, 0), "out": ("east", 2, 0)}
ANGLE = {"in": ("west", -2, 0), "out": ("south", 0, -2)}

TABLE: list[Iso] = [
    # 21 VALVE
    Iso("StraightwayValve", "2101", [bowtie()], INLINE),
    Iso("GateValve", "X8074", [bowtie(), line((0, -1), (0, 1))], INLINE),
    Iso("ButterflyValve", "X8075", [bowtie(), line((0, -1), (0, 1)),
                                    dot(0, 0)], INLINE),
    Iso("NeedleValve", "X8076", [bowtie(),
                                 solid((0, 0), (-0.3, 1.1), (0.3, 1.1))],
        INLINE),
    Iso("AngleValve", "2102", [angle_body()], ANGLE),
    Iso("AngleGlobeValve", "X8069", [angle_body(), dot(0, 0)], ANGLE),
    Iso("AngleBallValve", "X8072", [angle_body(), ring(0, 0, 1)], ANGLE),
    # 22 CHECK VALVE
    Iso("GlobeCheckValve", "X2113", [bowtie(), dot(0, 0), dot(-2, 1)], INLINE),
    # 23 VALVES AND FITTINGS WITH SAFETY FUNCTION
    Iso("SpringLoadedGlobeSafetyValve", "X2124",
        [bowtie(), seat(), spring(), dot(0, 0)],
        INLINE),
    Iso("RuptureDisc", "X8080",
        [box(-1, -2, 1, 2), line((-0.5, 2), (-0.5, 1)),
         arc(-0.5, 0, 1, -90, 90), line((-0.5, -1), (-0.5, -2))],
        {"in": ("west", -1, 0), "out": ("east", 1, 0)}),
    Iso("FlameArrestor", "2036",
        [box(-1, -2, 1, 2), line((0, 2), (0, -2)),
         line((-1, 1), (1, 1)), line((-1, 0), (1, 0)), line((-1, -1), (1, -1))],
        {"in": ("west", -1, 0), "out": ("east", 1, 0)}),
    # A breather valve sits on a tank nozzle and has one connection; Table 2
    # draws it in line, so the one port goes where its inlet stub is.
    Iso("BreatherValve", "X8088", [bowtie(), dot(-2, 1), dot(2, -1)],
        {"in": ("west", -2, 0)}),
    # 24 FITTINGS
    Iso("SightGlass", "2034", [box(-2, -1, 2, 1), circle(0, 0, 1)],
        {"in": ("west", -2, 0), "out": ("east", 2, 0)}),
    Iso("IlluminatedSightGlass", "X8089",
        [box(-2, -1, 2, 1), circle(0, 0, 1), ring(0, -2, 1),
         line((-0.7071, -2.7071), (0.7071, -1.2929)),
         line((-0.7071, -1.2929), (0.7071, -2.7071))],
        {"in": ("west", -2, 0), "out": ("east", 2, 0)}),
    Iso("Silencer", "2033",
        [box(-3, -2, 3, 2), line((0, 2), (0, -0.2)),
         line((-1.5, -2), (-1.5, -0.2)), line((1.5, -2), (1.5, -0.2))],
        {"in": ("west", -3, 0), "out": ("east", 3, 0)}),
    # The lens: two arcs through (0, +-2) and (+-1, 0), so radius 2.5 on
    # centres 1.5 steps to the other side.
    Iso("Compensator", "533",
        [arc(-1.5, 0, 2.5, -53.1301, 53.1301),
         arc(1.5, 0, 2.5, 126.8699, 233.1301)],
        {"in": ("west", -1, 0), "out": ("east", 1, 0)}),
    Iso("Strainer", "X8090",
        [box(-1, -2, 1, 2)] + dashed((-1, 2), (1, -2),
                                     [(0, .18), (.27, .45), (.55, .73),
                                      (.82, 1)]),
        {"in": ("west", -1, 0), "out": ("east", 1, 0)}),
    Iso("ConicalStrainer", "X8150",
        [box(-1, -2, 1, 2)]
        + dashed((-1, 2), (1, 0), [(.05, .4), (.6, 1)])
        + dashed((1, 0), (-1, -2), [(0, .4), (.6, .95)]),
        {"in": ("west", -1, 0), "out": ("east", 1, 0)}),
    # The vent's stem is part of the symbol, not a connection stub: it runs
    # from the connection up under the hood.
    Iso("VentLine", "2039", [line((0, -3), (0, 1)),
                             line((-2, 1), (0, 3), (2, 1))],
        {"in": ("south", 0, -3)}),
    Iso("Funnel", "2040", [line((0, -3), (0, 1)),
                           line((-2, 3), (0, 1), (2, 3))],
        {"in": ("north", 0, 1), "out": ("south", 0, -3)}),
    # Table 2 draws the steam trap in line; the lower-right half is solid.
    Iso("SteamTrap", "2181",
        [solid(*[(2 * math.cos(math.radians(a)), 2 * math.sin(math.radians(a)))
                 for a in range(45, -136, -15)]),
         circle(0, 0, 2)],
        {"in": ("west", -2, 0), "out": ("east", 2, 0)}),
    Iso("FlangedConnection", "511",
        [line((-0.5, -1), (-0.5, 1)), line((0.5, -1), (0.5, 1))],
        {"in": ("west", -0.5, 0), "out": ("east", 0.5, 0)}),
    # Three full waves; each half is a semicircle of radius 1.
    Iso("Hose", "X411",
        [arc(x, 0, 1, 0, 180) if k % 2 == 0 else arc(x, 0, 1, 180, 360)
         for k, x in enumerate((-5, -3, -1, 1, 3, 5))],
        {"in": ("west", -6, 0), "out": ("east", 6, 0)}),
    Iso("PipeCoupling", "C0100",
        [line((0.5, -2), (-1, -2), (-1, 2)), line((-0.5, 2), (1, 2), (1, -2))],
        {"in": ("west", -1, 0), "out": ("east", 1, 0)}),
    Iso("ClampedFlangeCoupling", "513",
        [line((-0.5, -2), (-0.5, 2)), line((0.5, -2), (0.5, 2)),
         line((-1, 1.5), (-1, 2.5), (1, 2.5), (1, 1.5)),
         line((-1, -1.5), (-1, -2.5), (1, -2.5), (1, -1.5))],
        {"in": ("west", -1, 0), "out": ("east", 1, 0)}),
    Iso("Penetration", "C0108",
        [line((-0.5, 2), (-0.5, -2)), line((0.5, 2), (0.5, -2)),
         line((-0.5, 0.5), (0.5, 0.5)), line((-0.5, -0.5), (0.5, -0.5)),
         solid((-0.8, -1), (-0.5, -1), (-0.5, 1), (-0.8, 1)),
         solid((0.5, -1), (0.8, -1), (0.8, 1), (0.5, 1)),
         line((-0.5, 0.5), (0.5, 1.5)), line((-0.5, 1), (0.5, 2)),
         line((-0.5, 1.5), (0, 2)), line((0, 0.5), (0.5, 1)),
         line((-0.5, -2), (0.5, -1)), line((-0.5, -1.5), (0.5, -0.5)),
         line((0, -2), (0.5, -1.5)), line((-0.5, -1), (0, -0.5))],
        {"in": ("west", -1, 0), "out": ("east", 1, 0)}),
    # A single flange is the bar alone; the pipe meets it from both sides.
    Iso("Flange", "X8152", [line((0, -1), (0, 1))],
        {"in": ("west", 0, 0), "out": ("east", 0, 0)}),
]

MACHINE = {"in": ("west", -3, 0), "out": ("east", 3, 0)}
FAN = MACHINE
TURBINE = {"in": ("north", -2, 1), "out": ("south", 2, -3),
           "shaft": ("east", 3, 0)}

TABLE += [
    # 15 LIQUID PUMPS
    # DEXPI's RotaryPump covers gear, screw, vane and cam pumps alike, and
    # Table 2 has no rotary-pump symbol above the individual types; the
    # general pump is the one that does not claim more than the class says.
    Iso("RotaryPump", "2301", [casing(), chevron()], MACHINE),
    Iso("EjectorPump", "X8096", [casing(), chevron(), *jets(1.45, 1.55)],
        {"suction": ("west", -3, 0), "discharge": ("east", 3, 0),
         "motive": ("north", 0, 3)}),
    # 16 COMPRESSORS, VACUUM PUMPS
    Iso("CentrifugalCompressor", "X8179",
        [casing(), *chords(), line((-3, 0), (3, 0))], MACHINE),
    # "Turbo type" is the dynamic compressor without the centrifugal one's
    # diameter; an axial machine is the one DEXPI class it fits.
    Iso("AxialCompressor", "X8102", [casing(), *chords(), circle(0, 0, 1.5)],
        MACHINE),
    Iso("ReciprocatingCompressor", "X8097",
        [casing(), *chords(), line((-1, 0), (1, 0)), line((1, -1), (1, 1))],
        MACHINE),
    Iso("RotaryCompressor", "X8105",
        [casing(), *chords(), line((-1.5, 0), (1.5, 0)),
         arc(0, 0, 1.5, 140, 220), arc(0, 0, 1.5, -40, 40)], MACHINE),
    Iso("AirEjector", "X8163", [casing(), *chords(), *jets()],
        {"suction": ("west", -3, 0), "out": ("east", 3, 0),
         "motive": ("north", 0, 3)}),
    # 17 BLOWERS, FANS — one symbol for every kind
    *[Iso(cls, "X8164",
          [casing(), *chords(), *blade(0), *blade(120), *blade(240)], FAN)
      for cls in ("AxialFan", "RadialFan", "AxialBlower", "CentrifugalBlower")],
    # 20 ENGINES
    Iso("GasTurbine", "2571", turbine(), TURBINE),
    Iso("SteamTurbine", "2571", turbine(),
        {"steam": TURBINE["in"], "exhaust": TURBINE["out"],
         "shaft": TURBINE["shaft"]}),
    Iso("AlternatingCurrentMotor", "X8157", driver("M", "AC"),
        {"shaft": ("east", 2, 0)}),
    Iso("DirectCurrentMotor", "X8158", driver("M", "DC"),
        {"shaft": ("east", 2, 0)}),
    Iso("AlternatingCurrentGenerator", "X8154", driver("G", "AC"),
        {"shaft": ("east", 2, 0)}),
    Iso("DirectCurrentGenerator", "X8155", driver("G", "DC"),
        {"shaft": ("east", 2, 0)}),
]

TABLE += [
    # 3 HEAT EXCHANGERS
    # 3.10: the finned tube under a fan, in one casing. The fan's two lines
    # meet the circle at 117 and 207 degrees (and mirrored).
    Iso("AirCoolingSystem", "X2505",
        [box(-4, -4.5, 4, 4.5, w=OUTLINE), circle(0, 1.5, 2),
         line((-0.908, 3.282), (-1.782, 0.592)),
         line((0.908, 3.282), (1.782, 0.592)),
         line((-3, -2.5), (3, -2.5)),
         *[line((x, -3), (x, -2)) for x in (-2, -1, 0, 1, 2)]],
        {"in": ("west", -4, -2.5), "out": ("east", 4, -2.5)}),
    Iso("SpiralHeatExchanger", "2517",
        [box(-4, -4, 4, 4, w=OUTLINE), circle(0, 0, 3), circle(0, 0, 2),
         circle(0, 0, 1), line((-4, 0), (-3, 0)), line((3, 0), (4, 0))],
        {"hot_in": ("west", -4, 0), "hot_out": ("east", 4, 0),
         "cold_in": ("north", 0, 4), "cold_out": ("south", 0, -4)}),
    # 3.13: the supply box with its E, wired to three elements in the
    # heated space. Table 2 draws no process stubs, so the connections go
    # on the heated box, the only place the medium can be.
    Iso("ElectricHeater", "X8132",
        [box(-6, -3, -2, 3, w=OUTLINE), text("E", -4, 0, 2.8),
         box(0, -4, 6, 4, w=OUTLINE),
         *[line((-2, y), (1, y)) for y in (2, 0, -2)],
         *[box(1, y - 0.5, 5, y + 0.5) for y in (2, 0, -2)],
         *[line((x, y - 0.5), (x, y + 0.5)) for y in (2, 0, -2)
           for x in (2, 3, 4)]],
        {"in": ("north", 3, 4), "out": ("south", 3, -4)}),
    # 3.14: body, cone, the jacket each side and the rotor on its shaft.
    Iso("ThinFilmEvaporator", "X8133",
        [line((-3, 4), (3, 4), (3, -2), (0, -5), (-3, -2), (-3, 4),
              w=OUTLINE),
         line((-3, 2), (-2, 2), (-2, -3)), line((3, 2), (2, 2), (2, -3)),
         line((0, 5), (0, 1)), line((-1, 1), (1, 1)),
         line((-1, -2), (1, -2)), line((-1, 1), (-1, -3)),
         line((1, 1), (1, -3))],
        {"in": ("north", -2, 4), "vapour": ("east", 3, 3),
         "out": ("south", 0, -5), "heat": ("west", -3, 0)}),
    # 4 STEAM GENERATORS, FURNACES
    Iso("Boiler", "2532",
        [box(-4, -4, 4, 4, w=OUTLINE), arc(0, 4, 2, 0, 180)],
        {"feedwater": ("west", -4, 2), "steam": ("north", 0, 6),
         "fuel": ("south", 0, -4)}),
    Iso("SteamGenerator", "X8103",
        [box(-4, -4, 4, 4, w=OUTLINE), arc(0, 4, 2, 0, 180),
         line((-4, -4), (4, 4))],
        {"feedwater": ("west", -4, 0), "steam": ("north", 0, 6),
         "hot_in": ("east", 4, 0), "hot_out": ("south", 0, -4)}),
    Iso("Furnace", "2533",
        [line((-4, 4), (-4, -2), (-2, -4), (2, -4), (4, -2), (4, 4), (-4, 4),
              w=OUTLINE),
         line((-2.5, 4), (-2.5, -1.35), (-1.35, -2.5), (1.35, -2.5),
              (2.5, -1.35), (2.5, 4))],
        {"in": ("west", -4, 2), "out": ("east", 4, 2),
         "fuel": ("south", 0, -4), "flue": ("north", 0, 4)}),
    Iso("Burner", "X8107",
        [box(-4, -1, 4, 1, w=OUTLINE), line((-3, 1), (0, 6), (3, 1)),
         line((-1.5, 1), (0, 3.5), (1.5, 1))],
        {"fuel": ("west", -4, 0), "air": ("south", 0, -1)}),
    Iso("Chimney", "2041",
        [line((-2, -5), (-1, 5), (1, 5), (2, -5), w=OUTLINE),
         line((-3, -5), (3, -5), w=OUTLINE)],
        {"in": ("west", -1.9, -4)}),
    Iso("Flare", "2591",
        [box(-1, -6, 1, 2, w=OUTLINE), line((-3, -6), (3, -6), w=OUTLINE),
         arc3((0, 2.2), (-1, 4), (0, 6)), arc3((0, 2.2), (1, 4), (0, 6))],
        {"in": ("west", -1, -5)}),
    # 5 COOLING TOWER. DEXPI tells dry from wet but not the draught, and
    # Table 2's six specific towers are all dry-or-wet *and* natural-,
    # forced- or induced-draught. Picking one would assert a draught the
    # class does not know, so both take the general tower.
    *[Iso(cls, "2521",
          [line((-4, -3), (-2, 5), (2, 5), (4, -3), w=OUTLINE),
           box(-4, -5, 4, -3, w=OUTLINE)],
          {"in": ("west", -4, -4), "out": ("east", 4, -4)})
      for cls in ("DryCoolingTower", "WetCoolingTower")],
    # 5.9: water sprayed in at the top, a baffle zigzag below it.
    Iso("SprayCooler", "X2504",
        [box(-4, -6, 4, 5, w=OUTLINE), line((-4, 3), (0, 3)),
         line((-1, 2), (0, 3), (1, 2)), line((0, 3), (0, 2)),
         line((-4, 0), (0, 0), (2, -2), (-2, -2), (0, -4), (-4, -4))],
        {"water": ("west", -4, 3), "gas_in": ("west", -4, -4),
         "gas_out": ("north", 0, 5), "drain": ("south", 0, -6)}),
]

def press_frame() -> list[dict]:
    """13.2-13.4: the trapezoid with its base compartment."""
    return [line((-3, 3), (3, 3), (5, -3), (-5, -3), (-3, 3), w=OUTLINE),
            line((-4.3333, -1), (4.3333, -1)),
            line((-3, -1), (-3, -3)), line((3, -1), (3, -3))]


def extruder_body() -> list[dict]:
    """14.2-14.3: barrel, cone and die."""
    return [line((-6, 3), (2, 3), (3, 1), (4, 1), (4, -1), (3, -1), (2, -3),
                 (-6, -3), (-6, 3), w=OUTLINE)]


def screen_body() -> list[dict]:
    """7.x: the screening device's pentagon."""
    return [line((-3, 3), (3, 3), (3, -3), (0, -6), (-3, -3), (-3, 3),
                 w=OUTLINE)]


def screen_line() -> list[dict]:
    return dashed((-3, 3), (3, -3), [(0, 1 / 6), (0.3, 0.468),
                                     (0.58, 0.748), (0.833, 1)])


DRIER = [line((-3, 6), (3, 6), (4, 4), (4, -6), (-4, -6), (-4, 4), (-3, 6),
              w=OUTLINE)]
SCREEN_PORTS = {"in": ("north", 0, 3), "over": ("east", 3, -2),
                "under": ("south", 0, -6)}
PRESS_PORTS = {"in": ("north", 0, 3), "out": ("south", 0, -3)}

TABLE += [
    # 10 DRIER. DEXPI's two driers are told apart by how the heat gets in;
    # Table 2's specific driers are told apart by how the material moves
    # (belt, drum, spray, fluidised bed). No specific one follows from the
    # class, so both take the general drier.
    Iso("ConvectionDryer", "C0046", DRIER,
        {"in": ("west", -4, 0), "out": ("east", 4, 0),
         "vent": ("north", 0, 6), "air": ("south", 0, -6)}),
    Iso("HeatedSurfaceDryer", "C0046", DRIER,
        {"in": ("west", -4, 0), "out": ("east", 4, 0),
         "heat": ("south", 0, -6)}),
    # 18 CONVEYING
    Iso("Conveyor", "X8060",
        [box(-6, -2, 6, 2, w=OUTLINE), line((-4, 0), (1, 0)),
         solid((1, 0.5), (3, 0), (1, -0.5))],
        {"in": ("north", -5, 2), "out": ("south", 5, -2)}),
    # 11 CRUSHING / GRINDING
    Iso("Crusher", "X8085",
        [line((-5, 3), (5, 3), (3, -3), (-3, -3), (-5, 3), w=OUTLINE),
         line((-3, 3), (-3, -3)), line((3, 3), (3, -3))],
        {"in": ("north", 0, 3), "out": ("south", 0, -3)}),
    Iso("Grinder", "X8086",
        [line((-5, 3), (5, 3), (3, -3), (-3, -3), (-5, 3), w=OUTLINE),
         line((-2.5, 3), (-4.2333, 0.7)), line((2.5, 3), (4.2333, 0.7))],
        {"in": ("north", 0, 3), "out": ("south", 0, -3)}),
    # 12 MIXERS / KNEADERS
    Iso("Kneader", "X8134",
        [box(-5, -3, 5, 3, w=OUTLINE),
         line((-6, 0), (-4, 0), (-2, 1), (1, -1), (4, 0), (5, 0))],
        {"in": ("north", -4, 3), "out": ("south", 4, -3)}),
    Iso("RotaryMixer", "X2672",
        [box(-6, -3, 6, 3, w=OUTLINE), line((-7, 0), (6, 0)),
         line((-5, 0.5), (-5, 2.5), (-1, -2.5), (-1, -0.5)),
         line((0, 0.5), (0, 2.5), (4, -2.5), (4, -0.5))],
        {"in": ("north", -5, 3), "out": ("south", 3, -3)}),
    # DEXPI's in-line mixer is a *static* mixer carried by the pipe, so it
    # is 12.2, not the rotary 12.1 its name might suggest.
    *[Iso(cls, "X2673",
          [box(-3, -3, 3, 3, w=OUTLINE),
           line((-2, 0.5), (-2, 2.5), (2, -2.5), (2, -0.5))],
          {"in": ("west", -3, 0), "out": ("east", 3, 0)})
      for cls in ("StaticMixer", "InLineMixer")],
    # 19 FEEDERS
    Iso("Feeder", "C2056",
        [circle(0, 0, 2, w=OUTLINE), line((-1.7321, 1), (1.7321, 1)),
         line((1.7321, 1), (-1.7321, -1)), line((-1.7321, -1), (1.7321, -1))],
        {"in": ("north", 0, 2), "out": ("south", 0, -2)}),
    # 13 SHAPING, VERTICAL
    Iso("RotatingPressureAgglomerator", "X8055",
        [*press_frame(), circle(-1, 1, 1), circle(1, 1, 1)], PRESS_PORTS),
    Iso("ReciprocatingPressureAgglomerator", "X8056",
        [*press_frame(), line((-2, 1), (2, 1)), line((0, 1), (0, 2.5))],
        PRESS_PORTS),
    Iso("RotatingGrowthAgglomerator", "X8057",
        [*press_frame(), circle(0, 1, 1)], PRESS_PORTS),
    # 14 SHAPING, HORIZONTAL
    Iso("RotatingExtruder", "X8058",
        [*extruder_body(), line((-7, 0), (3, 0)),
         line((-5, 0), (-4, 2), (-2, -2), (0, 2), (2, -2), (3, 0))],
        {"in": ("north", -5, 3), "out": ("east", 4, 0)}),
    Iso("ReciprocatingExtruder", "X8059",
        [*extruder_body(), line((-7, 0), (-4, 0)), line((-4, -2), (-4, 2))],
        {"in": ("north", -5, 3), "out": ("east", 4, 0)}),
    # 7 SCREENING
    Iso("StationarySieve", "X8123", [*screen_body(), *screen_line()],
        SCREEN_PORTS),
    Iso("VibratingSieve", "X2605",
        [*screen_body(), *screen_line(),
         line((-0.4, 1.26), (1.49, -0.66)),
         solid((1.49, -0.66), (0.69, -0.22), (1.09, 0.15)),
         line((0.02, 1.67), (2, -0.3)),
         solid((0.02, 1.67), (0.87, 1.16), (0.52, 0.81))],
        SCREEN_PORTS),
    # 7.6: a dashed drum under a curved hood — six arcs of about 50 deg.
    Iso("RevolvingSieve", "X8029",
        [*screen_body(), arc3((-1.49, 0.52), (0, 1), (1.55, 0.52)),
         *[arc(0, -1.5, 1.5, a, b) for a, b in
           ((1, 48), (58, 107), (118, 168), (180, 228), (240, 290),
            (301, 350))]],
        SCREEN_PORTS),
]

def settler_arrow() -> list[dict]:
    """The downward arrow of settling (8.3, 8.4)."""
    return [line((0, 2), (0, -1)), solid((-0.25, -1), (0, -2), (0.25, -1))]


TABLE += [
    # 6 FILTERS
    Iso("LiquidFilter", "X8116",
        [box(-3, -5, 3, 5, w=OUTLINE),
         *dashed((-3, 0), (3, 0), [(0, 1 / 6), (1 / 3, 2 / 3), (5 / 6, 1)])],
        {"in": ("north", 0, 5), "out": ("south", 0, -5)}),
    Iso("GasFilter", "X8122",
        [box(-3, -5, 3, 5, w=OUTLINE),
         *dashed((-3, 3), (3, 3), [(0, 1 / 6), (1 / 3, 2 / 3), (5 / 6, 1)]),
         line((-3, -2), (-2, -3)), line((3, -2), (2, -3)),
         line((-1, -4), (0, -5), (1, -4))],
        {"in": ("west", -3, 0), "out": ("north", 0, 5)}),
    # 8 SEPARATORS — the pentagon with what does the separating
    Iso("GravitationalSeparator", "X8031", [*screen_body(), *settler_arrow()],
        {"in": ("west", -3, 2), "light": ("east", 3, 2),
         "heavy": ("south", 0, -6)}),
    Iso("ScrubbingSeparator", "X8124",
        [*screen_body(), *settler_arrow(),
         arc(1, 2.2, 0.5, 180, 360), arc(2, 2.2, 0.5, 180, 360)],
        {"gas_in": ("west", -3, 2), "wash": ("east", 3, 2),
         "drain": ("south", 0, -6), "gas_out": ("north", 0, 3)}),
    Iso("ElectricalSeparator", "X8125",
        [*screen_body(), line((-2, -2), (-0.5, -2)),
         line((-0.5, -1), (-0.5, -3)), line((0.5, -1), (0.5, -3)),
         line((0.5, -2), (2, -2))],
        {"in": ("west", -3, 2), "out": ("east", 3, 2),
         "dust": ("south", 0, -6)}),
    # 9 CENTRIFUGES — the basket inside the casing, on its shaft; the
    # perforated shell's walls are dashed.
    Iso("FilteringCentrifuge", "X2614",
        [box(-4, -4, 4, 4, w=OUTLINE), line((-3, -3), (3, -3)),
         *dashed((-3, 3), (-3, -3), [(0, 0.17), (0.33, 0.6), (0.75, 1)]),
         *dashed((3, 3), (3, -3), [(0, 0.17), (0.33, 0.6), (0.75, 1)]),
         line((0, -3), (0, -5))],
        {"in": ("north", 0, 4), "solids": ("east", 4, 3),
         "liquid": ("east", 4, -2)}),
    Iso("SedimentalCentrifuge", "X8035",
        [box(-4, -4, 4, 4, w=OUTLINE), line((-3, 3), (-3, -3), (3, -3), (3, 3)),
         line((0, -3), (0, -5))],
        {"in": ("north", 0, 4), "liquid": ("east", 4, 2),
         "solids": ("east", 4, -4)}),
    # 1.8: a bunker is open at the top — walls and a cone, no roof.
    Iso("Silo", "2064",
        [line((-3, 3), (-3, -3), (0, -6), (3, -3), (3, 3), w=OUTLINE)],
        {"in": ("north", 0, 3), "out": ("south", 0, -6)}),
]

TRAYS = [(0, 0.25), (0.375, 0.625), (0.75, 1)]

TABLE += [
    # 1 VESSELS. Table 2 draws each vessel once, at one size; a real drawing
    # needs them at many. DEXPI's C01 draws two vessels of very different
    # proportions and gives both 2062, so a vessel's number names its
    # design — dished heads on a straight shell — not the example's aspect
    # ratio. The horizontal drum is 2062 turned a quarter turn, which is
    # what transform B says.
    Iso("PressureVessel", "2062",
        [line((-8, 4), (8, 4), w=OUTLINE), line((-8, -4), (8, -4), w=OUTLINE),
         # heads rise an eighth of the shell's width, as Table 2 draws
         # them; the drum this replaced bulged 1.6 steps, a deeper head
         # than the one the number names
         arc3((8, 4), (9, 0), (8, -4), w=OUTLINE),
         arc3((-8, 4), (-9, 0), (-8, -4), w=OUTLINE)],
        {"in": ("north", -4, 4), "out": ("south", 0, -4),
         "vent": ("north", 4, 4), "drain": ("south", -6, -4)},
        transform="B"),
    # 2 COLUMNS. The same reasoning: 2.2's design at the height the column
    # needs — dished heads rising an eighth of the width, as in the table,
    # and its full-width dashed trays every four steps. The nozzles stay
    # between trays, where a feed or a reflux actually enters.
    Iso("ProcessColumn", "X8101",
        [line((-4, 19), (-4, -19), w=OUTLINE), line((4, 19), (4, -19), w=OUTLINE),
         arc3((-4, 19), (0, 20), (4, 19), w=OUTLINE),
         arc3((-4, -19), (0, -20), (4, -19), w=OUTLINE),
         *[d for y in range(18, -19, -4) for d in dashed((-4, y), (4, y), TRAYS)]],
        {"feed": ("west", -4, 0), "reflux": ("west", -4, 15),
         "overhead": ("north", 0, 20), "bottoms": ("south", 0, -20),
         "reboiler_return": ("east", 4, -15)}),
    # 28.1: the shaft and the Z of the blades. The origin is the shaft's
    # upper end, where it is mounted.
    Iso("Agitator", "2672",
        [line((0, 0), (0, -5), w=OUTLINE),
         line((-2, -6), (-2, -4), (2, -6), (2, -4), w=OUTLINE)]),
    # 1.12 describes the transportable container DEXPI means: a box that
    # withstands shipment, drawn with its corner castings.
    Iso("TransportableContainer", "C0001",
        [box(-6, -3, 6, 3, w=OUTLINE),
         line((-6, 1.5), (-4.5, 1.5), (-4.5, 3)),
         line((6, 1.5), (4.5, 1.5), (4.5, 3)),
         line((-6, -1.5), (-4.5, -1.5), (-4.5, -3)),
         line((6, -1.5), (4.5, -1.5), (4.5, -3)),
         line((-4.5, 1.5), (4.5, -1.5)), line((-4.5, -1.5), (4.5, 1.5))],
        {"in": ("north", 0, 3), "out": ("south", 0, -3)}),
    # 18 LIFTING, CONVEYING AND TRANSPORT
    Iso("Lift", "3842",
        [box(-5, -5, 5, 5, w=OUTLINE), circle(1, 2.5, 1.5),
         line((-0.5, 2.5), (-0.5, -1)), box(-2, -4, 1, -1)],
        {"in": ("south", 0, -5), "out": ("north", 0, 5)}),
    Iso("ForkliftTruck", "3862",
        [box(-6, -5, 7, 5, w=OUTLINE), line((-4, 0), (1, 0)),
         line((-2, 0), (-2, 3.5), (0, 3.5), (1, 0)),
         circle(-3, -1.5, 1), circle(0, -1.5, 1),
         line((1.5, 3), (1.5, -2.5), (4.5, -2.5))],
        {"load": ("east", 7, 0)}),
    # DEXPI's Truck is "long, low and open, carrying goods by road": the
    # flat platform on wheels of 18.14, not the box truck of 18.16.
    Iso("Truck", "3871",
        [line((-6, 1), (6, 1), w=OUTLINE), circle(-3, 0, 1), circle(3, 0, 1)],
        {"out": ("east", 6, 1)}),
    # DEXPI's RailWaggon is any rail vehicle; Table 2 draws only the tank
    # wagon. On a process drawing that is the one that appears, and it is
    # what this symbol's label already says.
    Iso("RailWaggon", "3874",
        [line((-5, 3), (5, 3), w=OUTLINE), line((-5, -3), (5, -3), w=OUTLINE),
         arc3((-5, 3), (-6, 0), (-5, -3), w=OUTLINE),
         arc3((5, 3), (6, 0), (5, -3), w=OUTLINE),
         circle(-3, -4, 1), circle(3, -4, 1)],
        {"out": ("east", 6, 0)}),
    Iso("Ship", "3881",
        [line((-6, -1), (-5.5, -3), (3, -3), (4, 0), (0.5, -0.5), (0.5, -1),
              (-6, -1), w=OUTLINE),
         line((-4.5, -1), (-4.5, 0), (-3.5, 0), (-3.5, 1), (-2.5, 1),
              (-2.5, -1)),
         line((-2.5, 1), (-2.5, 3))],
        {"out": ("east", 4, 0)}),
    # A loading arm is the loading system Table 2 draws: three joints and
    # the two limbs between them.
    Iso("LoadingUnloadingSystem", "X8143",
        [circle(0, 5, 1), circle(-5, 0, 1), circle(5, 0, 1),
         line((-4.2929, 0.7071), (-0.7071, 4.2929)),
         line((0.7071, 4.2929), (4.2929, 0.7071))],
        {"in": ("west", -6, 0), "out": ("south", 5, -1)}),
]

# Not numbered, on purpose, and why:
#
# * RestrictionOrifice, FlowMeasuringElement (C0096 orifice plate), and the
#   spectacle blind, spade and spacer (2044, C0097, C0098). Table 2 draws
#   these as a paddle on a handle and shows no connection, so it does not
#   say where the pipe crosses. DEXPI's own reference drawing (C03) draws its
#   restriction orifice as a plate between flanges and leaves the
#   registration number empty. Guessing the crossing would put a number on
#   a drawing nobody has shown to be right.
# * Classes Table 2 has no symbol for, or only a narrower one.
NOT_NUMBERED = {
    "PlugValve": "表 2 没有旋塞阀",
    "AnglePlugValve": "同上",
    "CombustionEngine": "表 2 的原动机只有透平、电动机、发电机",
    "BatchWeigher": "表 2 没有秤",
    "ContinuousWeigher": "表 2 没有秤",
    "MechanicalSeparator": "DEXPI 指流体分离器；表 2 的 X8081 是固体筛分，不是一回事",
    "PackagingSystem": "表 2 只有装袋机、码垛机这类具体设备，比这个类窄",
    # Not in ISO 10628-2 at all: instrumentation is ISA 5.1 / ISO 14617.
    **{cls: "仪表类，属 ISA 5.1 / ISO 14617，不在 ISO 10628-2 里" for cls in (
        "ElectromagneticFlowMeter", "MassFlowMeasuringElement",
        "PositiveDisplacementFlowMeter", "TurbineFlowMeter",
        "VariableAreaFlowMeter", "VenturiTube", "VolumeFlowMeasuringElement",
        "FlowNozzle", "Sensorwell", "ControlledActuator",
        "instrumentation_bubble_shape_field", "instrumentation_interlock_shape",
        "instrumentation_bubble_shape_central")},
    **{cls: "跨页符是 DEXPI/Proteus 的图面约定，表 2 没有" for cls in (
        "FlowInPipeOffPageConnector", "FlowOutPipeOffPageConnector",
        "FlowInSignalOffPageConnector", "FlowOutSignalOffPageConnector")},
    "PropertyBreak": "物性分界是 DEXPI 的图面约定，表 2 没有",
    "t_type_connection": "三通接点只是管线交汇的点，表 2 没有",
    # Table 2 has a flow arrow, and it is a different drawing.
    **{cls: "表 2 的 241 是带杆的实心箭头；这里是 C01 画在管线上的开口折角，"
            "C01 也未给号" for cls in (
        "direction_of_flow_shape_for_primary_segment",
        "direction_of_flow_shape_for_secondary_segment")},
    "RestrictionOrifice": "C0096 画成带柄圆片，表里不示管线从哪里穿过；"
                          "DEXPI C03 参考图画法不同且未给登记号",
    "FlowMeasuringElement": "同上；而且它在 DEXPI 里是仪表，孔板是管件",
    "LineBlind": "2044 同为带柄圆片，未示管线穿过的位置",
    "PipeFlangeSpade": "C0097 同上",
    "PipeFlangeSpacer": "C0098 同上",
}


# --- applying it -----------------------------------------------------------------

def _files() -> dict[str, Path]:
    out = {}
    for path in sorted(SYMBOLS.glob("*.json")):
        if path.name.startswith("_"):
            continue
        doc = json.loads(path.read_text(encoding="utf-8"))
        out.setdefault(doc.get("dexpi_class") or doc.get("key"), path)
    return out


def _rdl_note(source: str) -> str:
    i = (source or "").find("RDL URI")
    return source[i:] if i >= 0 else ""


def apply(entry: Iso, path: Path) -> tuple[dict, dict]:
    old = json.loads(path.read_text(encoding="utf-8"))
    new = dict(old)
    new["geometry"] = entry.geometry
    new["iso_symbol"] = entry.number
    names = {p["name"] for p in old.get("ports") or []}
    unknown = set(entry.ports) - names
    if unknown:
        raise SystemExit(f"{entry.cls}: 没有这些管嘴 {sorted(unknown)}，"
                         f"现有 {sorted(names)}")
    ports = []
    for p in old.get("ports") or []:
        if p["name"] in entry.ports:
            side, x, y = entry.ports[p["name"]]
            p = dict(p, side=side, dx=_r(x * G), dy=_r(y * G))
        ports.append(p)
    new["ports"] = ports
    note = _rdl_note(old.get("source") or "")
    new["source"] = (SOURCE.format(reg=entry.reg) + " " + note).strip()
    return old, new


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()
    files = _files()
    seen = set()
    for entry in TABLE:
        if entry.cls in seen:
            raise SystemExit(f"{entry.cls} 出现了两次")
        seen.add(entry.cls)
        path = files.get(entry.cls)
        if path is None:
            raise SystemExit(f"符号库里没有 {entry.cls}")
        old, new = apply(entry, path)
        text = json.dumps(new, ensure_ascii=False, indent=2) + "\n"
        # Compared as text: 5.0 == 5 in Python, and a check that only
        # compares values would call a file current that is not written the
        # way this script writes it.
        same = text == path.read_text(encoding="utf-8")
        print(f"{'=' if same else '✎'} {entry.cls:34} "
              f"{old.get('iso_symbol') or '—':24} → {entry.number}")
        if args.write and not same:
            path.write_text(text, encoding="utf-8")
    if not args.write:
        print("\n（没写。加 --write 才写）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
