"""The symbol library: one JSON file per symbol, two renderers.

A symbol is geometry in a local frame — millimetres, Y up, origin at the item's
insertion point — expressed with the only three primitives Proteus has:
polyline, circle, arc. That single definition feeds both outputs:

    openpnid/symbols/BallValve.json
        ├── shape_catalogue()  ->  <ShapeCatalogue> in the DEXPI/Proteus XML
        └── svg_markup()       ->  the symbol on the SVG sheet

Adding a symbol means adding one JSON file. Nothing else changes.

Geometry, ISO registration numbers and the starter set come from the DEXPI C01
reference P&ID (CC BY 4.0); see openpnid/symbols/README.md. Regenerate with
`python tools/extract_c01_shapes.py`.
"""
from __future__ import annotations

import json
import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path

SYMBOL_DIR = Path(__file__).resolve().parent / "symbols"

SYMBOL_REGISTRATION_URI = (
    "http://sandbox.dexpi.org/rdl/SymbolRegistrationNumberAssignmentClass"
)

# Proteus element name -> the ID prefix C01 uses for that kind of shape entry.
SHAPE_ID_PREFIX = {
    "Equipment": "TaggedPlantItemShape",
    "Nozzle": "NozzleShape",
    "PipingComponent": "PipingComponentShape",
    "PipeOffPageConnector": "PipeOffPageConnectorShape",
    "ActuatingSystemComponent": "ActuatingSystemComponentShape",
    "ProcessInstrumentationFunction": "ProcessInstrumentationFunctionShape",
    "PipeFlowArrow": "PipeFlowArrowShape",
    "InsulationSymbol": "InsulationSymbolShape",
    "PipeSlopeSymbol": "PipeSlopeSymbolShape",
}


# Which way a nozzle faces, as a rotation of the symbol's own +X axis.
SIDE_ANGLE = {"east": 0.0, "north": 90.0, "west": 180.0, "south": 270.0}


def rotate_point(x: float, y: float, deg: float) -> tuple[float, float]:
    """Rotate about the origin, counter-clockwise, in the model's Y-up frame."""
    if not deg:
        return x, y
    a = math.radians(deg)
    ca, sa = math.cos(a), math.sin(a)
    return x * ca - y * sa, x * sa + y * ca


def place_point(x: float, y: float, deg: float = 0.0,
                mirrored: bool = False) -> tuple[float, float]:
    """Symbol coordinates -> placed coordinates: mirror first, then rotate.

    Mirroring is a left-right flip, which is what someone means by 镜像 on a
    P&ID: a pump facing the other way, an angle valve turning the other way.
    Flipping about the horizontal axis instead is the same set of results
    reached by a different pairing with rotation, so only one is needed.

    Order matters and is fixed here rather than at each call site, because
    mirror-then-rotate and rotate-then-mirror differ for every angle but 0
    and 180, and the renderers have to agree with the exporter exactly or a
    symbol lands one way on our sheet and the other way in the DEXPI file.
    """
    if mirrored:
        x = -x
    return rotate_point(x, y, deg)


def has_text(sym) -> bool:
    return any(g["type"] == "text" for g in sym.geometry)


# DEXPI Specification 2.0.1 p.111: the last part of a SymbolRegistrationNumber
# says how the Shape is transformed against the standard's own depiction.
# A none, B/C/D rotated 90/180/270, E mirrored, F/G/H mirrored and rotated.
# Mirroring a Shape therefore moves its registration number to the matching
# mirrored letter — it does not invalidate it, and dropping it would throw
# away a citation we do have.
MIRRORED_TRANSFORM = {"A": "E", "B": "F", "C": "G", "D": "H",
                      "E": "A", "F": "B", "G": "C", "H": "D"}


def mirrored_registration(number: str | None) -> str | None:
    if not number:
        return None
    head, _, last = number.rpartition("-")
    flipped = MIRRORED_TRANSFORM.get(last)
    return f"{head}-{flipped}" if head and flipped else None


