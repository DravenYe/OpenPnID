"""What can be placed, and the DEXPI identity of each thing.

Everything here is derived from the symbol library in `openpnid/symbols/` —
one JSON file per symbol, holding its DEXPI class, RDL URI, ISO 10628 symbol
registration number, nozzles and geometry. Add a symbol by adding a file; do
not add entries here.

Valves are piping components, not equipment. Pumps and tanks are equipment
with nozzles.
"""
from __future__ import annotations

import functools
import json
from pathlib import Path

from .shapes import (PortSpec, Symbol, get as _get, library, placeable,
                     svg_markup)

# Symbol is the one spec object; the old name is kept for callers.
ClassSpec = Symbol

__all__ = [
    "RDL", "ClassSpec", "PortSpec", "Symbol", "CLASSES", "PROCESS_FLUIDS",
    "UTILITY_FLUIDS", "spec", "datasheet_keys", "role_of", "catalog_payload",
    "symbols_used", "palette_groups",
]


@functools.lru_cache(maxsize=1)
def palette_groups() -> dict:
    """How the palette is filed, generated from the DEXPI 2.0.1 class tree.

    A symbol's group is the DEXPI class directly below PipingComponent or
    ProcessEquipment — 阀门, 管件, 泵, 换热器 … The grouping is therefore the
    standard's, not ours, and `tools/dexpi_coverage.py --groups` regenerates
    it. Missing file = one flat list, which is a worse palette but a working
    one.
    """
    path = Path(__file__).with_name("symbols") / "_groups.json"
    if not path.exists():
        return {"sections": {}, "groups": {}}
    return json.loads(path.read_text(encoding="utf-8"))

# Attributes and object classes that are not symbols — they have no geometry,
# so they live here rather than in the symbol library.
RDL = {
    "Nozzle": "http://data.posccaesar.org/rdl/RDS415214",
    "PipingNetworkSystem": "http://data.posccaesar.org/rdl/RDS270359",
    "PipingNetworkSegment": "http://data.posccaesar.org/rdl/RDS267704",
    "TagName": "http://sandbox.dexpi.org/rdl/TagNameAssignmentClass",
    "LineNumber": "http://sandbox.dexpi.org/rdl/LineNumberAssignmentClass",
    "FluidCode": "http://sandbox.dexpi.org/rdl/FluidCodeAssignmentClass",
    "NominalDiameter": (
        "http://sandbox.dexpi.org/rdl/"
        "NominalDiameterNumericalValueRepresentationAssignmentClass"
    ),
    "SubTag": "http://sandbox.dexpi.org/rdl/SubTagNameAssignmentClass",
    "Chamber": "http://data.posccaesar.org/rdl/RDS903151421",
    "ActuatingSystem": "http://sandbox.dexpi.org/rdl/ActuatingSystem",
    "ControlledActuator": "http://sandbox.dexpi.org/rdl/ControlledActuator",
    "OperatedValveReference": "http://sandbox.dexpi.org/rdl/OperatedValveReference",
    "FlowInOPC": "http://sandbox.dexpi.org/rdl/FlowInPipeOffPageConnector",
    "FlowOutOPC": "http://sandbox.dexpi.org/rdl/FlowOutPipeOffPageConnector",
}

# DEXPI Nozzle subclasses: the class written on the nested <Nozzle>, its RDL,
# and which symbol marks it on the sheet.
NOZZLE_CLASSES = {
    "Nozzle": ("http://data.posccaesar.org/rdl/RDS415214", "nozzle"),
    "ProcessNozzle": ("http://data.posccaesar.org/rdl/RDS4316825252", "nozzle"),
    "InstrumentNozzle": ("http://data.posccaesar.org/rdl/RDS431675630", "nozzle"),
    "AccessNozzle": ("http://sandbox.dexpi.org/rdl/AccessNozzle", "manhole"),
}


def nozzle_spec(nozzle_class: str | None) -> tuple[str, str, str]:
    """(ComponentClass, ComponentClassURI, symbol key) for a nozzle."""
    cls = nozzle_class or "Nozzle"
    uri, sym = NOZZLE_CLASSES.get(cls, NOZZLE_CLASSES["Nozzle"])
    return cls, uri, sym


