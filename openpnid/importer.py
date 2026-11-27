"""Read a Proteus/DEXPI file written by somebody else.

This is what lets the tool be used on a unit whose P&IDs live in another
package: nothing is redrawn, the existing export is read.

What real exports actually look like, measured on the DEXPI TrainingTestCases
rather than assumed:

* **Vendor A, Proteus 4.0.1** — DEXPI class names, `ComponentClassURI`, a
  `ShapeCatalogue`. Reads well. Units are `Metre`, not millimetres.
* **Vendor B, Proteus 4.0.1** — same, units already mm.
* **Vendor A, Proteus 3.3.3 (legacy native export)** — no ShapeCatalogue, no
  URIs, and vendor class names (`VerticalDrums`, `Shell&TubeExchangers`).
  Topology and tags still come through; the classes need the mapping below.

Four rules the importer keeps:

1. **Nothing is dropped silently.** A class we do not know still becomes an
   object; if the file carries its geometry we adopt it, otherwise it gets a
   placeholder. Either way it is counted in the report.
2. **Nothing is invented.** No RDL URI is guessed for a foreign class; the
   one in the file is kept as-is, or left empty.
3. **Attributes go back as the attributes they were.** Each keeps the
   set it came from, its RDL URI, its data type, its unit and — where the
   value is itself an RDL concept — that concept's URI. Name and value
   alone would demote a design pressure to a note in a bag nobody reads.
4. **Identity is carried, not recomputed.** `PersistentID` is how the
   originating system recognises its own objects when the file comes back.
   Re-minting it would turn a re-import from an update into a duplicate of
   the whole drawing, and nothing would report an error. So it is read,
   held on the object, and written out again unchanged.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from .catalog import RDL
from .dexpi_attrs import CLAIMED, LINE_FIELDS, proteus_name
from .model import (AttrSpec, Bubble, CENTRAL, Drawing, FIELD, INTERLOCK, Item, OpenEnd,
                    LineSpec, OffPageRef, Pipe, Port)
from .shapes import (Symbol, all_known, geometry_from_proteus, register)

# Proteus says what its coordinates mean; one writer uses metres.
UNIT_TO_MM = {
    "mm": 1.0, "millimetre": 1.0, "millimeter": 1.0,
    "m": 1000.0, "metre": 1000.0, "meter": 1000.0,
    "cm": 10.0, "centimetre": 10.0, "centimeter": 10.0,
    "in": 25.4, "inch": 25.4,
}

# Vendor class names seen in legacy exports -> the DEXPI class they mean.
# Only entries read off a real file belong here; add to it from evidence, not
# from a guess about what a vendor probably calls something.
VENDOR_CLASSES = {
    "VerticalDrums": "PressureVessel",
    "HorizontalDrums": "PressureVessel",
    "Shell&TubeExchangers": "TubularHeatExchanger",
    "HeatExchangers": "TubularHeatExchanger",
    "Pumps": "CentrifugalPump",
    "Controlvalvesandregulators": "GlobeValve",
    "Off-lineinstruments": "ProcessInstrumentationFunction",
    "Actuator": "ControlledActuator",
    "OPC": "FlowOutPipeOffPageConnector",
    # Seen in one DEXPI-conformant export: its own names for classes
    # DEXPI spells differently. Left unmapped on purpose:
    #   PlateAndShellHeatExchanger — a real distinct type with no DEXPI
    #     equivalent; forcing it to PlateHeatExchanger would be wrong.
    "ShellAndTubeHeatExchanger": "TubularHeatExchanger",
    "ShutOffValve": "StraightwayValve",   # 切断阀 = 通用隔离阀
    # Proteus had off-page connectors as an annotation long before DEXPI
    # modelled them, and 4.1 added the modelled element beside the old one
    # rather than replacing it. Writers that predate 4.1 still emit the
    # annotation. Same object, two spellings.
    "FlowInPipeConnectorSymbol": "FlowInPipeOffPageConnector",
    "FlowOutPipeConnectorSymbol": "FlowOutPipeOffPageConnector",
}

# Elements that hold an object but are not named after a DEXPI class, so
# `_object_elements()` cannot find them by reading the symbol library.
# `PipeConnectorSymbol` is Proteus's pre-4.1 off-page connector; the schema
# puts it inside a PipingNetworkSegment, exactly where the modelled
# `PipeOffPageConnector` goes.
ELEMENT_ALIASES = {"PipeConnectorSymbol": "off_page"}

# Where the tag lives differs by writer: an XML attribute in one, a DEXPI
# GenericAttribute in conformant files.
TAG_ATTRS = ("TagNameAssignmentClass", "TagName")
LINE_ATTRS = ("LineNumberAssignmentClass", "LineNumber", "PipingNetworkSystemNumber")
FLUID_ATTRS = ("FluidCodeAssignmentClass", "FluidCode")
DN_ATTRS = ("NominalDiameterNumericalValueRepresentationAssignmentClass",
            "NominalDiameterRepresentation", "NominalDiameter")

SUB_TAG_ATTRS = ("SubTagNameAssignmentClass", "SubTagName")
# Everything a Pipe already holds in a field of its own — the DEXPI names,
# plus the shorter spellings older writers use for the same thing.
PIPE_ATTRS = tuple(dict.fromkeys(
    CLAIMED + LINE_ATTRS + FLUID_ATTRS + DN_ATTRS))

# Where to read each field from, in order: the DEXPI name first, then the
# shorter spellings older exports use for the same thing.
FIELD_FROM = {
    "line_number": LINE_ATTRS,
    "fluid_code": FLUID_ATTRS,
    "dn": DN_ATTRS,
    "piping_class": (proteus_name(LINE_FIELDS["piping_class"]),
                     "PipingClass", "PipeClass"),
    "insulation": (proteus_name(LINE_FIELDS["insulation"]),
                   "InsulationType", "Insulation"),
}

KIND_BY_TAG = {
    "Equipment": "equipment",
    "PipingComponent": "piping_component",
    "PipeOffPageConnector": "off_page",
    "PipeConnectorSymbol": "off_page",
    "ActuatingSystemComponent": "actuator",
}


@dataclass
class Report:
    """What came through, and what did not. Printed, not swallowed."""
    source: str = ""
    format: str = "Proteus"
    originating_system: str = ""
    schema_version: str = ""
    units: str = ""
    scale_to_mm: float = 1.0
    items: int = 0
    logical: int = 0
    pipes: int = 0
    connections: int = 0
    nozzles: int = 0
    known_classes: set[str] = field(default_factory=set)
    adopted_shapes: dict[str, str] = field(default_factory=dict)
    placeholders: set[str] = field(default_factory=set)
    vendor_mapped: dict[str, str] = field(default_factory=dict)
    dangling: int = 0
    # Every Connection that does not join two objects by ID, whether or not
    # geometry found the other end. A downstream reader that treats an open
    # end as a gap in what it can see needs them one by one, and needs to
    # know which of `Drawing.pipes` rest on a coordinate match: `pipe` and
    # `inferred_to` are set when one does.
    open_ends: list[dict] = field(default_factory=list)
    persistent_ids: int = 0          # carried into the model
    persistent_in_file: int = 0      # present in the source
    bubbles: int = 0                 # instrument balloons
    attrs: int = 0                   # attribute values carried
    attrs_in_file: int = 0           # attribute values in the source
    persistent_context: str = ""
    unwritten_links: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)

    @property
    def topology(self) -> float:
        """Share of connections that became edges.

        This, not the symbol count, is what isolation analysis depends on: a
        drawing can look complete and still be unusable if the graph has
        holes.
        """
        return self.pipes / (self.connections or 1)

    @property
    def topology_fair(self) -> float:
        """Same, ignoring ends the source drawing itself left open."""
        closed = self.connections - self.dangling
        return self.pipes / (closed or 1)

    @property
    def understood(self) -> float:
        """Share of *drawn* objects we could render. Logical ones don't count."""
        drawn = self.items - self.logical
        return (drawn - len(self.placeholders)) / (drawn or 1)

    def text(self) -> str:
        out = [
            f"来源       {self.source}",
            f"产出系统   {self.originating_system or '未标明'}"
            f"   {self.format} {self.schema_version or '?'}"
            f"   单位 {self.units or '?'} (×{self.scale_to_mm:g} → mm)",
            f"读入       对象 {self.items}（其中逻辑对象 {self.logical} 个，"
            f"原图就不画），管嘴 {self.nozzles}",
            f"符号       认得 {self.understood:.0%}"
            f"（缺 {len(self.placeholders)} 类）",
            f"拓扑       连接 {self.connections} → 管段 {self.pipes}"
            f"（{self.topology:.0%}；扣掉原图悬空的 {self.dangling} 处后 "
            f"{self.topology_fair:.0%}）　"
            + ("完整" if self.topology_fair > 0.99
               else "⚠ 有缺口，隔离分析会受影响"),
        ]
        if self.vendor_mapped:
            out.append("厂商类名映射 " + "，".join(
                f"{k}→{v}" for k, v in sorted(self.vendor_mapped.items())))
        if self.adopted_shapes:
            out.append(f"沿用文件自带几何 {len(self.adopted_shapes)} 类："
                       + "、".join(sorted(self.adopted_shapes)))
        if self.placeholders:
            out.append(f"⚠ 既不认识、文件也没带几何 {len(self.placeholders)} 类："
                       + "、".join(sorted(self.placeholders)))
        if self.bubbles:
            out.append(f"仪表       仪表功能 {self.bubbles} 个，"
                       f"连同回路号、测点与被驱动的阀一起读入")
        if self.attrs_in_file:
            line = (f"属性       文件里有值的 GenericAttribute "
                    f"{self.attrs_in_file} 条，带回 {self.attrs}"
                    f"（{self.attrs / self.attrs_in_file:.0%}），"
                    f"按原来的属性集和 URI 写回")
            if self.attrs < self.attrs_in_file:
                line += ("；余下的挂在本工具还不建模的对象上——仪表回路、"
                         "装置层级，以及两端没能配上的管段")
            out.append(line)
        if self.persistent_in_file:
            line = (f"原系统标识   PersistentID 文件里 {self.persistent_in_file} 个，"
                    f"带回 {self.persistent_ids} 个"
                    f"（命名空间 {self.persistent_context or '未标明'}），"
                    f"导出时原样写回")
            lost = self.persistent_in_file - self.persistent_ids
            if lost:
                line += (f"；余下 {lost} 个挂在信号线上，或挂在与本图管段对不上"
                         f"一份的中心线上（一段管画了几条中心线、或串了几个元件"
                         f"时，那条线归哪一段都不对）")
            out.append(line)
        if self.dangling:
            out.append(f"原图就有 {self.dangling} 段管线一端悬空，未成对（不是读取错误）")
        if self.unwritten_links:
            out.append(
                f"跨页对侧 {len(self.unwritten_links)} 处只在别的图纸上："
                + "、".join(self.unwritten_links[:4])
                + "。Proteus 4.1.1 的 PipeOffPageConnector 没有放这条链接的"
                  "地方，单张图导出时写不出去；把两张图一起装包（package）"
                  "就会按 DEXPI 的 ObjectReference 配对")
        if self.skipped:
            out.append(f"⚠ 未处理 {len(self.skipped)} 处：" + "；".join(self.skipped[:6]))
        return "\n".join(out)