def mirrored_variant(sym):
    """The same symbol drawn mirrored, with its letters still readable.

    A left-right flip applied to the whole symbol reverses the glyphs too,
    and a reversed G is not a G. Every CAD package treats this as a special
    case (AutoCAD's MIRRTEXT defaults to off), so the library does as well:
    the geometry is mirrored here, once, and the text anchors move with it
    while the strings are left alone.

    The result is a separate Shape with its own ComponentName, which is also
    how DEXPI thinks about it — the transform letter in a
    SymbolRegistrationNumber (E for mirrored, spec p.111) describes a Shape
    that *is* the mirrored depiction, not an instance flag.
    """
    geometry = []
    for g in sym.geometry:
        g = dict(g)
        if g["type"] == "polyline":
            g["points"] = [[-x, y] for x, y in g["points"]]
        elif g["type"] == "text":
            ax, ay = g["at"]
            g["at"] = [-ax, ay]          # anchor moves, glyph does not
        else:
            cx, cy = g["center"]
            g["center"] = [-cx, cy]
            if g["type"] == "arc":
                # Mirroring reverses the sweep direction.
                g["start"], g["end"] = 180.0 - g["end"], 180.0 - g["start"]
        geometry.append(g)
    ports = tuple(replace(p, dx=-p.dx, side=mirror_side(p.side))
                  for p in sym.ports)
    return replace(sym, shape=f"{sym.shape}_MIRRORED",
                   iso_symbol=mirrored_registration(sym.iso_symbol),
                   geometry=tuple(geometry), ports=ports)


def drawn_as(sym, mirrored: bool):
    """(the symbol to draw, whether the renderer still has to flip it).

    One rule for all four outputs — SVG, PDF, DXF and Proteus — because a
    symbol that lands one way on our sheet and the other way in the DEXPI
    file is the worst kind of difference: both look deliberate.
    """
    if mirrored and has_text(sym):
        return mirrored_variant(sym), False
    return sym, mirrored


def mirror_side(side: str) -> str:
    """West and east swap under a left-right flip; north and south do not."""
    return {"west": "east", "east": "west"}.get(side, side)


@dataclass(frozen=True)
class PortSpec:
    name: str
    side: str          # west | east | north | south
    dx: float          # mm from the item origin, Y up
    dy: float
    nozzle_class: str | None = None   # ProcessNozzle | InstrumentNozzle |
    #                                   AccessNozzle; None = plain Nozzle


@dataclass(frozen=True)
class Symbol:
    key: str                     # what Drawing.place() takes
    shape: str | None            # Proteus ComponentName; None = no drawn symbol
    element: str                 # Proteus element the shape entry uses
    dexpi_class: str | None      # None for annotation-only symbols
    kind: str                    # equipment | piping_component | off_page
    #                              | actuator | annotation
    rdl: str | None
    iso_symbol: str | None       # e.g. ISO10628:2012-X8071-A
    label: str
    role: str
    scale: float
    datasheet: tuple[str, ...]
    ports: tuple[PortSpec, ...]
    geometry: tuple[dict, ...]
    source: str
    todo: tuple[str, ...] = ()   # non-empty = a stub still being drawn
    rdl_verified: bool = False   # True only when the URI came from a reference
    #                              file (C01) rather than being constructed
    piped: bool = True           # False = joins the plant through a DEXPI
    #                              relation, not through piping (an agitator
    #                              on a vessel, an actuator on a valve)
    label_above: bool = False    # put the tag over the symbol, for shapes that
    #                              hang far below their insertion point

    @property
    def draft(self) -> bool:
        """A stub from `dexpi_coverage.py --stub`, not finished yet."""
        return bool(self.todo)

    @property
    def placeable(self) -> bool:
        return (self.dexpi_class is not None and self.kind != "annotation"
                and not self.draft)

    def bbox(self) -> tuple[float, float, float, float]:
        """minx, miny, maxx, maxy of the drawn geometry, after scale."""
        xs: list[float] = []
        ys: list[float] = []
        for prim in self.geometry:
            if prim["type"] == "polyline":
                for x, y in prim["points"]:
                    xs.append(x)
                    ys.append(y)
            elif prim["type"] == "text":
                # A letter inside a circle is how ISO 10628 tells a motor
                # from a generator, and there is no way to draw it with
                # lines. Proteus allows <Text> inside a Shape — the official
                # reference files use it — so the library does too.
                tx, ty = prim["at"]
                h = prim.get("height", 3.5)
                half = h * 0.6 * max(len(prim["text"]), 1) / 2
                xs += [tx - half, tx + half]
                ys += [ty - h / 2, ty + h / 2]
            else:
                cx, cy = prim["center"]
                r = prim["radius"]
                if prim["type"] == "circle":
                    xs += [cx - r, cx + r]
                    ys += [cy - r, cy + r]
                else:
                    for x, y in _arc_extremes(cx, cy, r, prim["start"], prim["end"]):
                        xs.append(x)
                        ys.append(y)
        if not xs:
            spread = [p.dx for p in self.ports] or [0.0]
            up = [p.dy for p in self.ports] or [0.0]
            xs, ys = spread, up
        s = self.scale
        return min(xs) * s, min(ys) * s, max(xs) * s, max(ys) * s

    @property
    def w(self) -> float:
        minx, _, maxx, _ = self.bbox()
        return maxx - minx

    @property
    def h(self) -> float:
        _, miny, _, maxy = self.bbox()
        return maxy - miny

    def port(self, name: str) -> PortSpec:
        for p in self.ports:
            if p.name == name:
                return p
        raise KeyError(f"{self.key} 没有管嘴 {name}")


