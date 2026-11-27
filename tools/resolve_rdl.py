#!/usr/bin/env python
"""Look up a *candidate* RDL URI for a DEXPI class, from the PCA RDL.

SUPERSEDED for every class the DEXPI 2.0.1 specification covers — use
`tools/spec_rdl.py`, which reads the URI DEXPI prints on the class's own
page. Keep this only for classes the specification leaves without one.

Why it was demoted: this searches POSC Caesar for a concept whose label
matches the class name, which answers "is there a PCA concept called this?"
and not "which URI does DEXPI declare?". Those came apart for five classes —
Chimney, Flare, MassFlowMeasuringElement, RestrictionOrifice, Sensorwell.
PCA does have a matching concept for each, and DEXPI still maps them to
sandbox.dexpi.org, so writing the PCA URI asserted a mapping the standard
declines to make. An exact label match was the safeguard, and it was not
enough.

Nor can the sandbox URI be constructed from the class name: DEXPI calls
StationarySieve's concept StationaryScreen and VibratingSieve's
VibratingScreen, while RevolvingSieve keeps its own name.

`ComponentClassURI` is how a DEXPI file says what an object *is*. Getting it
wrong is the kind of error nobody downstream can catch, so this asks the POSC
Caesar reference data library instead of guessing.

The mapping was validated against the 11 classes whose URIs come from the
DEXPI C01 reference file: DEXPI CamelCase -> upper-case label with spaces ->
exact `rdfs:label` match gave all 11 back, with no mismatches.

    python tools/resolve_rdl.py --check              # what is still unverified
    python tools/resolve_rdl.py GateValve Strainer   # look these up
    python tools/resolve_rdl.py --fix                # resolve + write back
    python tools/resolve_rdl.py --missing            # pre-resolve classes we
                                                     # have not drawn yet

Only an **exact** label match is ever written back. Near misses are printed as
candidates for a human to choose — a plausible-looking wrong RDS number is
worse than an admitted gap.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SYMBOLS = ROOT / "openpnid" / "symbols"
SPARQL = "https://data.posccaesar.org/rdl/sparql"
LABEL = "<http://www.w3.org/2000/01/rdf-schema#label>"
TIMEOUT = 90


# Reviewed label variants: DEXPI's name and PCA's differ, but they denote the
# same thing. Each was found with a targeted search and checked by hand — this
# table is the audit trail, so never add to it from a fuzzy match alone.
VARIANTS: dict[str, tuple[str, str]] = {
    "RestrictionOrifice": ("RESTRICTION ORIFICE PLATE",
                           "http://data.posccaesar.org/rdl/RDS882629"),
    "InLineMixer": ("IN-LINE MIXER",
                    "http://data.posccaesar.org/rdl/RDS43167562195"),
    "Sensorwell": ("THERMOWELL",
                   "http://data.posccaesar.org/rdl/RDS418049"),
    "MassFlowMeasuringElement": ("MASS FLOW METER",
                                 "http://data.posccaesar.org/rdl/RDS418409"),
    "Chimney": ("STACK", "http://data.posccaesar.org/rdl/RDS14822899"),
}

# Searched and confirmed absent from the PCA RDL. These take DEXPI's own
# namespace, which is what C01 does for PlateHeatExchanger, ControlledActuator
# and the off-page connectors. Note the namespace does not dereference over
# HTTP — it is an identifier, not a web page.
NO_PCA_CLASS = {
    "AngleBallValve", "AnglePlugValve", "SpringLoadedAngleGlobeSafetyValve",
    "BreatherValve",        # PCA only has "BREATHER", a different thing
    "GlobeCheckValve",      # PCA only has the BS 1873 class qualification
    "FlangedConnection",    # PCA only has specific ASME flanged ends
    "FlowMeasuringElement",  # PCA 有 ORIFICE PLATE / FLOW METER，都不等价
    "VolumeFlowMeasuringElement",   # PCA 只有 VOLUME FLOW RATE 这类属性
    "IlluminatedSightGlass",        # PCA 只有 ILLUMINATED BUTTON
    "ClampedFlangeCoupling",        # PCA 只有 GRAYLOC/TECHLOC 等品牌卡箍
    # PCA 有 MANHOLE RDS1339832331 / HANDHOLE，但那是开孔，不是"用于人孔的
    # 管嘴"。想用就把它挪到 VARIANTS，别在这里悄悄等价。
    "AccessNozzle",
    # PCA 只有 SPIRAL TUBE HEAT EXCHANGER（螺旋**管**），DEXPI 这个类是
    # 螺旋**板**，不是一回事
    "SpiralHeatExchanger",
    # PCA 有 GAS FILTER，却只有泛化的 FILTER，没有 LIQUID FILTER
    "LiquidFilter",
}
DEXPI_NS = "http://sandbox.dexpi.org/rdl/"


def label_of(dexpi_class: str) -> str:
    """CentrifugalPump -> CENTRIFUGAL PUMP"""
    return re.sub(r"(?<!^)(?=[A-Z])", " ", dexpi_class).upper()


def ask(query: str) -> list[dict]:
    proc = subprocess.run(
        ["curl", "-sS", "-G", "--max-time", str(TIMEOUT), SPARQL,
         "--data-urlencode", f"query={query}",
         "-H", "Accept: application/sparql-results+json"],
        capture_output=True, text=True)
    if proc.returncode != 0:
        raise SystemExit(f"查询失败：{proc.stderr.strip()}")
    try:
        return json.loads(proc.stdout)["results"]["bindings"]
    except (json.JSONDecodeError, KeyError):
        raise SystemExit(f"返回的不是 SPARQL 结果：{proc.stdout[:300]}")


def exact(classes: list[str]) -> dict[str, str]:
    """class -> URI, for the ones whose label matches exactly."""
    found: dict[str, str] = {}
    for chunk in (classes[i:i + 60] for i in range(0, len(classes), 60)):
        values = " ".join(f'"{label_of(c)}"' for c in chunk)
        rows = ask(f"SELECT ?s ?l WHERE {{ VALUES ?l {{ {values} }} "
                   f"?s {LABEL} ?l . }}")
        by_label = {r["l"]["value"]: r["s"]["value"] for r in rows}
        for c in chunk:
            if label_of(c) in by_label:
                found[c] = by_label[label_of(c)]
    return found


def candidates(dexpi_class: str, limit: int = 6) -> list[tuple[str, str]]:
    """Labels containing the class's last word — for a human to pick from."""
    words = label_of(dexpi_class).split()
    if not words:
        return []
    needle = words[-1]
    rows = ask(
        f'SELECT ?s ?l WHERE {{ ?s {LABEL} ?l . '
        f'FILTER(regex(str(?l), "{needle}", "i")) }} LIMIT {limit * 4}')
    seen: list[tuple[str, str]] = []
    for r in rows:
        pair = (r["l"]["value"], r["s"]["value"])
        if pair not in seen:
            seen.append(pair)
    # prefer labels sharing more words with what we asked for
    seen.sort(key=lambda p: -len(set(p[0].split()) & set(words)))
    return seen[:limit]