def _attr(el: ET.Element, names) -> str | None:
    """A value from the XML attributes or any GenericAttribute, by name."""
    for n in names:
        if el.get(n):
            return el.get(n)
    for ga in el.iter("GenericAttribute"):
        if ga.get("Name") in names and ga.get("Value"):
            return ga.get("Value")
    return None


def _own_attr(el: ET.Element, names) -> str | None:
    """Like `_attr`, but only what this element itself states.

    `_attr` looks through everything inside: asked for a line's insulation it
    finds the first segment's, so a segment left blank on purpose (pilot sheet A's
    uninsulated drain stubs) came back with its neighbour's.
    """
    for n in names:
        if el.get(n):
            return el.get(n)
    for ga in el.findall("GenericAttributes/GenericAttribute"):
        if ga.get("Name") in names and ga.get("Value"):
            return ga.get("Value")
    return None


# The attribute set names this tool has written its own fields under.
OWN_SETS = ("OpenPnID", "openPID")


def _generic(el: ET.Element,
             claimed: tuple[str, ...] = ()) -> tuple[dict[str, str],
                                                     dict[str, AttrSpec]]:
    """This element's own `GenericAttributes`, values and how to write them.

    Only its own: `el.iter()` would swallow the attributes of every nozzle,
    node and nested component below it and re-file them on the parent, which
    is how a pump ends up claiming its nozzle's diameter.

    An attribute with no value is skipped. The vendor files are full of them
    — 960 of the 2089 in one — and an empty `GenericAttribute` asserts that
    the attribute was considered and left blank, which is not something we
    can honestly re-assert after the drawing has been edited.

    `claimed` names the attributes a typed field on the model already holds
    — the tag, the line number, the nominal diameter. Those are written from
    the field on the way out, so keeping a second copy here would put the
    attribute in the file twice and let the two disagree the moment anybody
    edits one of them.
    """
    values: dict[str, str] = {}
    meta: dict[str, AttrSpec] = {}
    for box in el.findall("GenericAttributes"):
        aset = box.get("Set") or "DexpiAttributes"
        for ga in box.findall("GenericAttribute"):
            name, value = ga.get("Name"), ga.get("Value")
            if not name or name in claimed or not (value or "").strip():
                continue
            # Our own fields, from a file this tool wrote — under its current
            # set name or the one before the rename (openPID). Read back as
            # ours, they are written under the current name.
            if aset in OWN_SETS:
                values.setdefault(name, value)
                continue
            key = name
            if key in meta and meta[key].set != aset:
                key = f"{aset}:{name}"      # same name, two sets
            if key in meta:
                continue                    # same name twice in one set
            values[key] = value
            meta[key] = AttrSpec(set=aset, name=name,
                                 uri=ga.get("AttributeURI"),
                                 fmt=ga.get("Format") or "string",
                                 value_uri=ga.get("ValueURI"),
                                 units=ga.get("Units"),
                                 units_uri=ga.get("UnitsURI"))
    return values, meta


# Elements whose GenericAttributes describe a piece of annotation rather
# than the plant: a label's font settings are not plant data, and counting
# them would flatter the round-trip figure.
_ANNOTATION = {"Label", "PipeFlowArrow", "Text"}


def _attr_values(root: ET.Element) -> int:
    """How many attribute values the file states about the plant.

    The ShapeCatalogue is excluded: those attributes belong to the writer's
    symbol library, not to this drawing, and OpenPnID writes a catalogue of
    its own.
    """
    parent = {id(c): p for p in root.iter() for c in p}
    total = 0
    for ga in root.iter("GenericAttribute"):
        if not (ga.get("Value") or "").strip():
            continue
        owner, skip = None, False
        node = parent.get(id(ga))
        while node is not None:
            if node.tag == "ShapeCatalogue":
                skip = True
                break
            if owner is None and node.tag != "GenericAttributes":
                owner = node.tag
            node = parent.get(id(node))
        if not skip and owner not in _ANNOTATION:
            total += 1
    return total


def _persistent(el: ET.Element) -> tuple[str | None, str | None]:
    """The originating system's own identifier for this object, and its
    namespace.

    Proteus keeps `PersistentID` apart from `ID` deliberately: `ID` need only
    be unique within the file, while this one is the handle the sending
    system matches on when the file comes back to it. One writer makes the
    two equal, another never does, so it can only be read — never derived.
    """
    pid = el.find("PersistentID")
    if pid is None:
        return None, None
    return pid.get("Identifier"), pid.get("Context")


