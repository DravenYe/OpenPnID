"""Write a Proteus 4.1 PlantModel. Does not use pyDEXPI."""
from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

from .dexpi_attrs import (LINE_FIELDS, OURS, SEGMENT_FIELDS,
                          proteus_name, uri as attr_uri)
from .catalog import (RDL, nozzle_spec, spec as class_spec,
                       symbol as class_symbol)
from .model import Drawing, Item, Pipe, chamber_key, chamber_names, split_chamber_key
from .layout import (label_spots, lettered_pipes, pipe_label_text,
                     pipe_marks, signal_lines)
from .sheet import inner_frame, primitives as sheet_primitives, size_of
from .shapes import Symbol, drawn_as, rotate_point, shape_catalogue


def _graphic(sym: Symbol, mirrored: bool = False) -> dict[str, str]:
    """The attribute that points an item at its ShapeCatalogue entry."""
    sym = drawn_as(sym, mirrored)[0]
    return {"ComponentName": sym.shape} if sym.shape and sym.geometry else {}


def _identity(sym: Symbol) -> dict[str, str]:
    """ComponentClass and its URI — omitted when the class is not known.

    A foreign file that never said what an object is does not become one by
    passing through here. One writer emits equipment with a ComponentName
    and no ComponentClass; inventing a class from the shape name would put a
    claim in the file that nobody made.
    """
    if not sym.dexpi_class:
        return {}
    out = {"ComponentClass": sym.dexpi_class}
    if sym.rdl:
        out["ComponentClassURI"] = sym.rdl
    return out


def _persistent(parent: ET.Element, drawing, obj) -> None:
    """Write the identity this object is known by.

    Proteus separates `PersistentID` from `ID`: the first survives across
    exports, the second need only be unique in the file. A system reading
    this file back matches on the first, so an object that returns without
    one is a *new* object to it — a round trip that dropped these would turn
    an update into a duplicate of the whole drawing, without any error.

    An imported object keeps the identifier and namespace it arrived with.
    One created here has its own, under `OPENPNID_CONTEXT`; OpenPnID never
    writes an identifier into somebody else's namespace. An imported object
    that arrived with none stays without one: its `ID` is not stable across
    the sender's exports, so anything derived from it would only look stable.

    The same identifier may legitimately land on several elements: one
    vendor's file stamps a tee and both centre lines either side of it with
    one id, because in its own model that whole branch is a single persisted
    object. Writing it back on each of them is fidelity, not duplication —
    de-duplicating would be us deciding which piece the vendor meant.
    """
    ident = obj.persistent_id
    if not ident:
        return
    el = ET.SubElement(parent, "PersistentID", Identifier=ident)
    context = obj.persistent_context or drawing.persistent_context
    if context:
        el.set("Context", context)


def _scale(parent: ET.Element, sym: Symbol) -> None:
    if sym.scale != 1.0:
        ET.SubElement(parent, "Scale", X=f"{sym.scale:g}", Y=f"{sym.scale:g}")


SB = "http://sandbox.dexpi.org/rdl/"

# Which Label class each thing gets, following C01's vocabulary.
MARK_ELEMENT = {"flow": "PipeFlowArrow",
                "insulation": "InsulationSymbol",
                "slope": "PipeSlopeSymbol"}

LABEL_CLASS = {
    "equipment": "EquipmentTagNameLabel",
    "piping_component": "ValveLabel",
    "off_page": "Label",
    "actuator": "ActuatingSystemNumberLabel",
}
FONT, LABEL_H = "Calibri", 3.0


def _label(parent: ET.Element, label_id: str, label_class: str, text: str,
           x: float, y: float, owner_id: str, attribute: str,
           height: float = LABEL_H) -> None:
    """A drawn label, tied to the attribute it displays.

    Proteus does not want free text on a drawing: the Text carries a
    TextStringFormatSpecification pointing at the attribute it is showing, so
    a reader knows the tag on the sheet and the tag in the data are the same
    thing rather than two copies that can drift.
    """
    lab = ET.SubElement(parent, "Label", ID=label_id,
                        ComponentClass=label_class,
                        ComponentClassURI=SB + label_class)
    txt = ET.SubElement(lab, "Text", String=text, Font=FONT,
                        Height=f"{height:g}", Width="0",
                        Justification="CenterCenter")
    ET.SubElement(txt, "Presentation", R="0", G="0", B="0")
    _pos(txt, x, y)
    spec_el = ET.SubElement(txt, "TextStringFormatSpecification")
    ET.SubElement(spec_el, "ObjectAttributesReference", ItemID=owner_id,
                  DependantAttribute=attribute,
                  DependantAttributeContents="Value")


def _attr(parent: ET.Element, name: str, uri: str, value, fmt: str = "string") -> None:
    """One GenericAttribute.

    `value` is stringified here rather than at every call site. A nominal
    diameter is a number and callers write `dn=80`; without this the export
    dies deep inside ElementTree with "cannot serialize 80 (type int)",
    which names neither the attribute nor the pipe. Proteus attribute values
    are strings, so this is the right place for the conversion.
    """
    ET.SubElement(parent, "GenericAttribute",
                  Name=name, AttributeURI=uri, Format=fmt, Value=str(value))


def _attrs(parent: ET.Element, pairs: list[tuple[str, str, str]]) -> None:
    if not pairs:
        return
    box = ET.SubElement(parent, "GenericAttributes",
                        Set="DexpiAttributes", Number=str(len(pairs)))
    for name, uri, value in pairs:
        _attr(box, name, uri, value)


def _carried(parent: ET.Element, attrs: dict[str, str], meta: dict) -> None:
    """Attributes that came out of somebody else's file, written back whole.

    Each goes back into the set it came from, with the URI, the type, the
    value's own URI and the unit the source gave it — not into OpenPnID's
    private set as a bare string. A receiving system looks the attribute up
    by `AttributeURI`; demoted to a string in a set it does not know, a
    design pressure is no longer a design pressure, it is a note.

    `attrs` may also hold OpenPnID's own datasheet fields (`Service`,
    `DesignP`). Those have no DEXPI URI because they are ours, so they keep
    going to the OpenPnID set, where a reader can tell they are ours.
    """
    mine = {k: v for k, v in attrs.items() if k not in meta}
    by_set: dict[str, list[tuple[str, str]]] = {}
    for key, value in attrs.items():
        if key in meta:
            by_set.setdefault(meta[key].set, []).append((key, value))
    for aset, entries in by_set.items():
        box = ET.SubElement(parent, "GenericAttributes",
                            Set=aset, Number=str(len(entries)))
        for key, value in entries:
            spec = meta[key]
            ga = ET.SubElement(box, "GenericAttribute",
                               Name=spec.name or key,
                               Format=spec.fmt, Value=str(value))
            for attr, val in (("AttributeURI", spec.uri),
                              ("ValueURI", spec.value_uri),
                              ("Units", spec.units),
                              ("UnitsURI", spec.units_uri)):
                if val:
                    ga.set(attr, val)
    _sheet_attrs(parent, mine)


def _standard_fields(el: ET.Element, item: Item, attrs: dict[str, str]) -> dict[str, str]:
    """The datasheet fields that have a DEXPI property on this class (容积,
    转速, 功率, 能力, 扬程, 整定压力; D-14), written as that property the way the
    vendor files write a quantity: its own name and URI, a double with its unit.
    Returns the rest, which stay openPID's own."""
    from .dexpi_attrs import FIELD_PROPERTIES, field_property
    from .dexpi_model import model
    from .dexpi_xml_write import design_value
    m = model()
    owner = m.qualified(item.dexpi_class) or item.dexpi_class
    typed, rest = [], {}
    for key, value in attrs.items():
        prop = field_property(key, item.dexpi_class, m) if key in FIELD_PROPERTIES else None
        said = design_value(prop, str(value).strip(), m, owner) if prop and str(value).strip() else None
        if said is None or isinstance(said, str):
            rest[key] = value
            continue
        typed.append(dict(Name=prop, AttributeURI=attr_uri(prop), Format="double",
                          Value=f"{said[0]:g}", Units=said[2]))
    if typed:
        box = ET.SubElement(el, "GenericAttributes", Set="DexpiAttributes", Number=str(len(typed)))
        for one in typed:
            ET.SubElement(box, "GenericAttribute", **one)
    return rest


def _sheet_attrs(parent: ET.Element, attrs: dict[str, str]) -> None:
    if not attrs:
        return
    box = ET.SubElement(parent, "GenericAttributes",
                        Set="OpenPnID", Number=str(len(attrs)))
    for name, value in attrs.items():
        ET.SubElement(box, "GenericAttribute", Name=name, Format="string",
                      Value=str(value))


