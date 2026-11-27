"""Read DEXPI XML, the format DEXPI 2 defines and its future versions keep.

Where a Proteus file leaves things to be worked out, this one states them. A
connection is an object naming its two ends, a nozzle names its chamber, and
the drawing is a separate layer that points at the plant, so a segment's
components need no reading off file order. Everything lands in the same
`Drawing` and `Report` the Proteus reader fills, so nothing downstream knows
which format a drawing came from.

The file's `id` is only unique within the file. What survives across exports is
a `PersistentIdentifier`, a value in a named context, and an object may have
several. The model here holds one per object, so the first is kept and the
others are reported. A file may also have none, the reference P&ID among them,
and those objects are then known only by their `id`.
The diagram layer has Y down and angles clockwise (specification p.129), the
opposite of the model here.

Attribute values come across as plain values. A file written back out as
Proteus therefore carries them in OpenPnID's own attribute set, not as the DEXPI
attributes they were.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

from .model import (Bubble, CENTRAL, Drawing, FIELD, Item, OffPageRef, OpenEnd, Pipe,
                    Port)
from .shapes import Symbol, all_known, register

# Parts inside a piece of equipment: real objects, but nothing a drawing here
# holds as its own, so they are counted rather than carried.
PARTS = ("Chambers", "TubeBundles", "Displacers", "Impellers", "Rotors", "Shafts", "Mounts")
# Typed fields of a Pipe, and where the file keeps them.
SEGMENT_FIELDS = {"fluid_code": "FluidCode", "piping_class": "PipingClassCode",
                  "dn": "NominalDiameterNumericalValueRepresentation",
                  "insulation": "InsulationType"}


def _slope(text: str | None) -> str | None:
    """Inclination back as the drawing writes it: 1 Percent -> 1:100, 0.3 -> 0.3%."""
    found = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*(\w*)", (text or "").strip())
    if not found:
        return text or None
    pct = float(found.group(1)) * (100 if found.group(2) == "Fraction" else 1)
    if pct and abs(100 / pct - round(100 / pct)) < 1e-6:
        return f"1:{round(100 / pct)}"
    return f"{pct:g}%"


# Where an object's tag is, in order. A piping component's identifier is its
# PipingComponentNumber (specification p. 340; the reference P&ID and pyDEXPI
# put valve tags there); PipingComponentName is a classification code. Files
# this tool wrote before 2026-11-19 put the tag in the name, so the name is
# read as the tag only when nothing else gives one.
NAMES = ("TagName", "PipingComponentNumber", "PositionNumber", "PipingComponentName",
         "SignalConnectorNumber")


def _class(obj: ET.Element) -> str:
    return obj.get("type", "").split(".")[-1].split("/")[-1]


def _value(node: ET.Element) -> str:
    """A `Data` element as text, however it is typed."""
    child = next(iter(node), None)
    if child is None:
        return ""
    if child.tag == "DataReference":
        return child.get("data", "").rsplit(".", 1)[-1]
    if child.tag == "AggregatedDataValue":
        parts = {d.get("property"): _value(d) for d in child.findall("Data")}
        return " ".join(p for p in (parts.get("Value"), parts.get("Unit")) if p)
    return (child.text or "").strip()


def _data(obj: ET.Element, name: str) -> str | None:
    for node in obj.findall("Data"):
        if node.get("property") == name:
            return _value(node) or None
    return None


def _refs(obj: ET.Element, name: str) -> list[str]:
    """The objects a reference names. The model allows one end per connection
    (2.0.1 lets many connections share an end, not the reverse), but a file
    that names more is read as written rather than cut down to the first."""
    return [ref.lstrip("#") for node in obj.findall("References")
            if node.get("property") == name
            for ref in node.get("objects", "").split()]


def _parts(obj: ET.Element, name: str) -> list[ET.Element]:
    return [o for node in obj.findall("Components")
            if node.get("property") == name for o in node.findall("Object")]


def _identity(obj: ET.Element, report) -> dict:
    """The identity an object is known by, as the fields of a model object."""
    found = _parts(obj, "PersistentIdentifiers")
    report.persistent_in_file += len(found)
    if not found:
        return {}
    if len(found) > 1:
        report.skipped.append(f"{obj.get('id')} 有 {len(found)} 个持久标识，只带了第一个")
    report.persistent_ids += 1
    return {"persistent_id": _data(found[0], "Value"),
            "persistent_context": _data(found[0], "Context")}


def _point(node: ET.Element, height: float) -> tuple[float, float]:
    value = node.find("AggregatedDataValue")
    parts = {d.get("property"): float(_value(d)) for d in value.findall("Data")}
    return parts["X"], height - parts["Y"]


class _Reader:
    def __init__(self, path: Path, root: ET.Element):
        from .importer import Report

        self.root = root
        self.report = Report(source=path.name, format="DEXPI XML", units="mm")
        for imported in root.findall("Import"):
            found = re.search(r"/models/([\d.]+)/", imported.get("source", ""))
            if found:
                self.report.schema_version = found.group(1)
        self.objects = {o.get("id"): o for o in root.iter("Object") if o.get("id")}
        self.plant = next(o for o in root.iter("Object")
                          if o.get("type") == "Plant/PlantModel")
        self.sheet = next((o for o in root.iter("Object")
                           if o.get("type") == "Core/Diagram.Diagram"), None)
        self.height = float(_data(self.sheet, "MaxY") or 297) if self.sheet is not None else 297.0
        width = float(_data(self.sheet, "MaxX") or 420) if self.sheet is not None else 420.0
        name = (_data(self.sheet, "Name") if self.sheet is not None else None) or path.stem
        self.drawing = Drawing(drawing_no=name, width=width, height=self.height)
        self.drawing.title_block.title = "导入的图纸"
        model = root.find("Object")
        self.report.originating_system = (_data(model, "OriginatingSystemName") or ""
                                          if model is not None else "")
        self.nodes: dict[str, tuple[float, float]] = {}
        self.shapes: dict[str, ET.Element] = {}
        self.spots: dict[str, tuple[float, float]] = {}
        self.lines: dict[str, list] = {}
        self.owner: dict[str, tuple[Item, Port]] = {}     # nozzle or node -> where
        self.segment_pipe: dict[str, str] = {}             # segment id -> a pipe of it
        self.items: dict[str, Item] = {}

    # -- the drawing layer ---------------------------------------------------
    def read_diagram(self) -> None:
        positions: dict[str, tuple[float, float]] = {}
        for obj in self.root.iter("Object"):
            kind = _class(obj)
            if kind.endswith("NodePosition"):
                spot = next((n for n in obj.findall("Data")
                             if n.get("property") == "Position"), None)
                if spot is None:
                    continue
                xy = _point(spot, self.height)
                positions[obj.get("id")] = xy
                for node in _refs(obj, "Node"):
                    self.nodes[node] = xy
            elif kind == "RepresentationGroup":
                for target in _refs(obj, "Represents"):
                    # An instrument may be drawn by nothing but a node position.
                    own = next((_point(d, self.height) for n in _parts(obj, "NodePositions")
                                for d in n.findall("Data")
                                if d.get("property") == "Position"), None)
                    if own:
                        self.spots.setdefault(target, own)
                    usage = next((o for o in obj.iter("Object")
                                  if _class(o) == "ShapeUsage"), None)
                    if usage is not None:
                        self.shapes.setdefault(target, usage)
                    self.line_of(obj, target, positions)
        self.positions = positions

    def line_of(self, group, target, positions) -> None:
        for line in group.iter("Object"):
            if _class(line) == "ConnectorLine":
                self.lines.setdefault(target, []).append(line)

    def route(self, pipe_id: str) -> list | None:
        drawn = self.lines.get(pipe_id)
        if not drawn:
            return None
        line = drawn[0]
        points = []
        for node in line.findall("Data"):
            if node.get("property") == "InnerPoints":
                points.append(_point(node, self.height))
        start = next((self.positions.get(r) for r in _refs(line, "Source")), None)
        finish = next((self.positions.get(r) for r in _refs(line, "Target")), None)
        route = [*([start] if start else []), *points, *([finish] if finish else [])]
        return route if len(route) >= 2 else None

    def place_of(self, obj_id: str, fallback=None) -> tuple[float, float, float, bool]:
        usage = self.shapes.get(obj_id)
        if usage is None:
            x, y = fallback or (0.0, 0.0)
            return x, y, 0.0, False
        where = next(n for n in usage.findall("Data") if n.get("property") == "Position")
        x, y = _point(where, self.height)
        turned = float(_data(usage, "Rotation") or 0.0)
        return x, y, -turned % 360, _data(usage, "IsMirrored") == "true"

    # -- objects -------------------------------------------------------------
    def new_item(self, obj: ET.Element, kind: str, fallback=None) -> Item:
        cls = _class(obj)
        _known(cls, kind)
        x, y, turned, mirrored = self.place_of(obj.get("id"), fallback)
        # Equipment has a TagName. A piping component has no such property: what
        # the sheet prints beside it is its name, or a safety device's position.
        said = next((n for n in NAMES if _data(obj, n)), None)
        tag = _data(obj, said) if said else None
        item = Item(id=obj.get("id"), dexpi_class=cls, kind=kind, x=x, y=y,
                    tag=tag, rotation=turned, mirrored=mirrored,
                    **_identity(obj, self.report))
        item.attrs = {n.get("property"): _value(n) for n in obj.findall("Data")
                      if n.get("property") != said and _value(n)}
        # A standard property that is one of our datasheet fields comes back
        # as that field (NominalCapacityVolume -> Volume), so the editor shows it.
        from .catalog import datasheet_keys
        from .dexpi_attrs import property_field
        keys = datasheet_keys(cls)
        for prop in list(item.attrs):
            field = property_field(prop, keys)
            if field and field not in item.attrs:
                item.attrs[field] = item.attrs.pop(prop)
        self.drawing.items.append(item)
        self.items[item.id] = item
        self.report.items += 1
        self.report.known_classes.add(cls)
        return item

    def read_equipment(self) -> None:
        for obj in _parts(self.plant, "TaggedPlantItems"):
            item = self.new_item(obj, "equipment")
            self.own_fields(item, obj)
            for part in PARTS:
                # Counted as objects the file holds, and as ones nobody draws.
                found = len(_parts(obj, part))
                self.report.items += found
                self.report.logical += found
            for nozzle in _parts(obj, "Nozzles"):
                self.add_nozzle(item, nozzle)
            # A measurement taken on the equipment at no named nozzle.
            for mount in _parts(obj, "Mounts"):
                self.owner[mount.get("id")] = (item, None)

    @staticmethod
    def own_fields(item: Item, obj: ET.Element) -> None:
        """Back into the fields OpenPnID shows: the description as the service,
        and the design conditions of a one-chamber item as the item's own
        (where `dexpi_xml_write` put them). With several chambers they belong
        to one side or the other, so they are left in the file's terms."""
        from .dexpi_xml_write import CHAMBER_FIELDS, SERVICE
        from .model import chamber_key
        said = [one.findtext("Data[@property='Value']/String") or ""
                for node in obj.findall("Data") if node.get("property") == SERVICE[1]
                for one in node.iter("AggregatedDataValue")
                if one.get("type", "").endswith("SingleLanguageString")]
        if any(said) and SERVICE[0] not in item.attrs:
            item.attrs[SERVICE[0]] = " / ".join(x for x in said if x)
        chambers = _parts(obj, "Chambers")
        if len(chambers) == 1:
            for key, name in CHAMBER_FIELDS.items():
                value = _data(chambers[0], name)
                if value and key not in item.attrs:
                    item.attrs[key] = value
            return
        # Several: each side's values under its own name ("DesignP@tube").
        for chamber in chambers:
            side = _data(chamber, "SubTagName") or chamber.get("id")
            item.chambers[chamber.get("id")] = side
            for key, name in CHAMBER_FIELDS.items():
                value = _data(chamber, name)
                if value:
                    item.attrs.setdefault(chamber_key(key, side), value)

    def add_nozzle(self, item: Item, nozzle: ET.Element) -> None:
        nodes = [n.get("id") for n in _parts(nozzle, "Nodes")]
        spot = next((self.nodes[n] for n in nodes if n in self.nodes), None)
        chamber = _refs(nozzle, "Chamber")
        cls = _class(nozzle)
        port = Port(name=nozzle.get("id"), side="east",
                    dx=spot[0] - item.x if spot else 0.0,
                    dy=spot[1] - item.y if spot else 0.0,
                    nozzle_id=nozzle.get("id"),
                    chamber_id=chamber[0] if chamber else None,
                    sub_tag=_data(nozzle, "SubTagName"),
                    nozzle_class=None if cls == "Nozzle" else cls,
                    **_identity(nozzle, self.report))
        item.ports.append(port)
        self.report.nozzles += 1
        for key in (nozzle.get("id"), *nodes):
            self.owner[key] = (item, port)

    def read_segments(self) -> None:
        for system in _parts(self.plant, "PipingNetworkSystems"):
            segments = _parts(system, "Segments")
            for segment in segments:
                for obj in _parts(segment, "Items"):
                    self.add_inline(obj)
        for system in _parts(self.plant, "PipingNetworkSystems"):
            for segment in _parts(system, "Segments"):
                self.read_connections(system, segment)

    def add_inline(self, obj: ET.Element) -> None:
        cls = _class(obj)
        kind = "off_page" if "OffPageConnector" in cls else "piping_component"
        nodes = _parts(obj, "Nodes")
        spots = [self.nodes[n.get("id")] for n in nodes if n.get("id") in self.nodes]
        middle = (sum(p[0] for p in spots) / len(spots),
                  sum(p[1] for p in spots) / len(spots)) if spots else None
        item = self.new_item(obj, kind, middle)
        # The ends' sizes back as the item's own: one size, or a reducer's two.
        sizes = [_data(node, "NominalDiameterNumericalValueRepresentation") for node in nodes]
        if any(sizes) and kind == "piping_component":
            from .catalog import datasheet_keys
            if "SizeIn" in datasheet_keys(cls) and len(sizes) == 2:
                item.attrs.setdefault("SizeIn", sizes[0])
                item.attrs.setdefault("SizeOut", sizes[1])
            else:
                item.attrs.setdefault("Size", next(x for x in sizes if x))
        for node in nodes:
            spot = self.nodes.get(node.get("id"))
            port = Port(name=node.get("id"), side="east",
                        dx=spot[0] - item.x if spot else 0.0,
                        dy=spot[1] - item.y if spot else 0.0,
                        nozzle_id=node.get("id"))
            item.ports.append(port)
            self.owner[node.get("id")] = (item, port)
        self.owner[obj.get("id")] = (item, None)
        if kind == "off_page":
            by_number = next((r for r in _parts(obj, "ConnectorReference")
                              if _class(r).endswith("ByNumber")), None)
            item.off_page = OffPageRef(
                number=_data(obj, "PipeConnectorNumber"),
                ref_connector=(_data(by_number, "ReferencedConnectorNumber")
                               if by_number is not None else None),
                ref_drawing=(_data(by_number, "ReferencedDrawingNumber")
                             if by_number is not None else None))
            item.tag = item.tag or item.off_page.number

    def end(self, connection: ET.Element, side: str) -> list[tuple[Item, Port | None]]:
        out = []
        nodes = _refs(connection, f"{side}Node")
        for k, ref in enumerate(_refs(connection, f"{side}Item")):
            where = self.owner.get(ref)
            if where is None:
                self.report.skipped.append(f"连接端点 {ref} 不在图上")
                continue
            item, port = where
            node = self.owner.get(nodes[k]) if k < len(nodes) else None
            out.append((item, node[1] if node and node[0] is item else port))
        return out

    def read_connections(self, system: ET.Element, segment: ET.Element) -> None:
        rep, key = self.report, _data(system, "LineNumber") or system.get("id")
        shared = {field: _data(segment, name) or _data(system, name)
                  for field, name in SEGMENT_FIELDS.items()}
        shared["line_number"] = _data(system, "LineNumber")
        slope = _slope(_data(segment, "Inclination"))
        for connection in _parts(segment, "Connections"):
            starts = self.end(connection, "Source")
            finishes = self.end(connection, "Target")
            if not starts or not finishes:
                rep.connections += 1
                rep.dangling += 1
                near = (starts or finishes or [(None, None)])[0]
                rep.open_ends.append({
                    **{k: shared[k] for k in ("line_number", "fluid_code", "dn")},
                    "connected_item": near[0].id if near[0] else None,
                    "connected_port": near[1].name if near[1] else None,
                    "open_end": "target" if starts else "source" if finishes else "both",
                    "pipe": None, "inferred_to": None})
                self.drawing.open_ends.append(OpenEnd(
                    id=f"Open-{len(self.drawing.open_ends) + 1}",
                    item=near[0].id if near[0] else None,
                    port=near[1].name if near[1] else None,
                    side="target" if starts else "source" if finishes else "both",
                    line=key, route=self.route(connection.get("id")),
                    anchor=(near[0].x, near[0].y) if near[0] else None,
                    **shared, **_identity(connection, rep)))
                continue
            identity = _identity(connection, rep)
            for a, a_port in starts:
                for b, b_port in finishes:
                    rep.connections += 1
                    rep.pipes += 1
                    # A measurement may name the segment: it means this pipe.
                    self.segment_pipe.setdefault(
                        segment.get("id"),
                        connection.get("id") or f"PNS-{len(self.drawing.pipes) + 1}")
                    self.drawing.pipes.append(Pipe(
                        id=connection.get("id") or f"PNS-{len(self.drawing.pipes) + 1}",
                        from_item=a.id, from_port=self.port_name(a, a_port),
                        to_item=b.id, to_port=self.port_name(b, b_port),
                        line=key, route_points=self.route(connection.get("id")),
                        slope=slope, **shared, **identity))

    def fold_tees(self) -> None:
        """Two tees joined by a pipe, one drawn and one not, are one junction:
        DEXPI has no cross, so a writer (`dexpi_xml_write` among them) puts
        a four-way junction down as two tees and a pipe of no length. On the
        sheet it is one point, so it comes back as one."""
        drawn = set(self.shapes) | set(self.spots)
        for pipe in list(self.drawing.pipes):
            a, b = self.items.get(pipe.from_item), self.items.get(pipe.to_item)
            if a is None or b is None or a is b or pipe.route_points \
                    or a.dexpi_class != "PipeTee" or b.dexpi_class != "PipeTee":
                continue
            if a.id in drawn and b.id not in drawn:
                keep, gone, joints = a, b, (pipe.from_port, pipe.to_port)
            elif b.id in drawn and a.id not in drawn:
                keep, gone, joints = b, a, (pipe.to_port, pipe.from_port)
            else:
                continue
            self.drawing.pipes.remove(pipe)
            self.report.pipes -= 1
            self.report.connections -= 1
            keep.ports = [p for p in keep.ports if p.name != joints[0]]
            for port in gone.ports:
                if port.name != joints[1]:
                    port.dx, port.dy = gone.x + port.dx - keep.x, gone.y + port.dy - keep.y
                    keep.ports.append(port)
            for other in self.drawing.pipes:
                other.from_item = keep.id if other.from_item == gone.id else other.from_item
                other.to_item = keep.id if other.to_item == gone.id else other.to_item
            for end in self.drawing.open_ends:
                end.item = keep.id if end.item == gone.id else end.item
            for key, (item, port) in list(self.owner.items()):
                if item is gone:
                    self.owner[key] = (keep, port)
            self.drawing.items.remove(gone)
            del self.items[gone.id]
            self.report.items -= 1

    @staticmethod
    def port_name(item: Item, port: Port | None) -> str:
        if port is not None:
            return port.name
        name = f"p{len(item.ports) + 1}"
        item.ports.append(Port(name=name, side="east", dx=0.0, dy=0.0,
                               nozzle_id=f"{item.id}-{name}"))
        return name

    def text_spots(self) -> dict[str, tuple[float, float, float]]:
        """Where each object's first text is drawn, by what its group represents."""
        drawn: dict[str, tuple[float, float, float]] = {}
        for group in self.root.iter("Object"):
            if _class(group) != "RepresentationGroup":
                continue
            text = next((o for o in group.iter("Object") if _class(o) == "Text"), None)
            spot = None if text is None else next(
                (d for d in text.findall("Data") if d.get("property") == "Position"), None)
            if spot is None:
                continue
            for target in _refs(group, "Represents"):
                drawn.setdefault(target, (*_point(spot, self.height),
                                          float(_data(text, "Size") or 3.0)))
        return drawn

    def read_notes(self) -> None:
        """The plant model's Notes, each where its text label stands. A note
        drawn nowhere still comes in, at the sheet's top left corner, rather
        than being lost; its words are its NoteText, not what a label shows."""
        from .model import Note
        drawn: dict[str, tuple[float, float, float]] = {}
        for group in self.root.iter("Object"):
            if _class(group) != "RepresentationGroup":
                continue
            text = next((o for o in group.iter("Object") if _class(o) == "Text"), None)
            spot = None if text is None else next(
                (d for d in text.findall("Data") if d.get("property") == "Position"), None)
            if spot is None:
                continue
            for target in _refs(group, "Represents"):
                drawn.setdefault(target, (*_point(spot, self.height),
                                          float(_data(text, "Size") or 3.0)))
        local = {fid: fid for fid in self.items} | dict(self.segment_pipe) | {
            b.id: b.id for b in self.drawing.bubbles}
        about: dict[str, list[str]] = {}
        for obj in self.root.iter("Object"):
            for ref in _refs(obj, "ReferencedNotes"):
                if obj.get("id") in local:
                    about.setdefault(ref, []).append(local[obj.get("id")])
        for obj in _parts(self.plant, "Notes"):
            words = _language_text(obj, "NoteText")
            if not words:
                self.report.skipped.append(f"注释 {obj.get('id')} 没有文字")
                continue
            x, y, size = drawn.get(obj.get("id"), (10.0, self.height - 10.0, 3.0))
            self.drawing.notes.append(Note(
                id=obj.get("id"), text=words, x=x, y=y, size=size,
                number=_data(obj, "LocalNoteIdentifier"), about=about.get(obj.get("id"), []),
                **_identity(obj, self.report)))

    def read_breaks(self) -> None:
        """What `dexpi_xml_write` folds away, back into the fields the editor
        shows: a valve's fail position from its actuator's FailAction, and a
        property break's two sides from the segments either side of it."""
        from .dexpi_xml_write import BREAKS, FAIL_TEXT
        for actuator, valve in self.drawing.actuations:
            act, owner = self.items.get(actuator), self.items.get(valve)
            said = act.attrs.pop("FailAction", None) if act else None
            if said and owner is not None:
                owner.attrs.setdefault("FailPosition", FAIL_TEXT.get(said, said))
        side = {"PipingClassBreak": "piping_class", "NominalDiameterBreak": "dn",
                "InsulationBreak": "insulation", "CompositionBreak": "fluid_code"}
        for item in self.drawing.items:
            if item.dexpi_class != "PropertyBreak":
                continue
            up = next((p for p in self.drawing.pipes if p.to_item == item.id), None)
            down = next((p for p in self.drawing.pipes if p.from_item == item.id), None)
            for kind in BREAKS:
                said = item.attrs.get(kind)
                if said is None:
                    continue
                if said != kind:                     # NoPipingClassBreak and the like
                    item.attrs[kind] = ""
                    continue
                pair = [getattr(p, side[kind]) or "" if p else "" for p in (up, down)]
                item.attrs[kind] = " / ".join(pair) if any(pair) else kind

    def read_actuators(self) -> dict[str, str]:
        valve_of: dict[str, str] = {}
        for system in _parts(self.plant, "ActuatingSystems"):
            valves = [v for ref in _parts(system, "OperatedValveReference")
                      for v in _refs(ref, "Valve")]
            for actuator in _parts(system, "ControlledActuator"):
                spot = self.items[valves[0]].x, self.items[valves[0]].y + 13.5 \
                    if valves and valves[0] in self.items else (0.0, 0.0)
                item = self.new_item(actuator, "actuator", spot)
                item.tag = item.tag or _data(system, "ActuatingSystemNumber")
                if valves and valves[0] in self.items:
                    self.drawing.actuations.append((item.id, valves[0]))
            if valves:
                valve_of[system.get("id")] = valves[0]
        return valve_of

    def read_instruments(self, valve_of: dict[str, str]) -> None:
        loops = {}
        for loop in _parts(self.plant, "InstrumentationLoopFunctions"):
            number = _data(loop, "InstrumentationLoopFunctionNumber")
            for ref in _refs(loop, "ProcessInstrumentationFunctions"):
                loops[ref] = number
        from .model import INTERLOCK, Signal, Trip
        system_valve = dict(valve_of)
        links: list[tuple[str, str, str, dict]] = []      # line id, source ref, target ref, identity
        drive_of: dict[str, str] = {}                     # first ActuatingFunction -> its function
        local: dict[str, str] = {}                        # file ref -> what it is on the sheet
        spots = self.text_spots()
        for obj in _parts(self.plant, "ProcessInstrumentationFunctions"):
            sensors = _parts(obj, "ProcessSignalGeneratingFunctions")
            actuators = _parts(obj, "ActuatingFunctions")
            if actuators:
                drive_of[actuators[0].get("id")] = obj.get("id")
            for act in actuators:
                valve = next((system_valve.get(r) for r in _refs(act, "Systems")
                              if system_valve.get(r)), None)
                if valve:
                    local[act.get("id")] = valve
            for conn in _parts(obj, "SignalConnectors"):   # a signal connector lives here
                spot = self.spots.get(conn.get("id"))
                item = self.new_item(conn, "off_page", spot)
                local[conn.get("id")] = item.id
            for aef in _parts(obj, "ActuatingElectricalFunctions"):     # a trip
                x, y, _ = spots.get(aef.get("id"), (obj_xy := self.place_of(obj.get("id"))[:2])
                                    + (0.0,))
                self.drawing.trips.append(Trip(
                    id=aef.get("id"), text=_data(aef, "ActuatingElectricalFunctionNumber") or aef.get("id"),
                    x=x, y=y, **_identity(aef, self.report)))
                local[aef.get("id")] = aef.get("id")
            for line in _parts(obj, "SignalConveyingFunctions"):
                if _class(line) in ("SignalLineFunction", "SignalConveyingFunction"):
                    src, tgt = _refs(line, "Source"), _refs(line, "Target")
                    if src and tgt:
                        links.append((line.get("id"), src[0], tgt[0], _identity(line, self.report)))
            local[obj.get("id")] = obj.get("id")
            sensed = next((r for s in sensors for r in _refs(s, "SensingLocation")), None)
            driven = next((r for a in actuators for r in _refs(a, "Systems")), None)
            x, y, _, _ = self.place_of(obj.get("id"), self.spots.get(obj.get("id")))
            where = self.owner.get(sensed) if sensed else None
            on_pipe = self.segment_pipe.get(sensed) if sensed and not where else None
            self.drawing.bubbles.append(Bubble(
                id=obj.get("id"),
                tag=_data(obj, "ProcessInstrumentationFunctionNumber") or obj.get("id"),
                first=_data(obj, "ProcessInstrumentationFunctionCategory") or "",
                # Succeeding letters in ProcessInstrumentationFunctions (p. 280);
                # files written before D-17 kept them in the Modifier.
                succ=(_data(obj, "ProcessInstrumentationFunctions")
                      or _data(obj, "ProcessInstrumentationFunctionModifier") or ""),
                modifier=(_data(obj, "ProcessInstrumentationFunctionModifier")
                          if _data(obj, "ProcessInstrumentationFunctions") else None),
                x=x, y=y, loop=loops.get(obj.get("id")),
                location=CENTRAL if _data(obj, "Location") == CENTRAL else FIELD,
                attached_to=where[0].id if where else on_pipe,
                attached_port=where[1].name if where and where[1] else None,
                signal_to=valve_of.get(driven),
                sensor_tag=next((_data(s, "ProcessSignalGeneratingFunctionNumber")
                                 for s in sensors), None),
                actuator_tag=next((_data(a, "ActuatingFunctionNumber")
                                   for a in actuators), None),
                kind=INTERLOCK if _class(obj) == "ProcessSafetyFunction" else "instrument",
                voting=_data(obj, "VotingSystemRepresentation"),
                sil=_data(obj, "SafetyRelevanceClass"),
                **_identity(obj, self.report)))
            self.report.bubbles += 1
        # The signals between functions; a function's line to its own first
        # ActuatingFunction is its drive, which the balloon already says.
        for line_id, src, tgt, identity in links:
            if drive_of.get(tgt) == src:
                continue
            a, z = local.get(src), local.get(tgt)
            if a is None or z is None:
                if not (src in self.owner or tgt in self.owner):      # not a measuring line
                    self.report.skipped.append(f"信号线 {line_id} 的一头不在图上")
                continue
            self.drawing.signals.append(Signal(id=line_id, source=a, target=z, **identity))