# --------------------------------------------------------------------------
# reading geometry back out of Proteus (the extractor and the importer share it)
# --------------------------------------------------------------------------

def _prim_location(el: ET.Element) -> tuple[float, float]:
    pos = el.find("Position/Location")
    if pos is None:
        return 0.0, 0.0
    return float(pos.get("X", 0)), float(pos.get("Y", 0))


def _prim_width(el: ET.Element) -> float:
    pres = el.find("Presentation")
    return float(pres.get("LineWeight", 0.25)) if pres is not None else 0.25


def _prim_white(el: ET.Element) -> bool:
    pres = el.find("Presentation")
    return pres is not None and all(
        float(pres.get(c, 0)) > 0.95 for c in "RGB")


def _round(v: float) -> float:
    r = round(v, 4)
    return int(r) if r == int(r) else r


def geometry_from_proteus(shape: ET.Element, scale: float = 1.0) -> list[dict]:
    """Proteus drawing primitives -> our geometry list.

    Used to seed the library from a reference file, and at import time to
    adopt the geometry of a class we have no symbol for — the file carries
    its own shapes, so a foreign P&ID can still be drawn exactly as its
    author drew it.
    """
    out: list[dict] = []
    for el in shape:
        # Some writers emit two-point segments as <Line>; C01 uses <PolyLine>.
        # Same thing, and a reader that only knows one of them silently
        # renders a blank symbol.
        if el.tag in ("PolyLine", "Line", "Shape"):
            pts = [[_round(float(c.get("X")) * scale),
                    _round(float(c.get("Y")) * scale)]
                   for c in el.findall("Coordinate")]
            if len(pts) >= 2:
                prim = {"type": "polyline", "points": pts,
                        "width": _prim_width(el)}
                # <Shape> is Proteus's closed polygon, and the only way it
                # has to say "solid": an arrowhead, a check valve's flap.
                if el.tag == "Shape" and el.get("Filled") == "Solid":
                    prim["fill"] = "white" if _prim_white(el) else "stroke"
                out.append(prim)
        elif el.tag == "Circle":
            cx, cy = _prim_location(el)
            prim = {"type": "circle",
                    "center": [_round(cx * scale), _round(cy * scale)],
                    "radius": _round(float(el.get("Radius", 0)) * scale),
                    "width": _prim_width(el)}
            if el.get("Filled") == "Solid":
                prim["fill"] = "white" if _prim_white(el) else "stroke"
            if prim["radius"] > 0:
                out.append(prim)
        elif el.tag == "Text" and (el.get("String") or "").strip():
            tx, ty = _prim_location(el)
            out.append({"type": "text",
                        "at": [_round(tx * scale), _round(ty * scale)],
                        "text": el.get("String").strip(),
                        "height": _round(float(el.get("Height") or 3.5) * scale),
                        "width": _prim_width(el)})
        elif el.tag == "TrimmedCurve":
            circ = el.find("Circle")
            if circ is None:
                continue
            cx, cy = _prim_location(circ)
            out.append({"type": "arc",
                        "center": [_round(cx * scale), _round(cy * scale)],
                        "radius": _round(float(circ.get("Radius", 0)) * scale),
                        "start": _round(float(el.get("StartAngle", 0))),
                        "end": _round(float(el.get("EndAngle", 0))),
                        "width": _prim_width(circ)})
    return out