def _pos(parent: ET.Element, x: float, y: float, rotation: float = 0.0,
         mirrored: bool = False) -> None:
    """Proteus states the placement as a local frame, not as angles.

    Reference is the local X axis and Axis the local Z; Y follows as Z cross
    X. With Axis = +Z that is a plain rotation. With Axis = -Z the frame is
    left-handed, which is how Proteus says "mirrored" — the DEXPI C01
    reference P&ID places its angle safety valve exactly this way.

    Working the algebra through: a left-right mirror followed by a rotation
    of theta is Axis = -Z with Reference at theta + 180 degrees. Getting the
    180 wrong flips the symbol the other way, which still opens and still
    looks deliberate, so it is pinned by a test rather than by eye.
    """
    angle = rotation + 180.0 if mirrored else rotation
    rx, ry = rotate_point(1.0, 0.0, angle)
    rx, ry = (0.0 if abs(rx) < 1e-9 else rx), (0.0 if abs(ry) < 1e-9 else ry)
    pos = ET.SubElement(parent, "Position")
    ET.SubElement(pos, "Location", X=f"{x:.3f}", Y=f"{y:.3f}", Z="0")
    ET.SubElement(pos, "Axis", X="0", Y="0", Z="-1" if mirrored else "1")
    ET.SubElement(pos, "Reference", X=f"{rx:.6g}", Y=f"{ry:.6g}", Z="0")


def _cross(drawing: Drawing, item: Item) -> tuple[list[str], list[str]] | None:
    """A tee with more than three pipes on it, as the two tees it is written as.

    A tee is three pipe ends (specification p. 356) and DEXPI has no cross;
    no vendor file in the official test cases writes a tee with four nodes
    either. The first two ports in use stay on the drawn tee, the rest go to
    a second one at the same spot, joined to it by a pipe of no length — the
    split `dexpi_xml_write` makes, so both formats say the same thing.
    """
    if item.dexpi_class != "PipeTee":
        return None
    used = _joined_ports(drawing, item)
    return (used[:2], used[2:]) if len(used) > 3 else None


def _joined_ports(drawing: Drawing, item: Item) -> list[str]:
    """The ports something is joined to, in the item's port order."""
    joined = ({(p.from_item, p.from_port) for p in drawing.pipes}
              | {(p.to_item, p.to_port) for p in drawing.pipes}
              | {(e.item, e.port) for e in drawing.open_ends if e.item})
    return [p.name for p in item.ports if (item.id, p.name) in joined]


def _unjoined_tee_ports(drawing: Drawing | None, item: Item) -> set[str]:
    """A tee's ends with nothing on them, which are not written.

    The symbol has four ports so a branch can leave on either side, but a
    tee is three pipe ends (specification p. 356): the fourth, written as a
    node nothing connects to, was a warning from pyDEXPI for every tee on
    pilot sheet A. The native file already writes only the joined ones (D-15).
    A tee with nothing on it yet keeps all four, so it still has its shape.
    """
    if drawing is None or item.dexpi_class != "PipeTee":
        return set()
    used = _joined_ports(drawing, item)
    return {p.name for p in item.ports if p.name not in used} if used else set()


def _second_tee(item_id: str) -> str:
    return f"{item_id}-second"


def _endpoint_id(drawing: Drawing, item_id: str, port_name: str) -> str:
    item = drawing.get(item_id)
    port = item.port(port_name)
    if item.kind == "equipment":
        return port.nozzle_id
    halves = _cross(drawing, item)
    if halves and port_name in halves[1]:
        return _second_tee(item.id)
    return item.id


def _process_ports(item: Item, drawing: Drawing | None = None) -> list[str]:
    """Port names in the order `_embed_piping_component` writes their nodes."""
    default = f"{item.id}-DefaultNode"
    seen = set() if any(p.nozzle_id == default for p in item.ports) else {default}
    skip = _unjoined_tee_ports(drawing, item)
    names = []
    for port in item.ports:
        if not port.nozzle_id or port.nozzle_id in seen or port.name in skip:
            continue
        seen.add(port.nozzle_id)
        names.append(port.name)
    return names


def _node_index(drawing: Drawing, item_id: str, port_name: str) -> str:
    """The 1-based place of a port among its component's process nodes.

    `Connection FromNode/ToNode` names the node a pipe leaves or enters by this
    number, as C01 does (a valve's outlet is 2, a tee's branch 3). Writing 1
    for every end made a pipe leaving a valve start at its inlet, so the one
    inlet node was claimed by the pipe arriving and the pipe leaving.
    Equipment ends at a nozzle and a connector has one node: both are 1.
    """
    item = drawing.get(item_id)
    if item.kind != "piping_component":
        return "1"
    halves = _cross(drawing, item)
    if halves:     # the drawn tee: line, joint, line; the second: joint, line, line
        first, second = halves
        return str((1, 3)[first.index(port_name)] if port_name in first
                   else second.index(port_name) + 2)
    names = _process_ports(item, drawing)
    return str(names.index(port_name) + 1) if port_name in names else "1"


def _joins_at_main_node(item: Item, port_name: str, side: str,
                        drawing: Drawing | None = None) -> bool:
    """Whether a pipe next to this component, in the same segment, meets it at
    the node a reader assumes: the first node coming in, the second going out.

    A component written inside a segment is joined to its neighbours at those
    two nodes whatever the Connection says. A tee entered through its branch,
    or a valve run backwards, would be read as entered at the wrong node, so
    that component is written elsewhere and named by the Connection instead.
    """
    names = _process_ports(item, drawing)
    if port_name not in names:
        return True
    at = names.index(port_name) + 1
    return at == 1 if side == "target" or len(names) < 2 else at == 2


def _now() -> datetime:
    """The clock, as one function.

    Freezing the clock by patching `dumps` does not work: every test module
    does `from openpnid.proteus import dumps`, which binds the real function
    at import time, so replacing the module attribute afterwards changes
    nothing. That went unnoticed because only one test compares two exports,
    and it only failed when the two straddled a second — which is exactly
    the intermittent failure that took three attempts to pin down.

    One seam, below every caller, and no binding can get around it.
    """
    return datetime.now(timezone.utc)


def to_element(drawing: Drawing,
               timestamp: datetime | None = None) -> ET.Element:
    """Build the PlantModel.

    `timestamp` is injectable because otherwise the export is not
    reproducible: two runs a second apart produce different bytes, so you
    cannot diff two revisions of a drawing and see only what actually
    changed. That matters for 变更管理 — and it is how this turned up, as an
    intermittent test failure that only appeared when a comparison happened
    to straddle a second.
    """
    now = timestamp or _now()
    root = ET.Element("PlantModel")
    info = ET.SubElement(
        root, "PlantInformation",
        Application="OpenPnID", ApplicationVersion="0.1.0",
        Date=now.strftime("%Y-%m-%d"), Time=now.strftime("%H:%M:%S"),
        Discipline="PID", Is3D="no",
        OriginatingSystem="OpenPnID",
        OriginatingSystemVendor="OpenPnID contributors",
        OriginatingSystemVersion="0.1.0",
        SchemaVersion="4.1.1", Units="mm",
    )
    ET.SubElement(info, "UnitsOfMeasure")
    meta = ET.SubElement(root, "MetaData", ID="MetaData-1",
                         ComponentClass="MetaData",
                         ComponentClassURI=SB + "MetaData")
    tb = drawing.title_block
    _attrs(meta, [("DrawingNumberAssignmentClass",
                   SB + "DrawingNumberAssignmentClass", drawing.drawing_no),
                  ("DrawingTitleAssignmentClass",
                   SB + "DrawingTitleAssignmentClass", tb.title or ""),
                  ("RevisionNumberAssignmentClass",
                   SB + "RevisionNumberAssignmentClass", tb.revision or "")])
    # Number, title and revision are written above from the drawing's own
    # fields. A drawing read back from a file also carries them as attributes;
    # writing that copy too put each in the file twice, and a reader that
    # keeps one of two has to guess which.
    own = {"DrawingNumberAssignmentClass", "DrawingTitleAssignmentClass",
           "RevisionNumberAssignmentClass"}
    _carried(meta, {k: v for k, v in drawing.meta_attrs.items() if k not in own},
             drawing.meta_attr_meta)
    extent = ET.SubElement(root, "Extent")
    ET.SubElement(extent, "Min", X="0", Y="0", Z="0")
    ET.SubElement(extent, "Max",
                  X=f"{drawing.width:.1f}", Y=f"{drawing.height:.1f}", Z="0")

    _spots.clear()
    _spots.update(label_spots(drawing))
    _lines.clear()
    _lines.update(lettered_pipes(drawing))
    _marks.clear()
    _marks.update(pipe_marks(drawing))
    _label_n[0] = 0
    _segment_of.clear()
    _seg_n[0] = 0

    written: set[str] = set()
    for group in _by_line(drawing):
        _write_line(root, drawing, group, written)
    _write_open_lines(root, drawing, written)

    for item in drawing.items:
        if drawing.owner_of(item.id):
            continue        # composed into another item; written nested there
        if item.kind == "equipment":
            _write_equipment(root, drawing, item)
        elif item.kind == "off_page":
            _write_off_page(root, drawing, item)
        elif item.kind == "piping_component":
            _write_lonely_valve(root, drawing, item, written=written)

    _write_actuations(root, drawing)
    _write_instrumentation(root, drawing)
    _write_drawing_frame(root, drawing)
    _write_notes(root.find("Drawing"), drawing)
    _write_shape_catalogue(root, drawing)
    return root


