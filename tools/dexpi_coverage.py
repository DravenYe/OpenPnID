#!/usr/bin/env python
"""How much of DEXPI the symbol library covers, and stubs for the rest.

The set of things a P&ID can hold is finite and enumerable: it is the leaf
classes of the DEXPI 2.0.1 UML model, which ships with this repo as
`DEXPI 2.0.1/Dexpi.xmi`. This reads that model and reports what
`openpnid/symbols/` still lacks.

    python tools/dexpi_coverage.py                 # coverage report
    python tools/dexpi_coverage.py --json          # write _coverage.json
    python tools/dexpi_coverage.py --stub GateValve CentrifugalCompressor

`--stub` writes a symbol file with the class, its DEXPI attributes as the
datasheet, and an empty `geometry` for you to draw. A stub is not placeable
until it has geometry or ports.
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
XMI = ROOT / "DEXPI 2.0.1" / "Dexpi.xmi"
SYMBOLS = ROOT / "openpnid" / "symbols"
NS = "{http://schema.omg.org/spec/XMI/2.1}"

# UML root -> (our `kind`, the Proteus element its ShapeCatalogue entry uses)
ROOTS = {
    "ProcessEquipment": ("equipment", "Equipment"),
    "PipingComponent": ("piping_component", "PipingComponent"),
    "Nozzle": ("equipment", "Nozzle"),
}

# --------------------------------------------------------------------------
# The full DEXPI 2.0.1 audit
#
# The target is the standard, not any one vendor: every major package is
# adapting to DEXPI, so what has to be covered is what DEXPI says exists.
#
# But "527 classes" is not the number to chase, and neither was the 129 this
# tool used to report. 129 was ProcessEquipment + PipingComponent + Nozzle
# leaves — the three branches whose leaves need a ShapeCatalogue entry in the
# Proteus export. That is a real criterion, but it was drawn from what the
# exporter handles, not from what DEXPI says a P&ID holds, so it quietly left
# out things that are just as much drawn: the instrument bubble, the actuator,
# the off-page connectors.
#
# So: classify every leaf class, one bucket each, and let the denominator fall
# out of the classification instead of being chosen first. 527 classes, 410 of
# them leaves; the 113 non-leaves are abstract parents (Pump, Vessel,
# Compressor) whose leaves are already counted, and are never placed.
#
# The buckets, and why a class is not in `symbol`:
#
#   symbol     drawn on the sheet with its own shape. THE DENOMINATOR.
#   label      text annotation (`*Label`) — drawn, but as text, not a shape;
#              counted separately because coverage means something different.
#   graphics   the Proteus graphics layer itself (PolyLine, Shape, Text).
#              We implement these; they are not things to have a symbol for.
#   pfd        the ProcessStep branch = DEXPI Process (PFD/BFD), a separate
#              model from the P&ID one. Out of scope for this tool.
#   value      QualifiedValue — measured/qualified quantities, pure data.
#   structure  plant / area / unit hierarchy — attributes, no graphics.
#   internal   a part of a parent equipment, never placed on its own. C01
#              settles this: no ComponentName, no Position.
#   plumbing   containers, references, metadata, materials.
#   logical    instrumentation functions and systems that carry the signal
#              chain but are not themselves drawn.
# --------------------------------------------------------------------------

# DEXPI 2.0.1 ships as Core / Plant / Process. The package a class sits in
# decides its bucket, except where a package genuinely mixes drawn and
# undrawn things — Piping, ProcessEquipment and Instrumentation do, and the
# named sets below are the only hand judgement in the whole audit.
PACKAGE_BUCKET = {
    "_Auxiliaries": "value",        # Undefined|String, PhysicalQuantity, …
    "Core": "plumbing",             # EngineeringModel, Note, Role
    "Core/Diagram": "graphics",     # PolyLine, Shape, Text — the Proteus layer
    "Plant": "plumbing",            # PlantModel
    "Plant/Diagram": "label",       # the *Label classes and their helpers
    "Plant/PlantStructure": "structure",
    "Process": "process",
    "Process/Process": "process",
    "Process/Diagram": "process",
}

# Plant/Piping and Plant/ProcessEquipment: everything is a symbol except
# these. Containers and references first.
NOT_DRAWN = {
    # containers / references / the network model itself
    "Pipe", "PipingNetworkSegment", "PipingNetworkSystem", "PipingNode",
    "PipingConnection", "DirectPipingConnection",
    "PipeOffPageConnectorObjectReference",
    "PipeOffPageConnectorReferenceByNumber", "OperatedValveReference",
    "SensorwellReference", "InlineMeasuringElementReference",
    "SignalOffPageConnectorObjectReference",
    "SignalOffPageConnectorReferenceByNumber",
    "ListOfMaterialComponents", "MaterialComponent", "PureMaterialComponent",
    "CustomMaterialComponent", "MaterialState", "MaterialStateType",
    "MaterialTemplate", "Composition", "InformationVariant",
    "MetaData", "PlantMetaData", "InstrumentationSystemActivity",
}

# Parts of an equipment. DEXPI models them as objects, but they are drawn
# inside their parent's symbol if at all — C01 confirms it: no ComponentName,
# no Position.
INTERNALS = {
    "AgitatorRotor", "BriquettingRoller", "Chamber", "CoolingTowerRotor",
    "CrusherElement", "Displacer", "DryingChamber", "FilterUnit",
    "FilteringCentrifugeDrum", "GearBox", "GrindingElement",
    "HeatExchangerRotor", "Impeller", "MixingElementAssembly", "Mount",
    "PelletizerDisc", "Screw", "SedimentalCentrifugeDrum", "SieveElement",
    "SprayNozzle", "TubeBundle", "TransmissionSystem", "TransmissionDriver",
    "MotorAsComponent", "AlternatingCurrentMotorAsComponent",
    "DirectCurrentMotorAsComponent", "CombustionEngineAsComponent",
    "ColumnInternalsArrangement", "ColumnPackingsArrangement",
    "ColumnTraysArrangement", "ColumnSection", "TaggedColumnSection",
    "SubTaggedColumnSection", "Vent", "EquipmentVent",
}

# Core/Diagram is the Proteus graphics layer — PolyLine, Shape, Text — but
# three of its classes are drawn annotations with a shape of their own.
DIAGRAM_SYMBOLS = {"PipeFlowArrow", "InsulationSymbol", "PipeSlopeSymbol"}

# Plant/Instrumentation is the one package where most classes are *not*
# drawn: they carry the signal chain. These are the ones that are.
INSTRUMENT_SYMBOLS = {
    "ProcessInstrumentationFunction",   # the bubble
    "ControlledActuator",               # the actuator on the valve
    # Spec p.295: "Graphically, it is usually represented as an arrow."
    "SignalOffPageConnector", "FlowInSignalOffPageConnector",
    "FlowOutSignalOffPageConnector",
}
# FlowDetector is deliberately *not* here. It is the only subtype of
# MeasuringSystem, which the spec (p.260) defines as "an assembly of artefacts
# that is designed to measure and transmit a property" — a logical assembly
# whose parts (MeasuringElement, Transmitter, Sensorwell) are the things that
# get drawn, together with the instrument bubble. Its spec page says nothing
# about graphics, unlike the two connector classes above. Counting it as a
# missing symbol inflated the gap by one.

# Drawn, and implemented — but not as a file in `openpnid/symbols/`, because
# they are not things you place. Registered here so the count stays honest:
# "no JSON" is not the same as "not covered", and neither is silently
# dropping them from the denominator.
IMPLEMENTED_IN_CODE = {
    "ProcessNozzle": "Port.nozzle_class -> <Nozzle> (shapes.py, proteus.py)",
    "InstrumentNozzle": "Port.nozzle_class -> <Nozzle> (shapes.py, proteus.py)",
    "AccessNozzle": "Port.nozzle_class -> <Nozzle> (shapes.py, proteus.py)",
    "PipeFlowArrow": "Pipe -> layout.pipe_marks (proteus.py, dxf.py)",
    "InsulationSymbol": "Pipe.insulation (proteus.py, dxf.py)",
    "PipeSlopeSymbol": "Pipe.slope (proteus.py, dxf.py)",
}

# The palette groups. These are not invented: each one is a DEXPI 2.0.1
# abstract class, and a symbol lands in the group of its nearest ancestor
# directly under PipingComponent or ProcessEquipment. The Chinese name is a
# translation of that class, nothing more — so the palette and the standard
# cannot drift apart.
GROUP_LABEL = {
    "OperatedValve": "阀门",
    "CheckValve": "止回阀",
    "SafetyValveOrFitting": "安全泄放",
    "PipeFitting": "管件",
    "InlineMeasuringElement": "在线测量元件",
    "Pump": "泵",
    "Compressor": "压缩机",
    "Blower": "鼓风机",
    "Fan": "通风机",
    "HeatExchanger": "换热器",
    "Heater": "加热设备",
    "CoolingTower": "冷却塔",
    "Vessel": "容器",
    "ProcessColumn": "塔",
    "Filter": "过滤设备",
    "Separator": "分离设备",
    "Centrifuge": "离心设备",
    "Dryer": "干燥设备",
    "Agitator": "搅拌器",
    "Mixer": "混合设备",
    "Mill": "粉碎设备",
    "Sieve": "筛分设备",
    "Weigher": "计量设备",
    "Agglomerator": "造粒设备",
    "Extruder": "挤出设备",
    "Turbine": "透平",
    "Motor": "电动机",
    "ElectricGenerator": "发电机",
    "WasteGasEmitter": "排放设备",
    "StationaryTransportSystem": "固定输送",
    "MobileTransportSystem": "移动运输",
    # Leaf classes that hang straight off ProcessEquipment, so they are their
    # own group of one.
    "Burner": "燃烧器",
    "Feeder": "给料机",
    "PackagingSystem": "包装设备",
    # Filed by their Proteus element instead, because DEXPI does not put them
    # under PipingComponent or ProcessEquipment: a PropertyBreak is a
    # PipingNetworkSegmentItem, and the two kinds of off-page connector are
    # different classes that must not read as one group on the palette.
    "PropertyBreak": "管线标记",
    "PipeOffPageConnector": "管道跨页",
    "SignalOffPageConnector": "信号跨页",
    "ActuatingSystemComponent": "执行机构",
}

# Sections, by our `kind`. A symbol with no DEXPI group falls back to these.
SECTION_LABEL = {
    "piping_component": "管道元件",
    "equipment": "设备",
    "instrument": "仪表",
    "actuator": "执行机构",
    "off_page": "跨页连接",
    "annotation": "标注",
}

BUCKET_LABEL = {
    "symbol": "需要符号",
    "label": "文字标注",
    "graphics": "图形基元（我们实现，不是符号）",
    # Not "another standard" — it is part of DEXPI 2.0.1, in the Process
    # package. OpenPnID does not draw it yet, and calling it out of scope
    # would be hiding a gap rather than reporting one.
    "process": "DEXPI 2.0.1 Process 包（PFD/BFD）—— 本工具尚未实现",
    "value": "量值数据类型",
    "structure": "装置层级结构",
    "internal": "设备内部件，不单独放置",
    "plumbing": "容器 / 引用 / 元数据",
    "logical": "逻辑功能，不画",
}


class Model:
    def __init__(self, path: Path):
        root = ET.parse(path).getroot()
        self.name: dict[str, str] = {}
        # DEXPI 2.0.1 ships as three top-level packages — Core, Plant, Process
        # — and the package a class lives in decides most of what it is far
        # more reliably than any rule written here. Recorded as the first two
        # levels: "Plant/Piping", "Process/Process", "Core/Diagram".
        self.package: dict[str, str] = {}
        # A class can have several generalizations — 32 of them do, mostly in
        # the instrumentation branch (ProcessInstrumentationFunction has four).
        # Keeping only one silently loses inherited attributes and puts a
        # symbol in the wrong palette drawer.
        self.parents: dict[str, list[str]] = collections.defaultdict(list)
        self.attrs: dict[str, list[str]] = {}
        self.kids: dict[str, list[str]] = collections.defaultdict(list)
        self._walk(root, [])

    def _walk(self, el, path: list[str]) -> None:
        for child in el.findall("packagedElement"):
            kind, name = child.get(NS + "type"), child.get("name")
            if kind in ("uml:Model", "uml:Package"):
                self._walk(child, path + [name])
                continue
            if kind != "uml:Class":
                continue
            eid = child.get(NS + "id")
            if not eid:
                continue
            self.name[eid] = name
            self.package[eid] = "/".join(path[:2])
            self.attrs[eid] = [a.get("name")
                               for a in child.findall("ownedAttribute")
                               if a.get("name")]
            for gen in child.findall("generalization"):
                self.parents[eid].append(gen.get("general"))
                self.kids[gen.get("general")].append(eid)

    def id_of(self, name: str) -> str | None:
        return next((i for i, n in self.name.items() if n == name), None)

    def leaves(self, root_name: str) -> list[str]:
        start = self.id_of(root_name)
        if start is None:
            return []
        out, stack = [], [start]
        while stack:
            cur = stack.pop()
            children = self.kids.get(cur, [])
            if children:
                stack.extend(children)
            elif cur != start:
                out.append(cur)
        return sorted(out, key=lambda i: self.name[i])

    def descendants(self, root_name: str) -> set[str]:
        start = self.id_of(root_name)
        if start is None:
            return set()
        out, stack = set(), [start]
        while stack:
            cur = stack.pop()
            out.add(cur)
            stack.extend(self.kids.get(cur, []))
        return out

    def leaf_ids(self) -> list[str]:
        return [i for i in self.name if not self.kids.get(i)]

    def ancestors(self, eid: str) -> list[str]:
        """Every class above this one, nearest first, across all parents."""
        out, seen, queue = [], {eid}, list(self.parents.get(eid, []))
        while queue:
            cur = queue.pop(0)
            if cur in seen:
                continue
            seen.add(cur)
            out.append(cur)
            queue.extend(self.parents.get(cur, []))
        return out

    def datasheet(self, eid: str, limit: int = 10) -> list[str]:
        """The class's own attributes plus inherited ones, nearest first."""
        seen: list[str] = ["Ident", "Service"]
        for cur in [eid] + self.ancestors(eid):
            for a in self.attrs.get(cur, []):
                if a not in seen:
                    seen.append(a)
        return seen[:limit] + ["IsolationRole"]


