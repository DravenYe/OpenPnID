"""Drawing model. Connecting two ports always creates a piping segment."""
from __future__ import annotations

import json
import uuid
import math
import re
from dataclasses import dataclass, field, asdict, replace

from .catalog import ClassSpec, datasheet_keys, spec as class_spec
from .shapes import mirror_side, place_point, rotate_point
from .sheet import TitleBlock, default_title_block

FLUID_NAMES = "FluidNames"      # a document attribute: code -> name, as JSON
PROCESS_CONDITIONS = "ProcessConditions"    # the same: connector -> conditions

# The namespace of every identifier OpenPnID issues itself.
OPENPNID_CONTEXT = "OpenPnID"


def _minted() -> dict:
    """A new identity, as the fields of a model object.

    Random rather than derived from `Item.id`: those are sequence numbers, and
    a sequence comes back round after a delete and a reload. Handing a retired
    identity to a new object is the one thing an identity must never do — an
    isolation plan would follow it to the wrong valve without any error.
    """
    return {"persistent_id": str(uuid.uuid4()),
            "persistent_context": OPENPNID_CONTEXT}


@dataclass
class OffPageRef:
    """Where a line goes when it leaves the sheet.

    DEXPI offers two ways and we keep both, because they answer different
    situations: `PipeOffPageConnectorObjectReference` when the other sheet is
    in the same model, `PipeOffPageConnectorReferenceByNumber` when it is a
    separate document you can only name.
    """
    number: str | None = None          # PipeConnectorNumber, this side
    ref_drawing: str | None = None     # ReferencedDrawingNumber
    ref_connector: str | None = None   # ReferencedConnectorNumber
    ref_item: str | None = None        # ReferencedConnector, resolved
    # What a foreign file said instead. Some writers do not use either
    # DEXPI form: they point at the connector on the other sheet by its
    # PersistentID, in a <CrossPageConnection>. That identifier names an
    # object in another document, so it cannot become an Association
    # here without claiming a link this file cannot resolve. It is kept
    # so the pairing is not lost, and reported rather than written out.
    linked_persistent: str | None = None


def _meta(raw) -> dict[str, "AttrSpec"]:
    """Rebuild the write-back metadata from a JSON round trip."""
    return {k: AttrSpec(**v) for k, v in (raw or {}).items()}


@dataclass(frozen=True)
class AttrSpec:
    """How one DEXPI attribute is written in Proteus, apart from its value.

    A `GenericAttribute` carries more than a name and a value: the RDL URI
    that says *which* DEXPI attribute it is, the data type, the URI of the
    value when the value is an RDL concept rather than a string, and the
    unit. Keep only name and value and the attribute comes back as an
    untyped string in a set nobody reads — present, and no longer the
    attribute it was.

    Held beside `attrs` rather than inside it so `attrs` stays a plain
    name -> value map, which is what the property card edits and what every
    report already reads.
    """
    # Proteus groups attributes into named sets. `DexpiAttributes` is the
    # standard one; a writer may add its own (`ComosProperties`,
    # `Systemdata`, `Processdata` — one file has twenty). Collapsing them
    # all into `DexpiAttributes` on the way out would claim that a vendor's
    # private field is a DEXPI attribute, which is worse than dropping it.
    set: str = "DexpiAttributes"
    # The name to write, when the key in `attrs` had to be qualified because
    # two sets on one object use the same name.
    name: str | None = None
    uri: str | None = None          # AttributeURI — which DEXPI attribute
    fmt: str = "string"             # Format — string | anyURI | double | ...
    value_uri: str | None = None    # ValueURI — the value as an RDL concept
    units: str | None = None
    units_uri: str | None = None

    def to_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v not in (None, "")}


@dataclass
class LineSpec:
    """A DEXPI `PipingNetworkSystem`: the line, which owns its segments.

    OpenPnID's `Pipe` is one connection, which maps onto a *segment*. The
    line above it is what carries the line number, the fluid and the piping
    class, and what a piping list counts as one row. Without this the export
    wrote one system per pipe, so a line with ten segments came back as ten
    lines — all sharing a number, which is exactly what a line number is
    supposed to rule out.
    """
    id: str | None = None           # the source's own element ID, if imported
    attrs: dict[str, str] = field(default_factory=dict)
    attr_meta: dict[str, AttrSpec] = field(default_factory=dict)


@dataclass
class Relation:
    """How two objects relate, the way DEXPI models it.

    The information model has exactly two shapes, and they serialise
    differently, so the distinction has to survive into the drawing:

    * `composite` — the target belongs to the owner and is written **inside**
      its XML element. `NozzleOwner.Nozzles`, `ChamberOwner.Chambers`,
      `ProcessEquipment.Motors`, `ProcessEquipment.TransmissionSystems`.
    * `reference` — the owner merely points at a separately tagged item, so it
      is written as an `<Association>`. `Vessel.Agitator`,
      `TransmissionSystem.Driver`, `ProcessEquipment.DrivingTransmissionSystem`.

    `role` is the DEXPI attribute name, so the file says which relation it is
    rather than leaving a reader to guess from the geometry.
    """
    kind: str          # composite | reference
    role: str          # the DEXPI attribute, e.g. "Agitator", "Motors"
    owner: str         # item id
    target: str        # item id


@dataclass
class Port:
    name: str
    side: str
    dx: float
    dy: float
    nozzle_id: str           # Proteus ID of the nozzle or process node
    chamber_id: str | None = None
    sub_tag: str | None = None
    nozzle_class: str | None = None   # the DEXPI Nozzle subclass, if any
    persistent_id: str | None = None  # see Item.persistent_id
    persistent_context: str | None = None   # see Item.persistent_context
    # Attributes on the element this port *is* — a `Nozzle` on equipment, a
    # `Node` on an inline component.
    attrs: dict[str, str] = field(default_factory=dict)
    attr_meta: dict[str, AttrSpec] = field(default_factory=dict)
    # A nozzle has a process `Node` inside it, and that node carries its own
    # attributes — the bore, usually. Two elements, so two homes: merging
    # them would write a node's diameter onto the nozzle, where a reader
    # looking for the connection's size would not find it.
    node_attrs: dict[str, str] = field(default_factory=dict)
    node_attr_meta: dict[str, AttrSpec] = field(default_factory=dict)


# Design conditions that belong to a chamber in DEXPI (Chamber, p. 491).
CHAMBER_DESIGN = ("DesignP", "DesignT", "Material")


def _spare(tag: str | None, taken: set[str]) -> str | None:
    """P-101A copied is the standby P-101B (or the next letter free): a tag
    that ends in a letter after its number names one of a set of spares."""
    m = re.match(r"^(.*\d)([A-Z])$", tag or "")
    if not m:
        return None
    for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        if letter > m.group(2) and f"{m.group(1)}{letter}" not in taken:
            return f"{m.group(1)}{letter}"
    return None


def _bump(tag: str | None, taken: set[str]) -> str | None:
    """FIC-101 -> FIC-102, until it is free. No number: a -2 is added."""
    if not tag:
        return tag
    m = re.match(r"^(.*?)(\d+)(\D*)$", tag)
    base, n, tail = (m.group(1), int(m.group(2)), m.group(3)) if m else (tag + "-", 1, "")
    width = len(m.group(2)) if m else 1
    while True:
        n += 1
        out = f"{base}{n:0{width}d}{tail}"
        if out not in taken:
            return out


# A component put into a line keeps this far (mm) from the leg's bends, and a
# leg too short to hold it counts as this much further from the drop.
INSERT_CLEARANCE = 2.5
SHORT_LEG_PENALTY = 10.0


def _near_route(route, point) -> float:
    """How far a point is from a polyline."""
    best = math.inf
    for (ax, ay), (bx, by) in zip(route, route[1:]):
        dx, dy = bx - ax, by - ay
        length = dx * dx + dy * dy
        t = 0.0 if not length else max(0.0, min(1.0, ((point[0] - ax) * dx + (point[1] - ay) * dy) / length))
        best = min(best, math.hypot(ax + t * dx - point[0], ay + t * dy - point[1]))
    return best


def chamber_key(field_name: str, chamber: str) -> str:
    """Where one chamber's design value is kept in `Item.attrs`."""
    return f"{field_name}@{chamber}"


def split_chamber_key(key: str) -> tuple[str, str] | None:
    """("DesignP", "tube") for "DesignP@tube"; None for an item-wide field."""
    name, at, chamber = key.partition("@")
    return (name, chamber) if at and name in CHAMBER_DESIGN and chamber else None


def chamber_names(item) -> dict[str, str]:
    """Every chamber of an item, named. A drawing saved before chambers had
    names still has its exchanger's ports called tube_* and shell_*."""
    names = dict(item.chambers)
    for port in item.ports:
        if port.chamber_id and port.chamber_id not in names:
            side = port.name.split("_", 1)[0]
            names[port.chamber_id] = side if side in ("tube", "shell") else port.chamber_id
    return names


@dataclass
class Item:
    id: str
    dexpi_class: str
    kind: str
    x: float
    y: float
    tag: str | None = None
    ports: list[Port] = field(default_factory=list)
    attrs: dict[str, str] = field(default_factory=dict)
    rotation: float = 0.0     # degrees counter-clockwise, Y up
    mirrored: bool = False    # left-right flip, applied before rotation
    off_page: OffPageRef | None = None   # only for off-page connectors
    # The identity the originating system knows this object by. Proteus
    # keeps it apart from `ID` on purpose: `ID` need only be unique inside
    # the file, while the PersistentID survives across exports and is what
    # the sending system matches on when the file comes back. In one vendor's
    # files the two happen to be equal; in another's they never are. So it
    # has to be carried, not recomputed — dropping it turns a re-import from
    # an update into 42 new objects.
    persistent_id: str | None = None
    # Whose identifier that is. None means the drawing's own namespace
    # (`Drawing.persistent_context`), which is every object of a file that
    # came from one system. An object created here says "OpenPnID", so adding
    # a valve to a vendor's drawing does not claim the vendor issued its id.
    persistent_context: str | None = None
    # How each entry in `attrs` is written back. Empty for a field OpenPnID
    # invented (`Service`, `DesignP`), which is why those go to their own
    # attribute set instead of claiming to be DEXPI attributes.
    attr_meta: dict[str, AttrSpec] = field(default_factory=dict)
    # Each chamber's name, by chamber id: "tube" and "shell" for an exchanger
    # placed here, the file's SubTagName for one read in. A design condition
    # of one chamber is kept in `attrs` as "<field>@<name>" (`chamber_key`):
    # one value for a two-chamber item cannot say which side it is for.
    chambers: dict[str, str] = field(default_factory=dict)

    def port(self, name: str) -> Port:
        for p in self.ports:
            if p.name == name:
                return p
        raise KeyError(f"{self.id} 没有管嘴 {name}")

    def xy(self, port: Port) -> tuple[float, float]:
        """Where the nozzle actually is, once the symbol has been rotated."""
        dx, dy = place_point(port.dx, port.dy, self.rotation, self.mirrored)
        return self.x + dx, self.y + dy

    def port_angle(self, port: Port) -> float:
        """Which way this nozzle faces on the sheet, in degrees."""
        from .shapes import SIDE_ANGLE
        side = mirror_side(port.side) if self.mirrored else port.side
        return (SIDE_ANGLE.get(side, 0.0) + self.rotation) % 360


@dataclass
class Pipe:
    id: str
    from_item: str
    from_port: str
    to_item: str
    to_port: str
    line_number: str | None = None
    fluid_code: str | None = None
    dn: str | None = None
    piping_class: str | None = None
    insulation: str | None = None
    slope: str | None = None          # e.g. "1:100 → E-202"
    material: str | None = None
    design_p: str | None = None
    design_t: str | None = None
    route_points: list[tuple[float, float]] | None = None
    # Which line this segment belongs to — the key into `Drawing.lines`.
    # Normally that is the line number, but a PipingNetworkSystem is allowed
    # to have no number and still group its segments, so an imported one
    # falls back to its own element ID. None means "group me by my line
    # number", which is what a pipe drawn here does.
    line: str | None = None
    # The PersistentID on the segment's CenterLine.
    persistent_id: str | None = None
    persistent_context: str | None = None   # see Item.persistent_context
    # Which end the file left open and a coordinate match filled in. The pipe
    # is drawn, but nothing says it is joined, and a file written from here
    # must not start saying so.
    inferred_end: str | None = None         # source | target
    # Everything the source said about this segment beyond the typed fields
    # above — kept whole so nothing has to be understood to survive.
    attrs: dict[str, str] = field(default_factory=dict)
    attr_meta: dict[str, AttrSpec] = field(default_factory=dict)
    # Where the two nozzles were when `route_points` was pinned. Set when a
    # route is placed by hand, left None for a route that came out of an
    # imported file — an imported centre line is the original author's
    # geometry and must not be quietly redrawn, even when it does not
    # quite meet the nozzle we computed. Drift from this anchor is what
    # tells the two apart.
    route_anchor: tuple[tuple[float, float], tuple[float, float]] | None = None
    """The centre line as drawn. Set on import so a foreign drawing keeps its
    own routing instead of being re-routed into our single-elbow shape."""