def _xy(el: ET.Element, scale: float) -> tuple[float, float]:
    loc = el.find("Position/Location")
    if loc is None:
        return 0.0, 0.0
    return float(loc.get("X", 0)) * scale, float(loc.get("Y", 0)) * scale


def _mirrored(el: ET.Element) -> bool:
    """Whether this placement is mirrored, by either of the two encodings.

    Proteus says it with a left-handed frame: Axis = -Z. C01 places its
    angle safety valve exactly that way.

    A symbol carrying a letter cannot use that encoding, because it would
    reverse the glyph, so OpenPnID writes those from a second Shape whose
    ComponentName ends in `_MIRRORED` and places it upright. That is our own
    naming, and it has to be understood on the way back in or the drawing
    returns with the symbol facing the wrong way — the file would still be
    right, and our re-render of it would not.
    """
    axis = el.find("Position/Axis")
    if axis is not None and float(axis.get("Z", 1)) < 0:
        return True
    return (el.get("ComponentName") or "").endswith("_MIRRORED")


def _rotation(el: ET.Element) -> float:
    """Proteus states rotation as the Reference vector.

    Mirrored placements carry Reference at rotation + 180, so the 180 has to
    come back off or the symbol returns flipped *and* turned around.
    """
    import math
    ref = el.find("Position/Reference")
    if ref is None:
        return 0.0
    x, y = float(ref.get("X", 1)), float(ref.get("Y", 0))
    if abs(x) < 1e-9 and abs(y) < 1e-9:
        return 0.0
    deg = math.degrees(math.atan2(y, x))
    axis = el.find("Position/Axis")
    if axis is not None and float(axis.get("Z", 1)) < 0:
        deg -= 180.0      # only the left-handed encoding carries the 180
    return round(deg, 3) % 360


# A nested <Equipment> is a composite part, not a second piece of equipment:
# C01 puts Chambers, the TubeBundle, the Impeller and the Displacer inside
# their parent. The DEXPI attribute they fill depends on the class.
COMPOSITE_ROLE = {
    "Chamber": "Chambers",
    "TubeBundle": "TubeBundles",
    "Impeller": "Impellers",
    "Displacer": "Displacers",
}


class _Loader:
    def __init__(self, root: ET.Element, source: str):
        self.segment_pipe: dict[str, str] = {}   # segment ID -> a pipe made from it
        self.root = root
        self.parent = {id(c): par for par in root.iter() for c in par}
        self.report = Report(source=source)
        info = root.find("PlantInformation")
        units = (info.get("Units") if info is not None else "") or "mm"
        self.scale = UNIT_TO_MM.get(units.strip().lower(), 1.0)
        if info is not None:
            self.report.originating_system = info.get("OriginatingSystem") or ""
            self.report.schema_version = info.get("SchemaVersion") or ""
        self.report.units = units
        self.report.persistent_in_file = sum(1 for _ in root.iter("PersistentID"))
        self.report.attrs_in_file = _attr_values(root)
        self.report.scale_to_mm = self.scale
        self.catalogue = self._read_catalogue()
        self.drawing = self._new_drawing()

    # -- sheet ---------------------------------------------------------
    def _new_drawing(self) -> Drawing:
        w, h = 841.0, 594.0
        ext = self.root.find("Extent/Max")
        if ext is not None:
            w = float(ext.get("X", 0)) * self.scale or w
            h = float(ext.get("Y", 0)) * self.scale or h
        info = self.root.find("PlantInformation")
        meta = self.root.find("MetaData")
        no = "IMPORTED"
        drw = self.root.find("Drawing")
        if drw is not None and drw.get("Name"):
            no = drw.get("Name")
        d = Drawing(drawing_no=no, width=round(w, 1), height=round(h, 1))
        d.doc_attrs, d.doc_attr_meta = (_generic(drw) if drw is not None
                                        else ({}, {}))
        # The reference drawing puts its document attributes on <MetaData>
        # rather than on <Drawing>; both are the document's own record.
        d.meta_attrs, d.meta_attr_meta = (_generic(meta) if meta is not None
                                          else ({}, {}))
        d.title_block.title = "导入的图纸"
        if info is not None:
            d.title_block.project = info.get("OriginatingSystem") or ""
        return d

    # -- symbols -------------------------------------------------------
    def _read_catalogue(self) -> dict[str, ET.Element]:
        cat = self.root.find("ShapeCatalogue")
        if cat is None:
            return {}
        return {e.get("ComponentName"): e for e in cat if e.get("ComponentName")}

    def _in_catalogue(self, el: ET.Element) -> bool:
        par = el
        while par is not None:
            if par.tag == "ShapeCatalogue":
                return True
            par = self.parent.get(id(par))
        return False

    def owner_element(self, el: ET.Element) -> ET.Element | None:
        """The Equipment/PipingComponent this one is nested in, if any."""
        par = self.parent.get(id(el))
        while par is not None and par.tag != "PlantModel":
            if par.tag in ("Equipment", "PipingComponent"):
                return par
            par = self.parent.get(id(par))
        return None

    @staticmethod
    def is_logical(el: ET.Element) -> bool:
        """No shape and no position: a Chamber, an Impeller — never drawn.

        These are real DEXPI objects and must be kept, but they are not a
        missing symbol, so they do not belong in the warning list.
        """
        return el.get("ComponentName") is None and el.find("Position") is None

    def persistent(self, el: ET.Element) -> dict:
        """Read this element's PersistentID as the fields of a model object.

        Every vendor export measured uses one namespace for the whole file,
        so that one is held on the drawing. A file OpenPnID has added to mixes
        two, and each object keeps its own: rewriting either would be
        claiming a different system issued that identifier.

        Reading one does not mean keeping one: the centre line of a segment
        whose connection we could not resolve is read and then dropped with
        the segment. So the report counts the model afterwards rather than
        the calls, and says what will actually be written back.
        """
        ident, context = _persistent(el)
        if ident is None:
            return {}
        if context and not self.drawing.persistent_context:
            self.drawing.persistent_context = context
            self.report.persistent_context = context
        own = context if context != self.drawing.persistent_context else None
        return {"persistent_id": ident, "persistent_context": own}

    def off_page_ref(self, el: ET.Element) -> OffPageRef | None:
        """What an off-page connector says about the sheet it continues on.

        Two encodings, and a file uses one or the other:

        * DEXPI's own — a `PipeOffPageConnectorNumber` attribute and a
          `PipeOffPageConnectorReference`. Read by the ordinary attribute
          path, so nothing special is needed here.
        * The pre-4.1 annotation — the connector number is simply the text
          drawn inside the balloon, and the counterpart is named by its
          PersistentID in a `<CrossPageConnection>`.

        Reading the drawn text is not inventing a number: in that encoding
        the printed text *is* the connector number, and it is what the reader
        of the sheet matches on. It is only taken when the element carries
        exactly one Text and no attribute already gave a number.
        """
        number = _attr(el, ("PipeOffPageConnectorNumberAssignmentClass",
                            "SignalOffPageConnectorNumberAssignmentClass",
                            "PipeConnectorNumberAssignmentClass"))
        if number is None:
            texts = [t.get("String") for t in el.findall("Text")
                     if t.get("String")]
            number = texts[0] if len(texts) == 1 else None
        linked = el.find("CrossPageConnection/LinkedPersistentID")
        linked_id = linked.get("Identifier") if linked is not None else None
        if linked_id:
            self.report.unwritten_links.append(number or linked_id)
        ref_drawing, ref_connector, ref_item = self.connector_reference(el)
        if not (number or linked_id or ref_connector or ref_item):
            return None
        return OffPageRef(number=number, linked_persistent=linked_id,
                          ref_drawing=ref_drawing, ref_connector=ref_connector,
                          ref_item=ref_item)

    @staticmethod
    def connector_reference(el: ET.Element) -> tuple[str | None, str | None, str | None]:
        """The `Pipe/SignalOffPageConnectorReference`: drawing, connector number, object.

        Proteus 4.1 and the DEXPI example drawings put the form in the
        reference's own `ComponentClass`, with the attributes or association
        on it. Files OpenPnID wrote before 2026-11 nested the form inside an
        empty wrapper; both are read.
        """
        holder = next((c for c in el if c.tag in ("PipeOffPageConnectorReference",
                                                  "SignalOffPageConnectorReference",
                                                  "InformationFlowOffPageConnectorReference")),
                      None)
        if holder is None:
            return None, None, None
        forms = [holder, *holder]
        names = ("ReferencedConnectorNumberAssignmentClass", "ReferencedConnectorNumber")
        drawings = ("ReferencedDrawingNumberAssignmentClass", "ReferencedDrawingNumber")
        ref_connector = next(filter(None, (_attr(f, names) for f in forms)), None)
        ref_drawing = next(filter(None, (_attr(f, drawings) for f in forms)), None)
        ref_item = next((a.get("ItemID") for f in forms for a in f.findall("Association")
                         if a.get("Type") == "refers to"), None)
        return ref_drawing, ref_connector, ref_item

    def symbol_for(self, el: ET.Element, kind: str) -> str:
        """Our symbol key for this element, adopting foreign geometry if need be."""
        raw = el.get("ComponentClass") or ""
        cls = VENDOR_CLASSES.get(raw, raw)
        if cls != raw and raw:
            self.report.vendor_mapped[raw] = cls

        known = all_known()
        for key, sym in known.items():
            if sym.dexpi_class == cls and sym.placeable:
                self.report.known_classes.add(cls)
                return key

        shape_name = el.get("ComponentName")
        shape_el = self.catalogue.get(shape_name)
        geometry = (geometry_from_proteus(shape_el, self.scale)
                    if shape_el is not None else [])
        logical = self.is_logical(el)
        if geometry:
            self.report.adopted_shapes[cls or shape_name] = shape_name
        elif logical:
            self.report.logical += 1
        else:
            self.report.placeholders.add(cls or shape_name or "(无类名)")
        return register(Symbol(
            key=cls or shape_name or "Unknown",
            shape=shape_name,
            element=el.tag if el.tag in KIND_BY_TAG else "Equipment",
            dexpi_class=cls or None,
            kind=kind,
            rdl=el.get("ComponentClassURI"),     # kept as found, never guessed
            iso_symbol=None,
            label=cls or shape_name or "未知",
            role="other",
            scale=1.0,
            datasheet=("Ident",),
            ports=(),
            geometry=tuple(geometry),
            source=f"导入自 {self.report.source}",
            rdl_verified=False,
            piped=not logical,
        )).key


