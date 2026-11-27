"""Write a drawing as DEXPI XML, the format DEXPI 2 defines.

Proteus and this are two ways out of one model, and a drawing should survive
either. What this format cannot hold is reported, not lost quietly: DEXPI XML
only has the properties the model declares, so a field OpenPnID keeps for itself
(`Service`, `DesignP`), or a vendor's private attribute, has nowhere to go.

Every file written here is meant to pass both `dexpi_model.schema_errors()` and
`dexpi_model.errors()`. The second is what catches a property a class does not
have, which the schema alone would let through.

The model says a Shape must carry a `SymbolRegistrationNumber`, and some symbols
have no ISO number. The DEXPI reference P&ID fills those with the shape's name,
so that is what happens here.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .catalog import spec as class_spec
from .dexpi_attrs import FIELD_PROPERTIES, field_property
from .dexpi_model import Model, model
from .layout import label_spots, note_rows, signal_lines
from .model import CENTRAL, Drawing, Item, chamber_names, split_chamber_key

VERSION = "2.0.1"
MODELS = f"https://data.dexpi.org/models/{VERSION}"
UNKNOWN_STAND_IN = "Plant/Piping.PipeFitting"
# How other files name what DEXPI calls by its plain property name.
SUFFIXES = ("AssignmentClass", "Specialization")
# OpenPnID's own short fields that do have a DEXPI property behind them.
SHORT_NAMES = {"Size": "NominalDiameterRepresentation", "Fluid": "FluidCode",
               "PipingClass": "PipingClassCode"}
BLACK = {"R": 0, "G": 0, "B": 0}
# OpenPnID's own equipment fields that DEXPI has a place for (FINDINGS-DEXPI D-14).
# The design conditions belong to a chamber (specification p. 491, properties
# p. 497), where the reference P&ID writes them; the service is the
# equipment's description.
CHAMBER_FIELDS = {"DesignP": "UpperLimitDesignPressure", "DesignT": "UpperLimitDesignTemperature",
                  "Material": "MaterialOfConstructionCode"}
SERVICE = ("Service", "EquipmentDescription")
# A component's size is its ends' (DEXPI 2 gives a valve no diameter of its own;
# its PipingNodes have one): Size for every end, SizeIn / SizeOut for a reducer's.
SIZE_KEYS = ("Size", "SizeIn", "SizeOut")
NODE_SIZE = "NominalDiameterNumericalValueRepresentation"
# A line's fields the segment has no property for (specification p. 362): they
# go in the export report instead of disappearing.
NO_SEGMENT_HOME = {"material": "材料", "design_p": "设计压力", "design_t": "设计温度"}


# A control valve's fail position, as drawings write it, to DEXPI 2's own
# values. DEXPI keeps it on the actuator (ControlledActuator.FailAction,
# specification p. 278), not on the valve the editor shows it on.
FAIL_ACTION = (("FailClose", ("F.C", "FC", "故障关")),
               ("FailOpen", ("F.O", "FO", "故障开")),
               ("FailRetainPosition", ("F.L", "FL", "保位", "故障保位")))
FAIL_TEXT = {"FailClose": "F.C", "FailOpen": "F.O", "FailRetainPosition": "F.L"}
# A property break's four kinds. DEXPI only says whether each one breaks; the
# values either side are the segments' own (class, insulation, size).
BREAKS = ("PipingClassBreak", "NominalDiameterBreak", "InsulationBreak", "CompositionBreak")


def fail_action(text: str) -> tuple[str | None, str]:
    """"F.O(L)" -> ("FailOpen", "(L)"): the DEXPI value and what it cannot say."""
    said = (text or "").strip()
    flat = said.upper().replace(" ", "")
    for value, words in FAIL_ACTION:
        for word in words:
            if flat.startswith(word.upper()):
                rest = said[len(word):].strip() if said.upper().startswith(word.upper()) \
                    else flat[len(word):]
                # "FC（故障关）" says the same thing twice; nothing is lost
                inner = rest.strip("()（） ").upper().replace(" ", "")
                if any(inner == w.upper() for w in words):
                    rest = ""
                return value, rest
    return None, said


def slope_percent(text: str) -> tuple[float | None, str]:
    """A slope as DEXPI's Inclination takes it, in percent, and whatever else
    was written with it: "1:100" -> (1, ""), "0.5%" -> (0.5, ""),
    "1:100 → STR-201" -> (1, "→ STR-201"), which way it falls having no home."""
    text = (text or "").strip().replace("：", ":").replace("％", "%")
    ratio = re.match(r"1\s*:\s*(\d+(?:\.\d+)?)", text)
    if ratio and float(ratio.group(1)):
        return round(100 / float(ratio.group(1)), 6), text[ratio.end():].strip()
    pct = re.match(r"(\d+(?:\.\d+)?)\s*%", text)
    if pct:
        return float(pct.group(1)), text[pct.end():].strip()
    return None, text


def design_value(name: str, value: str, m: Model | None = None,
                 owner: str = "Plant/ProcessEquipment.Chamber"):
    """A value as property `name` of class `owner` takes it: the text for a
    string property, (number, unit type, unit) for a quantity, None when it
    cannot be one — words ("常压"), absolute pressures, a unit of the wrong
    kind (a mass flow where a volume flow is asked for), unknown units."""
    m = m or model()
    prop = m.property(owner, name)
    if prop is None:
        return None
    if "Builtin/String" in prop.types:
        return value
    found = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*(\S+?)\s*(?:[(（]\s*[gG]\s*[)）])?", value.strip())
    if not found:
        return None
    said = found.group(2).lower()
    unit = UNITS.get(said) or UNITS.get(said.removesuffix("g")) or said
    allowed = next((t for t in prop.types if t.startswith("Core/PhysicalQuantities.")
                    and t.endswith("Unit")), None)
    unit = next((u for u in m.enums.get(allowed, ()) if u.lower() == unit.lower()), None)
    if allowed is None or unit is None:
        return None
    return float(found.group(1)), allowed, unit
# How people write units, to the model's names for them.
UNITS = {"mpa": "Megapascal", "kpa": "Kilopascal", "pa": "Pascal", "bar": "Bar",
         "mbar": "Millibar", "psi": "PoundForcePerInchSquared", "℃": "DegreeCelsius",
         "°c": "DegreeCelsius", "c": "DegreeCelsius", "degc": "DegreeCelsius",
         "°f": "DegreeFahrenheit", "k": "Kelvin",
         "m3": "MetreCubed", "m³": "MetreCubed", "l": "Litre", "dm3": "DecimetreCubed",
         "kw": "Kilowatt", "w": "Watt", "mw": "Megawatt",
         "rpm": "ReciprocalMinute", "r/min": "ReciprocalMinute", "1/min": "ReciprocalMinute",
         "m3/h": "MetreCubedPerHour", "m³/h": "MetreCubedPerHour", "m3/min": "MetreCubedPerMinute",
         "m3/s": "MetreCubedPerSecond", "m3/d": "MetreCubedPerDay", "l/s": "LitrePerSecond",
         "m": "Metre", "mm": "Millimetre"}


@dataclass
class WriteReport:
    written: int = 0
    dropped: list[str] = field(default_factory=list)     # nowhere to put it
    stand_ins: list[str] = field(default_factory=list)   # class DEXPI does not have

    def text(self) -> str:
        out = [f"DEXPI XML  写出 {self.written} 个对象"]
        if self.stand_ins:
            out.append("类型待确认 " + "、".join(self.stand_ins))
        if self.dropped:
            out.append(f"放不进去的属性 {len(self.dropped)} 条，例如 "
                       + "；".join(self.dropped[:4]))
        return "\n".join(out)


def _id(text: str, used: set[str]) -> str:
    """DEXPI ids are letters, digits and underscores, starting with a letter."""
    base = re.sub(r"\W", "_", text, flags=re.ASCII) or "Object"
    base = base if re.match(r"[A-Za-z_]", base) else f"_{base}"
    name, n = base, 1
    while name in used:
        n += 1
        name = f"{base}_{n}"
    used.add(name)
    return name


class _Writer:
    def __init__(self, drawing: Drawing):
        self.d = drawing
        self.m: Model = model()
        self.report = WriteReport()
        self.used: set[str] = set()
        self.ids: dict[tuple, str] = {}
        self.spots = label_spots(drawing)
        self.shapes: dict[str, str] = {}
        self.catalogue: list[ET.Element] = []
        self.used_ports = self._used_ports()

    def _used_ports(self) -> dict[str, list[str]]:
        """The ports of each item something is joined to, in port order."""
        joined = {(p.from_item, p.from_port) for p in self.d.pipes} \
            | {(p.to_item, p.to_port) for p in self.d.pipes} \
            | {(e.item, e.port) for e in self.d.open_ends if e.item}
        return {it.id: [p.name for p in it.ports if (it.id, p.name) in joined]
                for it in self.d.items}

    # A tee is three pipe ends (specification p. 356) and DEXPI has no cross.
    # Where four lines meet at one point, the file gets two tees joined by a
    # pipe of no length, which is how a cross is made of standard fittings.
    def is_cross(self, item: Item) -> bool:
        return item.dexpi_class == "PipeTee" and len(self.used_ports[item.id]) > 3

    def owner(self, item: Item, port_name: str) -> str:
        """The file object a connection names at this end."""
        if item.kind == "equipment":
            port = item.port(port_name)
            return self.ref("port", item.id, port.nozzle_id or port.name)
        if self.is_cross(item) and port_name in self.used_ports[item.id][2:]:
            return self.ref("item", item.id, "second")
        return self.ref("item", item.id)

    # -- building blocks -----------------------------------------------------
    def ref(self, *key) -> str:
        """The file id of a thing, whichever part of the writer asks first."""
        if key not in self.ids:
            self.ids[key] = _id(str(key[-1]), self.used)
        return self.ids[key]

    def obj(self, parent, type_: str, ident: str | None = None) -> ET.Element:
        attrs = {"type": type_}
        if ident:
            attrs["id"] = ident
        self.report.written += 1
        return ET.SubElement(parent, "Object", attrs)

    @staticmethod
    def holder(obj, name: str) -> ET.Element:
        found = next((c for c in obj if c.tag == "Components"
                      and c.get("property") == name), None)
        return found if found is not None else ET.SubElement(obj, "Components", property=name)

    @staticmethod
    def link(obj, name: str, *targets: str) -> None:
        ET.SubElement(obj, "References", objects=" ".join(f"#{t}" for t in targets),
                      property=name)

    @staticmethod
    def data(obj, name: str, value, kind: str = "String") -> None:
        if value in (None, ""):
            return
        node = ET.SubElement(obj, "Data", property=name)
        ET.SubElement(node, kind).text = (
            str(value).lower() if kind == "Boolean" else str(value))

    @staticmethod
    def enum(obj, name: str, data: str) -> None:
        ET.SubElement(ET.SubElement(obj, "Data", property=name), "DataReference", data=data)

    def point(self, node, x: float, y: float) -> None:
        value = ET.SubElement(node, "AggregatedDataValue", type="Core/Diagram.Point")
        self.data(value, "X", f"{x:.3f}", "Double")
        self.data(value, "Y", f"{self.d.height - y:.3f}", "Double")

    def position(self, obj, x: float, y: float, name: str = "Position") -> None:
        self.point(ET.SubElement(obj, "Data", property=name), x, y)

    def stroke(self, obj, width: float = 0.35, dash: str = "Solid") -> None:
        value = ET.SubElement(ET.SubElement(obj, "Data", property="Stroke"),
                              "AggregatedDataValue", type="Core/Diagram.Stroke")
        color = ET.SubElement(ET.SubElement(value, "Data", property="Color"),
                              "AggregatedDataValue", type="Core/Diagram.Color")
        for channel, level in BLACK.items():
            self.data(color, channel, level, "Integer")
        self.enum(value, "DashStyle", f"Core/Diagram.DashStyle.{dash}")
        self.data(value, "Width", width, "Double")

    def class_of(self, item: Item) -> str:
        qualified = self.m.qualified(item.dexpi_class)
        if qualified and not self.m.classes[qualified].abstract:
            return qualified
        # Nothing in DEXPI for this: a fitting says least about what it does,
        # and the drawing still has to show what is on the line.
        self.report.stand_ins.append(item.tag or item.id)
        return UNKNOWN_STAND_IN

    def attributes(self, obj, item_class: str, values: dict, label: str) -> None:
        for key, value in values.items():
            if key in FIELD_PROPERTIES and str(value).strip():
                # A datasheet field with a standard home on this class (D-14).
                prop = field_property(key, item_class, self.m)
                said = design_value(prop, str(value), self.m, item_class) if prop else None
                if said is None or isinstance(said, str):
                    self.report.dropped.append(f"{label}.{key}（{value}）")
                    continue
                number, allowed, unit = said
                node = ET.SubElement(ET.SubElement(obj, "Data", property=prop), "AggregatedDataValue",
                                     type="Core/PhysicalQuantities.PhysicalQuantity")
                self.enum(node, "Unit", f"{allowed}.{unit}")
                self.data(node, "Value", number, "Double")
                continue
            name = key
            for suffix in SUFFIXES:
                name = name.removesuffix(suffix)
            name = SHORT_NAMES.get(name, name)
            prop = self.m.property(item_class, name)
            if key in ("Ident",) or not str(value).strip():
                continue
            if prop is None or prop.kind != "Data" or any(
                    c.get("property") == name for c in obj):
                self.report.dropped.append(f"{label}.{key}")
                continue
            if not self.value(obj, name, str(value), prop):
                self.report.dropped.append(f"{label}.{key}")

    def value(self, obj, name: str, value: str, prop) -> bool:
        if "Builtin/String" in prop.types:
            self.data(obj, name, value)
            return True
        if "Core/DataTypes.MultiLanguageString" in prop.types:
            # One language, the one it is written in, the way the reference P&ID
            # writes each of its languages.
            many = ET.SubElement(ET.SubElement(obj, "Data", property=name), "AggregatedDataValue",
                                 type="Core/DataTypes.MultiLanguageString")
            one = ET.SubElement(ET.SubElement(many, "Data", property="SingleLanguageStrings"),
                                "AggregatedDataValue", type="Core/DataTypes.SingleLanguageString")
            self.data(one, "Language", "zh" if re.search(r"[\u4e00-\u9fff]", value) else "en")
            self.data(one, "Value", value)
            return True
        for type_ in prop.types:
            if value in self.m.enums.get(type_, ()):
                self.enum(obj, name, f"{type_}.{value}")
                return True
        for kind, cast in (("Builtin/Double", float), ("Builtin/Integer", int)):
            if kind in prop.types:
                try:
                    self.data(obj, name, cast(value), kind.split("/")[1])
                    return True
                except ValueError:
                    return False
        return self.quantity(obj, name, value)

    def quantity(self, obj, name: str, value: str) -> bool:
        """`26.0 CubicMetre` back into a value and a unit the model knows."""
        found = re.fullmatch(r"(-?[\d.]+(?:[eE]-?\d+)?)\s+(\w+)", value)
        if not found:
            return False
        unit = next((f"{e}.{found.group(2)}" for e, lits in self.m.enums.items()
                     if e.startswith("Core/PhysicalQuantities.")
                     and found.group(2) in lits), None)
        if unit is None:
            return False
        node = ET.SubElement(ET.SubElement(obj, "Data", property=name), "AggregatedDataValue",
                             type="Core/PhysicalQuantities.PhysicalQuantity")
        self.enum(node, "Unit", unit)
        self.data(node, "Value", found.group(1), "Double")
        return True

    def identity(self, obj, thing) -> None:
        if thing.persistent_id:
            ident = self.obj(self.holder(obj, "PersistentIdentifiers"),
                             "Core/PersistentIdentifier")
            self.data(ident, "Context", thing.persistent_context
                      or self.d.persistent_context or "unknown")
            self.data(ident, "Value", thing.persistent_id)

    # -- the plant -----------------------------------------------------------
    def plant(self, parent) -> ET.Element:
        plant = self.obj(parent, "Plant/PlantModel", "PlantModel1")
        self.used.add("PlantModel1")
        self.piping(plant)
        self.equipment(plant)
        self.actuators(plant)
        self.instruments(plant)
        self.notes(plant)
        return plant

    def notes(self, plant) -> None:
        """Each note as DEXPI's own Core/Note in the plant model's Notes
        (specification p. 134): its number and its words."""
        prop = self.m.property("Core/Note", "NoteText")
        for note in self.d.notes:
            obj = self.obj(self.holder(plant, "Notes"), "Core/Note", self.ref("note", note.id))
            self.identity(obj, note)
            self.data(obj, "LocalNoteIdentifier", note.number)
            if prop is None or not self.value(obj, "NoteText", note.text, prop):
                self.drop(f"注释 {note.number or note.id} 的文字")

    def equipment(self, plant) -> None:
        for item in self.d.items:
            if item.kind != "equipment" or self.d.owner_of(item.id):
                continue
            cls = self.class_of(item)
            if not self.m.is_a(cls, "Plant/ProcessEquipment.Equipment") and \
                    self.m.property(cls, "TagName") is None:
                self.report.dropped.append(f"{item.tag or item.id} 不是设备类 {cls}")
                continue
            obj = self.obj(self.holder(plant, "TaggedPlantItems"), cls,
                           self.ref("item", item.id))
            self.data(obj, "TagName", item.tag)
            self.identity(obj, item)
            values = dict(item.attrs)
            if str(values.get(SERVICE[0], "")).strip() and self.m.property(cls, SERVICE[1]) \
                    and not str(values.get(SERVICE[1], "")).strip():
                values[SERVICE[1]] = values.pop(SERVICE[0])
            design = {k: values.pop(k) for k in CHAMBER_FIELDS if str(values.get(k, "")).strip()}
            per_chamber = {k: values.pop(k) for k in list(values) if split_chamber_key(k)}
            self.attributes(obj, cls, values, item.tag or item.id)
            self.chambers(obj, cls, item, design, per_chamber)
            for port in item.ports:
                self.nozzle(obj, item, port)
            # Measured on the equipment, at no nozzle the drawing names: the
            # equipment is not a sensing location, a Mount on it is (p. 645).
            if any(b.attached_to == item.id and not self.tapping(b, item)
                   for b in self.d.bubbles):
                self.obj(self.holder(obj, "Mounts"), "Plant/ProcessEquipment.Mount",
                         self.ref("mount", f"{item.id}-Mount"))

    def chambers(self, obj, cls: str, item: Item, design: dict,
                 per_chamber: dict | None = None) -> None:
        names = chamber_names(item)
        made = {}
        for chamber in dict.fromkeys([p.chamber_id for p in item.ports if p.chamber_id]
                                     + list(item.chambers)):
            made[chamber] = self.obj(self.holder(obj, "Chambers"),
                                     "Plant/ProcessEquipment.Chamber", self.ref("chamber", chamber))
            # The name a reader shows ("Chamber 1" on the reference P&ID) and
            # the one each side's design values are filed under here.
            if names.get(chamber, chamber) != chamber:
                self.data(made[chamber], "SubTagName", names[chamber])
        label = item.tag or item.id
        for key, value in (per_chamber or {}).items():
            if not str(value).strip():
                continue
            name, side = split_chamber_key(key)
            chamber = next((c for c, n in names.items() if n == side and c in made), None)
            if chamber is None or not self.chamber_value(made[chamber], CHAMBER_FIELDS[name],
                                                         str(value).strip()):
                self.report.dropped.append(f"{label}.{key}（{value}）")
        if not design:
            return
        if len(made) > 1 or not self.m.property(cls, "Chambers"):
            # One value for the whole item, and more than one chamber: which
            # side it is for is not on the drawing. Fill in each side instead.
            self.report.dropped += [f"{label}.{key}（多个腔室，请分腔室填）" for key in design]
            return
        chamber = next(iter(made.values())) if made else self.obj(
            self.holder(obj, "Chambers"), "Plant/ProcessEquipment.Chamber",
            self.ref("chamber", f"{item.id}-design"))
        for key, value in design.items():
            if not self.chamber_value(chamber, CHAMBER_FIELDS[key], str(value).strip()):
                self.report.dropped.append(f"{label}.{key}（{value}）")

    def chamber_value(self, chamber, name: str, value: str) -> bool:
        """A design condition in the chamber's own property: text for the
        material, a number with a unit the property allows for the rest.
        Words ("常压") and absolute pressures have no place there."""
        said = design_value(name, value, self.m)
        if said is None:
            return False
        if isinstance(said, str):
            self.data(chamber, name, said)
            return True
        number, allowed, unit = said
        node = ET.SubElement(ET.SubElement(chamber, "Data", property=name), "AggregatedDataValue",
                             type="Core/PhysicalQuantities.PhysicalQuantity")
        self.enum(node, "Unit", f"{allowed}.{unit}")
        self.data(node, "Value", number, "Double")
        return True

    def nozzle(self, parent, item: Item, port) -> None:
        cls = self.m.qualified(port.nozzle_class or "ProcessNozzle") \
            or "Plant/ProcessEquipment.ProcessNozzle"
        nozzle = self.obj(self.holder(parent, "Nozzles"), cls,
                          self.ref("port", item.id, port.nozzle_id or port.name))
        self.data(nozzle, "SubTagName", port.sub_tag or port.name)
        self.identity(nozzle, port)
        if port.chamber_id:
            self.link(nozzle, "Chamber", self.ref("chamber", port.chamber_id))
        self.obj(self.holder(nozzle, "Nodes"), "Plant/Piping.PipingNode",
                 self.ref("node", item.id, port.name))

    def piping(self, plant) -> None:
        lines: dict[str, list] = {}
        for pipe in self.d.pipes:
            lines.setdefault(pipe.line or pipe.line_number or pipe.id, []).append(pipe)
        placed: set[str] = set()
        for key, pipes in lines.items():
            system = self.obj(self.holder(plant, "PipingNetworkSystems"),
                              "Plant/Piping.PipingNetworkSystem", self.ref("line", key))
            first = pipes[0]
            self.data(system, "LineNumber", first.line_number)
            self.data(system, "FluidCode", first.fluid_code)
            self.data(system, "PipingClassCode", first.piping_class)
            self.data(system, "NominalDiameterNumericalValueRepresentation", first.dn)
            for pipe in pipes:
                self.segment(system, pipe, placed)
        for end in self.d.open_ends:
            key = end.line or end.line_number or end.id
            if key in lines:
                system = next(o for o in self.holder(plant, "PipingNetworkSystems")
                              if o.get("id") == self.ref("line", key))
            else:
                lines[key] = []
                system = self.obj(self.holder(plant, "PipingNetworkSystems"),
                                  "Plant/Piping.PipingNetworkSystem", self.ref("line", key))
                self.data(system, "LineNumber", end.line_number)
                self.data(system, "FluidCode", end.fluid_code)
                self.data(system, "PipingClassCode", end.piping_class)
                self.data(system, "NominalDiameterNumericalValueRepresentation", end.dn)
            self.open_segment(system, end, placed)
        loose = [i for i in self.d.items if i.kind in ("piping_component", "off_page")
                 and i.id not in placed and not self.d.owner_of(i.id)
                 and not self.is_signal_connector(i.id)]     # those live in a function
        if loose:
            # A segment is the only place a component can live. An unconnected
            # one still has to reach the file.
            system = self.obj(self.holder(plant, "PipingNetworkSystems"),
                              "Plant/Piping.PipingNetworkSystem", self.ref("line", "Unconnected"))
            segment = self.obj(self.holder(system, "Segments"),
                               "Plant/Piping.PipingNetworkSegment", self.ref("seg", "Unconnected"))
            for item in loose:
                self.inline(segment, item)
        for system in self.holder(plant, "PipingNetworkSystems"):
            for segment in self.holder(system, "Segments"):
                self.declare_ends(segment)

    # A segment names where it starts and ends (specification: SourceItem is
    # "the item at which the PipingNetworkSegment starts", SourceNode the node,
    # and Target the same for the end). Both are read off what the segment
    # holds, the way a reader finds them: it starts at one of its items that
    # none of its pipes enters, or with a pipe that comes from outside it (and
    # then at that pipe's own source); it ends the other way round. A pipe or
    # item that touches nothing else in the segment says nothing about where a
    # run goes, so it counts only when the segment holds nothing else.
    def declare_ends(self, segment) -> None:
        held = segment.findall("Components[@property='Items']/Object")
        items = [o.get("id") for o in held]
        kind = {o.get("id"): o.get("type") for o in held}
        pipes = [{r.get("property"): r.get("objects").lstrip("#") for r in o.findall("References")}
                 | {"id": o.get("id")}
                 for o in segment.findall("Components[@property='Connections']/Object")]

        def after(member):
            if member in items:
                return [p["id"] for p in pipes if p.get("SourceItem") == member]
            pipe = next(p for p in pipes if p["id"] == member)
            return [pipe["TargetItem"]] if pipe.get("TargetItem") in items else []

        members = items + [p["id"] for p in pipes]
        led_to = {n for m in members for n in after(m)}
        starts = [m for m in members if m not in led_to]
        ends = [m for m in members if not after(m)]
        stray = set(starts) & set(ends)
        if stray and not set(members) <= stray:
            starts = [m for m in starts if m not in stray]
            ends = [m for m in ends if m not in stray]
        for side, found in (("Source", starts), ("Target", ends)):
            # An item may be an end only if the class allows it there: a FlowIn
            # connector is never a target, a FlowOut one never a source.
            allowed = self.m.property("Plant/Piping.PipingNetworkSegment", f"{side}Item").types
            found = [m for m in found if m not in items
                     or any(self.m.is_a(kind[m], t) for t in allowed)]
            if not found:
                continue
            where = found[0]
            if where in items:
                self.link(segment, f"{side}Item", where)
                continue
            pipe = next(p for p in pipes if p["id"] == where)
            for part in ("Item", "Node"):
                if pipe.get(side + part):
                    self.link(segment, side + part, pipe[side + part])

    @staticmethod
    def flows_backwards(start: Item, finish: Item) -> bool:
        """A pipe is only ever drawn from one end to the other, but DEXPI has a
        FlowIn connector as a source and a FlowOut one as a target."""
        return "FlowIn" in finish.dexpi_class or "FlowOut" in start.dexpi_class

    def segment(self, system, pipe, placed: set[str]) -> None:
        segment = self.obj(self.holder(system, "Segments"),
                           "Plant/Piping.PipingNetworkSegment", self.ref("seg", pipe.id))
        self.data(segment, "FluidCode", pipe.fluid_code)
        self.data(segment, "PipingClassCode", pipe.piping_class)
        self.data(segment, "NominalDiameterNumericalValueRepresentation", pipe.dn)
        self.line_fields(segment, pipe)
        self.attributes(segment, "Plant/Piping.PipingNetworkSegment",
                        {k: v for k, v in pipe.attrs.items()
                         if k.removesuffix("AssignmentClass") not in
                         ("FluidCode", "PipingClassCode",
                          "NominalDiameterNumericalValueRepresentation")},
                        pipe.line_number or pipe.id)
        for item_id in (pipe.from_item, pipe.to_item):
            item = self.d.get(item_id)
            if item.kind in ("piping_component", "off_page") and item.id not in placed:
                placed.add(item.id)
                self.inline(segment, item)
        link = self.obj(self.holder(segment, "Connections"), "Plant/Piping.Pipe",
                        self.ref("pipe", pipe.id))
        self.identity(link, pipe)
        ends = [("Source", pipe.from_item, pipe.from_port),
                ("Target", pipe.to_item, pipe.to_port)]
        if self.flows_backwards(self.d.get(pipe.from_item), self.d.get(pipe.to_item)):
            ends = [("Source", pipe.to_item, pipe.to_port),
                    ("Target", pipe.from_item, pipe.from_port)]
        # An end only a coordinate joined stays open: this format has no way to
        # say "probably", and saying "joined" would be claiming more than the
        # source drawing did.
        guessed = {"source": pipe.from_item, "target": pipe.to_item}.get(pipe.inferred_end)
        ends = [e for e in ends if e[1] != guessed]
        for side, item_id, port_name in ends:
            item = self.d.get(item_id)
            port = item.port(port_name)
            self.link(link, f"{side}Item", self.owner(item, port_name))
            self.link(link, f"{side}Node", self.ref("node", item.id, port.name))

    def line_fields(self, segment, pipe) -> None:
        """Insulation and slope where the segment keeps them; what it has no
        place for is named in the report, once per line."""
        label = pipe.line_number or pipe.id
        insulation = (getattr(pipe, "insulation", None) or "").strip()
        if insulation:
            self.data(segment, "InsulationType", insulation)
        slope = (getattr(pipe, "slope", None) or "").strip()
        if slope:
            pct, rest = slope_percent(slope)
            if pct is None:
                self.drop(f"{label}.坡度（{slope}，要写成 1:100 或 1%）")
            else:
                if rest:
                    self.drop(f"{label}.坡度后面的说明（{rest}，DEXPI 2 的坡度只有数值）")
                node = ET.SubElement(ET.SubElement(segment, "Data", property="Inclination"),
                                     "AggregatedDataValue",
                                     type="Core/PhysicalQuantities.PhysicalQuantity")
                self.enum(node, "Unit", "Core/PhysicalQuantities.RatioUnit.Percent")
                self.data(node, "Value", f"{pct:g}", "Double")
        for key, name in NO_SEGMENT_HOME.items():
            value = (getattr(pipe, key, None) or "").strip()
            if value:
                self.drop(f"{label}.{name}（{value}，DEXPI 2 的管段没有这一项）")

    def note_references(self, root) -> None:
        """What a note is about, the way DEXPI says it: each object it is
        about names the note in its ReferencedNotes."""
        about: dict[str, list[str]] = {}
        for note in self.d.notes:
            for target in note.about:
                fid = next((self.ids[k] for k in (("item", target), ("seg", target),
                                                   ("bubble", target)) if k in self.ids), None)
                if fid:
                    about.setdefault(fid, []).append(self.ref("note", note.id))
                else:
                    self.drop(f"注释 {note.number or note.id} 指向的 {target}（没有写出）")
        if not about:
            return
        for obj in root.iter("Object"):
            if obj.get("id") in about:
                self.link(obj, "ReferencedNotes", *about[obj.get("id")])

    def drop(self, what: str) -> None:
        if what not in self.report.dropped:
            self.report.dropped.append(what)

    def node(self, holder, item: Item, name: str, size: str | None = None):
        node = self.obj(holder, "Plant/Piping.PipingNode", self.ref("node", item.id, name))
        self.data(node, NODE_SIZE, (size or "").strip() or None)
        return node

    @staticmethod
    def node_size(item: Item, k: int) -> str | None:
        """The k-th end's size: a reducer's own in / out size, else the item's."""
        side = {0: "SizeIn", 1: "SizeOut"}.get(k)
        return str(item.attrs.get(side) or item.attrs.get("Size") or "").strip() or None

    def open_segment(self, system, end, placed: set[str]) -> None:
        segment = self.obj(self.holder(system, "Segments"),
                           "Plant/Piping.PipingNetworkSegment", self.ref("seg", end.id))
        self.data(segment, "FluidCode", end.fluid_code)
        self.data(segment, "PipingClassCode", end.piping_class)
        self.data(segment, "NominalDiameterNumericalValueRepresentation", end.dn)
        self.line_fields(segment, end)
        item = self.d.get(end.item) if end.item else None
        if item and item.kind in ("piping_component", "off_page") and item.id not in placed:
            placed.add(item.id)
            self.inline(segment, item)
        link = self.obj(self.holder(segment, "Connections"), "Plant/Piping.Pipe",
                        self.ref("pipe", end.id))
        self.identity(link, end)
        if item and end.port:
            side = "Target" if end.side == "source" else "Source"
            port = item.port(end.port)
            self.link(link, f"{side}Item", self.owner(item, end.port))
            self.link(link, f"{side}Node", self.ref("node", item.id, port.name))

    def inline(self, segment, item: Item) -> None:
        cls = self.class_of(item)
        obj = self.obj(self.holder(segment, "Items"), cls, self.ref("item", item.id))
        self.identity(obj, item)
        driven = any(v == item.id for _, v in self.d.actuations)
        breaks = cls == "Plant/Piping.PropertyBreak"
        self.attributes(obj, cls, {k: v for k, v in item.attrs.items()
                                   if k not in SIZE_KEYS
                                   and not (driven and k == "FailPosition")
                                   and not (breaks and k in BREAKS)},
                        item.tag or item.id)
        if breaks:
            # Each kind it breaks, as a flag: the two sides are on the segments.
            for kind in BREAKS:
                if str(item.attrs.get(kind, "")).strip():
                    self.enum(obj, kind, f"Plant/Enumerations.{kind}Classification.{kind}")
        if item.tag and not any(self.m.property(cls, n) for n in
                                ("PositionNumber", "PipingComponentNumber", "TagName",
                                 "PipeConnectorNumber")):
            self.drop(f"{item.tag} 的位号（DEXPI 2 的 {cls.split('.')[-1]} 没有编号属性）")
        # A component's identifier is its number (specification p. 340; its name
        # is a classification code), a safety device's its position number.
        for name in ("PositionNumber", "PipingComponentNumber"):
            if item.tag and self.m.property(cls, name):
                if not any(c.get("property") == name for c in obj):
                    self.data(obj, name, item.tag)
                break
        if item.kind == "off_page":
            ref = item.off_page
            self.data(obj, "PipeConnectorNumber", (ref.number if ref else None) or item.tag)
            if ref and ref.ref_connector:
                by_number = self.obj(self.holder(obj, "ConnectorReference"),
                                     "Plant/Piping.PipeOffPageConnectorReferenceByNumber")
                self.data(by_number, "ReferencedConnectorNumber", ref.ref_connector)
                self.data(by_number, "ReferencedDrawingNumber", ref.ref_drawing)
        if item.dexpi_class != "PipeTee":
            for k, port in enumerate(item.ports):
                self.node(self.holder(obj, "Nodes"), item, port.name, self.node_size(item, k))
            return
        # A tee gets a node for each end that is joined, not for every end our
        # symbol has room for.
        used = self.used_ports[item.id]
        first, second = (used[:2], used[2:]) if self.is_cross(item) else (used, [])
        size = str(item.attrs.get("Size") or "").strip() or None
        for name in first:
            self.node(self.holder(obj, "Nodes"), item, name, size)
        if not second:
            return
        other = self.obj(self.holder(segment, "Items"), "Plant/Piping.PipeTee",
                         self.ref("item", item.id, "second"))
        for name in second:
            self.node(self.holder(other, "Nodes"), item, name, size)
        for tee, end in ((obj, "joint-first"), (other, "joint-second")):
            self.obj(self.holder(tee, "Nodes"), "Plant/Piping.PipingNode",
                     self.ref("node", item.id, end))
        joint = self.obj(self.holder(segment, "Connections"), "Plant/Piping.Pipe",
                         self.ref("pipe", item.id, "joint"))
        self.link(joint, "SourceItem", self.ref("item", item.id))
        self.link(joint, "SourceNode", self.ref("node", item.id, "joint-first"))
        self.link(joint, "TargetItem", self.ref("item", item.id, "second"))
        self.link(joint, "TargetNode", self.ref("node", item.id, "joint-second"))

    def actuators(self, plant) -> None:
        valve_of = dict(self.d.actuations)
        for item in self.d.items:
            if item.kind != "actuator":
                continue
            system = self.obj(self.holder(plant, "ActuatingSystems"),
                              "Plant/Instrumentation.ActuatingSystem",
                              self.ref("system", item.id))
            self.data(system, "ActuatingSystemNumber", item.tag)
            actuator = self.obj(self.holder(system, "ControlledActuator"),
                                "Plant/Instrumentation.ControlledActuator",
                                self.ref("item", item.id))
            self.identity(actuator, item)
            valve = valve_of.get(item.id)
            owner = self.d.get(valve) if valve else None
            said = (item.attrs.get("FailPosition") or
                    (owner.attrs.get("FailPosition") if owner else "") or "").strip()
            if said:
                value, rest = fail_action(said)
                label = (owner.tag if owner else None) or item.tag or item.id
                if value is None:
                    self.drop(f"{label}.FailPosition（{said}，DEXPI 2 只有故障关、故障开、保位）")
                else:
                    self.enum(actuator, "FailAction",
                              f"Plant/Enumerations.FailActionClassification.{value}")
                    if rest:
                        self.drop(f"{label}.FailPosition 的“{rest}”（DEXPI 2 只记 {FAIL_TEXT[value]}）")
            if valve:
                reference = self.obj(self.holder(system, "OperatedValveReference"),
                                     "Plant/Instrumentation.OperatedValveReference")
                self.link(reference, "Valve", self.ref("item", valve))

    @staticmethod
    def tapping(bubble, item: Item):
        """The nozzle of `item` a balloon names as its tapping point."""
        return next((p for p in item.ports if p.name == bubble.attached_port), None) \
            if bubble.attached_port else None

    def sensing(self, bubble) -> str | None:
        """What `SensingLocation` names (p. 286): a nozzle, a mount, a piping
        component or a segment. Equipment is none of these, so a measurement on
        it goes to the nozzle chosen, or else to the Mount written with it."""
        if any(p.id == bubble.attached_to for p in self.d.pipes):
            return self.ref("seg", bubble.attached_to)     # the segment itself
        item = self.d.get(bubble.attached_to)
        if item.kind == "equipment":
            port = self.tapping(bubble, item)
            if port:
                return self.ref("port", item.id, port.nozzle_id or port.name)
            found = self.ids.get(("mount", f"{item.id}-Mount"))
            if found is None:
                self.report.dropped.append(f"{bubble.tag} 的测点（{item.tag or item.id} 没有写出）")
            return found
        if self.m.is_a(self.m.qualified(item.dexpi_class) or UNKNOWN_STAND_IN,
                       "Plant/Instrumentation.SensingLocation"):
            return self.ref("item", item.id)
        self.report.dropped.append(
            f"{bubble.tag} 的测点（{item.tag or item.id} 不是 DEXPI 的测点位置）")
        return None

    def instruments(self, plant) -> None:
        loops: dict[str, list] = {}
        system_of = {valve: actuator for actuator, valve in self.d.actuations}
        for bubble in self.d.bubbles:
            # An interlock is the specification's ProcessSafetyFunction (p. 284).
            pif = self.obj(self.holder(plant, "ProcessInstrumentationFunctions"),
                           "Plant/Instrumentation." + ("ProcessSafetyFunction" if bubble.interlock
                                                       else "ProcessInstrumentationFunction"),
                           self.ref("bubble", bubble.id))
            self.data(pif, "VotingSystemRepresentation", bubble.voting)    # p. 283
            self.data(pif, "SafetyRelevanceClass", bubble.sil)             # p. 281
            self.data(pif, "ProcessInstrumentationFunctionCategory", bubble.first)
            self.data(pif, "ProcessInstrumentationFunctionNumber", bubble.tag)
            # D-17: the first letter's modifier (D, Q) is the Modifier; the
            # succeeding letters (IC, IT) are ProcessInstrumentationFunctions,
            # as on the reference P&ID (specification p. 280).
            self.data(pif, "ProcessInstrumentationFunctionModifier", bubble.modifier)
            self.data(pif, "ProcessInstrumentationFunctions", bubble.succ)
            self.enum(pif, "Location", "Plant/Enumerations.LocationClassification."
                      + (CENTRAL if bubble.location == CENTRAL else "Field"))
            self.identity(pif, bubble)
            where = self.sensing(bubble) if bubble.attached_to else None
            if where:
                sensor = self.obj(self.holder(pif, "ProcessSignalGeneratingFunctions"),
                                  "Plant/Instrumentation.ProcessSignalGeneratingFunction",
                                  self.ref("sensor", bubble.id))
                self.data(sensor, "ProcessSignalGeneratingFunctionNumber", bubble.sensor_tag)
                self.link(sensor, "SensingLocation", where)
                # The line itself, from what senses to the balloon (p. 293), as the
                # reference P&ID writes it.
                line = self.obj(self.holder(pif, "SignalConveyingFunctions"),
                                "Plant/Instrumentation.MeasuringLineFunction",
                                self.ref("line_measuring", bubble.id))
                self.link(line, "Source", self.ref("sensor", bubble.id))
                self.link(line, "Target", self.ref("bubble", bubble.id))
            if bubble.signal_to in system_of:
                actuating = self.obj(self.holder(pif, "ActuatingFunctions"),
                                     "Plant/Instrumentation.ActuatingFunction",
                                     self.ref("actuating", bubble.id))
                self.data(actuating, "ActuatingFunctionNumber", bubble.actuator_tag)
                self.link(actuating, "Systems", self.ref("system", system_of[bubble.signal_to]))
                # From the balloon to what it drives. SignalLineFunction is the
                # specification's class for it (p. 294); the reference P&ID uses its
                # parent SignalConveyingFunction, which a reader of that also matches.
                line = self.obj(self.holder(pif, "SignalConveyingFunctions"),
                                "Plant/Instrumentation.SignalLineFunction",
                                self.ref("line_signal", bubble.id))
                self.link(line, "Source", self.ref("bubble", bubble.id))
                self.link(line, "Target", self.ref("actuating", bubble.id))
            if bubble.loop:
                loops.setdefault(bubble.loop, []).append(bubble)
        self.signal_links(plant, system_of)
        for number, members in loops.items():
            loop = self.obj(self.holder(plant, "InstrumentationLoopFunctions"),
                            "Plant/Instrumentation.InstrumentationLoopFunction",
                            self.ref("loop", number))
            self.data(loop, "InstrumentationLoopFunctionNumber", number)
            self.link(loop, "ProcessInstrumentationFunctions",
                      *[self.ref("bubble", b.id) for b in members])

    def signal_links(self, plant, system_of: dict[str, str]) -> None:
        """The signals between functions (`Drawing.signals`), each a
        SignalLineFunction from what sends to what receives (p. 289). A trip
        is an ActuatingElectricalFunction of the interlock that drives it
        (p. 240); a further valve an ActuatingFunction of its sender; a signal
        connector lives in the function it is joined to (p. 276)."""
        driven = {sig.target for sig in self.d.signals}
        for trip in self.d.trips:
            if trip.id not in driven:
                self.drop(f"电气动作“{trip.text}”（没有联锁驱动它，DEXPI 里它要属于一个联锁）")
        held = next((c for c in plant if c.tag == "Components"
                     and c.get("property") == "ProcessInstrumentationFunctions"), [])
        pifs = {o.get("id"): o for o in held}
        bubbles = {b.id for b in self.d.bubbles}
        made: set[str] = set()
        trips = {t.id: t for t in self.d.trips}

        def owner(ref):          # the function a line, trip or connector belongs to
            return pifs.get(self.ids.get(("bubble", ref)))

        def connector(item_id, home):
            if item_id not in made:
                made.add(item_id)
                item = self.d.get(item_id)
                obj = self.obj(self.holder(home, "SignalConnectors"), self.class_of(item),
                               self.ref("item", item_id))
                self.identity(obj, item)
                number = (item.off_page.number if item.off_page else None) or item.tag
                self.data(obj, "SignalConnectorNumber", number)
            return self.ids[("item", item_id)]

        # Connectors the balloons' own links reach (a drive to an outgoing one).
        for b in self.d.bubbles:
            for other in (b.signal_to, b.attached_to):
                if other and self.is_signal_connector(other):
                    connector(other, owner(b.id))
        for sig in self.d.signals:
            home = owner(sig.source) if sig.source in bubbles else owner(sig.target)
            if home is None:
                self.drop(f"信号 {sig.source} → {sig.target}（两头都不是仪表）")
                continue
            source = (self.ref("bubble", sig.source) if sig.source in bubbles
                      else connector(sig.source, home))
            if sig.target in bubbles:
                target = self.ref("bubble", sig.target)
            elif sig.target in trips:
                key = ("trip", sig.target)
                if key not in self.ids:
                    aef = self.obj(self.holder(home, "ActuatingElectricalFunctions"),
                                   "Plant/Instrumentation.ActuatingElectricalFunction",
                                   self.ref(*key))
                    self.identity(aef, trips[sig.target])
                    self.data(aef, "ActuatingElectricalFunctionNumber", trips[sig.target].text)
                target = self.ids[key]
            elif self.is_signal_connector(sig.target):
                target = connector(sig.target, home)
            elif sig.target in system_of:
                act = self.obj(self.holder(home, "ActuatingFunctions"),
                               "Plant/Instrumentation.ActuatingFunction",
                               self.ref("actuating_link", sig.id))
                self.link(act, "Systems", self.ref("system", system_of[sig.target]))
                target = self.ids[("actuating_link", sig.id)]
            else:
                self.drop(f"信号 {sig.source} → {sig.target}（接收端没有写出）")
                continue
            line = self.obj(self.holder(home, "SignalConveyingFunctions"),
                            "Plant/Instrumentation.SignalLineFunction",
                            self.ref("line_link", sig.id))
            self.identity(line, sig)
            self.link(line, "Source", source)
            self.link(line, "Target", target)

    def is_signal_connector(self, item_id: str) -> bool:
        item = next((i for i in self.d.items if i.id == item_id), None)
        return item is not None and class_spec(item.dexpi_class).element == "SignalOffPageConnector"

    # -- the sheet -----------------------------------------------------------
    def shape(self, key: str) -> str | None:
        sym = class_spec(key)
        if not sym.geometry:
            return None
        if sym.key in self.shapes:
            return self.shapes[sym.key]
        ident = self.ref("shape", sym.key)
        holder = ET.Element("Holder")
        shape = self.obj(holder, "Core/Diagram.Shape", ident)
        self.data(shape, "Name", sym.shape or sym.key)
        self.data(shape, "SymbolRegistrationNumber", sym.iso_symbol or sym.shape or sym.key)
        for prim in sym.geometry:
            self.primitive(shape, prim)
        self.catalogue.append(shape)
        self.shapes[sym.key] = ident
        return ident

    def local(self, node, x: float, y: float) -> None:
        value = ET.SubElement(node, "AggregatedDataValue", type="Core/Diagram.Point")
        self.data(value, "X", f"{x:.3f}", "Double")
        self.data(value, "Y", f"{-y:.3f}", "Double")

    def primitive(self, shape, prim: dict) -> None:
        holder = self.holder(shape, "Primitives")
        kind = prim.get("type")
        if kind == "polyline":
            line = self.obj(holder, "Core/Diagram.PolyLine")
            points = ET.SubElement(line, "Data", property="Points")
            for x, y in prim["points"]:
                self.local(points, x, y)
            self.stroke(line, prim.get("width", 0.35))
        elif kind in ("circle", "arc"):
            arc = kind == "arc"
            cx, cy = prim["center"]
            radius = prim["radius"]
            curve = self.obj(holder, f"Core/Diagram.{'EllipseArc' if arc else 'Ellipse'}")
            self.local(ET.SubElement(curve, "Data", property="Center"), cx, cy)
            if arc:
                self.data(curve, "StartAngle", -float(prim.get("end", 360)) % 360, "Double")
                self.data(curve, "EndAngle", -float(prim.get("start", 0)) % 360, "Double")
            else:
                self.enum(curve, "FillStyle", "Core/Diagram.FillStyle.Transparent")
            self.data(curve, "HorizontalSemiAxis", radius, "Double")
            self.data(curve, "VerticalSemiAxis", radius, "Double")
            self.data(curve, "Rotation", 0.0, "Double")
            self.stroke(curve, prim.get("width", 0.35))

    def diagram(self, parent) -> None:
        sheet = self.obj(parent, "Core/Diagram.Diagram")
        self.data(sheet, "Name", self.d.drawing_no)
        for name, value in (("MinX", 0.0), ("MinY", 0.0), ("MaxX", self.d.width),
                            ("MaxY", self.d.height)):
            self.data(sheet, name, value, "Double")
        color = ET.SubElement(ET.SubElement(sheet, "Data", property="BackgroundColor"),
                              "AggregatedDataValue", type="Core/Diagram.Color")
        for channel in "RGB":
            self.data(color, channel, 255, "Integer")
        self.link(sheet, "Represents", "PlantModel1")
        for item in self.d.items:
            if not self.d.owner_of(item.id) and ("item", item.id) in self.ids:
                self.item_group(sheet, item)
        for bubble in self.d.bubbles:
            group = self.obj(self.holder(sheet, "Groups"), "Core/Diagram.RepresentationGroup")
            self.link(group, "Represents", self.ref("bubble", bubble.id))
            self.usage(group, bubble.symbol, bubble.x, bubble.y)
            self.label(group, "Plant/Diagram.ProcessInstrumentationFunctionLabel",
                       f"{bubble.letters} {bubble.tag}", bubble.x, bubble.y)
        for trip in self.d.trips:
            if ("trip", trip.id) in self.ids:
                group = self.obj(self.holder(sheet, "Groups"), "Core/Diagram.RepresentationGroup")
                self.link(group, "Represents", self.ids[("trip", trip.id)])
                self.label(group, "Plant/Diagram.CustomLabel", trip.text, trip.x, trip.y)
        for note in self.d.notes:
            group = self.obj(self.holder(sheet, "Groups"), "Core/Diagram.RepresentationGroup")
            self.link(group, "Represents", self.ref("note", note.id))
            label = self.obj(self.holder(group, "Groups"), "Plant/Diagram.NoteTextLabel")
            for text, x, y in note_rows(note):
                self.text(label, text, x, y, note.size, "LeftBottom")
        for pipe in self.d.pipes:
            self.pipe_group(sheet, pipe)
        for end in self.d.open_ends:
            self.open_group(sheet, end)
        for line in signal_lines(self.d):
            self.instrument_line(sheet, line)

    def instrument_line(self, sheet, line) -> None:
        """Drawn where the editor draws it: a measuring line solid, a signal line
        dashed. Only for a line the plant part wrote."""
        drive = line.link is None or line.link.startswith("drive:")
        key = ("line_" + line.kind, line.bubble) if drive else ("line_link", line.link)
        if key not in self.ids or len(line.points) < 2:
            return
        group = self.obj(self.holder(sheet, "Groups"), "Core/Diagram.RepresentationGroup")
        self.link(group, "Represents", self.ids[key])
        static = self.obj(self.holder(group, "Groups"), "Core/Diagram.Static")
        drawn = self.obj(self.holder(static, "Elements"), "Core/Diagram.ConnectorLine")
        for x, y in line.points:
            self.point(ET.SubElement(drawn, "Data", property="InnerPoints"), x, y)
        self.stroke(drawn, 0.25, "Solid" if line.kind == "measuring" else "Dash")

    def node_position(self, group, type_, x, y, node=None) -> str:
        ident = _id(f"Position_{node or len(self.used)}", self.used)
        spot = self.obj(self.holder(group, "NodePositions"), type_, ident)
        if node:
            self.link(spot, "Node", node)
        self.position(spot, x, y)
        return ident

    def item_group(self, sheet, item: Item) -> None:
        group = self.obj(self.holder(sheet, "Groups"), "Core/Diagram.RepresentationGroup")
        self.link(group, "Represents", self.ref("item", item.id))
        self.usage(group, item.dexpi_class, item.x, item.y, item.rotation, item.mirrored)
        name = item.tag or (item.off_page.number if item.off_page else None)
        if name:
            spot = self.spots.get(item.id)
            kind = {"equipment": "Plant/Diagram.EquipmentTagNameLabel",
                    "piping_component": "Plant/Diagram.ValveLabel",
                    "off_page": "Plant/Diagram.OffPageConnectorNumberLabel"}.get(
                        item.kind, "Plant/Diagram.CustomLabel")
            self.label(group, kind, name, *((spot.x, spot.y) if spot
                                            else (item.x, item.y - 8)))
        if item.kind == "actuator":
            return                      # its nodes are not process nodes
        for port in item.ports:
            if item.dexpi_class == "PipeTee" and port.name not in self.used_ports[item.id]:
                continue                # an end with nothing on it has no node in the file
            x, y = item.xy(port)
            self.ids[("spot", item.id, port.name)] = self.node_position(
                group, "Plant/Diagram.PipingNodePosition", x, y,
                self.ref("node", item.id, port.name))

    def open_group(self, sheet, end) -> None:
        route = self.d.open_route(end)
        if len(route) < 2:
            return
        group = self.obj(self.holder(sheet, "Groups"), "Core/Diagram.RepresentationGroup")
        self.link(group, "Represents", self.ref("pipe", end.id))
        static = self.obj(self.holder(group, "Groups"), "Core/Diagram.Static")
        line = self.obj(self.holder(static, "Elements"), "Core/Diagram.ConnectorLine")
        near = self.ids.get(("spot", end.item, end.port)) if end.item else None
        side = "Target" if end.side == "source" else "Source"
        inner = route
        if near:
            inner = route[:-1] if end.side == "source" else route[1:]
            self.link(line, side, near)
        for x, y in inner:
            self.point(ET.SubElement(line, "Data", property="InnerPoints"), x, y)
        self.stroke(line, 0.5)

    def usage(self, group, key, x, y, rotation=0.0, mirrored=False) -> None:
        shape = self.shape(key)
        if shape is None:
            return
        static = self.obj(self.holder(group, "Groups"), "Core/Diagram.Static")
        usage = self.obj(self.holder(static, "Elements"), "Core/Diagram.ShapeUsage")
        self.data(usage, "IsMirrored", mirrored, "Boolean")
        self.position(usage, x, y)
        self.data(usage, "Rotation", -rotation % 360, "Double")
        self.data(usage, "ScaleX", 1.0, "Double")
        self.data(usage, "ScaleY", 1.0, "Double")
        self.link(usage, "Shape", shape)

    def label(self, group, type_: str, value: str, x: float, y: float) -> None:
        """Literal text: the value now, not a template bound to the attribute."""
        holder = self.obj(self.holder(group, "Groups"), type_)
        self.text(holder, value, x, y)

    def text(self, holder, value: str, x: float, y: float, size: float = 3.0,
             alignment: str = "CenterCenter") -> None:
        text = self.obj(self.holder(holder, "Elements"), "Core/Diagram.Text")
        self.enum(text, "Alignment", f"Core/Diagram.TextAlignment.{alignment}")
        color = ET.SubElement(ET.SubElement(text, "Data", property="Color"),
                              "AggregatedDataValue", type="Core/Diagram.Color")
        for channel, level in BLACK.items():
            self.data(color, channel, level, "Integer")
        self.data(text, "Font", "Arial")
        self.position(text, x, y)
        self.data(text, "Rotation", 0.0, "Double")
        self.data(text, "Size", float(size), "Double")
        self.data(text, "Text", value)

    def pipe_group(self, sheet, pipe) -> None:
        start = self.ids.get(("spot", pipe.from_item, pipe.from_port))
        finish = self.ids.get(("spot", pipe.to_item, pipe.to_port))
        if not (start and finish):
            return
        inner = self.d.route(pipe)[1:-1]
        if self.flows_backwards(self.d.get(pipe.from_item), self.d.get(pipe.to_item)):
            start, finish, inner = finish, start, inner[::-1]
        group = self.obj(self.holder(sheet, "Groups"), "Core/Diagram.RepresentationGroup")
        self.link(group, "Represents", self.ref("pipe", pipe.id))
        static = self.obj(self.holder(group, "Groups"), "Core/Diagram.Static")
        line = self.obj(self.holder(static, "Elements"), "Core/Diagram.ConnectorLine")
        for x, y in inner:
            self.point(ET.SubElement(line, "Data", property="InnerPoints"), x, y)
        self.link(line, "Source", start)
        self.link(line, "Target", finish)
        self.stroke(line, 0.5)