@dataclass
class OpenEnd:
    """A line on the drawing with an end that joins nothing.

    It is not a pipe, because a pipe has two ends, and it cannot be left out,
    because it is drawn and may lead somewhere the sheet does not show. For
    isolation that is an energy path nobody can see the far side of, so it has
    to survive every save and export for someone to answer it.
    """
    id: str
    item: str | None           # what it does join, if anything
    port: str | None
    side: str                  # the open one: source | target | both
    line_number: str | None = None
    fluid_code: str | None = None
    dn: str | None = None
    piping_class: str | None = None
    insulation: str | None = None
    line: str | None = None    # see Pipe.line
    route: list[tuple[float, float]] | None = None
    # Where the joined item stood when `route` was drawn.
    anchor: tuple[float, float] | None = None
    persistent_id: str | None = None
    persistent_context: str | None = None
    attrs: dict[str, str] = field(default_factory=dict)
    attr_meta: dict[str, AttrSpec] = field(default_factory=dict)


# ISA 5.1 draws a field instrument as a plain circle and a panel-mounted one
# with a line across it, and DEXPI says which with `Location`. The two names
# are the RDL concepts, not ours, so they can go straight back out.
FIELD, CENTRAL = "Field", "CentralLocation"


@dataclass
class Bubble:
    """ISA 5.1 balloon. Not a process node.

    One balloon is a `ProcessInstrumentationFunction`, and DEXPI hangs the
    rest of the loop off it: what it senses is a
    `ProcessSignalGeneratingFunction` and what it drives is an
    `ActuatingFunction`, each with a tag of its own — the transmitter is
    PT-4712.02 where the indicator is P-4712.02. Keeping only one tag makes
    them all the same on the way back out.
    """
    id: str
    tag: str
    first: str
    succ: str
    x: float
    y: float
    attached_to: str | None = None
    signal_to: str | None = None
    loop: str | None = None
    # The first letter's modifier (D in PDIT, Q in FQIC): DEXPI's
    # ProcessInstrumentationFunctionModifier. `succ` is the rest (IT, IC),
    # DEXPI's ProcessInstrumentationFunctions (specification p. 280).
    modifier: str | None = None
    # The nozzle of `attached_to` the measurement is taken at, when it is
    # equipment. DEXPI 2.0.1 lets a sensing location be a nozzle, a mount, a
    # piping component or a segment, never the equipment itself (p. 286), so
    # this decides what the export points at: this nozzle, or a `Mount` on the
    # equipment when none is named. A nozzle that only carries a tapping point
    # has no pipe on purpose, and a check for open nozzles needs to tell it apart.
    attached_port: str | None = None
    # When the measurement is on a pipe (DEXPI: the segment is the sensing
    # location), where on it the tapping is, for drawing the measuring line.
    tap: tuple[float, float] | None = None
    # Field or control room. Decides which balloon is drawn and goes out as
    # DEXPI's `Location`.
    location: str = FIELD
    # The tags of the two ends, when they differ from the balloon's own.
    sensor_tag: str | None = None
    actuator_tag: str | None = None
    # instrument | interlock. An interlock is DEXPI's ProcessSafetyFunction
    # (p. 284), drawn as the ISA diamond with its number in it.
    kind: str = "instrument"
    # "2oo3", "三取二": VotingSystemRepresentation (p. 283), drawn as a box
    # under the balloon that its inputs come into. "SIL2": SafetyRelevanceClass.
    voting: str | None = None
    sil: str | None = None
    # See Item.persistent_id and Item.attr_meta.
    persistent_id: str | None = None
    persistent_context: str | None = None
    attrs: dict[str, str] = field(default_factory=dict)
    attr_meta: dict[str, AttrSpec] = field(default_factory=dict)

    @property
    def interlock(self) -> bool:
        return self.kind == INTERLOCK

    @property
    def panel(self) -> bool:
        return self.location == CENTRAL

    @property
    def letters(self) -> str:
        """All the letters, as printed in the balloon: FQIC, PDIT."""
        return f"{self.first}{self.modifier or ''}{self.succ}"

    @property
    def symbol(self) -> str:
        if self.interlock:
            return "instrumentation_interlock_shape"
        return ("instrumentation_bubble_shape_central" if self.panel
                else "instrumentation_bubble_shape_field")


INTERLOCK = "interlock"          # Bubble.kind: a ProcessSafetyFunction, drawn as a diamond


@dataclass
class Signal:
    """A signal line between instrument functions, past what a balloon
    already says itself (what it measures, the one valve it drives):
    FT-6103A to the vote, FAS-6103 to interlock IS-1, IS-1 to I, I to a trip,
    a signal from another unit into I. DEXPI 2.0.1 lets a SignalLineFunction
    run from one instrument function to another (specification p. 289).

    `source` is a balloon or an incoming signal off-page connector; `target`
    a balloon, a trip, a valve (or its actuator) or an outgoing connector.
    """
    id: str
    source: str
    target: str
    persistent_id: str | None = None
    persistent_context: str | None = None


@dataclass
class Trip:
    """What an interlock does electrically: stop a pump, a fan, a heater.
    DEXPI 2.0.1's ActuatingElectricalFunction (p. 240): "all types of
    electrical consumers, e.g., motors and heaters". It may name a nozzle or
    a segment as where it acts, never the equipment, so the text says what
    it stops (停泵 P6001A) and nothing treats the pump as switched by it."""
    id: str
    text: str
    x: float
    y: float
    persistent_id: str | None = None
    persistent_context: str | None = None


@dataclass
class Note:
    """Words on the sheet that are not any object's attribute: "注1 脱盐水注入口
    示意图", "去 V6001", "设备附近严禁明火".

    DEXPI 2.0.1 has its own object for it, `Core/Note` (specification p. 134),
    kept in the plant model's Notes: a note identifier ("1") and the text. It
    is drawn as a NoteTextLabel. `x`, `y` are where the first line starts, on
    its baseline; further lines go down from there.
    """
    id: str
    text: str
    x: float
    y: float
    number: str | None = None        # LocalNoteIdentifier: the 1 of 注1
    size: float = 3.0                # text height, mm
    # What it is about: items, pipes, instruments. DEXPI keeps this on each
    # of them as ReferencedNotes (specification p. 134), not on the note.
    about: list[str] = field(default_factory=list)
    persistent_id: str | None = None
    persistent_context: str | None = None

    LINE_SPACING = 1.5               # baseline to baseline, in text heights

    def lines(self, lang: str = "zh") -> list[str]:
        """What is printed, line by line; a numbered note starts 注1： (Note 1: )."""
        from .wording import note_prefix
        rows = (self.text or "").split("\n") or [""]
        if self.number:
            rows[0] = note_prefix(self.number, lang) + rows[0]
        return rows


