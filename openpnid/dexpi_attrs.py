"""Which DEXPI attribute a field of ours is, and how to write it.

OpenPnID keeps a few things about a pipe in named fields rather than in the
attribute bag, because the drawing uses them: the line number is lettered
along the run, insulation draws a band, the fluid code decides which flow
arrow. They still have to leave as DEXPI attributes, or filling one in is
theatre — it shows on our sheet and is not in the file anybody receives.

The names and URIs are not written out here. They are read from
`_spec_attrs.json`, which `tools/spec_attrs.py` extracts from the DEXPI 2.0.1
specification, so a mapping that names an attribute DEXPI does not have, or
puts one on a class that does not declare it, fails a test rather than
producing a plausible-looking file.

**Only where DEXPI has somewhere to put it.** A `PipingNetworkSegment`
declares no material and no design pressure — those belong to a Chamber —
so `Pipe.material`, `design_p` and `design_t` are ours, and they go out in
OpenPnID's own attribute set saying as much. Writing them as DEXPI
attributes on a segment would be a file that validates and lies.
"""
from __future__ import annotations

import json
from pathlib import Path

TABLE = Path(__file__).resolve().parent / "symbols" / "_spec_attrs.json"
SANDBOX = "http://sandbox.dexpi.org/rdl/"


def _load() -> dict:
    return json.loads(TABLE.read_text(encoding="utf-8"))["attributes"]


ATTRS = _load()


def uri(attribute: str) -> str:
    """The RDL URI DEXPI 2.0.1 declares for this attribute."""
    return ATTRS[attribute]["uri"]


def owners(attribute: str) -> list[str]:
    """The classes the specification declares it on."""
    return ATTRS[attribute]["owners"]


def proteus_name(attribute: str) -> str:
    """The `Name` a Proteus GenericAttribute carries for it.

    The last segment of the URI — which holds for every DEXPI sandbox URI
    and for every one of these. The attributes DEXPI maps onto a POSC
    Caesar `RDS…` id have no derivable name and none of them is mapped
    here; `tools/spec_attrs.py` explains why.
    """
    return uri(attribute).rstrip("/").rsplit("/", 1)[-1]


# OpenPnID field -> DEXPI attribute, on the line (PipingNetworkSystem).
LINE_FIELDS = {
    "line_number": "LineNumber",
    "fluid_code": "FluidCode",
    "dn": "NominalDiameterNumericalValueRepresentation",
    "piping_class": "PipingClassCode",
    "insulation": "InsulationType",
}

# The same, on one run of it (PipingNetworkSegment). No line number: the
# number belongs to the line, and repeating it per segment is what made
# seven lines look like twenty.
SEGMENT_FIELDS = {k: v for k, v in LINE_FIELDS.items() if k != "line_number"}

# Ours, with no DEXPI attribute on either class. `slope` holds a gradient
# and a destination ("1:100 → E-202"); DEXPI's `Slope` is an enumeration of
# four values and `Inclination` is a percentage, so neither can hold it
# without losing what it says.
OURS = ("slope", "material", "design_p", "design_t")

# Every DEXPI attribute name we might see on a line or a run, so the
# importer can tell the ones a field already holds from the ones that go
# into the bag whole.
CLAIMED = tuple(proteus_name(a) for a in LINE_FIELDS.values())


# openPID datasheet field -> the DEXPI properties it can be, in order of
# preference. An item takes the first its class declares in the 2.0.1 model;
# a class that declares none keeps the field as openPID's own attribute and
# the export report lists it. Decided 2026-11-24 (FINDINGS-DEXPI D-14):
#   Volume      容积     the nominal capacity of a vessel
#   Speed       转速     design rotational speed
#   Power       功率     shaft power of a machine; a motor's nominal power;
#                        a heater's, burner's or turbine's design power
#   Capacity    能力     design volume flow — volume flow units only
#   Head        扬程     a pump's design pressure head
#   SetPressure 整定压力 the pressure a relief device opens at
#   SetVacuum   真空整定 the vacuum side of a breather valve
FIELD_PROPERTIES = {
    "Volume": ("NominalCapacityVolume",),
    "Speed": ("DesignRotationalSpeed",),
    "Power": ("DesignShaftPower", "NominalPower", "DesignPower"),
    "Capacity": ("DesignVolumeFlowRate",),
    "Head": ("DesignPressureHead",),
    "SetPressure": ("SetPressureHigh",),
    "SetVacuum": ("SetPressureLow",),
}


def field_property(field: str, item_class: str, m=None) -> str | None:
    """The DEXPI property this datasheet field goes to on this class, if any."""
    from .dexpi_model import model
    m = m or model()
    qualified = m.qualified(item_class) or item_class
    return next((p for p in FIELD_PROPERTIES.get(field, ()) if m.property(qualified, p)), None)


def property_field(prop: str, keys) -> str | None:
    """Back again: the datasheet field among `keys` a DEXPI property fills."""
    return next((f for f, props in FIELD_PROPERTIES.items() if prop in props and f in keys), None)