# Label positions are worked out once by openpnid.layout so the tag sits in the
# same place in the DEXPI file as it does on our own sheet.
_spots: dict = {}
_lines: dict = {}
_marks: dict = {}
_label_n = [0]


def _next_label() -> int:
    _label_n[0] += 1
    return _label_n[0]


def _tag_label(parent: ET.Element, drawing: Drawing, item: Item) -> None:
    spot = _spots.get(item.id)
    if spot is None or not item.tag:
        return
    cls = LABEL_CLASS.get(item.kind, "Label")
    if class_spec(item.dexpi_class).role == "relief":
        cls = "SafetyValveOrFittingLabel"
    height = 3.4 if item.kind == "equipment" else 2.8
    _label(parent, f"{cls}-{_next_label()}", cls, item.tag, spot.x, spot.y,
           item.id, "TagName", height)


def _write_instrumentation(root: ET.Element, drawing: Drawing) -> None:
    """The instrument bubbles, as DEXPI objects rather than only ink.

    Without this the whole instrumentation layer shows on our own sheet and
    vanishes from the exported file — the loops simply would not be there for
    anything downstream to read.
    """
    for i, b in enumerate(drawing.bubbles, 1):
        sym = class_symbol(b.symbol)
        cls = "ProcessSafetyFunction" if b.interlock else "ProcessInstrumentationFunction"
        pif = ET.SubElement(
            root, "ProcessInstrumentationFunction", ID=b.id,
            ComponentClass=cls, ComponentClassURI=SB + cls,
            ComponentName=sym.shape)
        _pos(pif, b.x, b.y)
        _persistent(pif, drawing, b)
        pairs = [("ProcessInstrumentationFunctionCategoryAssignmentClass",
                  SB + "ProcessInstrumentationFunctionCategoryAssignmentClass",
                  b.first),
                 ("ProcessInstrumentationFunctionNumberAssignmentClass",
                  SB + "ProcessInstrumentationFunctionNumberAssignmentClass",
                  b.tag)]
        # D-17: succeeding letters in ProcessInstrumentationFunctions, the
        # first letter's modifier (D, Q) in the Modifier (specification p. 280).
        if b.modifier:
            pairs.append(
                ("ProcessInstrumentationFunctionModifierAssignmentClass",
                 SB + "ProcessInstrumentationFunctionModifierAssignmentClass",
                 b.modifier))
        if b.succ:
            pairs.append(
                ("ProcessInstrumentationFunctionsAssignmentClass",
                 SB + "ProcessInstrumentationFunctionsAssignmentClass",
                 b.succ))
        # Voting and SIL under the names the DEXPI 1.x example files use.
        for name, value in (("VotingSystemRepresentationAssignmentClass", b.voting),
                            ("SafetyRelevanceClassAssignmentClass", b.sil)):
            if value:
                pairs.append((name, SB + name, value))
        _attrs(pif, pairs)
        # Field or control room, as DEXPI states it. It is the difference
        # between the two balloons ISA 5.1 draws, so leaving it out means
        # the drawing comes back with every instrument in the field.
        loc = ET.SubElement(pif, "GenericAttributes", Set="DexpiAttributes",
                            Number="1")
        ET.SubElement(loc, "GenericAttribute", Name="LocationSpecialization",
                      Format="anyURI", Value=b.location,
                      ValueURI=SB + b.location,
                      AttributeURI=SB + "LocationSpecialization")
        _carried(pif, b.attrs, b.attr_meta)
        _label(pif, f"ProcessInstrumentationFunctionLabel-{i}",
               "ProcessInstrumentationFunctionLabel", b.letters,
               b.x, b.y + 2.25, b.id,
               "ProcessInstrumentationFunctionCategory")
        if b.loop:
            loop = ET.SubElement(
                root, "InstrumentationLoopFunction", ID=f"Loop-{b.loop}-{i}",
                ComponentClass="InstrumentationLoopFunction",
                ComponentClassURI=SB + "InstrumentationLoopFunction")
            _attrs(loop, [("InstrumentationLoopFunctionNumberAssignmentClass",
                           SB + "InstrumentationLoopFunctionNumber"
                                "AssignmentClass", b.loop)])
            # "is a collection including" is what the reference drawing
            # writes: the loop gathers its functions, it does not refer to
            # them the way one object refers to another.
            ET.SubElement(loop, "Association",
                          Type="is a collection including", ItemID=b.id)
        _write_signal_chain(pif, drawing, b, i)
        # the signal off-page connectors this instrument reaches: the one
        # place the schema lets them be
        reached = {b.signal_to, b.attached_to} | _connectors_of(drawing, b.id)
        for item in drawing.items:
            if item.id in reached and class_spec(
                    item.dexpi_class).element == "SignalOffPageConnector":
                _write_connector_element(pif, drawing, item,
                                         class_spec(item.dexpi_class))
    _write_signal_links(root, drawing)


def _connectors_of(drawing: Drawing, bubble_id: str) -> set[str]:
    """The signal connectors whose signal is written in this balloon's function:
    a connector into it, and one it sends to (a connector into a balloon is
    written there, one out of a balloon there too)."""
    out = set()
    for sig in drawing.signals:
        for end, other in ((sig.source, sig.target), (sig.target, sig.source)):
            if other == bubble_id and any(
                    i.id == end and class_spec(i.dexpi_class).element == "SignalOffPageConnector"
                    for i in drawing.items):
                out.add(end)
    return out


def _write_signal_links(root: ET.Element, drawing: Drawing) -> None:
    """The signals between functions: an InformationFlow of class
    SignalLineFunction, written in the function it starts from (or, from an
    incoming connector, in the one it reaches). A trip is that function's
    ActuatingElectricalFunction; a further valve, its ActuatingFunction."""
    pifs = {el.get("ID"): el for el in root.findall("ProcessInstrumentationFunction")}
    lines = {s.link: s for s in signal_lines(drawing) if s.link}
    trips = {t.id: t for t in drawing.trips}
    made: set[str] = set()
    for sig in drawing.signals:
        home = pifs.get(sig.source) or pifs.get(sig.target)
        if home is None:
            continue
        flow_id = f"SignalLineFunction-{sig.id}"
        end = sig.target
        if sig.target in trips and sig.target not in made:
            made.add(sig.target)
            trip = trips[sig.target]
            aef = ET.SubElement(home, "ActuatingElectricalFunction", ID=trip.id,
                                ComponentClass="ActuatingElectricalFunction",
                                ComponentClassURI=SB + "ActuatingElectricalFunction")
            _pos(aef, trip.x, trip.y)
            _persistent(aef, drawing, trip)
            _attrs(aef, [("ActuatingElectricalFunctionNumberAssignmentClass",
                          SB + "ActuatingElectricalFunctionNumberAssignmentClass", trip.text)])
        elif sig.target in _actuating_system:
            end = f"ActuatingFunction-{sig.id}"
            act = ET.SubElement(home, "ActuatingFunction", ID=end,
                                ComponentClass="ActuatingFunction",
                                ComponentClassURI=SB + "ActuatingFunction")
            ET.SubElement(act, "Association", Type="is logical end of", ItemID=flow_id)
            ET.SubElement(act, "Association", Type="is fulfilled by",
                          ItemID=_actuating_system[sig.target])
        _information_flow(home, flow_id, "SignalLineFunction", sig.source, end,
                          lines.get(sig.id), sig.source, sig.target)
        flow = home.findall("InformationFlow")[-1]
        _persistent(flow, drawing, sig)
        pid = flow.find("PersistentID")
        if pid is not None:                 # the base item's part comes first
            flow.remove(pid)
            flow.insert(0, pid)


# DEXPI states a loop in three parts, all owned by the bubble:
#   sensed thing → ProcessSignalGeneratingFunction
#                → MeasuringLineFunction   → the bubble
#   the bubble   → SignalConveyingFunction → ActuatingFunction
#                → the ActuatingSystem that drives the valve
# An Association from the bubble alone loses which end is which.
def _sensing_location(drawing: Drawing, b) -> str:
    """The nozzle a measurement is taken at, when one is chosen.

    DEXPI 2.0.1 does not let equipment be a sensing location (p. 286); a
    nozzle is one, and the reference drawing points its level instruments at
    nozzles. Proteus 4.1 has no Mount, so a measurement on equipment with no
    nozzle chosen still names the equipment: the native DEXPI file writes the
    Mount, this format cannot.
    """
    if b.attached_to in _segment_of:       # measured on a pipe: its segment
        return _segment_of[b.attached_to]
    item = next((i for i in drawing.items if i.id == b.attached_to), None)
    if item is not None and item.kind == "equipment" and b.attached_port:
        port = next((p for p in item.ports if p.name == b.attached_port), None)
        if port is not None and port.nozzle_id:
            return port.nozzle_id
    return b.attached_to


