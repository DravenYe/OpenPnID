#!/usr/bin/env python
"""Seed openpnid/symbols/ from the DEXPI C01 reference P&ID ShapeCatalogue.

C01 (`C01V04-VER.EX01.xml`, DEXPI TrainingTestCases) is CC BY 4.0. Its
`<ShapeCatalogue>` holds 24 symbols drawn with three primitives only —
PolyLine, Circle, TrimmedCurve — on a 2.5 mm grid. Each carries the ISO 10628
symbol registration number it realises, which is what we cite; the geometry
travels with the file, the ISO drawing itself does not.

Run once to (re)generate the JSON symbol library:

    PYTHONPATH=. python tools/extract_c01_shapes.py

Anything hand-tuned afterwards lives in META below, not in the JSON, so the
extraction stays reproducible.
"""
from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

# The copy that comes with the tool (CC BY 4.0, see openpnid/samples/README.md).
C01 = Path(__file__).resolve().parent.parent / "openpnid" / "samples" / "C01V04-VER.EX01.xml"

OUT = Path(__file__).resolve().parent.parent / "openpnid" / "symbols"

SOURCE = "DEXPI C01 reference P&ID (TrainingTestCases), CC BY 4.0, DEXPI e.V."

PCA = "http://data.posccaesar.org/rdl/"
SB = "http://sandbox.dexpi.org/rdl/"


def P(name, side, dx, dy, nozzle_class=None):
    p = {"name": name, "side": side, "dx": dx, "dy": dy}
    if nozzle_class:
        p["nozzle_class"] = nozzle_class
    return p