def build(drawing: Drawing) -> tuple[ET.Element, WriteReport]:
    w = _Writer(drawing)
    root = ET.Element("Model", name=re.sub(r"\W", "_", "OpenPnID", flags=re.ASCII),
                      uri="https://openpnid.invalid/drawing")
    ET.SubElement(root, "Import", prefix="Core", source=f"{MODELS}/Core.xml")
    ET.SubElement(root, "Import", prefix="Plant", source=f"{MODELS}/Plant.xml")
    top = w.obj(root, "Core/EngineeringModel")
    w.plant(w.holder(top, "ConceptualModel"))
    w.diagram(w.holder(top, "Diagram"))
    w.note_references(root)
    w.data(top, "ExportDateTime", datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S"),
           "DateTime")
    w.data(top, "OriginatingSystemName", "OpenPnID")
    w.data(top, "OriginatingSystemVendorName", "OpenPnID")
    w.data(top, "OriginatingSystemVersion", "0.1.0")
    catalogue = w.obj(w.holder(top, "ShapeCatalogues"), "Core/Diagram.ShapeCatalogue")
    w.data(catalogue, "Name", "OpenPnID")
    if w.catalogue:
        w.holder(catalogue, "Shapes").extend(w.catalogue)
    return root, w.report


def dumps(drawing: Drawing) -> str:
    root, _ = build(drawing)
    ET.indent(root)
    return ET.tostring(root, encoding="unicode")


def write(drawing: Drawing, path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dumps(drawing), encoding="utf-8")
    return path