def _object_elements() -> list[tuple[str, str]]:
    """Which XML elements hold a placeable object, and what kind each is.

    Read off the symbol library rather than written out here. DEXPI does not
    put everything drawn on a line under PipingComponent — a PropertyBreak is
    a PipingNetworkSegmentItem and is written as <PropertyBreak>, a signal
    connector as <SignalOffPageConnector> — so a fixed list silently drops
    whatever it has not heard of. It dropped more than the object: an
    unknown element breaks every Connection that points at it, which took a
    whole drawing's topology to zero. Deriving the list means a new symbol
    teaches the importer by existing.
    """
    from .catalog import all_symbols

    out = {"PipingComponent": "piping_component",
           "ActuatingSystemComponent": "actuator", **ELEMENT_ALIASES}
    for sym in all_symbols().values():
        if sym.kind in ("piping_component", "off_page", "actuator"):
            out.setdefault(sym.element, sym.kind)
    return sorted(out.items())


def load(path: str | Path) -> tuple[Drawing, Report]:
    """Read a Proteus/DEXPI file into a drawing, with a report of what happened."""
    path = Path(path)
    root = ET.parse(path).getroot()
    if root.tag == "Model":
        from .dexpi_xml import load as load_dexpi_xml
        return load_dexpi_xml(path, root)
    if root.tag != "PlantModel":
        raise ValueError(f"不是 DEXPI 文件：根元素是 <{root.tag}>")
    ld = _Loader(root, path.name)
    d, rep, scale = ld.drawing, ld.report, ld.scale

    def add_item(el: ET.Element, kind: str) -> Item | None:
        if ld._in_catalogue(el):
            return None
        item_id = el.get("ID")
        if not item_id or any(i.id == item_id for i in d.items):
            return None
        key = ld.symbol_for(el, kind)
        x, y = _xy(el, scale)
        it = Item(id=item_id, dexpi_class=all_known()[key].dexpi_class or key,
                  kind=kind, x=x, y=y, tag=_attr(el, TAG_ATTRS),
                  rotation=_rotation(el), mirrored=_mirrored(el),
                  **ld.persistent(el))
        it.attrs, it.attr_meta = _generic(el, TAG_ATTRS)
        # A standard property that is one of our datasheet fields (D-14) comes
        # back as that field, with its unit, and is written from the field again.
        from .catalog import datasheet_keys
        from .dexpi_attrs import property_field
        keys = datasheet_keys(it.dexpi_class)
        for prop in [k for k in it.attrs if k in it.attr_meta]:
            field = property_field(prop, keys)
            if field and field not in it.attrs:
                units = it.attr_meta.pop(prop).units
                value = it.attrs.pop(prop)
                it.attrs[field] = f"{value} {units}" if units else value
        if kind == "off_page":
            it.off_page = ld.off_page_ref(el)
        d.items.append(it)
        rep.items += 1
        return it

    # equipment and their nozzles; nested ones become composite parts
    nested: list[tuple[str, str, str]] = []
    for eq in root.iter("Equipment"):
        owner = ld.owner_element(eq)
        it = add_item(eq, "equipment")
        if it is None:
            continue
        if owner is not None and owner.get("ID"):
            cls = eq.get("ComponentClass") or ""
            nested.append((owner.get("ID"), it.id,
                           COMPOSITE_ROLE.get(cls, "Components")))
        for nz in eq.findall("Nozzle"):
            nx, ny = _xy(nz, scale)
            it.ports.append(Port(
                name=nz.get("ID") or f"N{len(it.ports) + 1}",
                side="east", dx=nx - it.x, dy=ny - it.y,
                nozzle_id=nz.get("ID") or "",
                sub_tag=_attr(nz, ("SubTagNameAssignmentClass", "SubTagName")),
                nozzle_class=(nz.get("ComponentClass")
                              if nz.get("ComponentClass") not in (None, "Nozzle")
                              else None),
                **ld.persistent(nz)))
            port = it.ports[-1]
            port.attrs, port.attr_meta = _generic(nz, SUB_TAG_ATTRS)
            # The bore lives on the process node inside the nozzle, not on
            # the nozzle, and the two are different elements in the file.
            pnode = next((x for x in nz.findall("ConnectionPoints/Node")
                          if x.get("Type") == "process"), None)
            if pnode is not None:
                port.node_attrs, port.node_attr_meta = _generic(pnode)
            rep.nozzles += 1

    process_nodes: dict[str, list[str]] = {}
    for tag, kind in _object_elements():
        for el in root.iter(tag):
            # One writer emits ShutOffValveReference where DEXPI writes
            # OperatedValveReference; both are the link, not an object.
            if (el.get("ComponentClass") or "").endswith("ValveReference"):
                continue
            it = add_item(el, kind)
            if it is None:
                continue
            # A Connection may point at a node inside the component rather
            # than at the component itself, so the nodes have to be ports too.
            process_nodes[it.id] = [
                n.get("ID") for n in el.findall("ConnectionPoints/Node")
                if n.get("Type") == "process" and n.get("ID")]
            for node in el.findall("ConnectionPoints/Node"):
                nid = node.get("ID")
                if not nid or any(p.nozzle_id == nid for p in it.ports):
                    continue
                nx, ny = _xy(node, scale)
                values, meta = _generic(node)
                it.ports.append(Port(
                    name=nid, side="east",
                    dx=(nx - it.x) if node.find("Position") is not None else 0.0,
                    dy=(ny - it.y) if node.find("Position") is not None else 0.0,
                    nozzle_id=nid, attrs=values, attr_meta=meta))

    for owner_id, child_id, role in nested:
        try:
            d.attach(owner_id, child_id, role)
        except (KeyError, ValueError) as exc:
            rep.skipped.append(f"{child_id} 组合到 {owner_id} 失败：{exc}")

    by_id = {i.id: i for i in d.items}
    _read_chambers(root, d)

    # piping: one Pipe per hop along each segment, so a valve standing in the
    # line is on the line
    used: set[tuple[str, str]] = set()
    extra_hops: set[str] = set()      # share a segment's attributes with another

    def port_on(item_id: str, ref: str | None, node: str | None = None) -> str:
        """The port a hop lands on: the one the file names, else a free one.

        A Connection that names the component itself says which of its nodes by
        number (FromNode/ToNode, counted over its process nodes). Taking the
        next free port instead puts a tee's branch on whichever port was
        unused, so a drawing written and read back came out wired differently.
        """
        item = by_id[item_id]
        nodes = process_nodes.get(item_id, [])
        if ref and ref != item_id:
            name = _port_for(item, ref)
        elif (node or "").isdigit() and 1 <= int(node) <= len(nodes):
            name = _port_for(item, nodes[int(node) - 1])
        else:
            name = next((p.name for p in item.ports
                         if (item_id, p.name) not in used), None)
            name = name or _port_for(item, None)
        used.add((item_id, name))
        return name

    for sysel in root.iter("PipingNetworkSystem"):
        line = _attr(sysel, LINE_ATTRS)
        fluid = _attr(sysel, FLUID_ATTRS)
        dn = _attr(sysel, DN_ATTRS)
        # A PipingNetworkSystem is the line. Usually it has a number; when
        # it has not, it still groups its segments, so its own ID becomes
        # the key rather than letting each segment drift off alone.
        key = line or sysel.get("ID")
        if key:
            values, meta = _generic(sysel, PIPE_ATTRS)
            spec = d.lines.setdefault(key, LineSpec())
            spec.id = spec.id or sysel.get("ID")
            spec.attrs.update(values)
            spec.attr_meta.update(meta)
        runs = [run for seg in sysel.iter("PipingNetworkSegment")
                for run in _runs(seg, by_id, rep)]
        _join_neighbours(runs)
        for run in runs:
            seg = run.seg
            seg_attrs, seg_meta = _generic(seg, PIPE_ATTRS)
            shared = {
                "line_number": _attr(seg, LINE_ATTRS) or line,
                "fluid_code": _attr(seg, FLUID_ATTRS) or fluid,
                "dn": _attr(seg, DN_ATTRS) or dn,
            }
            first_hop = True

            def add_pipe(a_id, a_port, b_id, b_port, lines):
                nonlocal first_hop
                cl = lines[0] if lines else None
                pipe = Pipe(
                    id=f"PNS-{len(d.pipes) + 1}",
                    from_item=a_id, from_port=a_port,
                    to_item=b_id, to_port=b_port, line=key,
                    piping_class=(_attr(seg, FIELD_FROM["piping_class"])
                                  or _attr(sysel, FIELD_FROM["piping_class"])),
                    insulation=(_own_attr(seg, FIELD_FROM["insulation"])
                                or _own_attr(sysel, FIELD_FROM["insulation"])),
                    route_points=_points(cl, scale, run.reversed),
                    attrs=dict(seg_attrs), attr_meta=dict(seg_meta),
                    **shared, **(ld.persistent(cl) if cl is not None else {}))
                d.pipes.append(pipe)
                rep.pipes += 1
                # A measurement that names this segment means this pipe.
                ld.segment_pipe.setdefault(seg.get("ID"), pipe.id)
                if not first_hop:
                    extra_hops.add(pipe.id)
                first_hop = False
                return pipe

            def keep_open(side, near, near_port, lines):
                cl = lines[0] if lines else None
                d.open_ends.append(OpenEnd(
                    id=f"Open-{len(d.open_ends) + 1}", item=near, port=near_port,
                    side=side, line=key, route=_points(cl, scale, run.reversed),
                    anchor=(by_id[near].x, by_id[near].y) if near else None,
                    piping_class=(_attr(seg, FIELD_FROM["piping_class"])
                                  or _attr(sysel, FIELD_FROM["piping_class"])),
                    attrs=dict(seg_attrs), attr_meta=dict(seg_meta),
                    **shared, **(ld.persistent(cl) if cl is not None else {})))

            def leave_open(side, near, lines):
                """A hop with nothing on one end: the drawing leaves it open,
                unless a coordinate puts a nozzle there."""
                rep.connections += 1
                near_port = port_on(near, run.ref(side, near), run.node(side, near)) if near else None
                gap = {**shared, "connected_item": near,
                       "connected_port": near_port, "open_end": side,
                       "pipe": None, "inferred_to": None}
                found, found_port = ((None, None) if near is None else
                                     _by_geometry(by_id, seg, scale,
                                                  away_from=by_id[near]))
                if found is None:
                    rep.dangling += 1
                    rep.open_ends.append(gap)
                    keep_open(side, near, near_port, lines)
                    return
                ends = ((near, near_port, found.id, found_port)
                        if side == "target"
                        else (found.id, found_port, near, near_port))
                pipe = add_pipe(*ends, lines)
                pipe.inferred_end = side
                rep.open_ends.append(gap | {"pipe": pipe.id,
                                            "inferred_to": found.id})

            nodes = [run.source] if run.source else []
            pending: list[ET.Element] = []
            hops: list[list] = []
            leading: list[ET.Element] = []
            for step in run.steps:
                if step.tag == "CenterLine":
                    pending.append(step)
                    continue
                item_id = step.get("ID")
                if not nodes:
                    leading, pending = pending, []
                elif nodes[-1] != item_id:
                    hops.append([nodes[-1], item_id, pending])
                    pending = []
                if not nodes or nodes[-1] != item_id:
                    nodes.append(item_id)
            if run.target and (not nodes or nodes[-1] != run.target):
                if nodes:
                    hops.append([nodes[-1], run.target, pending])
                    pending = []
                nodes.append(run.target)
            # Both ends on the same component, at two different nodes: a loop
            # from a tee back to itself. Walking from item to item finds no hop,
            # but the file names one, and the DEXPI XML reader keeps it too.
            if (not hops and run.source and run.source == run.target
                    and run.from_node and run.to_node
                    and run.from_node != run.to_node):
                hops.append([run.source, run.target, pending])
                pending = []
            # A writer may put the line after both of its ends rather than
            # between them, in which case it still belongs to that hop.
            if pending and run.target and hops and not hops[-1][2]:
                hops[-1][2], pending = pending, []
            # All the line there is, and only its target named: the end that
            # is open is the source.
            if pending and not hops and run.target and run.source is None:
                leading, pending = pending, []

            if leading:
                leave_open("source", nodes[0] if nodes else None, leading)
            for a_id, b_id, lines in hops:
                rep.connections += 1
                add_pipe(a_id, port_on(a_id, run.ref("source", a_id),
                                       run.node("source", a_id)),
                         b_id, port_on(b_id, run.ref("target", b_id),
                                       run.node("target", b_id)), lines)
            if pending and not (leading and not nodes):
                leave_open("target", nodes[-1] if nodes else None, pending)

    # actuator -> valve
    for sysel in root.iter("ActuatingSystem"):
        act = next((c.get("ID") for c in sysel
                    if c.get("ComponentClass") == "ControlledActuator"), None)
        if not act:
            continue
        for c in sysel:
            for assoc in c.findall("Association"):
                if assoc.get("Type") != "refers to":
                    continue
                valve = assoc.get("ItemID")
                if act in by_id and valve in by_id:
                    d.actuations.append((act, valve))
                elif act in by_id:
                    rep.skipped.append(f"执行机构 {act} 指向的阀 {valve} 不在图上")

    _fold_crosses(d, rep)

    # The balloons come in before the tallies below, or they are not
    # in them.
    _read_instrumentation(ld, root, d, rep, scale)
    _read_notes(ld, root, d, rep, scale)

    # Only lines that ended up with a segment can be written, so only those
    # are counted: a figure that included lines with nowhere to hang would
    # promise more than the export delivers.
    placed = {pp.line or pp.line_number for pp in d.pipes}
    # The bags, plus the values that live in a typed field instead of a bag
    # and are written from it — the tag, the line number, the fluid and the
    # diameter. Leaving those out made the report read lower than the file
    # it describes.
    # A segment split into hops is still one segment's worth of values.
    segments = [pp for pp in d.pipes if pp.id not in extra_hops]
    typed = (sum(1 for i in d.items if i.tag)
             + sum(1 for i in d.items for pt in i.ports if pt.sub_tag)
             + sum(1 for pp in segments if pp.fluid_code)
             + sum(1 for pp in segments if pp.dn))
    for key in placed:
        group = [pp for pp in d.pipes if (pp.line or pp.line_number) == key]
        typed += bool(group[0].line_number)
        typed += any(pp.fluid_code for pp in group)
        typed += any(pp.dn for pp in group)
    rep.attrs = typed + (
        sum(len(bb.attrs) for bb in d.bubbles)
        + sum(1 for bb in d.bubbles for v in
              (bb.first, bb.tag, bb.succ, bb.location) if v)
        + sum(1 for bb in d.bubbles if bb.loop)
        + sum(1 for bb in d.bubbles if bb.sensor_tag)
        + sum(1 for bb in d.bubbles if bb.actuator_tag)) + (
        sum(len(i.attrs) for i in d.items)
        + sum(len(pt.attrs) + len(pt.node_attrs)
              for i in d.items for pt in i.ports)
        + sum(len(pp.attrs) for pp in segments)
        + sum(len(ln.attrs) for key, ln in d.lines.items() if key in placed)
        + len(d.doc_attrs) + len(d.meta_attrs))
    rep.persistent_ids = (
        sum(1 for i in d.items if i.persistent_id)
        + sum(1 for i in d.items for pt in i.ports if pt.persistent_id)
        + sum(1 for pp in d.pipes if pp.persistent_id)
        + sum(1 for ee in d.open_ends if ee.persistent_id)
        + sum(1 for bb in d.bubbles if bb.persistent_id)
        + sum(1 for nn in d.notes if nn.persistent_id))
    d._rebuild_seq()
    return d, rep