def _write_signal_chain(pif: ET.Element, drawing: Drawing, b, i: int) -> None:
    lines = {s.kind: s for s in signal_lines(drawing) if s.bubble == b.id
             and (s.kind == "measuring" or s.link == f"drive:{b.id}")}

    if b.attached_to:
        gen = ET.SubElement(
            pif, "ProcessSignalGeneratingFunction",
            ID=f"ProcessSignalGeneratingFunction-{i}",
            ComponentClass="ProcessSignalGeneratingFunction",
            ComponentClassURI=SB + "ProcessSignalGeneratingFunction")
        _attrs(gen, [("ProcessSignalGeneratingFunctionNumberAssignmentClass",
                      SB + "ProcessSignalGeneratingFunctionNumber"
                           "AssignmentClass", b.sensor_tag or b.tag)])
        ET.SubElement(gen, "Association", Type="is logical start of",
                      ItemID=f"MeasuringLineFunction-{i}")
        ET.SubElement(gen, "Association", Type="is located in",
                      ItemID=_sensing_location(drawing, b))
        _information_flow(
            pif, f"MeasuringLineFunction-{i}", "MeasuringLineFunction",
            f"ProcessSignalGeneratingFunction-{i}", b.id,
            lines.get("measuring"), _sensing_location(drawing, b), b.id)

    if b.signal_to:
        act = ET.SubElement(
            pif, "ActuatingFunction", ID=f"ActuatingFunction-{i}",
            ComponentClass="ActuatingFunction",
            ComponentClassURI=SB + "ActuatingFunction")
        driven = drawing.get(b.signal_to) if any(
            x.id == b.signal_to for x in drawing.items) else None
        _attrs(act, [("ActuatingFunctionNumberAssignmentClass",
                      SB + "ActuatingFunctionNumberAssignmentClass",
                      b.actuator_tag
                      or (driven.tag if driven else b.signal_to) or b.tag)])
        ET.SubElement(act, "Association", Type="is logical end of",
                      ItemID=f"SignalLineFunction-{i}")
        system = _actuating_system.get(b.signal_to)
        if system:
            ET.SubElement(act, "Association", Type="is fulfilled by",
                          ItemID=system)
        # The specification's class for a signal line (p. 294), as the DEXPI
        # example files write it; SignalConveyingFunction is its parent.
        _information_flow(
            pif, f"SignalLineFunction-{i}", "SignalLineFunction",
            b.id, f"ActuatingFunction-{i}",
            lines.get("signal"), b.id, b.signal_to)


def _information_flow(parent: ET.Element, flow_id: str, flow_class: str,
                      start: str, end: str, line, from_id: str,
                      to_id: str) -> None:
    flow = ET.SubElement(parent, "InformationFlow", ID=flow_id,
                         ComponentClass=flow_class,
                         ComponentClassURI=SB + flow_class)
    ET.SubElement(flow, "Association", Type="has logical start", ItemID=start)
    ET.SubElement(flow, "Association", Type="has logical end", ItemID=end)
    if line is not None:
        cl = ET.SubElement(flow, "CenterLine", NumPoints=str(len(line.points)))
        ET.SubElement(cl, "Presentation", LineType="1", LineWeight="0.2",
                      R="0", G="0.501960784", B="0")
        for x, y in line.points:
            ET.SubElement(cl, "Coordinate", X=f"{x:.3f}", Y=f"{y:.3f}")
    ET.SubElement(flow, "Connection", FromID=from_id, ToID=to_id,
                  FromNode="2", ToNode="2")


def _write_drawing_frame(root: ET.Element, drawing: Drawing) -> None:
    """The sheet itself as a DEXPI object, with its border."""
    # The attributes and the child order are the schema's, not a guess:
    # Proteus 4.1.1 gives <Drawing> a required Name and a required Type fixed
    # to "PID", allows no ID at all, and wants Presentation first with Extent
    # optional after it. We had an ID, no Type, and Extent where Presentation
    # belongs — three errors that validated against nothing until the schema
    # was actually run.
    landscape = drawing.width >= drawing.height
    drw = ET.SubElement(
        root, "Drawing", Name=drawing.drawing_no, Type="PID",
        Size=size_of(drawing.width, drawing.height) or "custom",
        Orientation="Landscape" if landscape else "Portrait")
    if drawing.title_block.title:
        drw.set("Title", drawing.title_block.title)
    if drawing.title_block.revision:
        drw.set("Revision", str(drawing.title_block.revision))
    # The sheet's own Presentation is its colour. Giving it a LineType and a
    # LineWeight as well makes pyDEXPI read it as a stroke, and a Diagram's
    # background cannot be one: it drops the whole drawing graphics with it.
    ET.SubElement(drw, "Presentation", R="0", G="0", B="0")
    # Extent takes Min and Max; an empty one is not an Extent. And
    # DrawingBorder, like Drawing, allows Name and Size but no ID.
    sheet_ext = ET.SubElement(drw, "Extent")
    ET.SubElement(sheet_ext, "Min", X="0", Y="0", Z="0")
    ET.SubElement(sheet_ext, "Max", X=f"{drawing.width:g}",
                  Y=f"{drawing.height:g}", Z="0")
    # The document's own record-keeping, when the drawing came from another
    # system: its document number, status, revision count and the handle
    # that system files it under. Those are how it recognises the document
    # the way PersistentID is how it recognises an object.
    _carried(drw, drawing.doc_attrs, drawing.doc_attr_meta)
    border = ET.SubElement(
        drw, "DrawingBorder", Name=f"{drawing.drawing_no}-border",
        Size=size_of(drawing.width, drawing.height) or "custom")
    x, y, w, h = inner_frame(drawing.width, drawing.height)
    ext = ET.SubElement(border, "Extent")
    ET.SubElement(ext, "Min", X=f"{x:g}", Y=f"{y:g}", Z="0")
    ET.SubElement(ext, "Max", X=f"{x + w:g}", Y=f"{y + h:g}", Z="0")

    # The frame and title block travel in the file, the way C01 does it:
    # otherwise a reader knows the sheet's bounds but cannot draw the sheet.
    n = 0
    for prim in sheet_primitives(drawing.width, drawing.height,
                                 drawing.title_block):
        if prim["type"] == "line":
            pl = ET.SubElement(border, "PolyLine",
                               NumPoints=str(len(prim["points"])))
            ET.SubElement(pl, "Presentation", LineType="0",
                          LineWeight=f"{prim['width']:g}",
                          R="0", G="0", B="0")
            for px, py in prim["points"]:
                ET.SubElement(pl, "Coordinate", X=f"{px:g}", Y=f"{py:g}")
        else:
            n += 1
            tx, ty = prim["at"]
            # DEXPI has no label class for sheet furniture, so a plain Label.
            # Readers that take the class from the ID's first part (pyDEXPI
            # does) must find "Label" there: "DrawingBorderLabel-1" sent it
            # looking for a class 2.0.1 does not have.
            lab = ET.SubElement(drw, "Label", ID=f"Label-Border-{n}",
                                ComponentClass="Label",
                                ComponentClassURI=SB + "Label")
            just = {"start": "LeftCenter", "middle": "CenterCenter",
                    "end": "RightCenter"}[prim["anchor"]]
            txt = ET.SubElement(lab, "Text", String=prim["s"], Font=FONT,
                                Height=f"{prim['size']:g}", Width="0",
                                Justification=just)
            ET.SubElement(txt, "Presentation", R="0", G="0", B="0")
            _pos(txt, tx, ty)


# The note's own words and number, as attributes of its label (DEXPI 2.0.1
# Core/Note, p. 134, under 1.x-style attribute names).
NOTE_TEXT, NOTE_NUMBER = "NoteText", "LocalNoteIdentifier"