def classify(model: "Model") -> dict[str, str]:
    """Every leaf class of DEXPI 2.0.1 -> exactly one bucket.

    Package first, because that is the standard's own division; the named
    sets only decide inside the three packages that mix drawn and undrawn
    things. The 117 non-leaf classes are abstract parents (Pump, Vessel,
    Compressor) and are never placed, so only leaves are classified.
    """
    out: dict[str, str] = {}
    for eid in model.leaf_ids():
        name, pkg = model.name[eid], model.package.get(eid, "")
        if name.endswith("Label"):
            out[name] = "label"
        elif name in DIAGRAM_SYMBOLS:
            out[name] = "symbol"
        elif pkg in PACKAGE_BUCKET:
            out[name] = PACKAGE_BUCKET[pkg]
        elif name in NOT_DRAWN:
            out[name] = "plumbing"
        elif name in INTERNALS:
            out[name] = "internal"
        elif pkg == "Plant/Instrumentation":
            out[name] = ("symbol" if name in INSTRUMENT_SYMBOLS
                         else "logical")
        elif pkg in ("Plant/Piping", "Plant/ProcessEquipment"):
            out[name] = "symbol"
        else:
            out[name] = "unclassified"
    return out


def audit(model: "Model") -> dict:
    """Coverage against the classes DEXPI 2.0.1 says are drawn on a P&ID."""
    buckets = classify(model)
    have = covered()
    by_bucket: dict[str, list[str]] = collections.defaultdict(list)
    for name, b in buckets.items():
        by_bucket[b].append(name)
    need = sorted(by_bucket["symbol"])
    in_code = sorted(c for c in need if c in IMPLEMENTED_IN_CODE)
    done = sorted(c for c in need if c in have)
    missing = sorted(c for c in need
                     if c not in have and c not in IMPLEMENTED_IN_CODE)
    shaped = {model.name[i] for r in ROOTS for i in model.leaves(r)}
    return {
        "classes": len(model.name),
        "leaves": len(buckets),
        "buckets": {b: sorted(v) for b, v in sorted(by_bucket.items())},
        "need_symbol": need,
        "have": done,
        "in_code": in_code,
        "missing": missing,
        "missing_by_branch": {
            r: sorted(c for c in missing
                      if c in {model.name[i] for i in model.leaves(r)})
            for r in ROOTS
        } | {"其它": sorted(c for c in missing if c not in shaped)},
        "unclassified": sorted(by_bucket.get("unclassified", [])),
        **_library_notes(),
    }