def _fold_crosses(d: Drawing, rep: Report) -> None:
    """Two tees at one spot, joined by a pipe of no length, are one junction.

    DEXPI has no cross, so a four-way junction goes into a file as two tees
    and a pipe between them (`proteus._write_cross` writes it so). On the
    sheet it is one point, and it comes back as one: the second tee's lines
    move onto the first, and the pipe and the second tee go.
    """
    def same(a: tuple, b: tuple) -> bool:
        return abs(a[0] - b[0]) < 1e-6 and abs(a[1] - b[1]) < 1e-6

    by_id = {i.id: i for i in d.items}
    for pipe in list(d.pipes):
        keep, gone = by_id.get(pipe.from_item), by_id.get(pipe.to_item)
        if (keep is None or gone is None or keep is gone
                or keep.dexpi_class != "PipeTee" or gone.dexpi_class != "PipeTee"
                or not same((keep.x, keep.y), (gone.x, gone.y))
                or any(not same(pt, (keep.x, keep.y)) for pt in pipe.route_points or [])):
            continue
        d.pipes.remove(pipe)
        rep.pipes -= 1
        rep.connections -= 1
        keep.ports = [p for p in keep.ports if p.name != pipe.from_port]
        # Only the second tee's lines: its own default node joins nothing.
        joined = ({(p.from_item, p.from_port) for p in d.pipes}
                  | {(p.to_item, p.to_port) for p in d.pipes}
                  | {(e.item, e.port) for e in d.open_ends})
        keep.ports += [p for p in gone.ports if (gone.id, p.name) in joined]
        for other in d.pipes:
            other.from_item = keep.id if other.from_item == gone.id else other.from_item
            other.to_item = keep.id if other.to_item == gone.id else other.to_item
        for end in d.open_ends:
            end.item = keep.id if end.item == gone.id else end.item
        d.items.remove(gone)
        del by_id[gone.id]
        rep.items -= 1