def _write_notes(drw: ET.Element, drawing: Drawing) -> None:
    """Each note as a NoteTextLabel on the drawing.

    Proteus has no note object, and wants no free text (see `_label`): so the
    label carries the words as its own attributes and its Text points at that
    attribute. The ID starts with Label for readers that take the class from
    it (pyDEXPI), as the border labels do.
    """
    for k, note in enumerate(drawing.notes, 1):
        lab = ET.SubElement(drw, "Label", ID=f"Label-Note-{k}",
                            ComponentClass="NoteTextLabel",
                            ComponentClassURI=SB + "NoteTextLabel")
        _persistent(lab, drawing, note)
        pairs = [(NOTE_TEXT, SB + "NoteText", note.text)]
        if note.number:
            pairs.append((NOTE_NUMBER, SB + "LocalNoteIdentifier", note.number))
        _attrs(lab, pairs)
        rows = note.lines()
        txt = ET.SubElement(lab, "Text", String="\n".join(rows), Font=FONT,
                            Height=f"{note.size:g}", Width="0",
                            Justification="LeftBottom")
        if len(rows) > 1:
            txt.set("NumLines", str(len(rows)))
        ET.SubElement(txt, "Presentation", R="0", G="0", B="0")
        _pos(txt, note.x, note.y)
        spec_el = ET.SubElement(txt, "TextStringFormatSpecification")
        ET.SubElement(spec_el, "ObjectAttributesReference", ItemID=lab.get("ID"),
                      DependantAttribute=NOTE_TEXT, DependantAttributeContents="Value")
        # What it is about: an item and an instrument go by their own ID, a
        # pipe by the segment written for it.
        for target in note.about:
            ET.SubElement(lab, "Association", Type="is about",
                          ItemID=_segment_of.get(target, target))


def _write_shape_catalogue(root: ET.Element, drawing: Drawing) -> None:
    """Ship the geometry of every symbol this drawing uses, in the file.

    Without this the XML carries topology but no graphics, and a DEXPI viewer
    has nothing to draw. Only shapes actually placed are written.
    """
    used: list[Symbol] = []
    signalled = {x for b in drawing.bubbles for x in (b.signal_to, b.attached_to)}
    signalled |= {x for sig in drawing.signals for x in (sig.source, sig.target)}
    for item in drawing.items:
        # a signal connector no instrument reaches is not written (see
        # _write_off_page), so neither is its shape
        if (item.id not in signalled and class_spec(item.dexpi_class).element
                == "SignalOffPageConnector"):
            continue
        try:
            sym = class_spec(item.dexpi_class)
        except KeyError:
            continue
        # A mirrored letter-bearing symbol is drawn from its own Shape, so
        # that Shape has to be in the catalogue or the ComponentName points
        # at nothing and the viewer draws a blank.
        used.append(drawn_as(sym, item.mirrored)[0])
    for it in drawing.items:
        for port in it.ports if it.kind == "equipment" else ():
            used.append(class_symbol(nozzle_spec(port.nozzle_class)[2]))
    for b in drawing.bubbles:
        used.append(class_symbol(b.symbol))
    for marks in pipe_marks(drawing).values():
        used += [class_symbol(m.symbol) for m in marks]
    shape_catalogue(root, used)


# Proteus states a reference twice, once from each side; C01 does this for
# every `refers to`. Composite relations need no association at all — the
# nesting is the statement.
REFERS, REFERENCED = "refers to", "is referenced by"


def _write_relations(el: ET.Element, drawing: Drawing, item: Item) -> None:
    """Associations for this item, both directions, plus the DEXPI role."""
    pairs = []
    for rel in drawing.relations:
        if rel.kind != "reference":
            continue
        if rel.owner == item.id:
            ET.SubElement(el, "Association", Type=REFERS, ItemID=rel.target)
            pairs.append((rel.role, rel.target))
        elif rel.target == item.id:
            ET.SubElement(el, "Association", Type=REFERENCED, ItemID=rel.owner)
    if pairs:
        # Proteus associations carry no role, so which DEXPI attribute this is
        # would be lost. Kept in our own set rather than thrown away.
        box = ET.SubElement(el, "GenericAttributes", Set="OpenPnID",
                            Number=str(len(pairs)))
        for role, target in pairs:
            ET.SubElement(box, "GenericAttribute", Name=f"Reference:{role}",
                          Format="string", Value=target)


def _write_composites(el: ET.Element, drawing: Drawing, item: Item) -> None:
    """Items composed into this one are written inside its element."""
    for rel in drawing.children_of(item.id):
        child = drawing.get(rel.target)
        if child.kind == "equipment":
            _write_equipment(el, drawing, child)
        elif child.kind == "piping_component":
            _write_lonely_valve(el, drawing, child, force=True)


def _write_equipment(root: ET.Element, drawing: Drawing, item: Item) -> None:
    cls = class_spec(item.dexpi_class)
    el = ET.SubElement(root, "Equipment",
                       ID=item.id, **_identity(cls), **_graphic(cls, item.mirrored))
    _pos(el, item.x, item.y, item.rotation,
         drawn_as(cls, item.mirrored)[1])
    _scale(el, cls)
    _persistent(el, drawing, item)
    pairs = []
    if item.tag:
        pairs.append(("TagNameAssignmentClass", RDL["TagName"], item.tag))
    _attrs(el, pairs)
    # A chamber's own design values go on the chamber, below.
    _carried(el, _standard_fields(el, item, {k: v for k, v in item.attrs.items()
                                             if not split_chamber_key(k)}),
             item.attr_meta)
    _tag_label(el, drawing, item)
    for port in item.ports:
        nz_cls, nz_uri, nz_sym = nozzle_spec(port.nozzle_class)
        nz = ET.SubElement(el, "Nozzle", ID=port.nozzle_id,
                           ComponentClass=nz_cls, ComponentClassURI=nz_uri,
                           **_graphic(class_symbol(nz_sym)))
        pts = ET.SubElement(nz, "ConnectionPoints", NumPoints="2")
        ET.SubElement(pts, "Node", ID=f"{port.nozzle_id}-DefaultNode")
        node = ET.SubElement(pts, "Node", Type="process",
                             ID=f"{port.nozzle_id}-P")
        px, py = item.xy(port)
        angle = item.port_angle(port)
        _pos(node, px, py)
        _carried(node, port.node_attrs, port.node_attr_meta)
        _pos(nz, px, py, angle)      # the nozzle mark points out of the vessel
        _persistent(nz, drawing, port)
        pairs_nz = []
        if port.sub_tag:
            pairs_nz.append(("SubTagNameAssignmentClass", RDL["SubTag"], port.sub_tag))
        _attrs(nz, pairs_nz)
        _carried(nz, port.attrs, port.attr_meta)
        if port.chamber_id:
            ET.SubElement(nz, "Association", Type="is located in",
                          ItemID=port.chamber_id)
    _write_nested_chambers(el, drawing, item)
    _write_composites(el, drawing, item)
    _write_relations(el, drawing, item)


def _write_nested_chambers(el: ET.Element, drawing: Drawing, item: Item) -> None:
    """The chambers a drawing here implies. One read from a file is already
    an object of its own and goes out with the composites."""
    objects = {i.id for i in drawing.items}
    groups: dict[str, list] = {}
    for port in item.ports:
        if port.chamber_id and port.chamber_id not in objects:
            groups.setdefault(port.chamber_id, []).append(port)
    names = chamber_names(item)
    for ch_id, ports in groups.items():
        name = names.get(ch_id) or ("tube" if ports[0].name.startswith("tube") else "shell")
        ch = ET.SubElement(el, "Equipment", ID=ch_id,
                           ComponentClass="Chamber",
                           ComponentClassURI=RDL["Chamber"])
        _attrs(ch, [("SubTagNameAssignmentClass", RDL["SubTag"], name)])
        _chamber_design(ch, item, name)
        for port in ports:
            ET.SubElement(ch, "Association", Type="is the location of",
                          ItemID=port.nozzle_id)


def _chamber_design(ch: ET.Element, item: Item, name: str) -> None:
    """One chamber's design pressure, temperature and material, written the
    way the vendor files in the official test cases write them on a Chamber:
    the attribute's own name, a double with its unit for the quantities.
    A value that is not a number with a unit stays in OpenPnID's set."""
    from .dexpi_xml_write import CHAMBER_FIELDS, design_value
    typed, loose = [], {}
    for key, attribute in CHAMBER_FIELDS.items():
        value = str(item.attrs.get(chamber_key(key, name), "")).strip()
        if not value:
            continue
        said = design_value(attribute, value)
        if said is None:
            loose[chamber_key(key, name)] = value
        elif isinstance(said, str):
            typed.append(dict(Name=f"{attribute}AssignmentClass", AttributeURI=attr_uri(attribute),
                              Format="string", Value=said))
        else:
            typed.append(dict(Name=attribute, AttributeURI=attr_uri(attribute), Format="double",
                              Value=f"{said[0]:g}", Units=said[2]))
    if typed:
        box = ET.SubElement(ch, "GenericAttributes", Set="DexpiAttributes", Number=str(len(typed)))
        for one in typed:
            ET.SubElement(box, "GenericAttribute", **one)
    _sheet_attrs(ch, loose)


_actuating_system: dict[str, str] = {}