_runtime: dict[str, Symbol] = {}


def register(sym: Symbol) -> Symbol:
    """Add a symbol for this session only — nothing is written to disk.

    Import uses this for classes the library does not have: the drawing stays
    faithful without quietly growing the on-disk library with foreign shapes.
    """
    _runtime[sym.key] = sym
    return sym


def forget_runtime() -> None:
    _runtime.clear()


# Not a foreign class of one file, so not for one session: a drawing keeps it
# when saved, and reopened somewhere else it still has to draw and export.
UNKNOWN = Symbol(
    key="CustomPipingComponent", shape="UNKNOWN_SHAPE", element="PipingComponent",
    dexpi_class="CustomPipingComponent", kind="piping_component", rdl=None, iso_symbol=None,
    label="未知元件（待确认）", role="other", scale=1.0, datasheet=("Ident",),
    ports=(PortSpec("in", "west", -5.0, 0.0), PortSpec("out", "east", 5.0, 0.0)),
    geometry=({"type": "polyline", "closed": True,
               "points": [[-5, -2.5], [5, -2.5], [5, 2.5], [-5, 2.5], [-5, -2.5]]},),
    source="CAD 导入时认不出的符号")


def _point_on(cx: float, cy: float, r: float, deg: float) -> tuple[float, float]:
    a = math.radians(deg)
    return cx + r * math.cos(a), cy + r * math.sin(a)


def _arc_extremes(cx: float, cy: float, r: float, start: float,
                  end: float) -> list[tuple[float, float]]:
    """Endpoints plus any axis crossing the counter-clockwise sweep passes."""
    pts = [_point_on(cx, cy, r, start), _point_on(cx, cy, r, end)]
    span = (end - start) % 360 or 360.0
    for axis in (0.0, 90.0, 180.0, 270.0):
        if ((axis - start) % 360) <= span:
            pts.append(_point_on(cx, cy, r, axis))
    return pts


def _load(path: Path) -> Symbol:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return Symbol(
        key=raw["key"],
        shape=raw.get("shape"),
        element=raw.get("element") or "PipingComponent",
        dexpi_class=raw.get("dexpi_class"),
        kind=raw.get("kind") or "annotation",
        rdl=raw.get("rdl"),
        iso_symbol=raw.get("iso_symbol"),
        label=raw.get("label") or raw["key"],
        role=raw.get("role") or "other",
        scale=float(raw.get("scale") or 1.0),
        datasheet=tuple(raw.get("datasheet") or ()),
        ports=tuple(PortSpec(p["name"], p["side"], float(p["dx"]),
                             float(p["dy"]), p.get("nozzle_class"))
                    for p in raw.get("ports") or ()),
        geometry=tuple(raw.get("geometry") or ()),
        source=raw.get("source") or "",
        todo=tuple(raw.get("todo") or ()),
        rdl_verified=bool(raw.get("rdl_verified")),
        piped=bool(raw.get("piped", True)),
        label_above=bool(raw.get("label_above")),
    )


@lru_cache(maxsize=1)
def library() -> dict[str, Symbol]:
    """Every symbol on disk, keyed by `key`. Cached; call reload() after edits."""
    out: dict[str, Symbol] = {}
    for path in sorted(SYMBOL_DIR.glob("*.json")):
        if path.name.startswith("_"):
            continue
        sym = _load(path)
        if sym.key in out:
            raise ValueError(f"符号 key 重复: {sym.key} ({path.name})")
        out[sym.key] = sym
    return out