# The attributes a Bubble already holds in a field of its own, so they are
# not also kept in its bag and written twice.
BUBBLE_ATTRS = ("ProcessInstrumentationFunctionCategoryAssignmentClass",
                "ProcessInstrumentationFunctionModifierAssignmentClass",
                "ProcessInstrumentationFunctionsAssignmentClass",
                "ProcessInstrumentationFunctionNumberAssignmentClass",
                "LocationSpecialization",
                "VotingSystemRepresentationAssignmentClass",
                "SafetyRelevanceClassAssignmentClass")


def _read_notes(ld: "_Loader", root: ET.Element, d: Drawing, rep: Report,
                scale: float) -> None:
    """Notes, as `proteus._write_notes` puts them: a NoteTextLabel that carries
    its words. Other labels are what objects show and come back with them."""
    from .model import Note
    from .proteus import NOTE_NUMBER, NOTE_TEXT
    for lab in root.iter("Label"):
        if lab.get("ComponentClass") != "NoteTextLabel" or ld._in_catalogue(lab):
            continue
        txt = lab.find("Text")
        words = _attr(lab, (NOTE_TEXT,))
        if not words:
            rep.skipped.append(f"注释 {lab.get('ID')} 没有文字")
            continue
        x, y = _xy(txt, scale) if txt is not None else (10.0, d.height - 10.0)
        size = float(txt.get("Height") or 3.0) if txt is not None else 3.0
        known = {o.id for o in (*d.items, *d.bubbles)}
        about = [ld.segment_pipe.get(a.get("ItemID"), a.get("ItemID"))
                 for a in lab.findall("Association") if a.get("Type") == "is about"]
        d.notes.append(Note(id=lab.get("ID"), text=words, x=x, y=y, size=size,
                            number=_attr(lab, (NOTE_NUMBER,)),
                            about=[x for x in about if x in known
                                   or any(p.id == x for p in d.pipes)],
                            **ld.persistent(lab)))