def _language_text(obj: ET.Element, name: str) -> str | None:
    """A MultiLanguageString property as one text; several languages are joined by a line."""
    node = next((n for n in obj.findall("Data") if n.get("property") == name), None)
    if node is None:
        return None
    said = [one.findtext("Data[@property='Value']/String") or ""
            for one in node.iter("AggregatedDataValue")
            if one.get("type", "").endswith("SingleLanguageString")]
    return "\n".join(x for x in said if x) or _value(node) or None


def _known(cls: str, kind: str) -> None:
    """Make sure a class can be drawn, the way the Proteus reader does."""
    if any(sym.dexpi_class == cls for sym in all_known().values()):
        return
    register(Symbol(key=cls, shape=None,
                    element={"equipment": "Equipment", "off_page": "PipeOffPageConnector",
                             "actuator": "ActuatingSystemComponent"}.get(kind, "PipingComponent"),
                    dexpi_class=cls, kind=kind, rdl=None, iso_symbol=None, label=cls,
                    role="other", scale=1.0, datasheet=("Ident",), ports=(), geometry=(),
                    source="DEXPI XML 导入"))


def load(path: Path, root: ET.Element):
    reader = _Reader(path, root)
    reader.read_diagram()
    reader.read_equipment()
    reader.read_segments()
    reader.fold_tees()
    reader.read_instruments(reader.read_actuators())
    reader.read_breaks()
    reader.read_notes()
    reader.drawing._rebuild_seq()
    return reader.drawing, reader.report