def reload() -> dict[str, Symbol]:
    library.cache_clear()
    return library()


def get(key: str) -> Symbol:
    lib = all_known()
    if key not in lib:
        raise KeyError(f"符号库里没有 {key}（openpnid/symbols/{key}.json）")
    return lib[key]


def all_known() -> dict[str, Symbol]:
    """The on-disk library plus anything registered for this session."""
    return {**library(), UNKNOWN.key: UNKNOWN, **_runtime}


def placeable() -> dict[str, Symbol]:
    return {k: s for k, s in all_known().items() if s.placeable and s is not UNKNOWN}


def drafts() -> dict[str, Symbol]:
    """Stubs waiting for geometry — the queue for completing the library."""
    return {k: s for k, s in all_known().items() if s.draft}


# --------------------------------------------------------------------------
# renderer 1: SVG
# --------------------------------------------------------------------------

def svg_markup(sym: Symbol, stroke: str = "#111", paper: str = "#fbfaf6") -> str:
    """The symbol as SVG, centred on the item origin. Flips Y-up to Y-down."""
    s = self_scale = sym.scale
    out: list[str] = []
    for prim in sym.geometry:
        width = prim.get("width", 0.25) * self_scale
        fill = prim.get("fill")
        paint = paper if fill == "white" else stroke if fill == "stroke" else "none"
        if prim["type"] == "polyline":
            pts = " ".join(f"{x * s:.3f},{-y * s:.3f}" for x, y in prim["points"])
            out.append(
                f'<polyline points="{pts}" fill="{paint}" stroke="{stroke}" '
                f'stroke-width="{width:.2f}" stroke-linejoin="round" '
                f'stroke-linecap="round"/>'
            )
        elif prim["type"] == "circle":
            cx, cy = prim["center"]
            out.append(
                f'<circle cx="{cx * s:.3f}" cy="{-cy * s:.3f}" '
                f'r="{prim["radius"] * s:.3f}" fill="{paint}" stroke="{stroke}" '
                f'stroke-width="{width:.2f}"/>'
            )
        elif prim["type"] == "text":
            tx, ty = prim["at"]
            h = prim.get("height", 3.5) * s
            out.append(
                f'<text x="{tx * s:.3f}" y="{-ty * s:.3f}" fill="{stroke}" '
                f'font-family="Arial, Helvetica, sans-serif" '
                f'font-size="{h:.2f}" text-anchor="middle" '
                f'dominant-baseline="central">{_esc(prim["text"])}</text>'
            )
        else:  # arc
            cx, cy = prim["center"]
            r = prim["radius"]
            x0, y0 = _point_on(cx, cy, r, prim["start"])
            x1, y1 = _point_on(cx, cy, r, prim["end"])
            span = (prim["end"] - prim["start"]) % 360 or 360.0
            large = 1 if span > 180 else 0
            # Y is mirrored on the way to SVG, so a counter-clockwise Proteus
            # sweep is drawn with sweep-flag 0.
            out.append(
                f'<path d="M {x0 * s:.3f},{-y0 * s:.3f} '
                f'A {r * s:.3f},{r * s:.3f} 0 {large} 0 '
                f'{x1 * s:.3f},{-y1 * s:.3f}" fill="none" stroke="{stroke}" '
                f'stroke-width="{width:.2f}" stroke-linecap="round"/>'
            )
    return "".join(out)


# --------------------------------------------------------------------------
def _esc(text: str) -> str:
    return (text.replace("&", "&amp;").replace("<", "&lt;")
                .replace(">", "&gt;"))


# renderer 2: Proteus ShapeCatalogue
# --------------------------------------------------------------------------

def _presentation(parent: ET.Element, width: float, fill: str | None) -> None:
    rgb = {"R": "1", "G": "1", "B": "1"} if fill == "white" else {
        "R": "0", "G": "0", "B": "0"}
    ET.SubElement(parent, "Presentation", LineType="0",
                  LineWeight=f"{width:g}", **rgb)