def _read_instrumentation(ld: "_Loader", root: ET.Element, d: Drawing,
                          rep: Report, scale: float) -> None:
    """The instrument balloons, their loops and what each one is wired to.

    DEXPI states a loop in pieces and hangs them off the balloon: the
    balloon is a `ProcessInstrumentationFunction`, what it senses is a
    nested `ProcessSignalGeneratingFunction`, and what it drives is a nested
    `ActuatingFunction`. Neither names its object the obvious way.

    * The sensing end's `is located in` names where the measurement is
      taken, which is usually a **nozzle** — the thermowell's connection —
      not the vessel. A nozzle is not something our drawing can point at, so
      it resolves to the item the nozzle belongs to.
    * The actuating end's `is located in` names the **pipe segment** the
      valve sits in, which is not the valve. The valve comes from
      `is fulfilled by`, which names an `ActuatingSystem`, whose controlled
      actuator the actuation table already maps to a valve.

    Reading either association as "the thing this instrument is wired to"
    gives an id that is on the drawing and is the wrong object.

    Balloons in the ShapeCatalogue are symbol definitions, not instruments:
    one file keeps four there and four in the drawing, and counting the
    elements gives eight instruments where there are four.

    Balloons in the ShapeCatalogue are symbol definitions, not instruments:
    one file keeps four there and four in the drawing, and counting the
    elements gives eight instruments where there are four.
    """
    by_id = {i.id: i for i in d.items}
    owner_of = {p.nozzle_id: i.id for i in d.items for p in i.ports
                if p.nozzle_id}
    owner_of.update(getattr(ld, "segment_pipe", {}))   # a segment: its pipe
    port_of = {p.nozzle_id: p.name for i in d.items for p in i.ports
               if p.nozzle_id}
    valve_of = dict(d.actuations)          # actuator id -> valve id
    system_valve = _actuating_system_valves(root, valve_of)

    loops: dict[str, str] = {}             # bubble id -> loop number
    for lf in root.iter("InstrumentationLoopFunction"):
        number = _attr(lf, ("InstrumentationLoopFunctionNumberAssignmentClass",
                            "InstrumentationLoopFunctionNumber"))
        for assoc in lf.findall("Association"):
            if assoc.get("ItemID"):
                loops[assoc.get("ItemID")] = number

    for el in root.iter("ProcessInstrumentationFunction"):
        if ld._in_catalogue(el):
            continue
        bid = el.get("ID")
        if not bid or any(b.id == bid for b in d.bubbles):
            continue
        x, y = _xy(el, scale)
        values, meta = _generic(el, BUBBLE_ATTRS)
        located = _attr(el, ("LocationSpecialization",))
        b = Bubble(
            id=bid,
            tag=(_attr(el, ("ProcessInstrumentationFunctionNumber"
                            "AssignmentClass",))
                 or el.get("TagName") or bid),
            first=_attr(el, ("ProcessInstrumentationFunctionCategory"
                             "AssignmentClass",)) or "",
            # The succeeding letters: where the specification puts them
            # (ProcessInstrumentationFunctions), else where a third of the
            # vendor files and our own older ones did (the Modifier).
            succ=(_attr(el, ("ProcessInstrumentationFunctionsAssignmentClass",))
                  or _attr(el, ("ProcessInstrumentationFunctionModifier"
                                "AssignmentClass",)) or ""),
            modifier=(_attr(el, ("ProcessInstrumentationFunctionModifierAssignmentClass",))
                      if _attr(el, ("ProcessInstrumentationFunctionsAssignmentClass",))
                      else None),
            x=x, y=y,
            loop=loops.get(bid),
            location=CENTRAL if located == CENTRAL else FIELD,
            kind=INTERLOCK if el.get("ComponentClass") == "ProcessSafetyFunction" else "instrument",
            voting=_attr(el, ("VotingSystemRepresentationAssignmentClass",)),
            sil=_attr(el, ("SafetyRelevanceClassAssignmentClass",)),
            attrs=values, attr_meta=meta, **ld.persistent(el))

        gen = el.find("ProcessSignalGeneratingFunction")
        if gen is not None:
            b.sensor_tag = _attr(gen, ("ProcessSignalGeneratingFunctionNumber"
                                       "AssignmentClass",))
            b.attached_to = _assoc(gen, "is located in", by_id, owner_of)
            tapped = next((a.get("ItemID") for a in gen.findall("Association")
                           if a.get("Type") == "is located in"), None)
            b.attached_port = port_of.get(tapped)
        act = el.find("ActuatingFunction")
        if act is not None:
            b.actuator_tag = _attr(act, ("ActuatingFunctionNumber"
                                         "AssignmentClass",))
            b.signal_to = _assoc(act, "is fulfilled by", by_id, system_valve)
        _wire_from_flows(el, b, by_id)
        d.bubbles.append(b)
        rep.bubbles += 1

    _read_signal_links(ld, root, d, rep, scale, by_id, system_valve)

    for b in d.bubbles:
        for name, target in (("测点", b.attached_to), ("驱动", b.signal_to)):
            if target and target not in by_id:
                rep.skipped.append(f"仪表 {b.tag} 的{name} {target} 不在图上")


def _own_chain(pif: ET.Element, flow: ET.Element) -> bool:
    """A line of the balloon's own loop: from its sensing function, or to its
    first actuating function. Every other line is a signal between functions."""
    sensors = {g.get("ID") for g in pif.findall("ProcessSignalGeneratingFunction")}
    first = pif.find("ActuatingFunction")
    ends = {a.get("Type"): a.get("ItemID") for a in flow.findall("Association")}
    return (ends.get("has logical start") in sensors
            or (first is not None and ends.get("has logical end") == first.get("ID")))


def _read_signal_links(ld, root: ET.Element, d: Drawing, rep: Report, scale: float,
                       by_id: dict[str, Item], system_valve: dict[str, str]) -> None:
    """Trips and the signals between functions, as `proteus._write_signal_links`
    puts them: an ActuatingElectricalFunction and an InformationFlow in a function."""
    from .model import Signal, Trip
    bubbles = {b.id for b in d.bubbles}
    local: dict[str, str] = {}
    pifs = [el for el in root.iter("ProcessInstrumentationFunction") if not ld._in_catalogue(el)]
    for el in pifs:
        for aef in el.findall("ActuatingElectricalFunction"):
            x, y = _xy(aef, scale)
            d.trips.append(Trip(id=aef.get("ID"), x=x, y=y,
                                text=_attr(aef, ("ActuatingElectricalFunctionNumberAssignmentClass",))
                                or aef.get("ID"), **ld.persistent(aef)))
            local[aef.get("ID")] = aef.get("ID")
        for act in el.findall("ActuatingFunction")[1:]:     # a further valve
            valve = _assoc(act, "is fulfilled by", by_id, system_valve)
            if valve:
                local[act.get("ID")] = valve
    for el in pifs:
        for flow in el.findall("InformationFlow"):
            if flow.get("ComponentClass") not in ("SignalLineFunction", "SignalConveyingFunction") \
                    or _own_chain(el, flow):
                continue
            ends = {a.get("Type"): a.get("ItemID") for a in flow.findall("Association")}
            a, z = (ends.get("has logical start"), ends.get("has logical end"))
            a = a if a in bubbles or a in by_id else local.get(a)
            z = z if z in bubbles or z in by_id else local.get(z)
            if not a or not z:
                rep.skipped.append(f"信号线 {flow.get('ID')} 的一头不在图上")
                continue
            d.signals.append(Signal(id=flow.get("ID"), source=a, target=z, **ld.persistent(flow)))


def _wire_from_flows(pif: ET.Element, b: Bubble,
                     by_id: dict[str, Item]) -> None:
    """Fill an end the functions left open from the signal lines' own
    Connection, which names both ends by ID.

    The functions are the better source when they resolve — they say what
    is measured and what is driven, which a line's direction does not — so
    this only fills a gap. The gap it was written for: an instrument wired
    to a signal off-page connector. There is no actuating system behind a
    connector for `is fulfilled by` to name, so the link survived only in
    the line, and a drawing read back lost it.

    Only an ID that is an object on this drawing is taken.
    """
    me = pif.get("ID")
    # Only a signal off-page connector: that is the gap. A line's direction
    # means different things to different writers — one vendor draws the
    # measuring line *from* the instrument to the nozzle — so reading any
    # other end off it would invent a sensor a hand switch never had.
    connectors = {pid for pid, it in by_id.items()
                  if it.kind == "off_page" and "Signal" in it.dexpi_class}
    for flow in pif.findall("InformationFlow"):
        conn = flow.find("Connection")
        if conn is None or (flow.find("Association") is not None and not _own_chain(pif, flow)):
            continue
        src, dst = conn.get("FromID"), conn.get("ToID")
        if src == me and dst in connectors and b.signal_to is None:
            b.signal_to = dst
        elif dst == me and src in connectors and b.attached_to is None:
            b.attached_to = src


def _actuating_system_valves(root: ET.Element,
                             valve_of: dict[str, str]) -> dict[str, str]:
    """ActuatingSystem id -> the valve it operates.

    An ActuatingFunction points at the system, and what a reader wants to
    know is which valve moves.
    """
    out: dict[str, str] = {}
    for sysel in root.iter("ActuatingSystem"):
        for comp in sysel:
            if comp.get("ID") in valve_of:
                out[sysel.get("ID")] = valve_of[comp.get("ID")]
            for assoc in comp.findall("Association"):
                if assoc.get("Type") == "refers to" and assoc.get("ItemID"):
                    out.setdefault(sysel.get("ID"), assoc.get("ItemID"))
    return out