def _library_notes() -> dict:
    """What the library itself still owes, independent of DEXPI coverage."""
    docs = [json.loads(p.read_text(encoding="utf-8"))
            for p in sorted(SYMBOLS.glob("*.json"))
            if not p.name.startswith("_")]
    return {
        "drafts": sorted(d["dexpi_class"] for d in docs
                         if d.get("todo") and d.get("dexpi_class")),
        "rdl_unverified": sorted(d["dexpi_class"] for d in docs
                                 if d.get("dexpi_class") and d.get("rdl")
                                 and not d.get("rdl_verified")),
    }


def covered() -> dict[str, dict]:
    out = {}
    for path in sorted(SYMBOLS.glob("*.json")):
        if path.name.startswith("_"):
            continue
        doc = json.loads(path.read_text(encoding="utf-8"))
        if doc.get("dexpi_class") and not doc.get("todo"):
            out.setdefault(doc["dexpi_class"], doc)
    return out


def group_of(model: "Model", class_name: str) -> str | None:
    """The DEXPI class a symbol should be filed under in the palette.

    The nearest ancestor that sits directly below PipingComponent or
    ProcessEquipment — i.e. DEXPI's own first level of classification.
    """
    eid = model.id_of(class_name)
    if eid is None:
        return None
    # Breadth-first, so the nearest qualifying ancestor wins even when the
    # class inherits along more than one path.
    level = [eid]
    seen = {eid}
    while level:
        nxt = []
        for cur in level:
            for par in model.parents.get(cur, []):
                if model.name.get(par) in ("PipingComponent",
                                           "ProcessEquipment"):
                    return model.name[cur]
                if par not in seen:
                    seen.add(par)
                    nxt.append(par)
        level = nxt
    return None