@dataclass
class Drawing:
    drawing_no: str = "PID-001"
    width: float = 420.0
    height: float = 297.0
    items: list[Item] = field(default_factory=list)
    pipes: list[Pipe] = field(default_factory=list)
    actuations: list[tuple[str, str]] = field(default_factory=list)  # actuator, valve
    relations: list[Relation] = field(default_factory=list)
    bubbles: list[Bubble] = field(default_factory=list)
    title_block: TitleBlock | None = None
    open_ends: list[OpenEnd] = field(default_factory=list)
    # The namespace of the file this drawing came from. One per file in every
    # vendor export measured, so it is held once here rather than repeated on
    # each object; an object from anywhere else carries its own.
    persistent_context: str | None = None
    # Line-level attributes, by line number: what the PipingNetworkSystem
    # carried above its segments.
    lines: dict[str, LineSpec] = field(default_factory=dict)
    # The drawing element's own attributes — document number, status, the
    # originating system's document handle. Its record-keeping, not ours.
    doc_attrs: dict[str, str] = field(default_factory=dict)
    doc_attr_meta: dict[str, AttrSpec] = field(default_factory=dict)
    # The same for the file's `MetaData` element, which is where the DEXPI
    # reference drawing keeps its document attributes instead.
    meta_attrs: dict[str, str] = field(default_factory=dict)
    meta_attr_meta: dict[str, AttrSpec] = field(default_factory=dict)
    notes: list[Note] = field(default_factory=list)
    signals: list[Signal] = field(default_factory=list)
    trips: list[Trip] = field(default_factory=list)
    _seq: dict[str, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.title_block is None:
            self.title_block = default_title_block(self.drawing_no)
        elif not self.title_block.drawing_no:
            self.title_block.drawing_no = self.drawing_no

    # The title block fields a user fills in (ISO 7200, HG/T 20519 names).
    TITLE_FIELDS = ("owner", "project", "project_no", "plant", "title", "drawing_no", "revision", "scale",
                    "date", "sheet", "designer", "checker", "reviewer", "approver")

    def set_title_block(self, **fields) -> None:
        """Fill in the title block. The drawing number is also the drawing's,
        so the two never disagree; it cannot be emptied."""
        unknown = [k for k in fields if k not in self.TITLE_FIELDS]
        if unknown:
            raise ValueError(f"图头没有这一栏：{'、'.join(unknown)}")
        clean = {k: str(v or "").strip() for k, v in fields.items()}
        if "drawing_no" in clean and not clean["drawing_no"]:
            raise ValueError("图号不能空")
        for key, value in clean.items():
            setattr(self.title_block, key, value)
        if "drawing_no" in clean:
            self.drawing_no = clean["drawing_no"]

    def _next(self, prefix: str) -> str:
        n = self._seq.get(prefix, 0) + 1
        self._seq[prefix] = n
        return f"{prefix}-{n}"

    def get(self, item_id: str) -> Item:
        for it in self.items:
            if it.id == item_id:
                return it
        raise KeyError(item_id)

    def place(self, dexpi_class: str, x: float, y: float,
              tag: str | None = None, item_id: str | None = None,
              rotation: float = 0.0) -> Item:
        spec: ClassSpec = class_spec(dexpi_class)
        item_id = item_id or self._next(dexpi_class)
        ports = [
            Port(p.name, p.side, p.dx, p.dy,
                 nozzle_id=self._next("Nozzle") if spec.kind == "equipment"
                 else f"{item_id}-{p.name}",
                 nozzle_class=p.nozzle_class,
                 **(_minted() if spec.kind == "equipment" else {}))
            for p in spec.ports
        ]
        item = Item(item_id, spec.dexpi_class, spec.kind, x, y, tag, ports,
                    rotation=rotation, **_minted())
        item.attrs = {k: "" for k in datasheet_keys(spec.dexpi_class)}
        if tag:
            item.attrs["Ident"] = tag
        if spec.dexpi_class == "TubularHeatExchanger":
            self._assign_exchanger_chambers(item)
        self.items.append(item)
        return item

    def _assign_exchanger_chambers(self, item: Item) -> None:
        tube = self._next("Chamber")
        shell = self._next("Chamber")
        item.chambers = {tube: "tube", shell: "shell"}
        names = {"tube_in": "N1", "tube_out": "N2", "shell_in": "N3", "shell_out": "N4"}
        for port in item.ports:
            if port.name.startswith("tube"):
                port.chamber_id, port.sub_tag = tube, names[port.name]
            else:
                port.chamber_id, port.sub_tag = shell, names[port.name]

    def attach(self, owner_id: str, child_id: str, role: str) -> Relation:
        """Make `child` a composite part of `owner` (nested in the XML)."""
        self.get(owner_id), self.get(child_id)
        if owner_id == child_id:
            raise ValueError("对象不能组合到自己身上")
        if self.owner_of(child_id):
            raise ValueError(f"{child_id} 已经属于别的对象")
        rel = Relation("composite", role, owner_id, child_id)
        self.relations.append(rel)
        return rel

    def refer(self, owner_id: str, target_id: str, role: str) -> Relation:
        """Point `owner` at `target` (an <Association>, both stay top level)."""
        self.get(owner_id), self.get(target_id)
        rel = Relation("reference", role, owner_id, target_id)
        self.relations.append(rel)
        return rel

    def owner_of(self, item_id: str) -> str | None:
        """The item this one is nested in, if any."""
        for r in self.relations:
            if r.kind == "composite" and r.target == item_id:
                return r.owner
        return None

    def children_of(self, item_id: str) -> list[Relation]:
        return [r for r in self.relations
                if r.kind == "composite" and r.owner == item_id]

    def references_of(self, item_id: str) -> list[Relation]:
        return [r for r in self.relations
                if r.kind == "reference" and r.owner == item_id]

    def rotate(self, item_id: str, by: float = 90.0) -> Item:
        """Turn a placed object about its own point, counter-clockwise. Its
        pipes follow the nozzles; a route drawn by hand stays as drawn."""
        item = self.get(item_id)
        if item.kind not in ("equipment", "piping_component", "off_page", "actuator"):
            raise ValueError(f"{item.tag or item.id} 不能旋转")
        item.rotation = (item.rotation + by) % 360
        # The actuator stays on the valve's stem: it turns about the valve.
        for act, valve in self.actuations:
            if valve == item_id and act != item_id:
                a = self.get(act)
                ox, oy = rotate_point(a.x - item.x, a.y - item.y, by)
                a.x, a.y = round(item.x + ox, 3), round(item.y + oy, 3)
                a.rotation = (a.rotation + by) % 360
        return item

    def _turn_pipe(self, pipe: Pipe) -> None:
        """The same pipe, drawn from its other end."""
        pipe.from_item, pipe.from_port, pipe.to_item, pipe.to_port = \
            pipe.to_item, pipe.to_port, pipe.from_item, pipe.from_port
        if pipe.route_points:
            pipe.route_points = list(reversed(pipe.route_points))
        if pipe.route_anchor:
            pipe.route_anchor = (pipe.route_anchor[1], pipe.route_anchor[0])
        if pipe.inferred_end:
            pipe.inferred_end = {"source": "target", "target": "source"}[pipe.inferred_end]

    def reverse(self, obj_id: str) -> list[str]:
        """Turn a pipe, or a component in a line, to run the other way.

        A check valve found shut against its own flow used to have to be
        deleted and put in again; mirroring it only turned the picture. Here
        the component swaps its inlet and outlet with the pipes staying where
        they are, and the pipes either side are turned to match. Returns the
        pipes that changed direction.
        """
        pipe = next((p for p in self.pipes if p.id == obj_id), None)
        if pipe is not None:
            self._turn_pipe(pipe)
            return [pipe.id]
        item = self.get(obj_id)
        sides = {p.name: (mirror_side(p.side) if item.mirrored else p.side) for p in item.ports}
        if item.kind != "piping_component" or not {"in", "out"} <= set(sides) or len(sides) != 2:
            raise ValueError(f"{item.tag or item.id} 不是管线上有进有出的管件，没有方向可调")
        pair = {sides["in"], sides["out"]}
        if pair == {"east", "west"}:
            item.mirrored = not item.mirrored        # the actuator stays on top
        elif pair == {"north", "south"}:
            self.rotate(item.id, 180)
        else:
            raise ValueError(f"{item.tag or item.id} 进出口不在一条线上（角阀之类），"
                             f"调不了方向：删掉按流向重新插")
        turned = []
        swap = {"in": "out", "out": "in"}
        for p in self.pipes:
            if p.from_item == item.id:
                p.from_port = swap[p.from_port]
            if p.to_item == item.id:
                p.to_port = swap[p.to_port]
            if (p.from_item == item.id and p.from_port == "in") or \
                    (p.to_item == item.id and p.to_port == "out"):
                self._turn_pipe(p)
                turned.append(p.id)
        return turned

    def align_to_flow(self) -> list[str]:
        """Turn every pipe drawn against a flow that can be worked out, so
        its arrows point the way the fluid goes. Components are left alone:
        one installed backwards is a question for the drawer, not a fix."""
        from .flow import against_flow
        turned = against_flow(self)
        for p in self.pipes:
            if p.id in turned:
                self._turn_pipe(p)
        return turned

    def move(self, item_id: str, x: float, y: float) -> Item:
        """Move an item; anything composed into it moves with it."""
        it = self.get(item_id)
        dx, dy = x - it.x, y - it.y
        it.x, it.y = x, y
        for rel in self.children_of(item_id):
            child = self.get(rel.target)
            self.move(child.id, child.x + dx, child.y + dy)
        # A control valve is one thing on the sheet: its actuator comes along.
        for act, valve in self.actuations:
            if valve == item_id and act != item_id:
                a = self.get(act)
                a.x, a.y = a.x + dx, a.y + dy
        return it

    def agitate(self, vessel_id: str, tag: str | None = None,
                dy: float = 18.0, item_id: str | None = None) -> Item:
        """Put an agitator on a vessel.

        DEXPI keeps the agitator as its own tagged item and has the vessel
        *refer* to it (`Vessel.Agitator`), so that is what this records — not
        a nested child.
        """
        vessel = self.get(vessel_id)
        agitator = self.place("Agitator", vessel.x, vessel.y + dy, tag=tag,
                              item_id=item_id)
        self.refer(vessel_id, agitator.id, "Agitator")
        return agitator

    def actuate(self, valve_id: str, tag: str | None = None) -> Item:
        """Attach a controlled actuator so isolation rules treat the valve as a control valve."""
        valve = self.get(valve_id)
        # 13.5 mm is the actuator symbol's own stem length, so the stem tip
        # lands on the valve centre — on the stem's side of a turned valve too.
        ox, oy = rotate_point(0.0, 13.5, valve.rotation)
        act = self.place("ControlledActuator", round(valve.x + ox, 3), round(valve.y + oy, 3),
                         tag=tag, rotation=valve.rotation)
        self.actuations.append((act.id, valve_id))
        return act

    def actuator_of(self, valve_id: str) -> str | None:
        return next((a for a, v in self.actuations if v == valve_id), None)

    def _retag_actuator(self, valve_id: str, old: str | None, new: str | None) -> None:
        """A control valve renamed: its actuator, still called after the old
        tag ("<old>-YC") or not called anything, takes the new one. One
        numbered on purpose is left alone."""
        act_id = self.actuator_of(valve_id)
        if act_id is None:
            return
        act = self.get(act_id)
        if act.tag and act.tag != (f"{old}-YC" if old else None):
            return
        act.tag = f"{new}-YC" if new else None
        act.attrs["Ident"] = act.tag or ""

    def can_actuate(self, valve_id: str) -> bool:
        """An operated valve (DEXPI `OperatedValve`) with no actuator yet."""
        from .dexpi_model import model
        m = model()
        cls = m.qualified(self.get(valve_id).dexpi_class)
        return bool(cls) and m.is_a(cls, "Plant/Piping.OperatedValve") \
            and self.actuator_of(valve_id) is None

    def make_control_valve(self, valve_id: str, actuator_id: str | None = None) -> Item:
        """Turn a valve into a control valve: a new actuator on it, or one
        already on the sheet moved onto it. Its tag follows the valve's."""
        valve = self.get(valve_id)
        if not self.can_actuate(valve_id):
            raise ValueError(f"{valve.tag or valve.id} 不能加执行机构"
                             + ("（已经有了）" if self.actuator_of(valve_id) else "（不是操作阀）"))
        tag = f"{valve.tag}-YC" if valve.tag else None
        if actuator_id is None:
            return self.actuate(valve_id, tag=tag)
        act = self.get(actuator_id)
        if act.kind != "actuator" or any(a == actuator_id for a, _ in self.actuations):
            raise ValueError(f"{act.tag or act.id} 不是空着的执行机构")
        ox, oy = rotate_point(0.0, 13.5, valve.rotation)
        act.x, act.y, act.rotation = round(valve.x + ox, 3), round(valve.y + oy, 3), valve.rotation
        act.tag = act.tag or tag
        self.actuations.append((act.id, valve_id))
        return act

    def nearest_free_valve(self, x: float, y: float, within: float = 20.0) -> str | None:
        """The operated valve without an actuator closest to a point, if one is near."""
        near = [(math.hypot(i.x - x, i.y - y), i.id) for i in self.items
                if i.kind == "piping_component" and self.can_actuate(i.id)]
        near = [n for n in near if n[0] <= within]
        return min(near)[1] if near else None

    def connect(self, from_item: str, from_port: str,
                to_item: str, to_port: str, *,
                line_number: str | None = None,
                fluid_code: str | None = None,
                dn: str | None = None,
                piping_class: str | None = None,
                insulation: str | None = None,
                slope: str | None = None,
                follow_flow: bool = False) -> Pipe:
        a, b = self.get(from_item), self.get(to_item)
        a.port(from_port)
        b.port(to_port)
        if from_item == to_item and from_port == to_port:
            raise ValueError("不能把同一管嘴连到自己")
        for p in self.pipes:
            ends = {(p.from_item, p.from_port), (p.to_item, p.to_port)}
            if {(from_item, from_port), (to_item, to_port)} == ends:
                raise ValueError("这两端已经有管段")
        # Drawn in the editor, the line runs the way the fluid does, whichever
        # end was clicked first: from an outlet to an inlet. Drawn from a tee
        # out to an inlet connector, it used to point backwards, and so did
        # every valve put into it afterwards (pilot sheet B: two safety valves, five
        # check valves). Callers that already know the order (an import, a
        # copy) keep it.
        from .flow import port_role
        lean = ((port_role(a, from_port) == "out") + (port_role(b, to_port) == "in")
                - (port_role(a, from_port) == "in") - (port_role(b, to_port) == "out"))
        if follow_flow and lean < 0:
            from_item, from_port, to_item, to_port = to_item, to_port, from_item, from_port
            a, b = b, a
        pipe = Pipe(self._next("PipingNetworkSystem"),
                    from_item, from_port, to_item, to_port,
                    line_number=line_number, fluid_code=fluid_code, dn=dn,
                    piping_class=piping_class,
                    insulation=insulation, slope=slope, **_minted())
        self.pipes.append(pipe)
        self._face(a, b.xy(b.port(to_port)))
        self._face(b, a.xy(a.port(from_port)))
        return pipe

    SIDE_ANGLE = {"east": 0.0, "north": 90.0, "west": 180.0, "south": 270.0}

    def _face(self, item: Item, toward: tuple[float, float]) -> None:
        """A fitting with one end (a blind flange, a breather valve, a vent)
        turns to face the pipe just joined to it: placed at 0 degrees a blind
        flange is a bar across a horizontal line, and on a vertical one it lay
        along the pipe and could not be seen (the methanol sample's BF-103)."""
        spec = class_spec(item.dexpi_class)
        if spec.kind != "piping_component" or len(spec.ports) != 1:
            return
        dx, dy = toward[0] - item.x, toward[1] - item.y
        if abs(dx) < 1e-6 and abs(dy) < 1e-6:
            return
        want = ("east" if dx > 0 else "west") if abs(dx) >= abs(dy) else \
               ("north" if dy > 0 else "south")
        base = spec.ports[0].side
        if item.mirrored:
            base = {"east": "west", "west": "east"}.get(base, base)
        turned = (self.SIDE_ANGLE[want] - self.SIDE_ANGLE[base]) % 360
        if turned != item.rotation % 360:
            self.rotate(item.id, (turned - item.rotation) % 360)

    def insert_on_pipe(self, pipe_id: str, dexpi_class: str | None, x: float, y: float,
                       tag: str | None = None, item_id: str | None = None) -> tuple[Item, Pipe]:
        """Put a valve or fitting into a line that is already drawn.

        The component lands on the line where it was dropped, turned to run
        with the flow, and the pipe becomes two: up to its first port and on
        from its second. Both keep the line's number, fluid, size and class.
        A route drawn by hand is given back to the router, since its bends
        were for a pipe that no longer exists. `item_id` puts in one already
        on the sheet and not yet piped, instead of a new one; the component
        takes the line's size and piping class where it has those fields.
        """
        pipe = next((p for p in self.pipes if p.id == pipe_id), None)
        if pipe is None:
            raise KeyError(pipe_id)
        existing = self.get(item_id) if item_id else None
        if existing is not None:
            dexpi_class = existing.dexpi_class
            if any(item_id in (p.from_item, p.to_item) for p in self.pipes):
                raise ValueError(f"{existing.tag or existing.id} 已经接了管线，先断开再插")
        spec = class_spec(dexpi_class)
        if spec.kind != "piping_component" or len(spec.ports) < 2:
            raise ValueError(f"{spec.label} 不能插在管线上")
        route = self.route(pipe)
        # The leg it goes on: the nearest one that holds the whole symbol clear
        # of its bends. A drop next to a corner otherwise lands on the short
        # jog of an L and stands across the run the user meant (pilot sheet A:
        # every suction valve on the pumps). A leg too short for it is still
        # taken when nothing that fits is anywhere near.
        a, b = spec.ports[0], spec.ports[1]
        half = math.hypot(b.dx - a.dx, b.dy - a.dy) / 2 + INSERT_CLEARANCE
        best = None
        for (ax, ay), (bx, by) in zip(route, route[1:]):
            dx, dy = bx - ax, by - ay
            length = dx * dx + dy * dy
            t = 0.0 if not length else max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / length))
            fits = math.sqrt(length) >= 2 * half
            if fits:
                room = half / math.sqrt(length)
                t = min(max(t, room), 1 - room)
            px, py = ax + t * dx, ay + t * dy
            score = math.hypot(px - x, py - y) + (0.0 if fits else SHORT_LEG_PENALTY)
            if best is None or score < best[0]:
                best = (score, px, py, dx, dy)
        _, px, py, dx, dy = best
        if existing is not None:
            item = self.move(existing.id, round(px, 1), round(py, 1))
        else:
            item = self.place(dexpi_class, round(px, 1), round(py, 1), tag=tag)
        for key, value in (("Size", pipe.dn), ("SizeIn", pipe.dn), ("PipingClass", pipe.piping_class)):
            if value and key in item.attrs and not str(item.attrs[key]).strip():
                item.attrs[key] = str(value)
        first, second = item.ports[0], item.ports[1]

        def along(rotation: float) -> float:
            item.rotation = rotation
            (ax, ay), (bx, by) = item.xy(first), item.xy(second)
            return (bx - ax) * dx + (by - ay) * dy
        was = item.rotation
        if (first.dx, first.dy) == (second.dx, second.dy):
            # In and out at one point (a property break): nothing runs along
            # the line, but the flag it carries must stand off it, or on a
            # vertical run it lies on the line and over the next valve
            # (pilot sheet A, SB-6024 at TV-6330). Up from a horizontal
            # line, to the right of a vertical one.
            turned = 270.0 if abs(dx) < abs(dy) else 0.0
        else:
            turned = max((0.0, 90.0, 180.0, 270.0), key=along)
        item.rotation = was
        self.rotate(item.id, (turned - was) % 360)

        rest = replace(pipe, id=self._next("PipingNetworkSystem"),
                       from_item=item.id, from_port=second.name,
                       route_points=None, route_anchor=None,
                       inferred_end=pipe.inferred_end if pipe.inferred_end == "target" else None,
                       attrs=dict(pipe.attrs), attr_meta=dict(pipe.attr_meta), **_minted())
        pipe.to_item, pipe.to_port = item.id, first.name
        pipe.route_points = pipe.route_anchor = None
        pipe.inferred_end = pipe.inferred_end if pipe.inferred_end == "source" else None
        self.pipes.insert(self.pipes.index(pipe) + 1, rest)
        # A measurement tapped on the far half now belongs to that half.
        for b in self.bubbles:
            if b.attached_to == pipe.id and b.tap and _near_route(self.route(rest), b.tap) \
                    < _near_route(self.route(pipe), b.tap):
                b.attached_to = rest.id
        return item, rest

    def add_nozzle(self, item_id: str, name: str, side: str, dx: float, dy: float,
                   nozzle_class: str = "InstrumentNozzle") -> Port:
        """One more nozzle on a piece of equipment — for an instrument, as a
        rule: the symbols carry the process nozzles, and a level gauge or a
        pressure tap needs its own. Offsets are in the symbol's own frame."""
        item = self.get(item_id)
        if item.kind != "equipment":
            raise ValueError(f"{item.tag or item.id} 不是设备，不能加管嘴")
        if any(p.name == name for p in item.ports):
            raise ValueError(f"{item.tag or item.id} 已经有管嘴 {name}")
        if side not in ("north", "south", "east", "west"):
            raise ValueError(f"管嘴朝向 {side} 不对")
        port = Port(name, side, float(dx), float(dy), nozzle_id=self._next("Nozzle"),
                    nozzle_class=nozzle_class, sub_tag=name.upper(), **_minted())
        item.ports.append(port)
        return port

    def nozzle_spot(self, item_id: str, x: float, y: float) -> tuple[str, float, float]:
        """Where on a piece of equipment a click at (x, y) means: the nearest
        edge of its symbol, as (side, dx, dy) in the symbol's own frame — the
        frame a nozzle is stored in, so it turns and flips with the item."""
        item = self.get(item_id)
        lx, ly = rotate_point(x - item.x, y - item.y, -item.rotation)
        if item.mirrored:
            lx = -lx
        minx, miny, maxx, maxy = class_spec(item.dexpi_class).bbox()
        grid = lambda v, lo, hi: min(max(round(v / 2.5) * 2.5, lo), hi)
        edges = {"west": abs(lx - minx), "east": abs(lx - maxx),
                 "south": abs(ly - miny), "north": abs(ly - maxy)}
        side = min(edges, key=edges.get)
        if side in ("west", "east"):
            return side, round(minx if side == "west" else maxx, 3), grid(ly, miny, maxy)
        return side, grid(lx, minx, maxx), round(miny if side == "south" else maxy, 3)

    def add_nozzle_at(self, item_id: str, x: float, y: float,
                      nozzle_class: str = "InstrumentNozzle") -> Port:
        """A nozzle where the equipment was clicked, numbered on: N1, N2, ..."""
        item = self.get(item_id)
        side, dx, dy = self.nozzle_spot(item_id, x, y)
        if any(abs(p.dx - dx) < 1 and abs(p.dy - dy) < 1 for p in item.ports):
            raise ValueError("这个位置已经有管嘴了")
        names = {p.name for p in item.ports} | {p.sub_tag for p in item.ports if p.sub_tag}
        n = 1
        while f"N{n}" in names or f"n{n}" in names:
            n += 1
        port = self.add_nozzle(item_id, f"n{n}", side, dx, dy, nozzle_class)
        port.sub_tag = f"N{n}"
        return port

    def remove_nozzle(self, item_id: str, name: str) -> None:
        """Take a nozzle off. Not one a pipe or an instrument is on: that
        would leave them pointing at nothing."""
        item = self.get(item_id)
        port = item.port(name)
        piped = any((p.from_item, p.from_port) == (item_id, name) or
                    (p.to_item, p.to_port) == (item_id, name) for p in self.pipes) or \
            any((e.item, e.port) == (item_id, name) for e in self.open_ends)
        if piped:
            raise ValueError(f"管嘴 {port.sub_tag or name} 上接着管线，先删管线")
        measured = [b.tag for b in self.bubbles
                    if b.attached_to == item_id and b.attached_port == name]
        if measured:
            raise ValueError(f"管嘴 {port.sub_tag or name} 上有仪表 {'、'.join(measured)}")
        item.ports.remove(port)

    def update_nozzle(self, item_id: str, name: str, sub_tag: str | None = None,
                      nozzle_class: str | None = None, flow: str | None = None) -> Port:
        """`flow`: "in" or "out" says which way the fluid crosses the nozzle,
        "" takes that back; the health check reads direction from it."""
        from .catalog import NOZZLE_CLASSES
        from .flow import FLOW_KEY
        port = self.get(item_id).port(name)
        if flow is not None:
            if flow not in ("", "in", "out"):
                raise ValueError(f"管嘴流向只能是进或出，不是 {flow}")
            if flow:
                port.attrs[FLOW_KEY] = flow
            else:
                port.attrs.pop(FLOW_KEY, None)
        if sub_tag is not None:
            port.sub_tag = sub_tag.strip() or None
        if nozzle_class is not None:
            if nozzle_class not in NOZZLE_CLASSES:
                raise ValueError(f"不认识的管嘴类型 {nozzle_class}")
            port.nozzle_class = None if nozzle_class == "Nozzle" else nozzle_class
        return port

    def point_on(self, pipe: Pipe, x: float, y: float) -> tuple[float, float]:
        """The point of a pipe's route nearest to (x, y)."""
        best = None
        route = self.route(pipe)
        for (ax, ay), (bx, by) in zip(route, route[1:]):
            dx, dy = bx - ax, by - ay
            length = dx * dx + dy * dy
            t = 0.0 if not length else max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / length))
            px, py = ax + t * dx, ay + t * dy
            gap = math.hypot(px - x, py - y)
            if best is None or gap < best[0]:
                best = (gap, round(px, 2), round(py, 2))
        return best[1], best[2]

    def branch_from_pipe(self, pipe_id: str, x: float, y: float,
                         tag: str | None = None) -> tuple[Item, list[str]]:
        """A tee put into a line where it was clicked; returns the tee and
        its free ports, for the branch to be drawn from whichever side faces
        where it goes."""
        tee, _ = self.insert_on_pipe(pipe_id, "PipeTee", x, y, tag=tag)
        used = {p.from_port for p in self.pipes if p.from_item == tee.id} | \
               {p.to_port for p in self.pipes if p.to_item == tee.id}
        return tee, [p.name for p in tee.ports if p.name not in used]

    def endpoints(self, pipe: Pipe) -> tuple[tuple[float, float],
                                             tuple[float, float]]:
        a, b = self.get(pipe.from_item), self.get(pipe.to_item)
        return a.xy(a.port(pipe.from_port)), b.xy(b.port(pipe.to_port))

    def _into_tees(self, pipe: Pipe,
                   points: list[tuple[float, float]]) -> list[tuple[float, float]]:
        """A tee has no symbol of its own: it is the point where lines meet.
        Routing stops at its ports, which leaves a gap on every sheet, so each
        line gets the last stub in. Added after routing: routed from the
        centre, a branch sets off along the main line and sits on top of it.
        """
        start, end = self.get(pipe.from_item), self.get(pipe.to_item)
        if start.dexpi_class == "PipeTee":
            points = [(start.x, start.y), *points]
        if end.dexpi_class == "PipeTee":
            points = [*points, (end.x, end.y)]
        return points

    def open_route(self, end: OpenEnd) -> list[tuple[float, float]]:
        """Where an open line runs. The route is the author's and stays as
        drawn; only if the item it joins has moved does that end move with it."""
        route = list(end.route or [])
        if not end.item:
            return route
        item = self.get(end.item)
        if not route:
            x, y = item.xy(item.port(end.port)) if end.port else (item.x, item.y)
            return [(x, y), (x + 10.0, y)]
        if end.anchor:
            k = -1 if end.side == "source" else 0
            route[k] = (route[k][0] + item.x - end.anchor[0],
                        route[k][1] + item.y - end.anchor[1])
        return route

    def route(self, pipe: Pipe) -> list[tuple[float, float]]:
        """The pipe's orthogonal centre line, in model coordinates (Y up).

        One router for every output — SVG, DXF, PDF and the Proteus CenterLine
        must agree on where the pipe runs.
        """
        return self.routes()[pipe.id]

    def _obstacles(self) -> list:
        from .catalog import spec as class_spec
        from .routing import Obstacle

        out = []
        for it in self.items:
            try:
                x0, y0, x1, y1 = class_spec(it.dexpi_class).bbox()
            except KeyError:
                continue
            # The box turns with the symbol, or a rotated vessel's nozzles
            # would sit outside its own outline.
            corners = [place_point(x, y, it.rotation, it.mirrored)
                       for x in (x0, x1) for y in (y0, y1)]
            xs, ys = [c[0] for c in corners], [c[1] for c in corners]
            out.append(Obstacle(it.id, it.x + min(xs), it.y + min(ys),
                                it.x + max(xs), it.y + max(ys)))
        from .layout import trip_box, voting_box
        for b in self.bubbles:
            r = 7.5 if b.interlock else 6.0
            out.append(Obstacle(b.id, b.x - r, b.y - r, b.x + r, b.y + r))
            vote = voting_box(b, self)
            if vote:
                out.append(Obstacle("vote:" + b.id, *vote))
        for t in self.trips:
            out.append(Obstacle(t.id, *trip_box(t)))
        return out

    def _nozzle_dir(self, item_id: str, port_name: str):
        """The unit step straight out of a nozzle, or None if it has no side
        or faces off the grid."""
        it = self.get(item_id)
        port = it.port(port_name)
        if port.side not in ("east", "west", "north", "south"):
            return None
        ang = it.port_angle(port)
        return {0.0: (1, 0), 90.0: (0, 1), 180.0: (-1, 0),
                270.0: (0, -1)}.get(round(ang, 6) % 360)

    def _off_nozzles(self, pipe: Pipe, points, by_owner, here, seen):
        """Re-route a pipe that runs through the item at one of its own ends.

        The router leaves a pipe's own two items out of its obstacles, since
        the pipe has to reach them. That let a line arrive at a heat
        exchanger's bottom nozzle by coming down through the whole shell, or
        cut along a vessel's centre line to reach its top nozzle. On a P&ID a
        line only meets equipment at the nozzle. So when that happens the
        pipe leaves each nozzle straight out for a short stub, and routes
        between the stub ends with its own items counted as obstacles.

        Only when it happens: a route that already stays outside is left
        exactly as it was, so clean drawings do not churn.
        """
        from .catalog import spec as class_spec
        from .routing import NOZZLE_STUB, route as _route, through_own, _tidy

        ends = [(0, pipe.from_item, pipe.from_port),
                (-1, pipe.to_item, pipe.to_port)]
        # Whether to re-route is decided by equipment only. A valve is a few
        # millimetres long and sits in the line; where one faces away from
        # where its line goes, the cure is to turn the valve, and forcing the
        # line out of its outlet first draws a hook round it instead.
        own: dict[str, list] = {}
        for idx, item_id, port_name in ends:
            try:
                kind = class_spec(self.get(item_id).dexpi_class).kind
            except KeyError:
                continue
            if item_id in by_owner and kind == "equipment":
                own.setdefault(item_id, []).append(
                    (idx, self._nozzle_dir(item_id, port_name)))
        if not any(through_own(points, by_owner[i], e) for i, e in own.items()):
            return points

        # Once re-routing, every nozzle with a side is left straight out,
        # a valve's as well as the vessel's. A tee is a point on the line,
        # not a nozzle, and keeps its end where it is.
        stubs, blocking = [], []
        for (idx, item_id, port_name), p in zip(ends, (points[0], points[-1])):
            box = by_owner.get(item_id)
            u = None if box is None or \
                self.get(item_id).dexpi_class == "PipeTee" else \
                self._nozzle_dir(item_id, port_name)
            if u is None:
                stubs.append(p)
                continue
            d = box.exit_along(p, u) + NOZZLE_STUB
            stubs.append((p[0] + u[0] * d, p[1] + u[1] * d))
            if box not in blocking:
                blocking.append(box)
        mid = _route(stubs[0], stubs[1], here + blocking, seen)
        return _tidy([points[0], *mid, points[-1]])

    def _route_fingerprint(self) -> tuple:
        return (tuple((i.id, i.x, i.y, i.rotation, i.mirrored,
                       i.dexpi_class) for i in self.items),
                tuple((b.id, b.x, b.y) for b in self.bubbles),
                tuple((p.id, p.from_item, p.from_port, p.to_item, p.to_port,
                       tuple(map(tuple, p.route_points or ())),
                       tuple(map(tuple, p.route_anchor or ()))) 
                      for p in self.pipes))

    def routes(self) -> dict[str, list[tuple[float, float]]]:
        """Every pipe's centre line, routed together.

        Together, because avoiding another pipe means knowing where it went.
        Pipes are routed in list order — the order they were drawn — so the
        result is deterministic and a re-export of an unchanged drawing is
        byte-identical.

        Recomputed whenever the drawing's geometry changes and cached
        otherwise. The cache is keyed on a fingerprint rather than
        invalidated by hand: every mutation would have to remember to clear
        it, and the one that forgot would leave pipes hanging off the old
        positions.
        """
        from .routing import reattach, route as _route

        key = self._route_fingerprint()
        if getattr(self, "_routes_key", None) == key:
            return self._routes_cache
        obstacles = self._obstacles()
        by_owner = {o.owner: o for o in obstacles}
        driven = {v: a for a, v in self.actuations}
        out: dict[str, list[tuple[float, float]]] = {}
        laid: list[tuple[set, list]] = []
        for pipe in self.pipes:
            ports = {(pipe.from_item, pipe.from_port),
                     (pipe.to_item, pipe.to_port)}
            if pipe.route_points:
                points = [tuple(q) for q in pipe.route_points]
                ends = self.endpoints(pipe)
                anchor = (tuple(pipe.route_anchor[0]),
                          tuple(pipe.route_anchor[1])) if pipe.route_anchor \
                    else None
                if anchor and anchor != ends:
                    # The object moved since this route was placed by hand.
                    # Keep the shape, put the ends back on the nozzles.
                    points = reattach(points, *ends)
            else:
                ends = {pipe.from_item, pipe.to_item}
                # An actuator rides on its valve; a pipe through that valve
                # is not crossing the actuator, and treating it as an
                # obstacle would send every control valve's line on a detour.
                mounted = {a for a, v in self.actuations if v in ends}
                here = [o for o in obstacles
                        if o.owner not in ends and o.owner not in mounted]
                # Two pipes off the *same nozzle* share their first stub.
                # That is a branch, and the tee is the point — pushing one
                # of them onto a lane to avoid it would be drawing a
                # connection that is not there. Sharing an item is not
                # enough: a line into a vessel and a line out of it are
                # separate runs, and those must not sit on one another.
                seen = [seg for ps, segs in laid if not (ps & ports)
                        for seg in segs]
                a, b = self.endpoints(pipe)
                points = _route(a, b, here, seen)
                points = self._off_nozzles(pipe, points, by_owner, here, seen)
            laid.append((ports, list(zip(points, points[1:]))))
            # A route read from a file already ends where its author put it.
            out[pipe.id] = (points if pipe.route_points and not pipe.route_anchor
                            else self._into_tees(pipe, points))
        self._routes_key, self._routes_cache = key, out
        return out

    def add_bubble(self, tag: str, first: str, succ: str, x: float, y: float,
                   attached_to: str | None = None, signal_to: str | None = None,
                   loop: str | None = None, location: str = FIELD,
                   bubble_id: str | None = None,
                   attached_port: str | None = None,
                   modifier: str | None = None, kind: str = "instrument") -> Bubble:
        self._must_exist("测点", attached_to, pipes_too=True)   # fail here, not at export
        self._must_exist("驱动的对象", signal_to)
        self._must_be_nozzle(attached_to, attached_port)
        b = Bubble(id=bubble_id or tag, tag=tag, first=first, succ=succ,
                   x=x, y=y, attached_to=attached_to, signal_to=signal_to,
                   loop=loop or tag.rsplit("-", 1)[-1], location=location,
                   attached_port=attached_port or None, modifier=modifier or None,
                   kind=INTERLOCK if kind == INTERLOCK else "instrument", **_minted())
        if any(x.id == b.id for x in self.bubbles):
            raise ValueError(f"已经有位号 {b.id} 的仪表泡")
        self.bubbles.append(b)
        return b

    def _must_exist(self, role: str, item_id: str | None, pipes_too: bool = False) -> None:
        """A link to an object that is not on the sheet exports as a
        reference nothing can resolve, so it is refused here where the
        message can still name what was meant. A measurement may also be
        taken on a pipe: DEXPI's sensing location can be the segment."""
        if item_id is None:
            return
        if pipes_too and any(p.id == item_id for p in self.pipes):
            return
        if not any(i.id == item_id for i in self.items):
            raise ValueError(f"{role} {item_id} 不在图上")

    def _must_be_nozzle(self, item_id: str | None, port: str | None) -> None:
        """A tapping point names a nozzle of the equipment measured."""
        if not port:
            return
        item = self.get(item_id) if item_id else None
        if item is None or item.kind != "equipment":
            raise ValueError(f"测点管嘴 {port} 只能选在设备上")
        if not any(p.name == port for p in item.ports):
            raise ValueError(f"{item.tag or item.id} 没有管嘴 {port}")

    def update_bubble(self, bubble_id: str, **fields) -> Bubble:
        """Change a balloon. An empty string clears a link; absent leaves it."""
        b = next((x for x in self.bubbles if x.id == bubble_id), None)
        if b is None:
            raise KeyError(bubble_id)
        for key, role in (("attached_to", "测点"), ("signal_to", "驱动的对象")):
            if key in fields:
                target = (fields[key] or "").strip()
                self._must_exist(role, target or None, pipes_too=key == "attached_to")
                if key == "attached_to" and target != (b.attached_to or ""):
                    b.attached_port = None     # a nozzle of what it was on
                    b.tap = None
                setattr(b, key, target or None)
        if "attached_port" in fields:
            port = (fields["attached_port"] or "").strip() or None
            self._must_be_nozzle(b.attached_to, port)
            b.attached_port = port
        if "kind" in fields:
            b.kind = INTERLOCK if fields["kind"] == INTERLOCK else "instrument"
        for key in ("voting", "sil"):
            if key in fields:
                setattr(b, key, (fields[key] or "").strip() or None)
        for key in ("tag", "first", "succ", "loop", "sensor_tag",
                    "actuator_tag", "modifier"):
            if key in fields:
                setattr(b, key, (fields[key] or "").strip() or None
                        if key in ("loop", "sensor_tag", "actuator_tag", "modifier")
                        else (fields[key] or "").strip())
        if "location" in fields:
            b.location = CENTRAL if fields["location"] in (CENTRAL, "central",
                                                           True) else FIELD
        if "x" in fields and "y" in fields:
            b.x, b.y = float(fields["x"]), float(fields["y"])
        return b

    def update_item(self, item_id: str, *, tag: str | None = None,
                    attrs: dict | None = None) -> Item:
        it = self.get(item_id)
        if tag is not None:
            old, new = it.tag, tag or None
            if new != old:
                # A number given by hand is the drawer's: no longer the
                # tool's guess waiting to be checked (tags.TAG_NOTE).
                it.attrs.pop("TagNote", None)
                # The properties form sends every attribute back, Ident
                # with the value it showed, i.e. the old tag. Left in, it
                # undid the Ident set just below: pilot sheet C kept TV-6150
                # with Ident TV-6145. An Ident typed in differently stays.
                if attrs and str(attrs.get("Ident") or "") in {
                        old or "", str(it.attrs.get("Ident") or "")}:
                    attrs = {k: v for k, v in attrs.items() if k != "Ident"}
                self._retag_actuator(it.id, old, new)
            it.tag = new
            it.attrs["Ident"] = tag
        if attrs:
            for key, val in attrs.items():
                it.attrs[str(key)] = "" if val is None else str(val)
            # A reducer's ends say what size the line is on each side of it.
            if it.dexpi_class == "PipeReducer":
                for key, port in (("SizeIn", "in"), ("SizeOut", "out")):
                    if str(attrs.get(key) or "").strip():
                        self.carry_size(it.id, port, str(attrs[key]).strip())
        return it

    def carry_size(self, item_id: str, port: str, dn: str) -> list[str]:
        """From one end of a reducer along its line: the pipes, and the in-line
        valves and fittings that were the old size, take the new one — up to
        the next tee, piece of equipment, reducer or connector. Returns the pipes."""
        here, old, changed = (item_id, port), None, []
        while True:
            pipe = next((p for p in self.pipes if p.id not in changed and
                         here in ((p.from_item, p.from_port), (p.to_item, p.to_port))), None)
            if pipe is None:
                break
            old = pipe.dn if old is None else old
            pipe.dn = dn
            changed.append(pipe.id)
            far = (pipe.to_item, pipe.to_port) if (pipe.from_item, pipe.from_port) == here \
                else (pipe.from_item, pipe.from_port)
            nxt = self.get(far[0])
            if nxt.kind != "piping_component" or nxt.dexpi_class in ("PipeReducer", "PipeTee") \
                    or len(nxt.ports) != 2:
                break
            if "Size" in nxt.attrs and str(nxt.attrs["Size"]).strip() in ("", str(old or "")):
                nxt.attrs["Size"] = dn
            here = (nxt.id, next(p.name for p in nxt.ports if p.name != far[1]))
        return changed

    def update_pipe(self, pipe_id: str, **fields) -> Pipe:
        pipe = next(p for p in self.pipes if p.id == pipe_id)
        for key in ("line_number", "fluid_code", "dn", "piping_class",
                    "insulation", "slope", "material", "design_p", "design_t"):
            if key in fields:
                setattr(pipe, key, fields[key] or None)
        return pipe

    # -- several at once: the table view, box selection, copy and paste --------
    def apply_batch(self, changes: list[dict]) -> None:
        """Edits from the table: [{"kind": item|pipe|bubble, "id", "set": {...}}].
        For an item, "tag" is its tag and every other key an attribute."""
        touched = []
        for change in changes:
            kind, oid, values = change.get("kind"), change.get("id"), dict(change.get("set") or {})
            if kind == "item":
                tag = values.pop("tag", None)
                self.update_item(oid, tag=None if tag is None else str(tag).strip(),
                                 attrs=values or None)
                touched.append(oid)
            elif kind == "pipe":
                if not any(p.id == oid for p in self.pipes):
                    raise KeyError(oid)
                self.update_pipe(oid, **values)
            elif kind == "bubble":
                self.update_bubble(oid, **values)
            else:
                raise ValueError(f"不认识的对象类型 {kind}")
        tags = [i.tag for i in self.items if i.tag]
        twice = sorted({t for t in tags if tags.count(t) > 1
                        and any(self.get(o).tag == t for o in touched)})
        if twice:
            raise ValueError(f"位号重复：{'、'.join(twice)}")

    def _carried_along(self, ids: set[str]) -> set[str]:
        """What moves with something else anyway: a control valve's actuator,
        a part composed into an item."""
        out = {a for a, v in self.actuations if v in ids and a in ids}
        out |= {r.target for r in self.relations if r.kind == "composite"
                and r.owner in ids and r.target in ids}
        return out

    def move_many(self, ids: list[str], dx: float, dy: float) -> None:
        chosen = set(ids)
        skip = self._carried_along(chosen)
        pipes = {p.id for p in self.pipes}
        for oid in chosen - skip - pipes:       # a pipe follows its ends
            bubble = next((b for b in self.bubbles if b.id == oid), None)
            if bubble is not None:
                bubble.x, bubble.y = bubble.x + dx, bubble.y + dy
                continue
            note = next((n for n in self.notes if n.id == oid), None) or \
                next((t for t in self.trips if t.id == oid), None)
            if note is not None:
                note.x, note.y = note.x + dx, note.y + dy
                continue
            item = self.get(oid)
            self.move(oid, item.x + dx, item.y + dy)
        for pipe in self.pipes:       # a hand-drawn route between moved things goes too
            if pipe.route_points and pipe.from_item in chosen and pipe.to_item in chosen:
                pipe.route_points = [(x + dx, y + dy) for x, y in pipe.route_points]

    # -- the sheet's edge ------------------------------------------------------
    def _placed(self):
        """Everything with a place of its own on the sheet: (id, name, object).
        An actuator rides on its valve and is left out."""
        riding = {a for a, _ in self.actuations}
        for i in self.items:
            if i.id not in riding:
                yield i.id, i.tag or i.id, i
        for b in self.bubbles:
            yield b.id, b.tag or b.id, b
        for n in self.notes:
            yield n.id, "注释", n
        for t in self.trips:
            yield t.id, t.text or t.id, t

    def on_sheet(self, x: float, y: float) -> tuple[float, float]:
        """Where a point dropped outside the frame lands: the nearest point
        of the drawing area, clear of the zone band, and above the title
        block rather than on it."""
        from .sheet import ZONE_BAND, inner_frame, title_block_box
        fx, fy, fw, fh = inner_frame(self.width, self.height)
        if fx <= x <= fx + fw and fy <= y <= fy + fh:
            return x, y           # inside the frame already: where it was put
        pad = ZONE_BAND + 5.0
        x = min(max(x, fx + pad), fx + fw - pad)
        y = min(max(y, fy + pad), fy + fh - pad)
        tx, ty, _, th = title_block_box(self.width, self.height, self.title_block)
        if x > tx - 5.0 and y < ty + th + 5.0:
            y = ty + th + 10.0
        return x, y

    def off_sheet(self) -> list[tuple[str, str]]:
        """Objects off the paper altogether: drawn nowhere, so nobody can see
        or click them (pilot sheet C: a balloon dragged out across the side panel
        was taken for one the editor had lost)."""
        return [(oid, name) for oid, name, o in self._placed()
                if not (0 <= o.x <= self.width and 0 <= o.y <= self.height)]

    def pull_onto_sheet(self) -> list[str]:
        """Bring every object off the paper to the nearest point inside the frame."""
        moved = []
        for oid, _, o in list(self._placed()):
            if 0 <= o.x <= self.width and 0 <= o.y <= self.height:
                continue
            x, y = self.on_sheet(o.x, o.y)
            if isinstance(o, Item):
                self.move(oid, x, y)
            else:
                o.x, o.y = x, y
            moved.append(oid)
        return moved

    def keep_on_sheet(self, ids: list[str], dx: float, dy: float) -> tuple[float, float]:
        """A shift for `ids` cut short where it would take one of them out of
        the frame. One already outside does not hold the others back."""
        from .sheet import inner_frame
        fx, fy, fw, fh = inner_frame(self.width, self.height)
        chosen = set(ids)
        for _, _, o in self._placed():
            if o.id not in chosen or not (fx <= o.x <= fx + fw and fy <= o.y <= fy + fh):
                continue
            dx = min(max(dx, fx - o.x), fx + fw - o.x)
            dy = min(max(dy, fy - o.y), fy + fh - o.y)
        return dx, dy

    def remove_many(self, ids: list[str]) -> None:
        for oid in ids:
            present = any(o.id == oid for o in (*self.items, *self.pipes, *self.bubbles,
                                                *self.notes, *self.trips, *self.signals))
            if present:
                self.remove(oid)

    def duplicate(self, ids: list[str], dx: float = 20.0, dy: float = -20.0) -> list[str]:
        """A copy of the chosen objects, shifted: attributes, the pipes between
        them, a control valve's actuator, the instruments wired to them.
        Tags continue the sheet's numbering; a copied pipe keeps its line."""
        from .tags import next_tag
        chosen = set(ids)
        if not any(o.id in chosen for o in (*self.items, *self.bubbles, *self.notes)):
            raise ValueError("选中的对象不在图上")
        new: dict[str, str] = {}
        for item in [i for i in self.items if i.id in chosen and i.kind != "actuator"]:
            tag = _spare(item.tag, {i.tag for i in self.items if i.tag}) \
                or (next_tag(self, item.dexpi_class, actuated=self.actuator_of(item.id) is not None)
                    if item.tag else None)
            copy = self.place(item.dexpi_class, item.x + dx, item.y + dy, tag=tag,
                              rotation=item.rotation)
            copy.mirrored = item.mirrored
            copy.attrs.update({k: v for k, v in item.attrs.items() if k != "Ident"})
            if tag:
                copy.attrs["Ident"] = tag
            new[item.id] = copy.id
            if self.actuator_of(item.id):
                self.make_control_valve(copy.id)
        for pipe in [p for p in self.pipes if p.from_item in new and p.to_item in new]:
            made = self.connect(new[pipe.from_item], pipe.from_port,
                                new[pipe.to_item], pipe.to_port)
            for key in ("line_number", "fluid_code", "dn", "piping_class", "insulation",
                        "slope", "material", "design_p", "design_t", "line"):
                setattr(made, key, getattr(pipe, key))
            made.attrs = dict(pipe.attrs)
            new[pipe.id] = made.id
        for b in [b for b in self.bubbles if b.id in chosen]:
            tag = _bump(b.tag, {x.id for x in self.bubbles})
            copy = Bubble(id=tag, tag=tag, first=b.first, succ=b.succ, modifier=b.modifier,
                          x=b.x + dx, y=b.y + dy, location=b.location,
                          attached_to=new.get(b.attached_to), signal_to=new.get(b.signal_to),
                          attached_port=b.attached_port if b.attached_to in new else None,
                          loop=_bump(b.loop, set()) if b.loop else None, **_minted())
            self.bubbles.append(copy)
            new[b.id] = copy.id
        for note in [n for n in self.notes if n.id in chosen]:
            # a copied note is a new note: its words, without its number,
            # which would otherwise say 注1 twice
            new[note.id] = self.add_note(note.text, note.x + dx, note.y + dy,
                                         size=note.size).id
        return list(new.values())

    def remove(self, obj_id: str) -> dict:
        """Delete an object; a note that was about it no longer is."""
        gone = self._remove(obj_id)
        dropped = {x for ids in gone.values() for x in ids}
        for note in self.notes:
            note.about = [x for x in note.about if x not in dropped]
        # a signal to or from what went goes too
        for sig in [s for s in self.signals if s.source in dropped or s.target in dropped]:
            self.signals.remove(sig)
            gone.setdefault("signals", []).append(sig.id)
        return gone

    def _remove(self, obj_id: str) -> dict:
        """Delete an item, a pipe or a bubble, and everything that hung off it.

        A dangling pipe or an actuation pointing at a deleted valve would be a
        drawing that exports but does not mean anything, so the dependants go
        too — and the caller is told what went with it.
        """
        gone: dict[str, list[str]] = {"items": [], "pipes": [],
                                      "bubbles": [], "relations": [],
                                      "actuations": []}

        pipe = next((p for p in self.pipes if p.id == obj_id), None)
        if pipe is not None:
            self.pipes.remove(pipe)
            gone["pipes"].append(pipe.id)
            for b in self.bubbles:            # measured on it: no longer anywhere
                if b.attached_to == pipe.id:
                    b.attached_to, b.tap = None, None
            return gone

        bubble = next((b for b in self.bubbles if b.id == obj_id), None)
        if bubble is not None:
            self.bubbles.remove(bubble)
            gone["bubbles"].append(bubble.id)
            return gone

        note = next((n for n in self.notes if n.id == obj_id), None)
        if note is not None:
            self.notes.remove(note)
            gone.setdefault("notes", []).append(note.id)
            return gone

        sig = next((x for x in self.signals if x.id == obj_id), None)
        if sig is not None:
            self.signals.remove(sig)
            gone.setdefault("signals", []).append(sig.id)
            return gone
        if obj_id.startswith("drive:"):            # a balloon's own drive
            owner = next((b for b in self.bubbles if b.id == obj_id[6:]), None)
            if owner is None or not owner.signal_to:
                raise KeyError(obj_id)
            owner.signal_to = None
            gone.setdefault("signals", []).append(obj_id)
            return gone

        trip = next((t for t in self.trips if t.id == obj_id), None)
        if trip is not None:
            self.trips.remove(trip)
            gone.setdefault("trips", []).append(trip.id)
            return gone

        item = next((i for i in self.items if i.id == obj_id), None)
        if item is None:
            raise KeyError(obj_id)

        # anything composed into it goes with it
        for rel in list(self.children_of(item.id)):
            child = self.remove(rel.target)
            for key, ids in child.items():
                gone[key] += ids

        for p in [p for p in self.pipes
                  if obj_id in (p.from_item, p.to_item)]:
            self.pipes.remove(p)
            gone["pipes"].append(p.id)
        for rel in [r for r in self.relations
                    if obj_id in (r.owner, r.target)]:
            self.relations.remove(rel)
            gone["relations"].append(f"{rel.owner}.{rel.role}")
        for act in [a for a in self.actuations if obj_id in a]:
            self.actuations.remove(act)
            gone["actuations"].append(act[0])
            # the actuator itself is meaningless without its valve
            if act[1] == obj_id and act[0] != obj_id:
                inner = self.remove(act[0])
                for key, ids in inner.items():
                    gone[key] += ids
        for b in [b for b in self.bubbles
                  if obj_id in (b.attached_to, b.signal_to)]:
            if b.attached_to == obj_id:
                b.attached_to = b.attached_port = None
            b.signal_to = None if b.signal_to == obj_id else b.signal_to

        # The line is still drawn; it just joins nothing now.
        for end in self.open_ends:
            if end.item == obj_id:
                end.item = end.port = None
                end.side = "both"

        self.items.remove(item)
        gone["items"].append(item.id)
        return gone

    def issues(self) -> list[dict]:
        """Authoring-time gaps. Empty drawing must not look complete."""
        out = []
        used = set()
        for p in self.pipes:
            used.add((p.from_item, p.from_port))
            used.add((p.to_item, p.to_port))
        # A nozzle an instrument measures at carries no pipe on purpose.
        used |= {(b.attached_to, b.attached_port) for b in self.bubbles if b.attached_port}
        for it in self.items:
            # The tee symbol is a junction with four ends; as a three-way tee
            # its fourth is simply not there, not a pipe left unconnected.
            tee_done = it.dexpi_class == "PipeTee" and \
                sum((it.id, p.name) in used for p in it.ports) >= 3
            for port in it.ports:
                if port.nozzle_class == "AccessNozzle" or tee_done:
                    continue        # a manhole is not meant to carry a pipe
                if (it.id, port.name) not in used:
                    out.append({
                        "kind": "open_port",
                        "item": it.id, "port": port.name,
                        "detail": f"{it.tag or it.id}.{port.name} 未接管",
                    })
        attached = {a for a, _ in self.actuations}
        for it in self.items:
            if it.kind == "actuator" and it.id not in attached:
                out.append({
                    "kind": "actuator_unattached", "item": it.id,
                    "detail": f"{it.tag or it.id} 执行机构未关联阀门",
                })
        # A signal off-page connector says the signal carries on somewhere
        # else — but DEXPI makes it part of the instrument whose signal it is
        # (ProcessInstrumentationFunction.SignalConnectors), and Proteus can
        # only write it inside that instrument. With no instrument pointing at
        # it, it has no place in the file: it is left out of the export, and
        # this is where the drawer finds out, rather than from a receiving
        # system that no longer has it. A reference to the other sheet does
        # not change that — it is written inside the connector, which is
        # still not written.
        signalled = {b.signal_to for b in self.bubbles if b.signal_to}
        signalled |= {b.attached_to for b in self.bubbles if b.attached_to}
        signalled |= {x for sig in self.signals for x in (sig.source, sig.target)}
        for it in self.items:
            if class_spec(it.dexpi_class).element != "SignalOffPageConnector":
                continue
            if it.id not in signalled:
                out.append({
                    "kind": "signal_connector_dangling", "item": it.id,
                    "detail": f"{it.tag or it.id} 信号跨页连接器没有仪表指向它。"
                              f"DEXPI 里它属于仪表功能，导出时写不进文件——"
                              f"点一个仪表泡，把驱动或测点接到它上面",
                })
        # A cross with no little bridge reads as two lines joined. Where
        # neither line can hop (a bend right at the crossing on both, or two
        # diagonals), say so — the drawing would otherwise show a junction the
        # data does not have (FINDINGS-DEXPI D-16).
        # An interlock that nothing trips, or that trips nothing, is a diamond
        # on paper; a trip nothing drives is a box. Both read as protection.
        ins = {sig.target for sig in self.signals}
        outs = {sig.source for sig in self.signals} | {b.id for b in self.bubbles if b.signal_to}
        for b in self.bubbles:
            if not b.interlock:
                continue
            if b.id not in ins and not b.attached_to:
                out.append({"kind": "interlock_without_input", "item": b.id,
                            "detail": f"联锁 {b.tag} 没有输入：把触发它的仪表、按钮或外来信号连到它上面"})
            if b.id not in outs:
                out.append({"kind": "interlock_without_output", "item": b.id,
                            "detail": f"联锁 {b.tag} 没有输出：把它要关的阀、要停的设备连上"})
        for t in self.trips:
            if t.id not in ins:
                out.append({"kind": "trip_without_input", "item": t.id,
                            "detail": f"电气动作“{t.text}”没有联锁驱动它"})
        # A check valve, a safety valve, a flow element works one way. Put in
        # against the flow it is still drawn, exported and isolated against,
        # and reads as right to everyone who does not trace the line.
        from .flow import against_flow, backwards, infer
        flow, _ = infer(self)
        names = {i.id: i.tag or i.id for i in self.items}
        for item_id, line in backwards(self, flow):
            out.append({
                "kind": "installed_backwards", "item": item_id,
                "detail": f"{names[item_id]} 装反了（{line or '无线号'}）："
                          f"按管线两头的设备和跨页符，流体是从它的出口进来的"
                          f"——选中它点“调向”",
            })
        back = against_flow(self, flow)
        if back:
            lines = sorted({p.line_number for p in self.pipes if p.id in back and p.line_number})
            shown = "、".join(lines[:6]) + ("…" if len(lines) > 6 else "")
            out.append({
                "kind": "pipes_against_flow", "item": back[0],
                "detail": f"{len(back)} 段管线画的方向和流向相反（{shown or '无线号'}），"
                          f"箭头朝回流——点“理顺流向”一次改过来",
            })
        lost = self.off_sheet()
        if lost:
            shown = "、".join(n for _, n in lost[:6]) + ("…" if len(lost) > 6 else "")
            out.append({
                "kind": "off_sheet", "item": lost[0][0],
                "detail": f"{len(lost)} 个对象在图纸外面（{shown}），图上看不见、点不着"
                          f"——点“挪回图框”",
            })
        from .layout import unbridged_crossings
        name = {p.id: p.line_number or p.id for p in self.pipes}
        for a, b, (x, y) in unbridged_crossings(self):
            out.append({
                "kind": "crossing_without_jump", "item": a, "other": b,
                "detail": f"管线 {name[a]} 和 {name[b]} 在 ({x:.0f}, {y:.0f}) 交叉，"
                          f"两条线在那里都贴着拐弯，画不出跨越的小半圆，看上去像接通了"
                          f"——把其中一条挪开几毫米",
            })
        if not self.pipes:
            out.append({"kind": "no_piping", "detail": "还没有管段，不是智能图"})
        return out

    def item_card(self, item_id: str) -> dict:
        """The property sheet for one object."""
        try:
            it = self.get(item_id)
        except KeyError:
            b = next((x for x in self.bubbles if x.id == item_id), None)
            if not b:
                raise
            return {
                "id": b.id, "tag": b.tag, "dexpi_class": "InstrumentBubble",
                "kind": "instrument",
                "attrs": {
                    "Loop": b.loop or "", "Function": b.letters,
                    "Attached": b.attached_to or "",
                    "SignalTo": b.signal_to or "",
                },
                "ports": [], "pipes": [], "loops": [],
            }
        pipes = [p for p in self.pipes
                 if item_id in (p.from_item, p.to_item)]
        actuator = self.actuator_of(item_id)
        return {
            # A valve's actuator, or whether it can take one (a control valve
            # is an operated valve plus an actuator, DEXPI p. 247).
            "actuator": ({"id": actuator, "tag": self.get(actuator).tag}
                         if actuator else None),
            "can_actuate": it.kind == "piping_component" and self.can_actuate(item_id),
            "id": it.id,
            "tag": it.tag,
            "dexpi_class": it.dexpi_class,
            "kind": it.kind,
            "attrs": dict(it.attrs),
            "ports": [
                {"name": p.name, "side": p.side, "chamber": p.chamber_id,
                 "sub_tag": p.sub_tag, "nozzle_id": p.nozzle_id,
                 "flow": p.attrs.get("FlowDirection", ""),
                 "nozzle_class": p.nozzle_class or "Nozzle",
                 # what is on it: a pipe, an instrument, or nothing yet
                 "use": ("管线" if any((q.from_item, q.from_port) == (item_id, p.name) or
                                       (q.to_item, q.to_port) == (item_id, p.name)
                                       for q in self.pipes)
                         else "、".join(b.tag for b in self.bubbles
                                       if b.attached_to == item_id and b.attached_port == p.name)
                         or "")}
                for p in it.ports
            ],
            "pipes": [
                {"id": p.id, "line_number": p.line_number,
                 "fluid_code": p.fluid_code, "dn": p.dn,
                 "piping_class": p.piping_class, "material": p.material,
                 "insulation": p.insulation,
                 "design_p": p.design_p, "design_t": p.design_t,
                 "from": f"{p.from_item}.{p.from_port}",
                 "to": f"{p.to_item}.{p.to_port}"}
                for p in pipes
            ],
            "loops": [
                {"id": b.id, "tag": b.tag, "loop": b.loop,
                 "function": b.letters}
                for b in self.bubbles
                if item_id in (b.attached_to, b.signal_to)
            ],
        }

    @property
    def fluid_names(self) -> dict[str, str]:
        """A drawing set's own table of fluid codes. DEXPI has a place for the
        code on a line and none for what the code means, so the table travels
        with the document's attributes."""
        return json.loads(self.doc_attrs.get(FLUID_NAMES, "{}"))

    @fluid_names.setter
    def fluid_names(self, names: dict[str, str]) -> None:
        self.doc_attrs[FLUID_NAMES] = json.dumps(names, ensure_ascii=False, sort_keys=True)

    @property
    def process_conditions(self) -> dict[str, dict]:
        """Pressure and temperature by off-page connector, from a set's flow
        diagrams. Design-case values, to start from and to confirm."""
        return json.loads(self.doc_attrs.get(PROCESS_CONDITIONS, "{}"))

    @process_conditions.setter
    def process_conditions(self, found: dict[str, dict]) -> None:
        self.doc_attrs[PROCESS_CONDITIONS] = json.dumps(found, ensure_ascii=False, sort_keys=True)

    def fluid_label(self, code: str | None) -> str:
        """The code with what it means, when the set says."""
        name = self.fluid_names.get(code or "")
        return f"{code} {name}" if name else (code or "")

    # What a pipe's property card offers, in the order an engineer fills it
    # in. The label is the sheet's word for it; the DEXPI attribute behind
    # each one is in `openpnid.dexpi_attrs`.
    PIPE_FIELDS = (
        ("line_number", "线号"),
        ("fluid_code", "介质代号"),
        ("dn", "公称直径 DN"),
        ("piping_class", "管道等级"),
        ("insulation", "保温类型"),
        ("slope", "坡度"),
        ("material", "材质"),
        ("design_p", "设计压力"),
        ("design_t", "设计温度"),
    )

    def pipe_card(self, pipe_id: str) -> dict:
        """The property sheet for one segment.

        Separate from `item_card` because a pipe is not an item: it has no
        tag, no nozzles and no symbol, and the fields that matter are the
        ones a piping list has columns for.
        """
        pipe = next((p for p in self.pipes if p.id == pipe_id), None)
        if pipe is None:
            raise KeyError(pipe_id)
        line = self.lines.get(pipe.line or pipe.line_number or "")
        return {
            "id": pipe.id,
            "kind": "pipe",
            "from": f"{pipe.from_item}.{pipe.from_port}",
            "to": f"{pipe.to_item}.{pipe.to_port}",
            "routed": "手工" if pipe.route_anchor else
                      ("原图" if pipe.route_points else "自动"),
            "fields": [{"key": k, "label": lab,
                        "value": getattr(pipe, k) or ""}
                       for k, lab in self.PIPE_FIELDS],
            # Whatever the source said about the line that we have no field
            # for. Read-only: they belong to the line, not to this run, and
            # editing one here would change every segment of it.
            "line_attrs": dict(line.attrs) if line else {},
            "line_key": pipe.line or pipe.line_number or "",
            # Every other segment carrying this line number.
            "siblings": [p.id for p in self.pipes
                         if p is not pipe
                         and (p.line or p.line_number)
                         == (pipe.line or pipe.line_number)],
        }

    # -- signals between instrument functions, and trips -------------------
    def _signal_connector(self, item_id: str, way: str) -> bool:
        item = next((i for i in self.items if i.id == item_id), None)
        return item is not None and item.dexpi_class == f"Flow{way}SignalOffPageConnector"

    def add_signal(self, source: str, target: str) -> Signal | None:
        """A signal from `source` to `target`. A balloon's first valve is its
        own drive (signal_to), as before; a further one, from an interlock,
        is a signal here. A valve without an actuator gets one: only a valve
        with an actuator can be driven."""
        bubbles = {b.id: b for b in self.bubbles}
        trips = {t.id for t in self.trips}
        if source == target:
            raise ValueError("信号线两头不能是同一个")
        if source not in bubbles and not self._signal_connector(source, "In"):
            raise ValueError("信号要从仪表、联锁或进来的信号跨页符出发")
        valve = next((v for a, v in self.actuations if a == target), target)
        is_valve = valve not in bubbles and valve not in trips and not \
            self._signal_connector(valve, "Out") and any(i.id == valve for i in self.items)
        if is_valve:
            if not (self.actuator_of(valve) or self.can_actuate(valve)):
                raise ValueError(f"{self.get(valve).tag or valve} 不是阀门，信号驱动不了它")
            if source not in bubbles:
                raise ValueError("跨页符来的信号要先进仪表或联锁，再去驱动阀")
            if not self.actuator_of(valve):
                self.make_control_valve(valve)
            owner = bubbles[source]
            if owner.signal_to in (None, valve) and not any(
                    s.source == source and s.target == valve for s in self.signals):
                owner.signal_to = valve
                return None
            target = valve
        elif target not in bubbles and target not in trips \
                and not self._signal_connector(target, "Out"):
            raise ValueError("信号要送到仪表、联锁、电气动作、阀或出去的信号跨页符")
        if any(s.source == source and s.target == target for s in self.signals):
            raise ValueError("这两个之间已经有信号线")
        sig = Signal(self._next("Signal"), source, target, **_minted())
        self.signals.append(sig)
        return sig

    def signal_links(self) -> list[tuple[str, str, str]]:
        """Every signal on the sheet as (source, target, id): a balloon's own
        drive first, then the rest. What draws and exports them all."""
        out = [(b.id, b.signal_to, f"drive:{b.id}") for b in self.bubbles if b.signal_to]
        return out + [(s.source, s.target, s.id) for s in self.signals]

    def add_trip(self, text: str, x: float, y: float, trip_id: str | None = None) -> Trip:
        text = (text or "").strip()
        if not text:
            raise ValueError("电气动作要写清楚停什么，比如 停泵 P6001A")
        trip = Trip(trip_id or self._next("Trip"), text, x, y, **_minted())
        self.trips.append(trip)
        return trip

    def update_trip(self, trip_id: str, **fields) -> Trip:
        trip = next((t for t in self.trips if t.id == trip_id), None)
        if trip is None:
            raise KeyError(trip_id)
        if "text" in fields:
            text = (fields["text"] or "").strip()
            if not text:
                raise ValueError("电气动作要写清楚停什么，比如 停泵 P6001A")
            trip.text = text
        for key in ("x", "y"):
            if key in fields:
                setattr(trip, key, float(fields[key]))
        return trip

    NOTE_SIZES = (2.5, 3.0, 3.5, 5.0, 7.0)    # mm; the text heights drawings use

    def note(self, note_id: str) -> Note:
        found = next((n for n in self.notes if n.id == note_id), None)
        if found is None:
            raise KeyError(note_id)
        return found

    def add_note(self, text: str, x: float, y: float, number: str | None = None,
                 size: float = 3.0, note_id: str | None = None) -> Note:
        """A note at (x, y), the start of its first line."""
        note = Note(id=note_id or self._next("Note"), text=text, x=x, y=y,
                    **_minted())
        self.update_note(note, number=number, size=size, text=text)
        self.notes.append(note)
        return note

    def update_note(self, note: "Note | str", **fields) -> Note:
        """Change a note's words, number or text height. Empty words are
        refused: a note with nothing to say is a blank spot that still
        exports as an object."""
        note = self.note(note) if isinstance(note, str) else note
        unknown = set(fields) - {"text", "number", "size", "x", "y", "about"}
        if unknown:
            raise ValueError(f"注释没有这一项：{'、'.join(sorted(unknown))}")
        if "text" in fields:
            text = str(fields["text"] or "").replace("\r\n", "\n").strip("\n")
            if not text.strip():
                raise ValueError("注释不能是空的")
            note.text = text
        if "number" in fields:
            note.number = str(fields["number"] or "").strip() or None
        if "size" in fields:
            size = float(fields["size"] or 3.0)
            if not 1.5 <= size <= 20:
                raise ValueError("字高要在 1.5 到 20 mm 之间")
            note.size = size
        for key in ("x", "y"):
            if key in fields:
                setattr(note, key, float(fields[key]))
        if "about" in fields:
            known = {o.id for o in (*self.items, *self.pipes, *self.bubbles)}
            about = list(dict.fromkeys(str(x) for x in (fields["about"] or []) if x))
            missing = [x for x in about if x not in known]
            if missing:
                raise ValueError(f"图上没有 {'、'.join(missing)}")
            note.about = about
        return note

    def note_card(self, note_id: str) -> dict:
        note = self.note(note_id)
        name = {i.id: (i.tag or i.dexpi_class) for i in self.items}
        name.update({b.id: b.tag for b in self.bubbles})
        lines = {p.id: f"{p.line_number or p.id}：{name.get(p.from_item, p.from_item)}"
                       f" → {name.get(p.to_item, p.to_item)}" for p in self.pipes}
        return {"id": note.id, "kind": "note", "text": note.text,
                "number": note.number or "", "size": note.size,
                "sizes": list(self.NOTE_SIZES),
                "about": [{"id": x, "label": name.get(x) or lines.get(x, x)} for x in note.about],
                "targets": sorted(({"id": i, "label": n} for i, n in name.items()),
                                  key=lambda t: t["label"]),
                "pipe_targets": sorted(({"id": i, "label": n} for i, n in lines.items()),
                                       key=lambda t: t["label"])}

    def _end_label(self, ref: str) -> str:
        """What a signal's end is called on the sheet."""
        for b in self.bubbles:
            if b.id == ref:
                return b.tag
        for t in self.trips:
            if t.id == ref:
                return t.text
        item = next((i for i in self.items if i.id == ref), None)
        if item is not None:
            return item.tag or (item.off_page.number if item.off_page else None) or item.id
        return ref

    def bubble_card(self, bubble_id: str) -> dict:
        """The property sheet for one instrument balloon."""
        b = next((x for x in self.bubbles if x.id == bubble_id), None)
        if b is None:
            raise KeyError(bubble_id)
        name = {i.id: (i.tag or i.dexpi_class) for i in self.items}
        return {
            "id": b.id,
            "kind": "instrument",
            "tag": b.tag,
            "function": b.letters,
            "fields": [
                {"key": "tag", "label": "位号", "value": b.tag},
                {"key": "first", "label": "首位字母", "value": b.first},
                {"key": "modifier", "label": "首位修饰", "value": b.modifier or ""},
                {"key": "succ", "label": "后续字母", "value": b.succ},
                {"key": "loop", "label": "回路号", "value": b.loop or ""},
                {"key": "sensor_tag", "label": "变送器位号",
                 "value": b.sensor_tag or ""},
                {"key": "actuator_tag", "label": "执行器位号",
                 "value": b.actuator_tag or ""},
                {"key": "voting", "label": "表决（如 2oo3、三取二）", "value": b.voting or ""},
                {"key": "sil", "label": "SIL", "value": b.sil or ""},
            ],
            "panel": b.panel,
            "attached_to": b.attached_to or "",
            "attached_label": name.get(b.attached_to, "") or next(
                (f"{p.line_number or p.id}" for p in self.pipes if p.id == b.attached_to), ""),
            "attached_port": b.attached_port or "",
            # The nozzles of each piece of equipment, for "measured at which
            # nozzle". Empty choice: on the equipment, exported as a Mount.
            # Each shown by its nozzle number when it has one (LT1), else its name.
            "nozzle_labels": {i.id: {p.name: p.sub_tag or p.name for p in i.ports}
                              for i in self.items if i.kind == "equipment" and i.ports},
            "nozzles": {i.id: [p.name for p in i.ports] for i in self.items
                        if i.kind == "equipment" and i.ports},
            "signal_to": b.signal_to or "",
            "signal_label": name.get(b.signal_to, ""),
            "interlock": b.interlock,
            "voting": b.voting or "", "sil": b.sil or "",
            # The signals into it and out of it, past its own measurement and drive.
            "links_in": [{"id": s.id, "label": self._end_label(s.source)}
                         for s in self.signals if s.target == b.id],
            "links_out": [{"id": s.id, "label": self._end_label(s.target)}
                          for s in self.signals if s.source == b.id],
            # What it can be wired to: anything on the sheet. Offered as a
            # list so the page never has to invent an id.
            "targets": [{"id": i, "label": lab} for i, lab in
                        sorted(name.items(), key=lambda kv: kv[1])],
            # A measurement is as often on a line as on a vessel (a TI on the
            # suction header), so the pipes are offered too, by line and ends.
            "pipe_targets": sorted(
                ({"id": p.id,
                  "label": f"{p.line_number or p.id}：{name.get(p.from_item, p.from_item)}"
                           f" → {name.get(p.to_item, p.to_item)}"}
                 for p in self.pipes), key=lambda t: t["label"]),
            "attached_is_pipe": any(p.id == b.attached_to for p in self.pipes),
            "attrs": dict(b.attrs),
        }

    def to_dict(self) -> dict:
        return {
            "drawing_no": self.drawing_no,
            "width": self.width, "height": self.height,
            "items": [asdict(i) for i in self.items],
            "pipes": [asdict(p) for p in self.pipes],
            "actuations": [{"actuator": a, "valve": v} for a, v in self.actuations],
            "relations": [asdict(r) for r in self.relations],
            "bubbles": [asdict(b) for b in self.bubbles],
            "notes": [asdict(n) for n in self.notes],
            "signals": [asdict(x) for x in self.signals],
            "trips": [asdict(t) for t in self.trips],
            "persistent_context": self.persistent_context,
            "open_ends": [asdict(e) for e in self.open_ends],
            "lines": {no: {"id": ln.id, "attrs": dict(ln.attrs),
                           "attr_meta": {k: v.to_dict()
                                         for k, v in ln.attr_meta.items()}}
                      for no, ln in self.lines.items()},
            "doc_attrs": dict(self.doc_attrs),
            "doc_attr_meta": {k: v.to_dict()
                              for k, v in self.doc_attr_meta.items()},
            "meta_attrs": dict(self.meta_attrs),
            "meta_attr_meta": {k: v.to_dict()
                               for k, v in self.meta_attr_meta.items()},
            "title_block": self.title_block.to_dict(),
            "issues": self.issues(),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Drawing":
        d = cls(drawing_no=data.get("drawing_no", "PID-001"),
                width=float(data.get("width", 420)),
                height=float(data.get("height", 297)),
                persistent_context=data.get("persistent_context"))
        d.doc_attrs = dict(data.get("doc_attrs") or {})
        d.doc_attr_meta = _meta(data.get("doc_attr_meta"))
        d.meta_attrs = dict(data.get("meta_attrs") or {})
        d.meta_attr_meta = _meta(data.get("meta_attr_meta"))
        for no, raw in (data.get("lines") or {}).items():
            d.lines[no] = LineSpec(id=raw.get("id"),
                                   attrs=dict(raw.get("attrs") or {}),
                                   attr_meta=_meta(raw.get("attr_meta")))
        if data.get("title_block"):
            d.title_block = TitleBlock.from_dict(data["title_block"])
            if not d.title_block.drawing_no:
                d.title_block.drawing_no = d.drawing_no
        for raw in data.get("items", []):
            d.items.append(Item(
                id=raw["id"], dexpi_class=raw["dexpi_class"], kind=raw["kind"],
                x=float(raw["x"]), y=float(raw["y"]), tag=raw.get("tag"),
                rotation=float(raw.get("rotation") or 0.0),
                mirrored=bool(raw.get("mirrored")),
                off_page=OffPageRef(**raw["off_page"])
                if raw.get("off_page") else None,
                persistent_id=raw.get("persistent_id"),
                persistent_context=raw.get("persistent_context"),
                attrs=dict(raw.get("attrs") or {}),
                attr_meta=_meta(raw.get("attr_meta")),
                chambers=dict(raw.get("chambers") or {}),
                ports=[Port(
                    name=p["name"], side=p["side"], dx=float(p["dx"]), dy=float(p["dy"]),
                    nozzle_id=p["nozzle_id"], chamber_id=p.get("chamber_id"),
                    sub_tag=p.get("sub_tag"),
                    nozzle_class=p.get("nozzle_class"),
                    persistent_id=p.get("persistent_id"),
                    persistent_context=p.get("persistent_context"),
                    attrs=dict(p.get("attrs") or {}),
                    attr_meta=_meta(p.get("attr_meta")),
                    node_attrs=dict(p.get("node_attrs") or {}),
                    node_attr_meta=_meta(p.get("node_attr_meta")),
                ) for p in raw.get("ports", [])],
            ))
        for raw in data.get("pipes", []):
            d.pipes.append(Pipe(
                id=raw["id"], from_item=raw["from_item"], from_port=raw["from_port"],
                to_item=raw["to_item"], to_port=raw["to_port"],
                line_number=raw.get("line_number"), fluid_code=raw.get("fluid_code"),
                dn=raw.get("dn"), piping_class=raw.get("piping_class"),
                insulation=raw.get("insulation"), slope=raw.get("slope"),
                material=raw.get("material"),
                design_p=raw.get("design_p"), design_t=raw.get("design_t"),
                line=raw.get("line"),
                persistent_id=raw.get("persistent_id"),
                persistent_context=raw.get("persistent_context"),
                inferred_end=raw.get("inferred_end"),
                attrs=dict(raw.get("attrs") or {}),
                attr_meta=_meta(raw.get("attr_meta")),
                route_points=[tuple(p) for p in raw["route_points"]]
                if raw.get("route_points") else None,
                route_anchor=(tuple(raw["route_anchor"][0]),
                              tuple(raw["route_anchor"][1]))
                if raw.get("route_anchor") else None,
            ))
        for raw in data.get("open_ends", []):
            fields = {k: raw[k] for k in OpenEnd.__dataclass_fields__ if k in raw}
            fields["attr_meta"] = _meta(fields.get("attr_meta"))
            if fields.get("route"):
                fields["route"] = [tuple(p) for p in fields["route"]]
            if fields.get("anchor"):
                fields["anchor"] = tuple(fields["anchor"])
            d.open_ends.append(OpenEnd(**fields))
        for raw in data.get("actuations", []):
            d.actuations.append((raw["actuator"], raw["valve"]))
        for raw in data.get("relations", []):
            d.relations.append(Relation(**{k: raw[k] for k in
                                           Relation.__dataclass_fields__}))
        for raw in data.get("bubbles", []):
            fields = {k: raw[k] for k in Bubble.__dataclass_fields__ if k in raw}
            fields["attr_meta"] = _meta(fields.get("attr_meta"))
            if fields.get("tap"):
                fields["tap"] = tuple(fields["tap"])
            d.bubbles.append(Bubble(**fields))
        for raw in data.get("signals", []):
            d.signals.append(Signal(**{k: raw[k] for k in Signal.__dataclass_fields__ if k in raw}))
        for raw in data.get("trips", []):
            fields = {k: raw[k] for k in Trip.__dataclass_fields__ if k in raw}
            fields["x"], fields["y"] = float(fields["x"]), float(fields["y"])
            d.trips.append(Trip(**fields))
        for raw in data.get("notes", []):
            fields = {k: raw[k] for k in Note.__dataclass_fields__ if k in raw}
            fields["x"], fields["y"] = float(fields["x"]), float(fields["y"])
            fields["size"] = float(fields.get("size") or 3.0)
            d.notes.append(Note(**fields))
        d._rebuild_seq()
        return d

    def _rebuild_seq(self) -> None:
        import re
        pat = re.compile(r"^([A-Za-z]+)-(\d+)$")
        # A line's own id counts too: a loaded drawing names its pipes PNS-n but
        # its lines PipingNetworkSystem-n, and a new pipe draws from the second
        # sequence. Skipping the lines handed the first new pipe the id of an
        # existing line, so the revised file defined that system twice.
        ids = [it.id for it in self.items] + [p.id for p in self.pipes]
        ids += [ln.id for ln in self.lines.values() if ln.id]
        ids += [n.id for n in self.notes] + [s.id for s in self.signals] + [t.id for t in self.trips]
        for name in ids:
            m = pat.match(name)
            if m:
                self._seq[m.group(1)] = max(self._seq.get(m.group(1), 0), int(m.group(2)))
        for it in self.items:
            for port in it.ports:
                m = pat.match(port.nozzle_id)
                if m:
                    self._seq[m.group(1)] = max(
                        self._seq.get(m.group(1), 0), int(m.group(2)))
