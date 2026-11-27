"""The DEXPI model itself, read from the files DEXPI publishes.

`Core.xml` and `Plant.xml` define every class, its parents, and each property's
kind, type and multiplicity. The XML schema only checks the shape of a file:
it accepts a pump with a property no pump has. This checks what the file says
against what DEXPI defines, and the writer asks it what each property is.

Models are CC BY 4.0, DEXPI e.V., and sit unchanged in `schema/dexpi/`.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

SCHEMA_DIR = Path(__file__).resolve().parent / "schema" / "dexpi"
XSD = SCHEMA_DIR / "DEXPI_XML_Schema.xsd"
KINDS = {"DataProperty": "Data", "CompositionProperty": "Components",
         "ReferenceProperty": "References"}
CLASSES = ("ConcreteClass", "AbstractClass")
BUILTIN_LITERALS = {"Builtin/String": "String", "Builtin/AnyURI": "AnyURI",
                    "Builtin/Double": "Double", "Builtin/Integer": "Integer",
                    "Builtin/Boolean": "Boolean", "Builtin/DateTime": "DateTime"}


@dataclass
class Property:
    name: str
    kind: str                  # Data | Components | References
    lower: int
    upper: int | None          # None: no limit
    types: tuple[str, ...]     # what it may hold, qualified


@dataclass
class Class:
    name: str                  # qualified: Plant/Piping.BallValve
    abstract: bool
    parents: tuple[str, ...]
    properties: dict[str, Property] = field(default_factory=dict)


class Model:
    def __init__(self):
        self.classes: dict[str, Class] = {}
        self.enums: dict[str, set[str]] = {}
        self.records: set[str] = set()
        for name in ("Core", "Plant"):
            root = ET.parse(SCHEMA_DIR / f"{name}.xml").getroot()
            self._package(root, name, "")
        self.by_short: dict[str, str] = {}
        for qualified in self.classes:
            self.by_short.setdefault(qualified.rsplit(".", 1)[-1].rsplit("/", 1)[-1],
                                     qualified)

    @staticmethod
    def _qualify(ref: str, model: str) -> str:
        """`/Piping.Pipe` is this model's; `Core/Diagram.Shape` says whose it is."""
        return f"{model}{ref}" if ref.startswith("/") else ref

    def _package(self, node: ET.Element, model: str, path: str) -> None:
        for child in node:
            name = child.get("name")
            full = f"{model}/{path}.{name}" if path else f"{model}/{name}"
            if child.tag == "Package":
                self._package(child, model, f"{path}.{name}" if path else name)
            elif child.tag in CLASSES:
                self._class(child, model, full)
            elif child.tag == "Enumeration":
                self.enums[full] = {e.get("name") for e in child
                                    if e.tag == "EnumerationLiteral"}
            elif child.tag in ("AggregatedDataType", "ConcreteDataType",
                               "AbstractDataType") or child.tag.endswith("DataType"):
                self.records.add(full)

    def _class(self, node: ET.Element, model: str, full: str) -> None:
        parents = tuple(self._qualify(p, model)
                        for p in (node.get("superTypes") or "").split())
        cls = Class(full, node.tag == "AbstractClass", parents)
        for prop in node:
            kind = KINDS.get(prop.tag)
            if kind is None:
                continue
            upper = prop.get("upper")
            types = tuple(self._qualify(t.get("type"), model) for t in prop.iter()
                          if t.tag in ("ClassReference", "DataTypeReference") and t.get("type"))
            cls.properties[prop.get("name")] = Property(
                prop.get("name"), kind, int(prop.get("lower", "1")),
                int(upper) if upper not in (None, "*") else None, types)
        self.classes[full] = cls

    def lineage(self, name: str) -> list[str]:
        seen, todo = [], [name]
        while todo:
            current = todo.pop()
            if current in seen or current not in self.classes:
                continue
            seen.append(current)
            todo += self.classes[current].parents
        return seen

    def is_a(self, name: str, parent: str) -> bool:
        return parent in self.lineage(name)

    def property(self, name: str, prop: str) -> Property | None:
        for cls in self.lineage(name):
            if prop in self.classes[cls].properties:
                return self.classes[cls].properties[prop]
        return None

    def all_properties(self, name: str) -> dict[str, Property]:
        out: dict[str, Property] = {}
        for cls in reversed(self.lineage(name)):
            out.update(self.classes[cls].properties)
        return out

    def qualified(self, short: str) -> str | None:
        return self.by_short.get(short)