# Utilities are the closed list; everything else is process. The other way
# round is a trap: a new process fluid nobody added to the list would quietly
# be drawn as a utility — thin line, secondary arrow, filtered out of the
# process view. Being wrong about a process line is worse than being wrong
# about a utility.
UTILITY_FLUIDS = {
    "CW", "CWS", "CWR",          # 循环冷却水
    "N2", "AIR", "IA", "PA",     # 氮气、空气、仪表风
    "LS", "MS", "HS", "ST",      # 蒸汽
    "COND", "BFW", "FW",         # 冷凝液、锅炉给水
    "VENT", "DRN", "FL",         # 放空、排凝、火炬
}
PROCESS_FLUIDS = {"MeOH", "P"}   # kept for callers; prefer is_process()


def is_process(fluid_code: str | None) -> bool:
    """A line is process unless its fluid is a known utility."""
    return (fluid_code or "").strip().upper() not in UTILITY_FLUIDS


class _Classes(dict):
    """`CLASSES` reads the symbol library live, so edits show up on reload."""

    def __getitem__(self, key: str) -> Symbol:
        return placeable()[key]

    def __iter__(self):
        return iter(placeable())

    def __len__(self) -> int:
        return len(placeable())

    def __contains__(self, key) -> bool:
        return key in placeable()

    def keys(self):
        return placeable().keys()

    def values(self):
        return placeable().values()

    def items(self):
        return placeable().items()

    def get(self, key, default=None):
        return placeable().get(key, default)


CLASSES = _Classes()


def spec(key: str) -> Symbol:
    """Look up by catalogue key, then by DEXPI class (StorageTank -> Tank).

    Falls back to the whole runtime registry, not just what is placeable.
    An imported object whose class the file never stated — one writer emits
    `<Equipment ComponentName="22">` with no ComponentClass at all — is not
    something to offer in the palette, but it is still on the drawing and
    still has to render and export. Looking only at placeable symbols made
    that object crash the exporter instead.
    """
    from .shapes import all_known

    lib = placeable()
    if key in lib:
        return lib[key]
    for sym in lib.values():
        if sym.dexpi_class == key:
            return sym
    known = all_known()
    if key in known:
        return known[key]
    raise KeyError(f"v1 不支持的类: {key}")


def datasheet_keys(dexpi_class: str) -> tuple[str, ...]:
    try:
        return spec(dexpi_class).datasheet or ("Ident", "Service")
    except KeyError:
        return ("Ident", "Service")


def role_of(dexpi_class: str) -> str:
    try:
        return spec(dexpi_class).role
    except KeyError:
        return "other"


def symbols_used(dexpi_classes) -> list[Symbol]:
    """The symbols a drawing needs, in a stable order, for the ShapeCatalogue."""
    out: list[Symbol] = []
    seen: set[str] = set()
    for cls in dexpi_classes:
        try:
            sym = spec(cls)
        except KeyError:
            continue
        if sym.key not in seen:
            seen.add(sym.key)
            out.append(sym)
    return out


def catalog_payload() -> list[dict]:
    """Palette for the browser: each entry carries its own drawn symbol.

    Only the on-disk library. Symbols registered at import time exist so a
    foreign drawing renders faithfully; they are not things to draw with, and
    the logical ones (Chamber, Impeller) would place an invisible object.
    """
    table = palette_groups()
    groups, sections = table["groups"], table["sections"]
    return [
        {
            "id": sym.dexpi_class, "key": sym.key, "kind": sym.kind,
            "label": sym.label, "role": sym.role,
            "group": groups.get(sym.dexpi_class, {}).get(
                "group", sym.kind),
            "group_label": groups.get(sym.dexpi_class, {}).get(
                "label", sections.get(sym.kind, sym.kind)),
            "iso_symbol": sym.iso_symbol,
            "w": round(sym.w, 3), "h": round(sym.h, 3),
            "bbox": [round(v, 3) for v in sym.bbox()],
            "svg": svg_markup(sym),
            "ports": [{"name": p.name, "side": p.side, "dx": p.dx, "dy": p.dy}
                      for p in sym.ports],
        }
        for sym in library().values() if sym.placeable
    ]


def all_symbols() -> dict[str, Symbol]:
    """Every symbol on disk, including annotation-only ones."""
    return library()


def symbol(key: str) -> Symbol:
    return _get(key)