def groups_table(model: "Model") -> dict[str, dict]:
    """dexpi_class -> {group, label} for every symbol on disk.

    One function, used by the generator and by the test that checks the
    generated file is current. Two copies of this rule drifted apart once
    already.
    """
    groups: dict[str, dict] = {}
    for path in sorted(SYMBOLS.glob("*.json")):
        if path.name.startswith("_"):
            continue
        doc = json.loads(path.read_text(encoding="utf-8"))
        cls = doc.get("dexpi_class")
        if not cls:
            continue
        # DEXPI's own first level of classification, and where a class sits
        # outside both of those branches, its Proteus element — still the
        # standard's naming, never ours.
        branch = group_of(model, cls)
        g = branch or doc.get("element")
        if g and g in GROUP_LABEL:
            groups[cls] = {"group": g, "label": GROUP_LABEL[g]}
        elif branch:
            groups[cls] = {"group": branch, "label": branch}
    return groups


def write_groups(model: "Model") -> Path:
    """Bake the palette grouping so the package never has to read the XMI."""
    out = SYMBOLS / "_groups.json"
    out.write_text(json.dumps(
        {"_comment": "generated by tools/dexpi_coverage.py --groups; "
                     "the group is the DEXPI 2.0.1 class directly below "
                     "PipingComponent / ProcessEquipment, or the Proteus "
                     "element for classes outside both branches",
         "sections": SECTION_LABEL,
         "groups": dict(sorted(groups_table(model).items()))},
        ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out


def stub(model: Model, class_name: str) -> Path:
    eid = model.id_of(class_name)
    if eid is None:
        raise SystemExit(f"DEXPI 2.0.1 模型里没有这个类: {class_name}")
    kind, element = "piping_component", "PipingComponent"
    for root_name, (k, e) in ROOTS.items():
        if eid in model.leaves(root_name):
            kind, element = k, e
            break
    # The RDL URI comes from the specification, never from the class name.
    # DEXPI calls StationarySieve's concept StationaryScreen and
    # VibratingSieve's VibratingScreen, while RevolvingSieve keeps its own
    # name — there is no rule to derive, so a stub that left this blank
    # would be inviting someone to guess.
    try:
        from spec_rdl import table as _spec_rdl
        rdl = _spec_rdl().get(class_name)
    except Exception:
        rdl = None
    doc = {
        "key": class_name,
        "shape": _shape_name(class_name),
        "element": element,
        "dexpi_class": class_name,
        "kind": kind,
        "rdl": rdl,
        "iso_symbol": None,
        "label": class_name,
        "role": "other",
        "scale": 1.0,
        "datasheet": model.datasheet(eid),
        "ports": [],
        "geometry": [],
        "rdl_verified": bool(rdl),
        "source": ("OpenPnID, drawn from the ISO 10628 symbol of this class."
                   + (" RDL URI 取自 DEXPI Specification 2.0 正文"
                      "（该类页上印的 RDL 行）。" if rdl else "")),
        "todo": [t for t in ("rdl", "iso_symbol", "label", "role", "ports",
                             "geometry") if not (t == "rdl" and rdl)],
    }
    path = SYMBOLS / f"{class_name}.json"
    if path.exists():
        raise SystemExit(f"已存在，不覆盖: {path}")
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")
    return path


def _shape_name(class_name: str) -> str:
    out = []
    for i, ch in enumerate(class_name):
        if ch.isupper() and i and not class_name[i - 1].isupper():
            out.append("_")
        out.append(ch.upper())
    return "".join(out) + "_SHAPE"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--json", action="store_true",
                    help="write openpnid/symbols/_coverage.json")
    ap.add_argument("--stub", nargs="+", metavar="CLASS",
                    help="create skeleton symbol files for these DEXPI classes")
    ap.add_argument("--list-missing", action="store_true",
                    help="print only the missing class names, one per line")
    ap.add_argument("--groups", action="store_true",
                    help="write openpnid/symbols/_groups.json (palette groups)")
    ap.add_argument("--buckets", action="store_true",
                    help="print how every DEXPI 2.0.1 leaf class was classified")
    args = ap.parse_args()

    if not XMI.exists():
        print(f"DEXPI 2.0.1 模型不在: {XMI}", file=sys.stderr)
        return 1
    model = Model(XMI)

    if args.stub:
        for name in args.stub:
            print(f"  wrote {stub(model, name)}")
        return 0

    if args.groups:
        print(f"wrote {write_groups(model)}")
        return 0

    data = audit(model)
    if args.list_missing:
        for name in data["missing"]:
            print(name)
        return 0

    if args.buckets:
        for b, names in data["buckets"].items():
            print(f"\n=== {b} ({len(names)}) — {BUCKET_LABEL.get(b, b)} ===")
            print("  " + ", ".join(names))
        return 0

    need = len(data["need_symbol"])
    got = len(data["have"]) + len(data["in_code"])
    print(f"DEXPI 2.0.1: {data['classes']} 个类，其中叶子类 {data['leaves']} 个"
          f"（其余是抽象父类，不放置）\n")
    for b, names in data["buckets"].items():
        mark = "<<" if b == "symbol" else "  "
        print(f" {mark} {b:11}{len(names):4}  {BUCKET_LABEL.get(b, b)}")
    print(f"\n分母是 symbol 这一桶：{need} 个类要画在图上。"
          f"已覆盖 {got}（{got / need:.0%}），缺 {len(data['missing'])}。")
    print(f"  符号文件  {len(data['have']):3}  openpnid/symbols/*.json")
    print(f"  代码内    {len(data['in_code']):3}  "
          f"{', '.join(data['in_code'])}")
    for branch, names in data["missing_by_branch"].items():
        if names:
            print(f"\n--- {branch} 还缺 {len(names)} ---")
            print("  " + ", ".join(names))
    if data["unclassified"]:
        print("\n!! 没归类的叶子类（分类规则漏了）: "
              + ", ".join(data["unclassified"]))
    # The other mandatory field on a Shape, tracked next to coverage so it
    # is a known gap rather than a silent one.
    try:
        from iso_symbols import report as _iso
        iso = _iso()
        n = len(iso["filled"]) + len(iso["missing"])
        print(f"\nISO 登记号（规范 p.110 必填）：{len(iso['filled'])}/{n}。"
              f"\n  可引用的来源已用尽，其余要 ISO 10628-2:2012 正文；"
              f"明细跑 python tools/iso_symbols.py")
    except Exception:
        pass
    if data["rdl_unverified"]:
        print(f"\nRDL URI 未核实（出正式图前需对照 DEXPI RDL）："
              f"{', '.join(data['rdl_unverified'])}")
    if data["drafts"]:
        print(f"\n草稿（已建文件、还没画几何）: {', '.join(data['drafts'])}")

    if args.json:
        out = SYMBOLS / "_coverage.json"
        out.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8")
        print(f"\nwrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