def symbol_files() -> dict[str, Path]:
    out = {}
    for p in sorted(SYMBOLS.glob("*.json")):
        if p.name.startswith("_"):
            continue
        doc = json.loads(p.read_text(encoding="utf-8"))
        if doc.get("dexpi_class"):
            out[doc["dexpi_class"]] = p
    return out


def unverified() -> list[str]:
    out = []
    for cls, path in symbol_files().items():
        doc = json.loads(path.read_text(encoding="utf-8"))
        if not doc.get("rdl_verified"):
            out.append(cls)
    return sorted(out)


def write_back(dexpi_class: str, uri: str) -> bool:
    path = symbol_files().get(dexpi_class)
    if path is None:
        return False
    text = path.read_text(encoding="utf-8")
    doc = json.loads(text)
    old = doc.get("rdl")
    if old == uri and doc.get("rdl_verified"):
        return False
    text = re.sub(r'("rdl":\s*)("[^"]*"|null)', lambda m: m.group(1) + json.dumps(uri),
                  text, count=1)
    if '"rdl_verified"' in text:
        text = re.sub(r'"rdl_verified":\s*(true|false)', '"rdl_verified": true',
                      text, count=1)
    else:
        text = text.replace('  "source":', '  "rdl_verified": true,\n  "source":', 1)
    path.write_text(text, encoding="utf-8")
    return True


def missing_classes() -> list[str]:
    proc = subprocess.run([sys.executable, str(Path(__file__).with_name(
        "dexpi_coverage.py")), "--list-missing"], capture_output=True, text=True)
    return proc.stdout.split()