# key -> how the C01 shape is bound into our placeable catalogue.
# `key` is what Drawing.place() takes; `dexpi_class` is what goes in the XML.
META: dict[str, dict] = {
    "CENTRIFUGAL_PUMP_SHAPE": dict(
        key="CentrifugalPump", dexpi_class="CentrifugalPump",
        kind="equipment", rdl=PCA + "RDS416834", label="离心泵", role="energy",
        datasheet=["Ident", "Service", "Type", "Fluid", "DesignP", "DesignT",
                   "Material", "Spare"],
        ports=[P("suction", "west", -7.5, 0), P("discharge", "east", 7.5, 0),
               P("drain", "south", 0, -7.5)],
    ),
    "RECIPROCATING_PUMP_SHAPE": dict(
        key="ReciprocatingPump", dexpi_class="ReciprocatingPump",
        kind="equipment", rdl=PCA + "RDS416969", label="往复泵", role="energy",
        datasheet=["Ident", "Service", "Type", "Fluid", "DesignP", "DesignT",
                   "Material"],
        ports=[P("suction", "west", -7.5, 0), P("discharge", "east", 7.5, 0)],
    ),
    "VESSEL_WITH_DISHED_HEADS_SHAPE": dict(
        key="Tank", dexpi_class="Tank",
        kind="equipment", rdl=PCA + "RDS445139", label="罐 Tank", role="energy",
        datasheet=["Ident", "Service", "Fluid", "DesignP", "DesignT",
                   "Volume", "Material"],
        ports=[P("in", "west", -10, 7.5), P("out", "east", 10, -7.5)],
        also=[dict(
            key="StorageTank", label="储罐",
            ports=[P("in", "west", -10, 7.5), P("out", "east", 10, -7.5),
                   P("n2", "north", -7.5, 15), P("vent", "north", 7.5, 15),
                   P("manhole", "north", 0, 15, nozzle_class="AccessNozzle"),
                   P("drain", "south", 0, -15)],
        )],
    ),
    "PLATE_TYPE_HEAT_EXCHANGER_SHAPE": dict(
        key="PlateHeatExchanger", dexpi_class="PlateHeatExchanger",
        kind="equipment", rdl=SB + "PlateHeatExchanger", label="板式换热器",
        role="energy",
        datasheet=["Ident", "Service", "Type", "DesignP", "DesignT",
                   "Material"],
        ports=[P("hot_in", "west", -15, 2.5), P("hot_out", "east", 15, 2.5),
               P("cold_in", "east", 15, -2.5), P("cold_out", "west", -15, -2.5)],
    ),
    "FLOATING_HEAD_TUBE_BUNDLE_HEAT_EXCHANGER_SHAPE": dict(
        key="TubularHeatExchanger", dexpi_class="TubularHeatExchanger",
        kind="equipment", rdl=PCA + "RDS13971182", label="管壳换热器",
        role="energy",
        datasheet=["Ident", "Service", "Type", "TubeSide", "ShellSide",
                   "DesignP", "DesignT", "Material"],
        ports=[P("tube_in", "west", -17.5, 0), P("tube_out", "east", 17.5, 0),
               P("shell_in", "south", 0, -5), P("shell_out", "north", 0, 5)],
    ),
    "BALL_VALVE_SHAPE": dict(
        key="BallValve", dexpi_class="BallValve",
        kind="piping_component", rdl=PCA + "RDS416654", label="球阀",
        role="isolatable",
        datasheet=["Ident", "Service", "Size", "PipingClass", "Material"],
        ports=[P("in", "west", -5, 0), P("out", "east", 5, 0)],
    ),
    "GLOBE_VALVE_SHAPE": dict(
        key="GlobeValve", dexpi_class="GlobeValve",
        kind="piping_component", rdl=PCA + "RDS416204", label="截止阀/调节阀",
        role="control",
        datasheet=["Ident", "Service", "Type", "FailPosition", "Loop",
                   "Size"],
        ports=[P("in", "west", -5, 0), P("out", "east", 5, 0)],
    ),
    "SWING_CHECK_VALVE_SHAPE": dict(
        key="SwingCheckValve", dexpi_class="SwingCheckValve",
        kind="piping_component", rdl=PCA + "RDS610424", label="止回阀",
        role="check",
        datasheet=["Ident", "Type", "Size"],
        ports=[P("in", "west", -5, 0), P("out", "east", 5, 0)],
    ),
    "BUTTERFLY_VALVE_SHAPE": dict(
        key="ButterflyValve", dexpi_class="ButterflyValve",
        kind="piping_component", rdl=PCA + "RDS416609", label="蝶阀",
        role="isolatable",
        datasheet=["Ident", "Service", "Size", "PipingClass", "Material"],
        ports=[P("in", "west", -5, 0), P("out", "east", 5, 0)],
    ),
    # C01 把这个**角式**几何挂在了直通类 SpringLoadedGlobeSafetyValve 上。
    # 几何没错，类名错了：进口朝下、出口朝东，就是角式。这里归到正确的类；
    # 直通式另有手绘符号，见 openpnid/symbols/SpringLoadedGlobeSafetyValve.json。
    "ANGLE_SAFETY_VALVE_SPRING_LOADED_SHAPE": dict(
        key="SpringLoadedAngleGlobeSafetyValve",
        dexpi_class="SpringLoadedAngleGlobeSafetyValve",
        kind="piping_component",
        rdl=SB + "SpringLoadedAngleGlobeSafetyValve",
        label="角式弹簧安全阀", role="relief",
        datasheet=["Ident", "Service", "SetPressure", "Size", "Discharge"],
        ports=[P("in", "south", 0, -5), P("out", "east", 5, 0)],
    ),
    "BLIND_COVER_SHAPE": dict(
        key="BlindFlange", dexpi_class="BlindFlange",
        kind="piping_component", rdl=PCA + "RDS414719", label="盲法兰",
        role="other", datasheet=["Ident", "Size"],
        ports=[P("in", "west", 0, 0)],
    ),
    "REDUCER_GENERAL_SHAPE": dict(
        key="PipeReducer", dexpi_class="PipeReducer",
        kind="piping_component", rdl=PCA + "RDS416294", label="异径管",
        role="other", datasheet=["Ident", "SizeIn", "SizeOut"],
        ports=[P("in", "west", -5, 0), P("out", "east", 5, 0)],
    ),
    "CONTROLLED_ACTUATOR_SHAPE": dict(
        key="ControlledActuator", dexpi_class="ControlledActuator",
        kind="actuator", rdl=SB + "ControlledActuator", label="执行机构",
        role="instrument", datasheet=["Ident", "Loop", "FailPosition"],
        ports=[], piped=False,
        # C01 draws the actuator to the right of its attach point. Stand it up
        # and shift it so the body sits at the item origin and the stem reaches
        # down to the valve; Drawing.actuate() places it 13.5 mm above.
        rotate=90, translate=[0, -13.5],
    ),
    "ARROW_FOR_INLET_OF_ESSENTIAL_SUBSTANCES_SHAPE": dict(
        key="FlowInPipeOffPageConnector",
        dexpi_class="FlowInPipeOffPageConnector",
        kind="off_page", rdl=SB + "FlowInPipeOffPageConnector", label="跨页进入",
        role="energy", datasheet=["Ident", "Service", "Fluid"],
        ports=[P("out", "east", 0, 0)],
    ),
    "ARROW_FOR_OUTLET_OF_ESSENTIAL_SUBSTANCES_SHAPE": dict(
        key="FlowOutPipeOffPageConnector",
        dexpi_class="FlowOutPipeOffPageConnector",
        kind="off_page", rdl=SB + "FlowOutPipeOffPageConnector", label="跨页离开",
        role="energy", datasheet=["Ident", "Service", "Fluid"],
        ports=[P("in", "west", 0, 0)],
    ),
}