def _write_actuations(root: ET.Element, drawing: Drawing) -> None:
    """Every actuator on the sheet, whether or not it drives a valve.

    An actuator placed but not yet attached still has to reach the file — a
    symbol that shows on screen and silently vanishes on export is the worst
    kind of bug, because the drawing looks right.
    """
    _actuating_system.clear()
    attached = {a for a, _ in drawing.actuations}
    orphans = [(it.id, None) for it in drawing.items
               if it.kind == "actuator" and it.id not in attached]
    for i, (act_id, valve_id) in enumerate(list(drawing.actuations) + orphans, 1):
        act = drawing.get(act_id)
        sys_el = ET.SubElement(
            root, "ActuatingSystem",
            ID=f"ActuatingSystem-{i}",
            ComponentClass="ActuatingSystem",
            ComponentClassURI=RDL["ActuatingSystem"],
        )
        act_sym = class_spec("ControlledActuator")
        comp = ET.SubElement(
            sys_el, "ActuatingSystemComponent",
            ID=act.id, ComponentClass="ControlledActuator",
            ComponentClassURI=RDL["ControlledActuator"], **_graphic(act_sym),
        )
        _pos(comp, act.x, act.y, act.rotation,
             drawn_as(act_sym, act.mirrored)[1])
        _scale(comp, act_sym)
        _persistent(comp, drawing, act)
        if act.tag:
            _attrs(comp, [("TagNameAssignmentClass", RDL["TagName"], act.tag)])
            _tag_label(comp, drawing, act)
        if valve_id is None:
            continue        # not attached to a valve yet
        ref = ET.SubElement(
            sys_el, "ActuatingSystemComponent",
            ID=f"OperatedValveReference-{i}",
            ComponentClass="OperatedValveReference",
            ComponentClassURI=RDL["OperatedValveReference"],
        )
        ET.SubElement(ref, "Association", Type=REFERS, ItemID=valve_id)
        _actuating_system[valve_id] = sys_el.get("ID")


def _write_off_page(root: ET.Element, drawing: Drawing, item: Item) -> None:
    """An off-page connector no pipe reaches.

    The schema gives each kind exactly one home, and the root is neither:
    a PipeOffPageConnector lives in a PipingNetworkSegment, a
    SignalOffPageConnector in a ProcessInstrumentationFunction. Writing
    them at the root made any drawing with a signal connector, or with a
    pipe connector not yet piped, fail validation — including a drawing
    whose only object is the connector just placed.

    A signal connector is written by the instrument that signals to it, in
    `_write_instrumentation`. One that no instrument reaches has no place
    in the file at all; the drawing check already reports it as dangling.
    A pipe connector gets a segment of its own, the way a valve on no line
    does: on the drawing, and on no line.
    """
    used = any(item.id in (p.from_item, p.to_item) for p in drawing.pipes)
    if used:
        return
    cls = class_spec(item.dexpi_class)
    if cls.element != "PipeOffPageConnector":
        return
    holder = ET.SubElement(
        root, "PipingNetworkSystem", ID=f"PNS-for-{item.id}",
        ComponentClass="PipingNetworkSystem",
        ComponentClassURI=RDL["PipingNetworkSystem"])
    root = ET.SubElement(
        holder, "PipingNetworkSegment", ID=f"PNS-for-{item.id}-1",
        ComponentClass="PipingNetworkSegment",
        ComponentClassURI=RDL["PipingNetworkSegment"])
    _write_connector_element(root, drawing, item, cls)


def _write_connector_element(parent: ET.Element, drawing: Drawing,
                             item: Item, cls) -> None:
    el = ET.SubElement(parent, cls.element, ID=item.id,
                       **_identity(cls), **_graphic(cls, item.mirrored))
    _pos(el, item.x, item.y, item.rotation,
         drawn_as(cls, item.mirrored)[1])
    _scale(el, cls)
    _persistent(el, drawing, item)
    number = (item.off_page.number if item.off_page else None) or item.tag
    if number and cls.element == "SignalOffPageConnector":
        name = "SignalOffPageConnectorNumberAssignmentClass"
        _attrs(el, [(name, SB + name, number)])
    _connector_reference(el, drawing, item)
    _tag_label(el, drawing, item)


def _write_lonely_valve(root: ET.Element, drawing: Drawing, item: Item,
                        force: bool = False,
                        written: set[str] | None = None) -> None:
    """A valve not sitting on any pipe is still exported so it is not silent.

    In a segment of its own, though. A PipingComponent has no place directly
    under PlantModel — the schema puts it inside a PipingNetworkSegment, and
    writing it at the root produced a file that parsed and did not validate.
    A one-component segment with no connection says exactly what is true: the
    valve is on the drawing and on no line.
    """
    used = any(item.id in (p.from_item, p.to_item) for p in drawing.pipes)
    if used and item.id in (written or ()):
        used = True
    elif used and written is not None:
        used = False        # on pipes, but no segment could hold it: hold it here
    if used and not force:
        return
    cls = class_spec(item.dexpi_class)
    holder = ET.SubElement(
        root, "PipingNetworkSystem", ID=f"PNS-for-{item.id}",
        ComponentClass="PipingNetworkSystem",
        ComponentClassURI=RDL["PipingNetworkSystem"])
    seg = ET.SubElement(
        holder, "PipingNetworkSegment", ID=f"PNS-for-{item.id}-1",
        ComponentClass="PipingNetworkSegment",
        ComponentClassURI=RDL["PipingNetworkSegment"])
    el = ET.SubElement(seg, cls.element, ID=item.id,
                       **_identity(cls), **_graphic(cls, item.mirrored))
    _pos(el, item.x, item.y, item.rotation,
         drawn_as(cls, item.mirrored)[1])
    _scale(el, cls)
    _persistent(el, drawing, item)
    pairs = []
    if item.tag:
        pairs.append(("TagNameAssignmentClass", RDL["TagName"], item.tag))
    _attrs(el, pairs)
    _carried(el, _standard_fields(el, item, item.attrs), item.attr_meta)
    # Its connection points too. A valve reached this branch because no pipe
    # in *our* model ends at it — which happens to every component in the
    # middle of a segment that strings several together — and its nodes
    # carry the diameters. Dropping them because of how we split segments
    # would lose data the drawing never lost.
    skip = _unjoined_tee_ports(drawing, item)     # numbered the same as in a segment
    ports = [port for port in item.ports if port.name not in skip]
    if ports:
        pts = ET.SubElement(el, "ConnectionPoints",
                            NumPoints=str(len(ports)))
        for port in ports:
            node = ET.SubElement(pts, "Node", Type="process",
                                 ID=port.nozzle_id)
            px, py = item.xy(port)
            _pos(node, px, py)
            _carried(node, port.attrs, port.attr_meta)
    _tag_label(el, drawing, item)
    _write_relations(el, drawing, item)


def _by_line(drawing: Drawing) -> list[list[Pipe]]:
    """The drawing's pipes grouped the way DEXPI groups them: by line.

    A `PipingNetworkSystem` *is* the line, and its segments are the runs
    that make it up. Writing one system per segment — which this did until
    the round trip was measured — turns a line of ten segments into ten
    lines that all claim the same number, and a line number that is not
    unique is not a line number. On the reference drawing it turned 7 lines
    into 20.

    Pipes with no line number are not a line yet, so each keeps a system of
    its own rather than being lumped into one anonymous heap. Order follows
    the drawing so the file stays diffable.
    """
    groups: dict[str, list[Pipe]] = {}
    out: list[list[Pipe]] = []
    for pipe in drawing.pipes:
        key = pipe.line or pipe.line_number
        if not key:
            out.append([pipe])
            continue
        if key not in groups:
            groups[key] = []
            out.append(groups[key])
        groups[key].append(pipe)
    return out


def _field_pairs(pipes: list[Pipe], fields: dict[str, str]) -> list[tuple]:
    """The DEXPI attributes these pipes' fields amount to.

    Given several pipes it states what the line as a whole says, taking the
    first run that states each thing — a line whose segments disagree about
    the fluid is a drawing error, not something to average.
    """
    out = []
    for field, attribute in fields.items():
        value = _first(pipes, field)
        if value:
            out.append((proteus_name(attribute), attr_uri(attribute), value))
    return out


def _first(pipes: list[Pipe], field: str):
    """The first pipe in the line that states this, if any."""
    for pipe in pipes:
        value = getattr(pipe, field, None)
        if value:
            return value
    return None


