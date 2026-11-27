#!/usr/bin/env python
"""The RDL URI DEXPI 2.0.1 declares for each class, read from the specification.

This supersedes `resolve_rdl.py` for every class the specification covers.
The difference matters:

* `resolve_rdl.py` asks the POSC Caesar endpoint for a concept whose label
  matches the class name. That finds a *plausible* URI. It is a search.
* This reads the URI DEXPI itself prints on the class's page. That is the
  URI a receiving DEXPI system compares against. It is the answer.

They disagree for five of our symbols. In each case PCA does have a concept
with a matching label, and DEXPI still chose not to map the class to it —
writing the PCA URI claims a mapping the standard does not make. The
specification wins; the endpoint is only for classes the specification
leaves without one.

    python tools/spec_rdl.py                  # audit the symbol library
    python tools/spec_rdl.py --fix            # write the corrections
    python tools/spec_rdl.py --show CLASS...  # what the spec says about these
    python tools/spec_rdl.py --json           # write _spec_rdl.json

Needs the specification PDF at `DEXPI 2.0.1/DEXPI_Specification_2.0.1.pdf`
(CC BY 4.0, DEXPI e.V., release 2.0.1 of 2026-09-30).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PDF = ROOT / "DEXPI 2.0.1" / "DEXPI_Specification_2.0.1.pdf"
SYMBOLS = ROOT / "openpnid" / "symbols"
CACHE = SYMBOLS / "_spec_rdl.json"

# "Boiler Plant::ProcessEquipment::Boiler", then — often across a page break,
# with a footer and a running header in between — "Overview Concrete Class
# RDL: <uri>". So the heading is matched first and the URI looked for in the
# text that follows, rather than in one expression.
HEADING = re.compile(
    r"\b([A-Z][A-Za-z0-9]*) ((?:Core|Plant|Process|Builtin)(?:::[A-Za-z0-9]+)+)")
RDL = re.compile(r"RDL: (\S+)")
# How far past the heading the URI may sit. A page break inserts about 60
# characters of footer and header; 400 clears that with room to spare and
# stops well short of the next class.
WINDOW = 400


def spec_text() -> str:
    import fitz

    doc = fitz.open(PDF)
    return " ".join(" ".join(p.get_text().split()) for p in doc)


def spec_rdl(text: str | None = None) -> dict[str, str]:
    """dexpi_class -> the RDL URI the specification prints for it."""
    text = spec_text() if text is None else text
    out: dict[str, str] = {}
    for m in HEADING.finditer(text):
        name, path = m.group(1), m.group(2)
        if path.split("::")[-1] != name:
            continue            # a mention, not the class's own heading
        if name in out:
            continue            # first heading is the definition
        window = text[m.end():m.end() + WINDOW]
        hit = RDL.search(window)
        # An abstract class has no URI of its own, and the next one the window
        # reaches belongs to whatever class comes after it.
        if hit and "Abstract Class" not in window[:hit.start()]:
            out[name] = hit.group(1).rstrip(".,;")
    return out


def table() -> dict[str, str]:
    """The extraction, cached next to the symbols so tests need no PDF."""
    if CACHE.exists():
        return json.loads(CACHE.read_text(encoding="utf-8"))["rdl"]
    return spec_rdl()


def symbols() -> dict[str, tuple[Path, dict]]:
    out = {}
    for path in sorted(SYMBOLS.glob("*.json")):
        if path.name.startswith("_"):
            continue
        doc = json.loads(path.read_text(encoding="utf-8"))
        if doc.get("dexpi_class"):
            out[doc["dexpi_class"]] = (path, doc)
    return out


def audit(spec: dict[str, str]) -> dict:
    agree, differ, absent = [], [], []
    for cls, (_path, doc) in sorted(symbols().items()):
        want = spec.get(cls)
        if want is None:
            absent.append(cls)
        elif doc.get("rdl") == want:
            agree.append(cls)
        else:
            differ.append((cls, doc.get("rdl"), want))
    return {"agree": agree, "differ": differ, "absent": absent}


NOTE = ("RDL URI 取自 DEXPI Specification 2.0 正文（该类页上印的 RDL 行），"
        "这是 DEXPI 自己声明的标识符。")


def _provenance(source: str) -> str:
    """Keep the geometry provenance, drop whatever the source said about the
    RDL, and state the one true thing in its place.

    `source` is the provenance field. Left alone it accumulates: five symbols
    ended up asserting both that the URI came from a POSC Caesar lookup and
    that it came from the specification, and five older ones still said
    "未经核实（rdl_verified=false）" beside `rdl_verified: true`. A provenance
    note that contradicts the data is worse than no note, because it is the
    field someone reads when they want to know whether to trust the URI.
    """
    head = (source or "").split("RDL URI")[0].strip()
    return (head + " " + NOTE).strip()


def fix(spec: dict[str, str], prose: bool = True) -> list[str]:
    """Write the specification's URI where ours differs, and make every
    symbol's provenance say where its URI actually came from."""
    changed = []
    for cls, (path, doc) in sorted(symbols().items()):
        want = spec.get(cls)
        if want is None:
            continue
        before = (doc.get("rdl"), doc.get("source"), doc.get("rdl_verified"))
        doc["rdl"] = want
        doc["rdl_verified"] = True
        if prose:
            doc["source"] = _provenance(doc.get("source") or "")
        if (doc["rdl"], doc["source"], doc["rdl_verified"]) == before:
            continue
        path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")
        changed.append(cls)
    return changed


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--fix", action="store_true",
                    help="write the specification's URI where ours differs")
    ap.add_argument("--json", action="store_true",
                    help="write openpnid/symbols/_spec_rdl.json from the PDF")
    ap.add_argument("--show", nargs="+", metavar="CLASS",
                    help="print what the specification says for these classes")
    ap.add_argument("--missing", action="store_true",
                    help="print the URI for every DEXPI class we have no "
                         "symbol for yet")
    args = ap.parse_args()

    if args.json or not CACHE.exists():
        if not PDF.exists():
            print(f"规范 PDF 不在: {PDF}", file=sys.stderr)
            return 1
        found = spec_rdl()
        CACHE.write_text(json.dumps(
            {"_comment": "generated by tools/spec_rdl.py --json from "
                         "DEXPI Specification 2.0.1 (CC BY 4.0, DEXPI e.V.); "
                         "the RDL URI printed on each class's own page",
             "rdl": dict(sorted(found.items()))},
            ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {CACHE}  ({len(found)} 个类)")
        if args.json:
            return 0

    spec = table()

    if args.show:
        for cls in args.show:
            print(f"{cls:34}{spec.get(cls) or '规范里没有这个类的 RDL'}")
        return 0

    if args.missing:
        have = set(symbols())
        for cls, uri in sorted(spec.items()):
            if cls not in have:
                print(f"{cls:36}{uri}")
        return 0

    if args.fix:
        for cls in fix(spec):
            print(f"  改了 {cls}")
        return 0

    rep = audit(spec)
    total = len(symbols())
    print(f"符号 {total} 个，规范里有 RDL 的 {len(spec)} 个类\n")
    print(f"  与规范一致   {len(rep['agree'])}")
    print(f"  与规范不符   {len(rep['differ'])}")
    print(f"  规范未声明   {len(rep['absent'])}")
    if rep["differ"]:
        print("\n--- 与规范不符（规范说了算，跑 --fix 改过来）---")
        for cls, ours, theirs in rep["differ"]:
            print(f"  {cls}\n     我们 {ours}\n     规范 {theirs}")
    if rep["absent"]:
        print("\n--- 规范没给 RDL 的类 ---")
        print("  " + ", ".join(rep["absent"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