# Shapes we keep in the library as drawable decoration but that are not
# placeable plant items in v1.
# 不再取 C01 的几何：这两个仪表泡改成了自绘的正圆（tools/make_bubble_symbols.py）。
OWN_DRAWN = {"instrumentation_bubble_shape_field", "instrumentation_bubble_shape_central"}

ANNOTATIONS = {
    "NOZZLE_SHAPE": "管嘴",
    "MANHOLE_SHAPE": "人孔",
    "T_TYPE_CONNECTION_SHAPE": "三通接点",
    "PIPING_INSULATED_SHAPE": "保温标记",
    "SLOPE_SHAPE": "坡度标记",
    "DIRECTION_OF_FLOW_SHAPE_FOR_PRIMARY_SEGMENT": "流向箭头（主管段）",
    "DIRECTION_OF_FLOW_SHAPE_FOR_SECONDARY_SEGMENT": "流向箭头（支管段）",
    "INSTRUMENTATION_BUBBLE_SHAPE_FIELD": "仪表泡（现场）",
    "INSTRUMENTATION_BUBBLE_SHAPE_CENTRAL": "仪表泡（控制室）",
}

# Placeable items with no drawn symbol of their own: the connecting process
# lines form them. Kept out of the ShapeCatalogue on purpose.
GEOMETRYLESS = {
    "PipeTee": dict(
        key="PipeTee", dexpi_class="PipeTee", kind="piping_component",
        rdl=PCA + "RDS427724", label="三通/四通节点", role="other",
        # 没有 iso_symbol：三通不画符号，也就没有 Shape 可挂登记号。这里
        # 一度写着 ISO10628:2012-X8069-A —— 不在 C01 里、正好是截止阀
        # X8068 加一，查不到出处。删过一次 JSON 却没删这里，重跑就长回来了。
        datasheet=["Ident", "Size"],
        ports=[P("a", "west", -8, 0), P("b", "east", 8, 0),
               P("c", "north", 0, 8), P("d", "south", 0, -8)],
        geometry=[],
    ),
}


