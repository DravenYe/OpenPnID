#!/usr/bin/env python
"""Draw the 43 equipment symbols DEXPI 2.0.1 has and OpenPnID did not.

Run once; the output is 43 files in `openpnid/symbols/`, which are the record
from then on. It only creates files that do not exist, and most of these
have since been redrawn to ISO 10628-2 Table 2 by `make_iso_symbols.py`,
which also gave them their registration numbers — so what follows describes
the first drawing, not the current one, for any class listed there. Kept in the repo because it shows how the shapes were arrived
at — a reviewer can read the intent here rather than reverse-engineer
coordinates out of JSON.

**Provenance.** The geometry is drawn here, by OpenPnID, following the common
P&ID conventions of ISO 10628 (shape families: rectangles for solids-handling
machines, circles for rotating machines, the 60-degree hopper, the inclined
belt) on a 2.5 mm grid, at the size of the equipment symbols already in the
library. It is *not* traced from ISO 10628 and no ISO registration number is
claimed: `iso_symbol` stays null for all 43. Writing a registration number we
have not checked against the standard's own drawing would be a citation
nobody verified, which is how the RDL URIs went wrong before.

The RDL URI is a different matter: that one is read out of the DEXPI 2.0.1
specification, where each class prints its own, so it is exact.

Letters inside a circle (M for motor, G for generator, T for turbine) are how
ISO 10628 separates drivers that are otherwise the same circle. They need the
`text` geometry primitive, which Proteus supports and the official reference
files use.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SYMBOLS = ROOT / "openpnid" / "symbols"
sys.path.insert(0, str(ROOT / "tools"))

OUTLINE, DETAIL = 0.35, 0.25
SOURCE = ("OpenPnID 自绘。几何按 ISO 10628 常见画法在 2.5 mm 网格上绘制，"
          "未描摹标准图样，因此不声明 ISO 登记号（iso_symbol 为 null）。"
          "RDL URI 取自 DEXPI Specification 2.0 正文（该类页上印的 RDL 行），"
          "这是 DEXPI 自己声明的标识符。")


# --- primitives -------------------------------------------------------------

def box(w: float, h: float, width: float = OUTLINE) -> dict:
    x, y = w / 2, h / 2
    return {"type": "polyline", "width": width,
            "points": [[-x, -y], [x, -y], [x, y], [-x, y], [-x, -y]]}


def line(*pts, width: float = DETAIL) -> dict:
    return {"type": "polyline", "points": [list(p) for p in pts],
            "width": width}


def circle(cx: float, cy: float, r: float, width: float = OUTLINE,
           fill: str | None = None) -> dict:
    p = {"type": "circle", "center": [cx, cy], "radius": r, "width": width}
    if fill:
        p["fill"] = fill
    return p


def text(s: str, cy: float = 0.0, h: float = 6.0, cx: float = 0.0) -> dict:
    return {"type": "text", "at": [cx, cy], "text": s, "height": h}


def hopper(w: float, top: float, waist: float, tip: float) -> dict:
    """The 60-degree hopper under a bin — ISO 10628 draws solids outlets so."""
    x = w / 2
    return {"type": "polyline", "width": OUTLINE,
            "points": [[-x, top], [x, top], [x, waist], [0, tip],
                       [-x, waist], [-x, top]]}


def zigzag(x0: float, x1: float, y: float, n: int = 4,
           amp: float = 1.5) -> dict:
    """A sine, as a polyline — the IEC mark for alternating current."""
    step = (x1 - x0) / (n * 2)
    pts = [[x0, y]]
    for i in range(n * 2):
        pts.append([round(x0 + step * (i + 1), 3),
                    round(y + (amp if i % 2 == 0 else -amp), 3)])
    pts.append([x1, y])
    return {"type": "polyline", "points": pts, "width": DETAIL}


def port(name: str, side: str, dx: float, dy: float) -> dict:
    return {"name": name, "side": side, "dx": dx, "dy": dy}


IN_OUT_H = [port("in", "west", -10, 0), port("out", "east", 10, 0)]
TOP_BOTTOM = [port("in", "north", 0, 10), port("out", "south", 0, -10)]

SHEET = ["Ident", "Service", "Material", "Type"]
SHEET_P = SHEET + ["DesignP", "DesignT"]
SHEET_DRIVE = ["Ident", "Service", "Type", "Power", "Speed"]
SHEET_SOLIDS = ["Ident", "Service", "Material", "Type", "Capacity"]


def driver(letter: str, r: float = 9.0) -> list[dict]:
    """A rotating machine: the circle, and the letter that says which."""
    return [circle(0, 0, r), text(letter, 0, r * 0.95)]


# --- the 43 -----------------------------------------------------------------
# (dexpi_class, 中文名, geometry, ports, datasheet)

def _defs():
    d = []

    # --- drivers: circle + ISO letter ---------------------------------------
    for cls, cn, letter in (
            ("AlternatingCurrentMotor", "交流电动机", "M"),
            ("DirectCurrentMotor", "直流电动机", "M"),
            ("AlternatingCurrentGenerator", "交流发电机", "G"),
            ("DirectCurrentGenerator", "直流发电机", "G")):
        geo = driver(letter)
        # IEC current-type mark under the letter: a sine for AC, a bar over
        # a shorter bar for DC. Without it the four are one symbol.
        if cls.startswith("Alternating"):
            geo.append(zigzag(-4.5, 4.5, -5.0, n=2, amp=1.0))
        else:
            geo += [line((-4.5, -4.5), (4.5, -4.5)),
                    line((-3.0, -6.0), (3.0, -6.0))]
        d.append((cls, cn, geo, [port("shaft", "east", 9, 0)], SHEET_DRIVE))

    d.append(("CombustionEngine", "内燃机",
              driver("E") + [line((-4.5, -5.0), (4.5, -5.0))],
              [port("shaft", "east", 9, 0),
               port("fuel", "west", -9, 0)], SHEET_DRIVE))
    # A turbine is the widening trapezoid. An earlier draft drew the driver
    # circle over it as well and the two read as one smudge.
    d.append(("GasTurbine", "燃气透平",
              [line((-9, 5), (-9, -5), (9, -8), (9, 8), (-9, 5),
                    width=OUTLINE), text("T", 0, 5.5)],
              [port("in", "west", -9, 5), port("out", "east", 9, 8),
               port("shaft", "south", 0, -6.5)], SHEET_DRIVE))
    d.append(("SteamTurbine", "汽轮机",
              [line((-9, 5), (-9, -5), (9, -8), (9, 8), (-9, 5),
                    width=OUTLINE), text("T", 0, 5.5),
               line((-6, -7.5), (6, -7.5))],
              [port("steam", "west", -9, 5), port("exhaust", "east", 9, 8),
               port("shaft", "south", 0, -7.5)], SHEET_DRIVE))

    # --- weighing: a bin on a scale -----------------------------------------
    for cls, cn, mark in (("BatchWeigher", "间歇计量秤", "B"),
                          ("ContinuousWeigher", "连续计量秤", "C")):
        d.append((cls, cn,
                  [hopper(20, 10, -2.5, -10),
                   line((-12.5, -12.5), (12.5, -12.5), width=OUTLINE),
                   line((-5, -10), (-5, -12.5)), line((5, -10), (5, -12.5)),
                   text(mark, 2.5, 5.0)],
                  [port("in", "north", 0, 10), port("out", "south", 0, -10)],
                  SHEET_SOLIDS))

    # --- dryers --------------------------------------------------------------
    d.append(("ConvectionDryer", "对流干燥器",
              [box(30, 17.5),
               zigzag(-11, 11, 3.5, n=3, amp=1.5),
               zigzag(-11, 11, -3.5, n=3, amp=1.5)],
              [port("in", "west", -15, 0), port("out", "east", 15, 0),
               port("air", "south", 0, -8.75), port("vent", "north", 0, 8.75)],
              SHEET_SOLIDS))
    d.append(("HeatedSurfaceDryer", "接触式干燥器",
              [box(30, 17.5),
               line((-11, 2.5), (11, 2.5), width=OUTLINE),
               line((-11, -2.5), (11, -2.5), width=OUTLINE),
               line((-11, -7.0), (11, -7.0), width=OUTLINE)],
              [port("in", "west", -15, 0), port("out", "east", 15, 0),
               port("heat", "south", 0, -8.75)], SHEET_SOLIDS))

    # --- solids handling -----------------------------------------------------
    d.append(("Conveyor", "输送机",
              [line((-15, -5), (15, 5), width=OUTLINE),
               line((-15, -10), (15, 0), width=OUTLINE),
               circle(-15, -7.5, 2.5, DETAIL), circle(15, 2.5, 2.5, DETAIL)],
              [port("in", "west", -15, -5), port("out", "east", 15, 5)],
              SHEET_SOLIDS))
    d.append(("Feeder", "给料机",
              [hopper(20, 10, 0, -7.5),
               line((-10, -10), (10, -10), width=OUTLINE),
               line((-7.5, -7.5), (-7.5, -10)), line((7.5, -7.5), (7.5, -10))],
              [port("in", "north", 0, 10), port("out", "south", 0, -10)],
              SHEET_SOLIDS))
    # Jaws springing from the side walls. Drawn free-floating they met in
    # the middle and read as an X, which is RotaryMixer's mark.
    d.append(("Crusher", "破碎机",
              [box(25, 20),
               line((-12.5, 8), (-2.5, -2), (-12.5, -8), width=OUTLINE),
               line((12.5, 8), (2.5, -2), (12.5, -8), width=OUTLINE)],
              TOP_BOTTOM, SHEET_SOLIDS))
    d.append(("Grinder", "研磨机",
              [box(25, 20), circle(0, 0, 6.5, OUTLINE),
               line((-6.5, 0), (6.5, 0)), line((0, -6.5), (0, 6.5))],
              TOP_BOTTOM, SHEET_SOLIDS))
    d.append(("Kneader", "捏合机",
              [box(25, 17.5), circle(-5, -1, 5, DETAIL),
               circle(5, -1, 5, DETAIL),
               line((-12.5, 8.75), (12.5, 8.75), width=OUTLINE)],
              [port("in", "north", 0, 8.75), port("out", "south", 0, -8.75)],
              SHEET_SOLIDS))
    d.append(("Lift", "提升机",
              [box(15, 32.5),
               line((0, 14), (0, -14)),
               line((-4, 9), (4, 9)), line((-4, 0), (4, 0)),
               line((-4, -9), (4, -9))],
              [port("in", "south", 0, -16.25), port("out", "north", 0, 16.25)],
              SHEET_SOLIDS))

    # --- separators ----------------------------------------------------------
    d.append(("GravitationalSeparator", "重力分离器",
              [box(30, 17.5), line((-15, -2.5), (15, -2.5), width=DETAIL)],
              [port("in", "west", -15, 2.5),
               port("light", "east", 15, 5), port("heavy", "south", 0, -8.75)],
              SHEET_P))
    d.append(("MechanicalSeparator", "机械分离器",
              [box(25, 20), circle(0, 2.5, 6, DETAIL),
               line((-6, -6), (6, -6), width=DETAIL)],
              [port("in", "west", -12.5, 5), port("out", "east", 12.5, 5),
               port("solids", "south", 0, -10)], SHEET_P))
    d.append(("ElectricalSeparator", "电除尘器",
              [box(25, 25),
               line((-7.5, 10), (-7.5, -10)), line((0, 10), (0, -10)),
               line((7.5, 10), (7.5, -10)), text("E", 0, 4.0, cx=-10.0)],
              [port("in", "west", -12.5, 5), port("out", "east", 12.5, 5),
               port("dust", "south", 0, -12.5)], SHEET_P))
    d.append(("ScrubbingSeparator", "洗涤分离器",
              [box(20, 30),
               line((-10, 7.5), (10, 7.5), width=DETAIL),
               line((-10, -2.5), (10, -2.5), width=DETAIL),
               line((-4, 13), (-4, 9)), line((0, 13), (0, 9)),
               line((4, 13), (4, 9))],
              [port("gas_in", "west", -10, -8), port("gas_out", "north", 0, 15),
               port("wash", "east", 10, 12), port("drain", "south", 0, -15)],
              SHEET_P))

    # --- centrifuges ---------------------------------------------------------
    for cls, cn, inner in (("FilteringCentrifuge", "过滤离心机", True),
                           ("SedimentalCentrifuge", "沉降离心机", False)):
        geo = [circle(0, 0, 11, OUTLINE), circle(0, 0, 7, DETAIL)]
        geo.append(line((-7, 0), (7, 0)) if inner
                   else circle(0, 0, 3, DETAIL, fill="stroke"))
        d.append((cls, cn, geo,
                  [port("in", "north", 0, 11), port("liquid", "east", 11, 0),
                   port("solids", "south", 0, -11)], SHEET_P))

    # --- sieves --------------------------------------------------------------
    d.append(("StationarySieve", "固定筛",
              [box(27.5, 15),
               line((-13.75, 0), (13.75, 0), width=OUTLINE),
               line((-8, 0), (-8, -7.5)), line((0, 0), (0, -7.5)),
               line((8, 0), (8, -7.5))],
              [port("in", "north", 0, 7.5), port("over", "east", 13.75, 2.5),
               port("under", "south", 0, -7.5)], SHEET_SOLIDS + ["MeshSize"]))
    d.append(("VibratingSieve", "振动筛",
              [box(27.5, 15),
               line((-13.75, 0), (13.75, 0), width=OUTLINE),
               zigzag(-10, 10, -4.5, n=3, amp=1.2)],
              [port("in", "north", 0, 7.5), port("over", "east", 13.75, 2.5),
               port("under", "south", 0, -7.5)], SHEET_SOLIDS + ["MeshSize"]))
    d.append(("RevolvingSieve", "回转筛",
              [circle(0, 0, 11, OUTLINE), circle(0, 0, 6.5, DETAIL),
               line((-11, 0), (-6.5, 0)), line((11, 0), (6.5, 0)),
               line((0, 11), (0, 6.5)), line((0, -11), (0, -6.5))],
              [port("in", "west", -11, 0), port("over", "east", 11, 0),
               port("under", "south", 0, -11)], SHEET_SOLIDS + ["MeshSize"]))

    # --- agglomerators -------------------------------------------------------
    d.append(("RotatingPressureAgglomerator", "对辊压球机",
              [box(25, 20), circle(-5.5, 0, 5, DETAIL),
               circle(5.5, 0, 5, DETAIL)],
              TOP_BOTTOM, SHEET_SOLIDS))
    d.append(("ReciprocatingPressureAgglomerator", "冲压成型机",
              [box(25, 20),
               line((-8, 8), (-8, 1), (8, 1), (8, 8), width=OUTLINE),
               line((0, 8), (0, 12)), line((-8, -5), (8, -5), width=OUTLINE)],
              TOP_BOTTOM, SHEET_SOLIDS))
    d.append(("RotatingGrowthAgglomerator", "圆盘造粒机",
              [circle(0, 0, 11, OUTLINE), circle(0, 0, 5, DETAIL),
               line((-11, -7.5), (11, -7.5))],
              [port("in", "north", 0, 11), port("out", "south", 0, -11)],
              SHEET_SOLIDS))

    # --- extruders / mixers --------------------------------------------------
    d.append(("RotatingExtruder", "螺杆挤出机",
              [box(32.5, 12.5),
               line((-14, 0), (-10, 4), (-6, 0), (-2, 4), (2, 0), (6, 4),
                    (10, 0)),
               hopper(9, 12.5, 6.25, 6.25)],
              [port("in", "north", 0, 12.5), port("out", "east", 16.25, 0)],
              SHEET_SOLIDS))
    d.append(("ReciprocatingExtruder", "柱塞挤出机",
              [box(32.5, 12.5),
               line((-14, 3), (2, 3), (2, -3), (-14, -3), (-14, 3),
                    width=OUTLINE),
               line((-14, 0), (-18, 0), width=OUTLINE)],
              [port("in", "north", 0, 6.25), port("out", "east", 16.25, 0)],
              SHEET_SOLIDS))
    d.append(("RotaryMixer", "回转混合机",
              [circle(0, 0, 10, OUTLINE),
               line((-7, -7), (7, 7)), line((-7, 7), (7, -7))],
              [port("in", "north", 0, 10), port("out", "south", 0, -10)],
              SHEET_SOLIDS))

    # --- transport -----------------------------------------------------------
    d.append(("Truck", "汽车槽车",
              [line((-17.5, -2.5), (-17.5, 5), (-10, 5), (-7.5, 10),
                    (17.5, 10), (17.5, -2.5), (-17.5, -2.5), width=OUTLINE),
               circle(-11, -5, 2.5, DETAIL), circle(12, -5, 2.5, DETAIL)],
              [port("out", "east", 17.5, 2.5)], SHEET_P))
    d.append(("ForkliftTruck", "叉车",
              [line((-12.5, -2.5), (-12.5, 7.5), (0, 7.5), (0, -2.5),
                    (-12.5, -2.5), width=OUTLINE),
               line((5, 12.5), (5, -7.5), width=OUTLINE),      # the mast
               line((5, -7.5), (12.5, -7.5), width=OUTLINE),   # the forks
               line((5, -2.5), (10, -2.5), width=OUTLINE),
               circle(-9, -5, 2.5, DETAIL), circle(-3, -5, 2.5, DETAIL)],
              [port("load", "east", 12.5, -7.5)], SHEET))
    d.append(("RailWaggon", "铁路槽车",
              [line((-17.5, 0), (-17.5, 7.5), (17.5, 7.5), (17.5, 0),
                    (-17.5, 0), width=OUTLINE),
               line((-20, -2.5), (20, -2.5), width=OUTLINE),
               circle(-12, -5, 2.5, DETAIL), circle(-7, -5, 2.5, DETAIL),
               circle(7, -5, 2.5, DETAIL), circle(12, -5, 2.5, DETAIL)],
              [port("out", "east", 17.5, 3.75)], SHEET_P))
    d.append(("Ship", "船舶",
              [line((-20, 5), (20, 5), (15, -5), (-15, -5), (-20, 5),
                    width=OUTLINE),
               line((-7.5, 5), (-7.5, 12.5), (2.5, 12.5), (2.5, 5),
                    width=OUTLINE)],
              [port("out", "east", 20, 5)], SHEET_P))
    d.append(("TransportableContainer", "可移动容器",
              [box(25, 20),
               line((-12.5, 6.5), (12.5, 6.5), width=DETAIL),
               line((-12.5, -6.5), (12.5, -6.5), width=DETAIL)],
              [port("in", "north", 0, 10), port("out", "south", 0, -10)],
              SHEET_P))
    d.append(("LoadingUnloadingSystem", "装卸设施",
              [line((-12.5, -10), (-12.5, 12.5), (7.5, 12.5), width=OUTLINE),
               line((7.5, 12.5), (7.5, 2.5), width=OUTLINE),
               line((-17.5, -10), (-7.5, -10), width=OUTLINE),
               circle(7.5, 0, 2.5, DETAIL)],
              [port("in", "west", -17.5, -10), port("out", "south", 7.5, -2.5)],
              SHEET_P))
    d.append(("PackagingSystem", "包装设备",
              [box(30, 20),
               line((-9, 10), (-9, -10)), line((3, 10), (3, -10)),
               line((-15, -3), (15, -3), width=DETAIL)],
              [port("in", "west", -15, 5), port("out", "east", 15, 5)],
              SHEET_SOLIDS))

    # --- the rest ------------------------------------------------------------
    d.append(("AirEjector", "空气喷射器",
              [line((-12.5, 5), (-2.5, 1.5), (12.5, 1.5), (12.5, -1.5),
                    (-2.5, -1.5), (-12.5, -5), (-12.5, 5), width=OUTLINE),
               line((-2.5, 9), (-2.5, 1.5), width=OUTLINE),
               line((-6, 9), (1, 9), width=OUTLINE)],
              [port("suction", "west", -12.5, 0),
               port("motive", "north", -2.5, 9),
               port("out", "east", 12.5, 0)], SHEET_P))
    d.append(("Burner", "燃烧器",
              [line((-12.5, 4), (0, 4), (10, 1.5), (10, -1.5), (0, -4),
                    (-12.5, -4), (-12.5, 4), width=OUTLINE),
               line((12.5, 5), (10, 0), (12.5, -5), width=DETAIL)],
              [port("fuel", "west", -12.5, 0), port("air", "south", -6, -4)],
              ["Ident", "Service", "Type", "Fluid", "Duty"]))
    d.append(("SprayCooler", "喷淋冷却器",
              [box(20, 30),
               line((-6, 10), (-6, 6)), line((0, 10), (0, 6)),
               line((6, 10), (6, 6)),
               line((-10, 12.5), (10, 12.5), width=DETAIL),
               line((-10, -7.5), (10, -7.5), width=DETAIL)],
              [port("gas_in", "west", -10, -2.5),
               port("gas_out", "north", 0, 15),
               port("water", "east", 10, 12.5),
               port("drain", "south", 0, -15)], SHEET_P))
    d.append(("ThinFilmEvaporator", "薄膜蒸发器",
              [box(15, 35),
               line((0, 15), (0, -15), width=DETAIL),
               line((-4, 11), (4, 11)), line((-4, 3), (4, 3)),
               line((-4, -5), (4, -5))],
              [port("in", "north", 0, 17.5), port("vapour", "east", 7.5, 12),
               port("out", "south", 0, -17.5),
               port("heat", "west", -7.5, -5)], SHEET_P + ["Duty"]))
    return d


def _shape_name(cls: str) -> str:
    out = []
    for i, ch in enumerate(cls):
        if ch.isupper() and i and not cls[i - 1].isupper():
            out.append("_")
        out.append(ch.upper())
    return "".join(out) + "_SHAPE"


def main() -> int:
    from spec_rdl import table as spec_rdl

    rdl = spec_rdl()
    defs = _defs()
    names = [c for c, *_ in defs]
    assert len(names) == len(set(names)), "同一个类写了两遍"

    written = 0
    for cls, label, geometry, ports, sheet in defs:
        path = SYMBOLS / f"{cls}.json"
        if path.exists():
            print(f"  已存在，跳过 {cls}")
            continue
        uri = rdl.get(cls)
        if uri is None:
            print(f"  !! 规范里没有 {cls} 的 RDL，不写", file=sys.stderr)
            continue
        path.write_text(json.dumps({
            "key": cls,
            "shape": _shape_name(cls),
            "element": "Equipment",
            "dexpi_class": cls,
            "kind": "equipment",
            "rdl": uri,
            "iso_symbol": None,
            "label": label,
            "role": "energy",
            "scale": 1.0,
            "datasheet": sheet,
            "ports": ports,
            "geometry": geometry,
            "rdl_verified": True,
            "source": SOURCE,
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        written += 1
    print(f"写了 {written} 个，共定义 {len(defs)} 个")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