def _assoc(el: ET.Element, kind: str, by_id: dict[str, Item],
           through: dict[str, str]) -> str | None:
    """Follow one association to an object our drawing has.

    `through` redirects the ids that stand for something else — a nozzle for
    its vessel, an actuating system for its valve. An id that resolves to
    neither is returned unchanged so the report can name it, rather than
    quietly becoming None.
    """
    for assoc in el.findall("Association"):
        if assoc.get("Type") != kind:
            continue
        target = assoc.get("ItemID")
        if target in by_id:
            return target
        return through.get(target, target)
    return None


def _points(cl: ET.Element | None, scale: float, reverse: bool = False):
    if cl is None:
        return None
    pts = [(round(float(c.get("X", 0)) * scale, 3),
            round(float(c.get("Y", 0)) * scale, 3))
           for c in cl.findall("Coordinate")]
    if len(pts) < 2:
        return None
    return pts[::-1] if reverse else pts


@dataclass
class _Run:
    """One stretch of pipe in a segment, in the order it runs.

    A `Connection` names only the two ends of a segment. What stands between
    them is in the file order of the segment's children: components and centre
    lines, alternating. Reading the ends alone connects a tee straight to a
    blind flange and leaves the valve between them touching nothing.
    """
    seg: ET.Element
    steps: list[ET.Element]
    from_ref: str | None
    to_ref: str | None
    source: str | None
    target: str | None
    reversed: bool = False
    from_node: str | None = None
    to_node: str | None = None

    @property
    def inline(self) -> set[str]:
        return {s.get("ID") for s in self.steps if s.tag != "CenterLine"}

    def ref(self, side: str, item_id: str) -> str | None:
        """What the file names on this end, if this item is that end."""
        if side == "source" and item_id == self.source:
            return self.from_ref
        if side == "target" and item_id == self.target:
            return self.to_ref
        return None

    def node(self, side: str, item_id: str) -> str | None:
        """The node number the file gives for this end, if this item is it."""
        if side == "source" and item_id == self.source:
            return self.from_node
        if side == "target" and item_id == self.target:
            return self.to_node
        return None


def _runs(seg: ET.Element, by_id: dict[str, Item], rep: Report) -> list[_Run]:
    conns = seg.findall("Connection")
    steps = [c for c in seg if c.tag == "CenterLine" or c.get("ID") in by_id]

    def ends(conn: ET.Element | None) -> tuple:
        a = conn.get("FromID") if conn is not None else None
        b = conn.get("ToID") if conn is not None else None
        ia, ib = _endpoint(by_id, a), _endpoint(by_id, b)
        for ref, item in ((a, ia), (b, ib)):
            if ref and item is None:
                rep.skipped.append(f"连接端点 {ref} 不在图上")
        return a, b, ia.id if ia else None, ib.id if ib else None

    # Every segment measured has at most one. With more, nothing says which
    # components sit on which, so the ends are all that can be taken as read.
    if len(conns) > 1:
        rep.skipped.append(f"管段 {seg.get('ID')} 有 {len(conns)} 个 Connection，"
                           "段内元件的位置无法确定")
        return [_Run(seg, [], *ends(c), from_node=c.get("FromNode"),
                     to_node=c.get("ToNode")) for c in conns]

    a, b, source, target = ends(conns[0] if conns else None)
    objects = [s for s in steps if s.tag != "CenterLine"]
    flipped = bool(objects) and (source == objects[-1].get("ID") != objects[0].get("ID")
                                 or target == objects[0].get("ID") != objects[-1].get("ID"))
    if flipped:
        steps = steps[::-1]
    # With no end given, a segment that starts on a component starts there;
    # one that starts on a centre line starts in the open.
    if steps and steps[0].tag != "CenterLine":
        source = source or steps[0].get("ID")
    if steps and steps[-1].tag != "CenterLine":
        target = target or steps[-1].get("ID")
    conn = conns[0] if conns else None
    return [_Run(seg, steps, a, b, source, target, flipped,
                 from_node=conn.get("FromNode") if conn is not None else None,
                 to_node=conn.get("ToNode") if conn is not None else None)]


def _join_neighbours(runs: list[_Run]) -> None:
    """Close open ends the DEXPI way: a segment with no source continues from
    the previous one if that one ends on a component of its own, and the same
    forwards. This is what the order of segments in a system means, not a
    guess from where things happen to be drawn."""
    for i, run in enumerate(runs):
        before = runs[i - 1] if i else None
        after = runs[i + 1] if i + 1 < len(runs) else None
        if run.source is None and before and before.target in before.inline:
            run.source = before.target
        if run.target is None and after and after.source in after.inline:
            run.target = after.source


def _read_chambers(root: ET.Element, d: Drawing) -> None:
    """Which chamber each nozzle opens into.

    A heat exchanger's shell and tube sides are one symbol and two spaces
    with no way through. The file says which is which, from either end of the
    association, and only the element's class says the far end is a chamber:
    the ids are the writer's own.
    """
    chambers = {el.get("ID"): el for el in root.iter("Equipment")
                if el.get("ComponentClass") == "Chamber" and el.get("ID")}
    located: dict[str, str] = {}
    for nz in root.iter("Nozzle"):
        for assoc in nz.findall("Association"):
            if (assoc.get("Type") == "is located in"
                    and assoc.get("ItemID") in chambers):
                located[nz.get("ID")] = assoc.get("ItemID")
    for ch_id, ch in chambers.items():
        for assoc in ch.findall("Association"):
            if assoc.get("Type") == "is the location of":
                located.setdefault(assoc.get("ItemID"), ch_id)
    for item in d.items:
        for port in item.ports:
            port.chamber_id = located.get(port.nozzle_id, port.chamber_id)


def _by_geometry(by_id: dict[str, Item], seg: ET.Element, scale: float,
                 away_from: Item, tol: float = 1.5):
    """Match a segment's open end to a nozzle by coordinate.

    Exact coordinates are the one thing every writer agrees on, so this is
    more reliable than guessing which neighbouring segment was meant.
    """
    cl = seg.find("CenterLine")
    if cl is None:
        return None, None
    pts = [(float(c.get("X", 0)) * scale, float(c.get("Y", 0)) * scale)
           for c in cl.findall("Coordinate")]
    if len(pts) < 2:
        return None, None
    known = {(round(px, 3), round(py, 3))
             for p in away_from.ports for px, py in [away_from.xy(p)]}
    for end in (pts[0], pts[-1]):
        if (round(end[0], 3), round(end[1], 3)) in known:
            continue
        best, best_port, best_d = None, None, tol
        for it in by_id.values():
            if it is away_from:
                continue
            for port in it.ports:
                px, py = it.xy(port)
                dist = abs(px - end[0]) + abs(py - end[1])
                if dist <= best_d:
                    best, best_port, best_d = it, port.name, dist
        if best is not None:
            return best, best_port
    return None, None


def _endpoint(by_id: dict[str, Item], ref: str | None) -> Item | None:
    """A Connection points at an item or at one of its nozzles."""
    if not ref:
        return None
    if ref in by_id:
        return by_id[ref]
    for it in by_id.values():
        if any(p.nozzle_id == ref for p in it.ports):
            return it
    return None


def _port_for(item: Item, ref: str | None) -> str:
    for p in item.ports:
        if p.nozzle_id == ref or p.name == ref:
            return p.name
    # an inline component the writer gave no nozzles: give it one so the
    # segment still has somewhere to land
    name = f"p{len(item.ports) + 1}"
    item.ports.append(Port(name=name, side="east", dx=0.0, dy=0.0,
                           nozzle_id=f"{item.id}-{name}"))
    return name