def dump(doc: dict) -> str:
    """JSON with coordinate arrays kept on one line — this file is hand-edited."""
    holes: dict[str, str] = {}

    def stash(value) -> str:
        token = f"@@{len(holes)}@@"
        holes[token] = json.dumps(value)
        return token

    doc = json.loads(json.dumps(doc, ensure_ascii=False))  # deep copy
    for prim in doc.get("geometry") or []:
        for field in ("points", "center"):
            if field in prim:
                prim[field] = stash(prim[field])
    doc["ports"] = [stash(p) for p in doc.get("ports") or []]
    doc["datasheet"] = stash(doc.get("datasheet") or [])
    text = json.dumps(doc, ensure_ascii=False, indent=2)
    for token, inline in holes.items():
        text = text.replace(f'"{token}"', inline)
    return text + "\n"


def _loc(el: ET.Element) -> tuple[float, float]:
    p = el.find("Position/Location")
    if p is None:
        return 0.0, 0.0
    return float(p.get("X")), float(p.get("Y"))


def _weight(el: ET.Element) -> float:
    pres = el.find("Presentation")
    return float(pres.get("LineWeight", 0.25)) if pres is not None else 0.25


def _is_white(el: ET.Element) -> bool:
    pres = el.find("Presentation")
    if pres is None:
        return False
    return all(float(pres.get(c, 0)) > 0.95 for c in "RGB")


def _round(v: float) -> float:
    r = round(v, 4)
    return int(r) if r == int(r) else r


def read_geometry(shape: ET.Element) -> list[dict]:
    out: list[dict] = []
    for el in shape:
        if el.tag == "PolyLine":
            out.append({
                "type": "polyline",
                "points": [[_round(float(c.get("X"))), _round(float(c.get("Y")))]
                           for c in el.findall("Coordinate")],
                "width": _weight(el),
            })
        elif el.tag == "Circle":
            cx, cy = _loc(el)
            prim = {"type": "circle", "center": [_round(cx), _round(cy)],
                    "radius": _round(float(el.get("Radius"))),
                    "width": _weight(el)}
            if el.get("Filled") == "Solid":
                prim["fill"] = "white" if _is_white(el) else "stroke"
            out.append(prim)
        elif el.tag == "TrimmedCurve":
            circ = el.find("Circle")
            cx, cy = _loc(circ)
            out.append({
                "type": "arc", "center": [_round(cx), _round(cy)],
                "radius": _round(float(circ.get("Radius"))),
                "start": _round(float(el.get("StartAngle"))),
                "end": _round(float(el.get("EndAngle"))),
                "width": _weight(circ),
            })
    return out


def rotate(geometry: list[dict], deg: float) -> list[dict]:
    import math
    a = math.radians(deg)
    ca, sa = math.cos(a), math.sin(a)

    def rot(x, y):
        return _round(x * ca - y * sa), _round(x * sa + y * ca)

    out = []
    for g in geometry:
        g = dict(g)
        if g["type"] == "polyline":
            g["points"] = [list(rot(x, y)) for x, y in g["points"]]
        else:
            g["center"] = list(rot(*g["center"]))
            if g["type"] == "arc":
                g["start"] = _round((g["start"] + deg) % 360)
                g["end"] = _round((g["end"] + deg) % 360)
        out.append(g)
    return out


def translate(geometry: list[dict], dx: float, dy: float) -> list[dict]:
    out = []
    for g in geometry:
        g = dict(g)
        if g["type"] == "polyline":
            g["points"] = [[_round(x + dx), _round(y + dy)] for x, y in g["points"]]
        else:
            cx, cy = g["center"]
            g["center"] = [_round(cx + dx), _round(cy + dy)]
        out.append(g)
    return out


def iso_number(shape: ET.Element) -> str | None:
    for ga in shape.iter("GenericAttribute"):
        if ga.get("Name", "").startswith("SymbolRegistrationNumber"):
            return ga.get("Value") or None
    return None


# 人工整理过、不能被重跑冲掉的字段。几何和管嘴来自参考图，重跑应当更新；
# 出处说明、RDL、登记号、中文名是后来补的，重跑不该把它们打回原形。
# 这不是假设：一次 `--help`（脚本不认这个参数，于是直接跑了）把 16 个文件
# 的 source 冲掉，还把删掉的假登记号写了回来。
CURATED = ("source", "rdl", "rdl_verified", "iso_symbol", "label",
           "role", "datasheet")