def audit() -> int:
    """Re-query every PCA URI in the library and check it says what we claim.

    A hand-typed RDS number looks exactly like a correct one. This is the only
    way to catch that, so run it before issuing anything.
    """
    rows = []
    for cls, path in sorted(symbol_files().items()):
        doc = json.loads(path.read_text(encoding="utf-8"))
        uri = doc.get("rdl") or ""
        if uri.startswith("http://data.posccaesar.org/"):
            rows.append((cls, uri))
    if not rows:
        print("库里没有 PCA URI")
        return 0
    print(f"反查 {len(rows)} 个 PCA URI…")
    labels: dict[str, str] = {}
    for chunk in (rows[i:i + 50] for i in range(0, len(rows), 50)):
        values = " ".join(f"<{u}>" for _, u in chunk)
        for r in ask(f"SELECT ?s ?l WHERE {{ VALUES ?s {{ {values} }} "
                     f"?s {LABEL} ?l . }}"):
            labels[r["s"]["value"]] = r["l"]["value"]

    bad = []
    for cls, uri in rows:
        got = labels.get(uri)
        expect = label_of(cls)
        variant = VARIANTS.get(cls)
        ok = got is not None and (
            got == expect or (variant and got == variant[0]))
        if not ok:
            bad.append((cls, uri, got))
    for cls, uri, got in bad:
        print(f"  ✗ {cls:32} {uri.rsplit('/', 1)[1]:18} "
              f"实际是 {got or '（这个 URI 不存在）'}")
    print(f"\n名副其实 {len(rows) - len(bad)}/{len(rows)}")
    return 1 if bad else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("classes", nargs="*", help="DEXPI 类名")
    ap.add_argument("--check", action="store_true", help="列出还没核实的")
    ap.add_argument("--fix", action="store_true",
                    help="解析所有未核实的符号并写回 JSON")
    ap.add_argument("--missing", action="store_true",
                    help="预先解析还没画的类，输出到 _rdl_resolved.json")
    ap.add_argument("--audit", action="store_true",
                    help="把库里所有 PCA URI 反查回标签，核对是否名副其实")
    ap.add_argument("--suggest", action="store_true",
                    help="对查不到的类列出候选，供人工挑选")
    args = ap.parse_args()

    if args.audit:
        return audit()

    if args.check:
        todo = unverified()
        print(f"未核实 {len(todo)} 个：{', '.join(todo) or '无'}")
        return 0

    if args.missing:
        classes = missing_classes()
    elif args.fix:
        classes = unverified()
    else:
        classes = args.classes
    if not classes:
        ap.error("给几个类名，或者用 --fix / --missing")

    print(f"查 {len(classes)} 个类…")
    found = exact(classes)
    variants = {c: VARIANTS[c][1] for c in classes if c in VARIANTS and c not in found}
    found.update(variants)
    dexpi_only = {c: DEXPI_NS + c for c in classes
                  if c in NO_PCA_CLASS and c not in found}
    unmatched = [c for c in classes
                 if c not in found and c not in dexpi_only]

    for c in sorted(found):
        mark = ""
        if args.fix and write_back(c, found[c]):
            mark = "  → 已写回"
        print(f"  ✓ {c:34} {found[c]}{mark}")
    if variants:
        print(f"\n按已审核的名称变体匹配 {len(variants)} 个：")
        for c in sorted(variants):
            print(f"  ≈ {c:34} {variants[c]}   (PCA 叫 {VARIANTS[c][0]})")
    if dexpi_only:
        print(f"\nPCA 里没有对应类，用 DEXPI 命名空间 {len(dexpi_only)} 个：")
        for c in sorted(dexpi_only):
            print(f"  · {c:34} {dexpi_only[c]}")
    if unmatched:
        print(f"\n还没查清 {len(unmatched)} 个：")
        for c in unmatched:
            print(f"  ✗ {c}  (查的标签: {label_of(c)})")
            if args.suggest:
                for lab, uri in candidates(c):
                    print(f"        候选 {lab:44} {uri.rsplit('/', 1)[1]}")

    if args.missing:
        out = SYMBOLS / "_rdl_resolved.json"
        out.write_text(json.dumps({
            "_note": "画符号前的 RDL 预解析结果。pca=从 POSC Caesar RDL 查到；"
                     "variant=名称变体，已人工核对；dexpi=PCA 无此类，用 DEXPI "
                     "命名空间（不可 HTTP 解析，但这是 C01 的做法）；"
                     "unresolved=还没查清，画之前要先查。",
            "pca": {k: v for k, v in found.items() if k not in variants},
            "variant": variants,
            "dexpi": dexpi_only,
            "unresolved": unmatched,
        }, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8")
        print(f"\nwrote {out}")
    print(f"\n有 URI 的 {len(found) + len(dexpi_only)}/{len(classes)}"
          f"（PCA {len(found) - len(variants)}，变体 {len(variants)}，"
          f"DEXPI 命名空间 {len(dexpi_only)}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