def _write_line(root: ET.Element, drawing: Drawing, pipes: list[Pipe],
                written: set[str]) -> None:
    """One PipingNetworkSystem, and a segment inside it for each pipe."""
    head = pipes[0]
    number = head.line_number
    key = head.line or number
    spec = drawing.lines.get(key) if key else None
    sys_el = ET.SubElement(
        root, "PipingNetworkSystem",
        ID=(spec.id if spec and spec.id else head.id),
        ComponentClass="PipingNetworkSystem",
        ComponentClassURI=RDL["PipingNetworkSystem"],
    )
    # Every field the line states, under the name and URI the specification
    # gives it. A field filled in on our sheet and left out of the file is
    # worse than an empty one: it looks done.
    # …except one some of its segments leave blank: a reader fills a blank
    # segment from its line, so pilot sheet A's uninsulated drain stubs came back
    # with the line's insulation. Each segment states its own anyway.
    patchy = {f for f in SEGMENT_FIELDS
              if any(getattr(p, f, None) for p in pipes)
              and not all(getattr(p, f, None) for p in pipes)}
    _attrs(sys_el, _field_pairs(pipes, {f: a for f, a in LINE_FIELDS.items()
                                        if f not in patchy}))
    if spec:
        _carried(sys_el, spec.attrs, spec.attr_meta)

    # The number is printed wherever the line is drawn, so a line made of
    # several runs carries several labels — all on the one system.
    for pipe in pipes:
        spot = _lines.get(pipe.id)
        text = pipe_label_text(pipe)
        if spot and text:
            _label(sys_el, f"PipingNetworkSystemLabel-{_next_label()}",
                   "PipingNetworkSystemLabel", text, spot.x, spot.y,
                   sys_el.get("ID"), "LineNumber", 2.6)

    for pipe in pipes:
        _write_segment(sys_el, drawing, pipe, _segment_n(), written)
    for end in drawing.open_ends:
        if key and (end.line or end.line_number) == key:
            _write_open_segment(sys_el, drawing, end, _segment_n(), written)


def _write_open_lines(root: ET.Element, drawing: Drawing, written: set[str]) -> None:
    """The open lines no pipe of theirs brought into the file."""
    keys = {p.line or p.line_number for p in drawing.pipes}
    systems: dict = {}
    for end in drawing.open_ends:
        key = end.line or end.line_number
        if key and key in keys:
            continue
        sys_el = systems.get(key) if key else None
        if sys_el is None:
            spec = drawing.lines.get(key) if key else None
            sys_el = ET.SubElement(
                root, "PipingNetworkSystem",
                ID=(spec.id if spec and spec.id else f"PNS-{end.id}"),
                ComponentClass="PipingNetworkSystem",
                ComponentClassURI=RDL["PipingNetworkSystem"])
            _attrs(sys_el, _field_pairs([end], LINE_FIELDS))
            if spec:
                _carried(sys_el, spec.attrs, spec.attr_meta)
            systems[key] = sys_el
        _write_open_segment(sys_el, drawing, end, _segment_n(), written)


def _write_open_segment(sys_el: ET.Element, drawing: Drawing, end, n: int,
                        written: set[str]) -> None:
    """A segment with one end named, the way the drawing has it."""
    seg = ET.SubElement(
        sys_el, "PipingNetworkSegment", ID=f"PipingNetworkSegment-{n}",
        ComponentClass="PipingNetworkSegment",
        ComponentClassURI=RDL["PipingNetworkSegment"])
    _attrs(seg, _field_pairs([end], SEGMENT_FIELDS))
    _carried(seg, end.attrs, end.attr_meta)
    item = drawing.get(end.item) if end.item else None
    if item is not None and item.id not in written:
        if item.kind == "piping_component" and _cross(drawing, item):
            _write_cross(sys_el, drawing, item, written)
        elif item.kind == "piping_component":
            _embed_piping_component(seg, drawing, item)
            written.add(item.id)
        elif item.kind == "off_page":
            _embed_opc(seg, drawing, item)
            written.add(item.id)
    route = drawing.open_route(end)
    cl = ET.SubElement(seg, "CenterLine", NumPoints=str(len(route)))
    for x, y in route:
        ET.SubElement(cl, "Coordinate", X=f"{x:.3f}", Y=f"{y:.3f}")
    _persistent(cl, drawing, end)
    if item is not None:
        ref = _endpoint_id(drawing, end.item, end.port) if end.port else item.id
        side = "To" if end.side == "source" else "From"
        node = _node_index(drawing, end.item, end.port) if end.port else "1"
        ET.SubElement(seg, "Connection", {f"{side}ID": ref, f"{side}Node": node})


_seg_n = [0]
_segment_of: dict[str, str] = {}     # pipe id -> the segment written for it


def _segment_n() -> int:
    _seg_n[0] += 1
    return _seg_n[0]


def _write_segment(sys_el: ET.Element, drawing: Drawing, pipe: Pipe, n: int,
                   written: set[str]) -> None:
    seg = ET.SubElement(
        sys_el, "PipingNetworkSegment",
        ID=f"PipingNetworkSegment-{n}",
        ComponentClass="PipingNetworkSegment",
        ComponentClassURI=RDL["PipingNetworkSegment"],
    )
    _segment_of[pipe.id] = seg.get("ID")
    # The DEXPI reference P&ID states the fluid, the diameter and the piping
    # class on every segment as well as on the line above it — a segment may
    # differ, which is the whole point of a reducer. Writing them only on
    # the line left fifty attributes behind on the round trip.
    _attrs(seg, _field_pairs([pipe], SEGMENT_FIELDS))
    # What DEXPI has no segment attribute for. A PipingNetworkSegment
    # declares no material and no design pressure, so these say plainly
    # that they are OpenPnID's rather than posing as DEXPI attributes on a
    # class that does not have them.
    _sheet_attrs(seg, {f: getattr(pipe, f) for f in OURS if getattr(pipe, f)})
    _carried(seg, pipe.attrs, pipe.attr_meta)
    a, b = drawing.get(pipe.from_item), drawing.get(pipe.to_item)
    # An end that only a coordinate joined is not this segment's to claim.
    def embed(item: Item, side: str) -> None:
        if item.id in written or side == pipe.inferred_end:
            return
        port = pipe.from_port if side == "source" else pipe.to_port
        if item.kind == "piping_component" and _cross(drawing, item):
            _write_cross(sys_el, drawing, item, written)
            return          # two tees in a segment of their own
        if (item.kind == "piping_component"
                and not _joins_at_main_node(item, port, side, drawing)):
            return          # a segment of its own, below
        if item.kind == "piping_component":
            _embed_piping_component(seg, drawing, item)
            written.add(item.id)
        elif item.kind == "off_page":
            _embed_opc(seg, drawing, item)
            written.add(item.id)

    # The order of a segment's children is its topology: a reader takes the
    # CenterLine to be the pipe between the element before it and the one
    # after. Source end, pipe, target end. Writing both ends first made the
    # pipe leave from and arrive at the same valve.
    embed(a, "source")

    # Flow arrows, insulation bands and slope marks belong to the segment;
    # the Reference vector carries the direction, exactly as in C01.
    for k, mk in enumerate(_marks.get(pipe.id, []), 1):
        sym = class_symbol(mk.symbol)
        el = ET.SubElement(seg, MARK_ELEMENT[mk.kind],
                           ID=f"{MARK_ELEMENT[mk.kind]}-{n}-{k}",
                           ComponentName=sym.shape)
        _pos(el, mk.x, mk.y, mk.angle)
        _scale(el, sym)

    # Same router as the SVG/DXF/PDF sheets, so the CenterLine in the DEXPI
    # file is the pipe the reader sees, elbows included.
    route = drawing.route(pipe)
    cl = ET.SubElement(seg, "CenterLine", NumPoints=str(len(route)))
    for x, y in route:
        ET.SubElement(cl, "Coordinate", X=f"{x:.3f}", Y=f"{y:.3f}")
    # CenterLine is one of the few sequences in the schema: the identifier
    # goes after the coordinates, not before.
    _persistent(cl, drawing, pipe)
    embed(b, "target")
    joined = {}
    if pipe.inferred_end != "source":
        joined |= {"FromID": _endpoint_id(drawing, pipe.from_item, pipe.from_port),
                   "FromNode": _node_index(drawing, pipe.from_item, pipe.from_port)}
    if pipe.inferred_end != "target":
        joined |= {"ToID": _endpoint_id(drawing, pipe.to_item, pipe.to_port),
                   "ToNode": _node_index(drawing, pipe.to_item, pipe.to_port)}
    ET.SubElement(seg, "Connection", joined)