def _redrawn() -> set[str]:
    """Symbols `make_iso_symbols.py` has redrawn to ISO 10628-2 Table 2.

    Those files have a new owner. C01 is not always the standard: its
    butterfly valve has no stem and carries X8130, a number Table 2 does not
    contain, where the standard draws the stem and registers X8075. Letting
    this extractor write C01's geometry back while the curated number stays
    put produced exactly that — Table 2's number on C01's drawing.
    """
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from make_iso_symbols import TABLE
    return {entry.cls for entry in TABLE}


def _write(path: Path, doc: dict, force: bool) -> int:
    """写一个符号文件，保留已有文件里人工整理过的字段。"""
    if (doc.get("dexpi_class") or doc.get("key")) in _redrawn():
        return 0
    if path.exists():
        old = json.loads(path.read_text(encoding="utf-8"))
        if not force:
            for k in CURATED:
                if k in old:
                    doc[k] = old[k]
        if json.loads(dump(doc)) == old:
            return 0
    path.write_text(dump(doc), encoding="utf-8")
    print(f"  wrote {path.name}")
    return 1


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--force", action="store_true",
                    help="连人工整理过的字段一起覆盖（出处、RDL、登记号、中文名）")
    args = ap.parse_args()
    if not C01.exists():
        print(f"C01 not found: {C01}", file=sys.stderr)
        return 1
    root = ET.parse(C01).getroot()
    OUT.mkdir(parents=True, exist_ok=True)

    written = 0
    for shape in root.find("ShapeCatalogue"):
        name = shape.get("ComponentName")
        geometry = read_geometry(shape)
        iso = iso_number(shape)
        meta = META.get(name)

        if name.lower().removesuffix("_shape") in OWN_DRAWN:
            continue             # 自绘的，见 make_bubble_symbols.py
        if meta is None:
            if name not in ANNOTATIONS:
                print(f"  skip (unmapped): {name}")
                continue
            records = [dict(key=name.lower().removesuffix("_shape"),
                            dexpi_class=None, kind="annotation",
                            rdl=None, label=ANNOTATIONS[name], role="other",
                            datasheet=[], ports=[])]
        else:
            records = [meta] + [
                {**meta, **extra} for extra in meta.get("also", [])
            ]

        for rec in records:
            geo = geometry
            if rec.get("rotate"):
                geo = rotate(geo, rec["rotate"])
            if rec.get("translate"):
                geo = translate(geo, *rec["translate"])
            doc = {
                "key": rec["key"],
                "shape": name,
                "element": shape.tag,
                "dexpi_class": rec["dexpi_class"],
                "kind": rec["kind"],
                "rdl": rec["rdl"],
                "iso_symbol": iso or None,
                "label": rec["label"],
                "role": rec["role"],
                "scale": rec.get("scale", 1.0),
                "datasheet": rec["datasheet"],
                "ports": rec["ports"],
                "geometry": geo,
                "piped": rec.get("piped", True),
                "rdl_verified": True,
                "source": SOURCE,
            }
            written += _write(OUT / f"{rec['key']}.json", doc, args.force)

    for key, rec in GEOMETRYLESS.items():
        doc = {
            "key": rec["key"], "shape": None, "element": "PipingComponent",
            "dexpi_class": rec["dexpi_class"], "kind": rec["kind"],
            "rdl": rec["rdl"], "iso_symbol": rec.get("iso_symbol"),
            "label": rec["label"], "role": rec["role"], "scale": 1.0,
            "datasheet": rec["datasheet"], "ports": rec["ports"],
            "geometry": rec["geometry"], "rdl_verified": True,
            "source": "OpenPnID; drawn by the connecting process lines",
        }
        written += _write(OUT / f"{key}.json", doc, args.force)

    print(f"{written} symbols -> {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
