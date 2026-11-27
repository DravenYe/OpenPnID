"""Check an exported file against the Proteus XML schema itself.

Reading the specification tells you what *should* be in the file. Running the
schema tells you what *is*. They came apart in three places the first time
this was run, all in the sheet frame — `<Drawing>` carried an `ID` the schema
forbids, was missing the `Type` attribute the schema requires, and put
`Extent` where `Presentation` belongs. Two thousand lines of equipment,
piping, instrumentation and shapes were clean; the frame nobody looks at was
not.

**The schema needs one edit before libxml2 will compile it**, and that is a
defect in the published schema rather than in the file being checked. Proteus
4.1.1 added `Symbol` to the `PlantItem` base type ("MOD in 4.1.1: Symbol
added") while leaving it in `InformationFlow`'s own repeating choice. Two
repeating choices in sequence that can both match `Symbol` breaks XSD's
Unique Particle Attribution rule, so a strict processor refuses the whole
schema. `_compilable()` drops the duplicate from the extension — the base
still allows it, so nothing the schema accepts or rejects changes. Proteus
4.2 has the same defect in the same place.

The control is the DEXPI C01 reference P&ID: it validates clean here, which
is what says the harness is right rather than lenient. Vendor exports do not
— one vendor file puts `PropertyBreak` where the schema has no place for it,
and the older ones declare schema versions of their own.

    python -m openpnid.validate out/distillation.xml
"""
from __future__ import annotations

import sys
from pathlib import Path

SCHEMA = (Path(__file__).resolve().parent / "schema"
          / "ProteusPIDSchema 4.1.1 release candidate 1.xsd")
XS = "{http://www.w3.org/2001/XMLSchema}"


def available() -> bool:
    """Whether validation can run here at all: it needs lxml and the schema."""
    try:
        import lxml.etree  # noqa: F401
    except ImportError:
        return False
    return SCHEMA.exists()


def _compilable(tree):
    """Remove the one duplicate that makes the published schema ambiguous.

    Only members of an extension's repeating choice that the base type
    already allows are dropped, so the set of documents the schema accepts is
    unchanged. Doing it here rather than editing the file keeps the vendored
    schema byte-identical to the one DEXPI publishes.
    """
    root = tree.getroot()
    base = next((ct for ct in root.iter(XS + "complexType")
                 if ct.get("name") == "PlantItem"), None)
    if base is None:
        return tree
    allowed = {e.get("ref") for e in base.iter(XS + "element") if e.get("ref")}
    for ext in root.iter(XS + "extension"):
        if ext.get("base") != "PlantItem":
            continue
        for choice in ext.findall(XS + "choice"):
            if choice.get("maxOccurs") != "unbounded":
                continue
            for el in list(choice.findall(XS + "element")):
                if el.get("ref") in allowed:
                    choice.remove(el)
    return tree


def schema():
    from lxml import etree

    return etree.XMLSchema(_compilable(etree.parse(str(SCHEMA))))


def errors(path: str | Path) -> list[str]:
    """Schema violations in this file, as readable lines. Empty means clean."""
    from lxml import etree

    validator = schema()
    doc = etree.parse(str(path))
    if validator.validate(doc):
        return []
    return [f"行{e.line}: {e.message}" for e in validator.error_log]


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    if not available():
        print("需要 lxml，且 schema 要在 openpnid/schema/ 目录下", file=sys.stderr)
        return 2
    bad = 0
    for path in argv:
        found = errors(path)
        print(f"{path}: {'通过 ✔' if not found else f'{len(found)} 条不合规'}")
        for line in found:
            print(f"  {line}")
        bad += bool(found)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