def _position(parent: ET.Element, x: float, y: float) -> None:
    pos = ET.SubElement(parent, "Position")
    ET.SubElement(pos, "Location", X=f"{x:g}", Y=f"{y:g}", Z="0")
    ET.SubElement(pos, "Axis", X="0", Y="0", Z="1")
    ET.SubElement(pos, "Reference", X="1", Y="0", Z="0")


def _circle(parent: ET.Element, prim: dict) -> ET.Element:
    cx, cy = prim["center"]
    attrs = {"Radius": f"{prim['radius']:g}"}
    if prim.get("fill"):
        attrs["Filled"] = "Solid"
    el = ET.SubElement(parent, "Circle", **attrs)
    _presentation(el, prim.get("width", 0.25), prim.get("fill"))
    _position(el, cx, cy)
    return el


def shape_catalogue(root: ET.Element, symbols: list[Symbol],
                    name: str = "Shapes") -> ET.Element | None:
    """Append <ShapeCatalogue> holding the shapes these symbols reference.

    Symbols with no geometry (a tee, say, which the process lines draw) and
    duplicates are skipped, so the catalogue lists each ComponentName once.
    """
    seen: set[str] = set()
    entries: list[Symbol] = []
    for sym in symbols:
        if not sym.shape or not sym.geometry or sym.shape in seen:
            continue
        seen.add(sym.shape)
        entries.append(sym)
    if not entries:
        return None

    cat = ET.SubElement(root, "ShapeCatalogue", Name=name)
    counters: dict[str, int] = {}
    for sym in entries:
        prefix = SHAPE_ID_PREFIX.get(sym.element, "Shape")
        counters[prefix] = counters.get(prefix, 0) + 1
        el = ET.SubElement(cat, sym.element,
                           ID=f"{prefix}-{counters[prefix]}",
                           ComponentName=sym.shape)
        if sym.iso_symbol:
            box = ET.SubElement(el, "GenericAttributes",
                                Set="DexpiAttributes", Number="1")
            ET.SubElement(box, "GenericAttribute",
                          Name="SymbolRegistrationNumberAssignmentClass",
                          AttributeURI=SYMBOL_REGISTRATION_URI,
                          Format="string", Value=sym.iso_symbol)
        for prim in sym.geometry:
            if prim["type"] == "polyline":
                # A filled outline is a <Shape>, which is what the DEXPI
                # training files use for arrowheads and flaps; a PolyLine
                # has no way to be solid.
                filled = prim.get("fill")
                attrs = {"NumPoints": str(len(prim["points"]))}
                if filled:
                    attrs["Filled"] = "Solid"
                pl = ET.SubElement(el, "Shape" if filled else "PolyLine",
                                   **attrs)
                _presentation(pl, prim.get("width", 0.25), filled)
                for x, y in prim["points"]:
                    ET.SubElement(pl, "Coordinate", X=f"{x:g}", Y=f"{y:g}")
            elif prim["type"] == "circle":
                _circle(el, prim)
            elif prim["type"] == "text":
                tx, ty = prim["at"]
                h = prim.get("height", 3.5)
                txt = ET.SubElement(el, "Text", String=prim["text"],
                                    Font="Arial", Justification="CenterCenter",
                                    Height=f"{h:g}", Width="0", TextAngle="0")
                _presentation(txt, prim.get("width", 0.25), None)
                pos = ET.SubElement(txt, "Position")
                ET.SubElement(pos, "Location", X=f"{tx:g}", Y=f"{ty:g}", Z="0")
                ET.SubElement(pos, "Axis", X="0", Y="0", Z="1")
                ET.SubElement(pos, "Reference", X="1", Y="0", Z="0")
            else:
                tc = ET.SubElement(el, "TrimmedCurve",
                                   StartAngle=f"{prim['start']:g}",
                                   EndAngle=f"{prim['end']:g}")
                _circle(tc, {k: v for k, v in prim.items() if k != "fill"})
    return cat