@lru_cache(maxsize=1)
def model() -> Model:
    return Model()


def schema_errors(path: str | Path) -> list[str]:
    """What the published XML schema says about a file. Needs lxml."""
    from lxml import etree

    schema = etree.XMLSchema(etree.parse(str(XSD)))
    schema.validate(etree.parse(str(path)))
    return [f"第 {e.line} 行：{e.message}" for e in schema.error_log]


def errors(path: str | Path) -> list[str]:
    """Everything a file says that DEXPI does not define."""
    m = model()
    root = ET.parse(path).getroot()
    out: list[str] = []
    types: dict[str, str] = {}
    for obj in root.iter("Object"):
        if obj.get("id"):
            if obj.get("id") in types:
                out.append(f"id 重复：{obj.get('id')}")
            types[obj.get("id")] = obj.get("type", "")
    for obj in root.iter("Object"):
        _check(m, obj, types, out)
    return out


def _check(m: Model, obj: ET.Element, types: dict[str, str], out: list[str]) -> None:
    name = obj.get("type", "")
    where = obj.get("id") or name
    cls = m.classes.get(name)
    if cls is None:
        out.append(f"{where}：DEXPI 没有这个类 {name}")
        return
    if cls.abstract:
        out.append(f"{where}：{name} 是抽象类，不能实例化")
    props = m.all_properties(name)
    counts: dict[str, int] = {}
    for child in obj:
        prop_name = child.get("property")
        if child.tag not in ("Data", "Components", "References") or prop_name is None:
            continue
        if "/" in prop_name:
            continue                     # MetaData/... annotations
        prop = props.get(prop_name)
        if prop is None:
            out.append(f"{where}：{name} 没有属性 {prop_name}")
            continue
        if prop.kind != child.tag:
            out.append(f"{where}.{prop_name}：应该写成 {prop.kind}，写成了 {child.tag}")
            continue
        if child.tag == "Components":
            held = child.findall("Object")
            counts[prop_name] = counts.get(prop_name, 0) + len(held)
            for part in held:
                if not any(m.is_a(part.get("type", ""), t) for t in prop.types):
                    out.append(f"{where}.{prop_name}：不能放 {part.get('type')}")
        elif child.tag == "References":
            refs = child.get("objects", "").split()
            counts[prop_name] = counts.get(prop_name, 0) + len(refs)
            for ref in refs:
                target = types.get(ref.lstrip("#"))
                if target is None:
                    out.append(f"{where}.{prop_name}：引用的 {ref} 不存在")
                elif not any(m.is_a(target, t) for t in prop.types):
                    out.append(f"{where}.{prop_name}：不能引用 {target}")
        else:
            counts[prop_name] = counts.get(prop_name, 0) + len(child)
            for value in child:
                _check_value(m, value, prop, where, out)
    for prop in props.values():
        found = counts.get(prop.name, 0)
        if found < prop.lower:
            out.append(f"{where}：缺必填属性 {prop.name}")
        if prop.upper is not None and found > prop.upper:
            out.append(f"{where}.{prop.name}：最多 {prop.upper} 个，写了 {found} 个")


def _check_value(m: Model, value: ET.Element, prop: Property, where: str,
                 out: list[str]) -> None:
    if value.tag == "DataReference":
        owner, _, literal = value.get("data", "").rpartition(".")
        if literal not in m.enums.get(owner, ()):
            out.append(f"{where}.{prop.name}：枚举里没有 {value.get('data')}")
    elif value.tag in BUILTIN_LITERALS.values():
        allowed = {BUILTIN_LITERALS.get(t) for t in prop.types}
        # A number is also a valid String in the model's loose unions.
        if value.tag not in allowed and allowed - {None}:
            out.append(f"{where}.{prop.name}：类型应为 {sorted(allowed - {None})}，"
                       f"写成了 {value.tag}")