def _write_cross(sys_el: ET.Element, drawing: Drawing, item: Item,
                 written: set[str]) -> None:
    """A four-way junction: the drawn tee, a pipe of no length, and an undrawn
    tee at the same spot (see `_cross`). Readers that know the pattern — ours,
    and `dexpi_xml` for the native file — put the two back together."""
    if item.id in written:
        return
    written.add(item.id)
    first, second = _cross(drawing, item)
    cls = class_spec(item.dexpi_class)
    seg = ET.SubElement(
        sys_el, "PipingNetworkSegment", ID=f"PipingNetworkSegment-{_segment_n()}",
        ComponentClass="PipingNetworkSegment",
        ComponentClassURI=RDL["PipingNetworkSegment"])

    def tee(tee_id: str, names: list[str], joint: str, joint_first: bool,
            drawn: bool) -> ET.Element:
        el = ET.SubElement(seg, cls.element, ID=tee_id, **_identity(cls),
                           **(_graphic(cls, item.mirrored) if drawn else {}))
        pts = ET.SubElement(el, "ConnectionPoints", NumPoints=str(len(names) + 2))
        ET.SubElement(pts, "Node", ID=f"{tee_id}-DefaultNode")
        # The joint is the drawn tee's second node and the other tee's first:
        # a reader joins two components in a row in one segment from the
        # first one's second node to the next one's first, whatever the
        # Connection says. With the joint third, pyDEXPI joined the drawn
        # tee's second line to the other tee as well, one node on two ends.
        lines = [(item.port(n).nozzle_id, item.port(n)) for n in names]
        joint_node = (f"{item.id}-{joint}", None)
        nodes = ([joint_node, *lines] if joint_first
                 else [lines[0], joint_node, *lines[1:]])
        for node_id, port in nodes:
            node = ET.SubElement(pts, "Node", Type="process", ID=node_id)
            _pos(node, *(item.xy(port) if port else (item.x, item.y)))
            if port is not None:
                _carried(node, port.attrs, port.attr_meta)
        _pos(el, item.x, item.y, item.rotation, drawn_as(cls, item.mirrored)[1])
        _scale(el, cls)
        return el

    el = tee(item.id, first, "joint-1", False, True)
    _persistent(el, drawing, item)
    if item.tag:
        _attrs(el, [("TagNameAssignmentClass", RDL["TagName"], item.tag)])
    _carried(el, _standard_fields(el, item, item.attrs), item.attr_meta)
    _tag_label(el, drawing, item)
    _write_relations(el, drawing, item)
    cl = ET.SubElement(seg, "CenterLine", NumPoints="2")
    for _ in range(2):
        ET.SubElement(cl, "Coordinate", X=f"{item.x:.3f}", Y=f"{item.y:.3f}")
    tee(_second_tee(item.id), second, "joint-2", True, False)
    ET.SubElement(seg, "Connection", FromID=item.id, FromNode="2",
                  ToID=_second_tee(item.id), ToNode="1")


def _operated_by(drawing: Drawing, valve_id: str) -> str | None:
    """The OperatedValveReference id that points at this valve, if any."""
    for i, (_act, valve) in enumerate(drawing.actuations, 1):
        if valve == valve_id:
            return f"OperatedValveReference-{i}"
    return None


def _embed_piping_component(seg: ET.Element, drawing: Drawing,
                            item: Item) -> None:
    cls = class_spec(item.dexpi_class)
    # The Proteus element is the symbol's, not always "PipingComponent": a
    # PropertyBreak is a PipingNetworkSegmentItem, so DEXPI writes it as
    # <PropertyBreak>. Everything else in the library says "PipingComponent",
    # so this changes no existing output.
    if seg.find(f".//{cls.element}[@ID='{item.id}']") is not None:
        return
    el = ET.SubElement(seg, cls.element, ID=item.id,
                       **_identity(cls), **_graphic(cls, item.mirrored))
    # Node IDs are xs:ID, so they have to be unique in the whole file. An
    # imported component can already own a port called "<id>-DefaultNode" —
    # C01 names one exactly that — and adding our own synthetic default on
    # top of it writes the same ID twice. The file still parses; it stops
    # being valid, and every reader that resolves IDs gets one of the two.
    seen: set[str] = set()
    pts = ET.SubElement(el, "ConnectionPoints")
    default = f"{item.id}-DefaultNode"
    if not any(p.nozzle_id == default for p in item.ports):
        ET.SubElement(pts, "Node", ID=default)
        seen.add(default)
    skip = _unjoined_tee_ports(drawing, item)
    for port in item.ports:
        if not port.nozzle_id or port.nozzle_id in seen or port.name in skip:
            continue
        seen.add(port.nozzle_id)
        node = ET.SubElement(pts, "Node", Type="process", ID=port.nozzle_id)
        px, py = item.xy(port)
        _pos(node, px, py)
        _carried(node, port.attrs, port.attr_meta)
    pts.set("NumPoints", str(len(seen)))
    _pos(el, item.x, item.y, item.rotation,
         drawn_as(cls, item.mirrored)[1])
    _scale(el, cls)
    _persistent(el, drawing, item)
    pairs = []
    if item.tag:
        pairs.append(("TagNameAssignmentClass", RDL["TagName"], item.tag))
    _attrs(el, pairs)
    _carried(el, _standard_fields(el, item, item.attrs), item.attr_meta)
    # C01 states every reference from both sides; the actuator says
    # "refers to", so the valve has to say "is referenced by".
    ref_id = _operated_by(drawing, item.id)
    if ref_id:
        ET.SubElement(el, "Association", Type=REFERENCED, ItemID=ref_id)
    _tag_label(el, drawing, item)
    _write_relations(el, drawing, item)


def _connector_reference(el: ET.Element, drawing: Drawing, item: Item) -> None:
    """Where this line goes when it leaves the sheet.

    DEXPI has two forms and the right one depends on what is known: a direct
    object reference when the other connector is in this model, a reference
    by drawing + connector number when it is another document.

    Proteus 4.1 allows one `PipeOffPageConnectorReference` per connector, an
    annotation item of its own: it carries its ID, says which of the two forms
    it is in `ComponentClass`, and holds the attributes or the association
    itself — as the DEXPI 1.3 example drawings write it. The earlier writer
    nested the form inside an empty wrapper with no ID, and pyDEXPI skipped
    the reference.

    When the number of the other connector is known it is written by number:
    a package writes each sheet to its own file, and an object reference to a
    connector in another file names an ID this file does not have. The object
    form is used only when the other connector is in this drawing.

    Signals have the same two forms under their own class names — DEXPI does
    not share one reference class between pipes and signals, so the prefix
    follows the connector's own element.
    """
    ref = item.off_page
    if ref is None:
        return
    kind = "Signal" if class_spec(
        item.dexpi_class).element.startswith("Signal") else "Pipe"
    if ref.number:
        _attrs(el, [(f"{kind}ConnectorNumberAssignmentClass",
                     SB + f"{kind}ConnectorNumberAssignmentClass",
                     ref.number)])
    if ref.ref_connector:
        form = f"{kind}OffPageConnectorReferenceByNumber"
    elif ref.ref_item and any(i.id == ref.ref_item for i in drawing.items):
        form = f"{kind}OffPageConnectorObjectReference"
    else:
        return
    holder = ET.SubElement(el, f"{kind}OffPageConnectorReference",
                           ID=f"{item.id}-Reference", ComponentClass=form,
                           ComponentClassURI=SB + form)
    if form.endswith("ByNumber"):
        _attrs(holder, [
            ("ReferencedConnectorNumberAssignmentClass",
             SB + "ReferencedConnectorNumberAssignmentClass",
             ref.ref_connector),
            ("ReferencedDrawingNumberAssignmentClass",
             SB + "ReferencedDrawingNumberAssignmentClass",
             ref.ref_drawing or ""),
        ])
    else:
        ET.SubElement(holder, "Association", Type=REFERS, ItemID=ref.ref_item)


def _embed_opc(seg: ET.Element, drawing: Drawing, item: Item) -> None:
    cls = class_spec(item.dexpi_class)
    if seg.find(f".//{cls.element}[@ID='{item.id}']") is not None:
        return
    flow = "FlowOut" if "FlowOut" in cls.dexpi_class else "FlowIn"
    el = ET.SubElement(seg, cls.element, ID=item.id,
                       **_identity(cls), **_graphic(cls, item.mirrored))
    flow_attr = {"FlowOut": "1"} if flow == "FlowIn" else {"FlowIn": "1"}
    pts = ET.SubElement(el, "ConnectionPoints", NumPoints="2", **flow_attr)
    # An imported connector brings its own nodes, and the process one
    # carries the diameter of the line leaving the sheet. Replacing them
    # with a synthetic pair threw that away.
    real = [p for p in item.ports if p.attrs]
    if real:
        ET.SubElement(pts, "Node", ID=f"{item.id}-DefaultNode")
        node = ET.SubElement(pts, "Node", Type="process", ID=real[0].nozzle_id)
        _pos(node, item.x, item.y)
        _carried(node, real[0].attrs, real[0].attr_meta)
    else:
        ET.SubElement(pts, "Node", ID=f"{item.id}-DefaultNode")
        node = ET.SubElement(pts, "Node", Type="process", ID=f"{item.id}-P")
        _pos(node, item.x, item.y)
    _pos(el, item.x, item.y, item.rotation,
         drawn_as(cls, item.mirrored)[1])
    _scale(el, cls)
    _persistent(el, drawing, item)
    _connector_reference(el, drawing, item)
    _tag_label(el, drawing, item)


def dumps(drawing: Drawing, timestamp: datetime | None = None) -> str:
    root = to_element(drawing, timestamp)
    ET.indent(root, space="  ")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(
        root, encoding="unicode")


def write(drawing: Drawing, path: str | Path,
          timestamp: datetime | None = None) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dumps(drawing, timestamp), encoding="utf-8")
    return path
