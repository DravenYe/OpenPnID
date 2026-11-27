#!/usr/bin/env python
"""The ISO 10628 registration number on each Shape: what we have, what we do
not, and how to fill it without inventing anything.

DEXPI 2.0.1 makes `SymbolRegistrationNumber` mandatory on a Shape (spec p.110,
multiplicity 1) and fixes its form (p.110-111):

    [standard]:[version]-[id]-[transform]      e.g. ISO10628:2012-2322-A

`transform` is A for none, B/C/D for 90/180/270 degrees, E for mirrored and
F/G/H for mirrored and turned.

**Where a number may come from — two places, and nowhere else:**

1. The DEXPI C01 reference P&ID, which carries eighteen, for the shapes it
   draws.
2. ISO 10628-2:2012 Table 2 itself, for a symbol `make_iso_symbols.py` has
   redrawn to that table. The number and the drawing arrive together there,
   so one cannot be right without the other.

Checked against Table 2, C01 is right seventeen times out of eighteen. Its
butterfly valve carries X8130, which Table 2 does not contain; the standard
registers the butterfly valve as X8075, and draws it with a stem C01 leaves
out. Where the two disagree, the standard is the authority on its own
numbers.

A registration number asserts that a named standard draws this symbol this
way, and one nobody checked is a citation nobody can defend. `PipeTee` used
to carry ISO10628:2012-X8069-A — not in C01, one past the globe valve's
X8068, on a symbol with no geometry at all. Table 2 says X8069 is the angle
globe valve. It is gone from the tee.

    python tools/iso_symbols.py                    # what is missing
    python tools/iso_symbols.py --set BallValve=ISO10628:2012-X8071-A ...
    python tools/iso_symbols.py --check            # format and provenance
"""
from __future__ import annotations

import argparse
import collections
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SYMBOLS = ROOT / "openpnid" / "symbols"

# Spec p.110-111. The transform letter is the last part and must be A-H.
PATTERN = re.compile(r"^[A-Za-z0-9]+:[0-9]{4}-[A-Za-z0-9]+-[A-H]$")

# The eighteen numbers the DEXPI C01 reference P&ID carries, by the shape
# name it uses. This is the whole of what can be cited without the standard.
C01 = {
    "ANGLE_SAFETY_VALVE_SPRING_LOADED_SHAPE": "ISO10628:2012-X2125-A",
    "BALL_VALVE_SHAPE": "ISO10628:2012-X8071-A",
    "BLIND_COVER_SHAPE": "ISO10628:2012-X8153-A",
    # Not in Table 2 — the standard registers the butterfly as X8075. Kept
    # here because it is what C01 says; our butterfly follows the standard.
    "BUTTERFLY_VALVE_SHAPE": "ISO10628:2012-X8130-A",
    "CENTRIFUGAL_PUMP_SHAPE": "ISO10628:2012-2322-A",
    "FLOATING_HEAD_TUBE_BUNDLE_HEAT_EXCHANGER_SHAPE": "ISO10628:2012-2512-A",
    "GLOBE_VALVE_SHAPE": "ISO10628:2012-X8068-A",
    "HIGH_VESSEL_WITH_DISHED_HEADS_SHAPE": "ISO10628:2012-2062-A",
    "MANHOLE_SHAPE": "ISO10628:2012-X8159-A",
    "NOZZLE_SHAPE": "ISO10628:2012-X8160-A",
    "OPERATED_VALVE_SHAPE": "ISO10628:2012-2101-A",
    "PIPING_INSULATED_SHAPE": "ISO10628:2012-X322-A",
    "PLATE_TYPE_HEAT_EXCHANGER_SHAPE": "ISO10628:2012-2516-A",
    "RECIPROCATING_PUMP_SHAPE": "ISO10628:2012-X8094-A",
    "REDUCER_GENERAL_SHAPE": "ISO10628:2012-516-A",
    "SLOPE_SHAPE": "ISO10628:2012-3061-A",
    "SWING_CHECK_VALVE_SHAPE": "ISO10628:2012-X8165-A",
    "VESSEL_WITH_DISHED_HEADS_SHAPE": "ISO10628:2012-2062-A",
}


def symbols() -> list[tuple[Path, dict]]:
    out = []
    for path in sorted(SYMBOLS.glob("*.json")):
        if path.name.startswith("_"):
            continue
        out.append((path, json.loads(path.read_text(encoding="utf-8"))))
    return out


def redrawn() -> dict[str, str]:
    """class -> the number `make_iso_symbols.py` gives it with its drawing."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from make_iso_symbols import TABLE
    return {entry.cls: entry.number for entry in TABLE}


def report() -> dict:
    filled, missing, shapeless, malformed, off_c01 = [], [], [], [], []
    table2 = redrawn()
    for _path, doc in symbols():
        number, shape = doc.get("iso_symbol"), doc.get("shape")
        name = doc.get("dexpi_class") or doc.get("key")
        if not doc.get("geometry"):
            # No geometry means no Shape, and a Shape is what the number
            # belongs to. Such a symbol should have none.
            if number:
                shapeless.append((name, number))
            continue
        if not number:
            missing.append((doc.get("kind") or "?", name, shape))
            continue
        filled.append((name, number))
        if not PATTERN.match(number):
            malformed.append((name, number))
        elif C01.get(shape) != number and table2.get(name) != number:
            off_c01.append((name, shape, number))
    return {"filled": filled, "missing": missing, "shapeless": shapeless,
            "malformed": malformed, "off_c01": off_c01}


def set_numbers(pairs: list[str]) -> list[str]:
    """Write `Class=NUMBER`, refusing anything that is not a valid number.

    The check is the point. Filling these in from the standard is careful
    work, and a typo here is indistinguishable from a citation.
    """
    wanted = {}
    for pair in pairs:
        if "=" not in pair:
            raise SystemExit(f"要写成 类名=登记号，收到: {pair}")
        cls, number = pair.split("=", 1)
        if not PATTERN.match(number):
            raise SystemExit(
                f"{number} 不符合 DEXPI 2.0.1 规定的 "
                f"[standard]:[version]-[id]-[transform]，transform 取 A-H")
        wanted[cls] = number

    done = []
    for path, doc in symbols():
        name = doc.get("dexpi_class") or doc.get("key")
        if name not in wanted:
            continue
        if not doc.get("geometry"):
            wanted.pop(name)
            print(f"  跳过 {name}：没有几何，就没有 Shape 可挂",
                  file=sys.stderr)
            continue
        doc["iso_symbol"] = wanted.pop(name)
        path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")
        done.append(name)
    for left in wanted:
        print(f"  符号库里没有 {left}", file=sys.stderr)
    return done


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--set", nargs="+", metavar="CLASS=NUMBER",
                    help="write these registration numbers, with validation")
    ap.add_argument("--check", action="store_true",
                    help="exit non-zero if any number is malformed or "
                         "traces to neither C01 nor Table 2")
    ap.add_argument("--list", action="store_true",
                    help="print only the class names still missing one")
    args = ap.parse_args()

    if args.set:
        for name in set_numbers(args.set):
            print(f"  写入 {name}")
        return 0

    data = report()
    if args.list:
        for _kind, name, _shape in data["missing"]:
            print(name)
        return 0

    if args.check:
        bad = data["malformed"] + data["shapeless"]
        for name, number in bad:
            print(f"✗ {name}: {number}", file=sys.stderr)
        for name, shape, number in data["off_c01"]:
            print(f"? {name} ({shape}): {number} —— 既不是 C01 参考图里的，"
                  f"也不是按表 2 重绘时一并给的", file=sys.stderr)
        return 1 if bad or data["off_c01"] else 0

    total = len(data["filled"]) + len(data["missing"])
    print(f"需要 Shape 的符号 {total} 个："
          f"有 ISO 登记号 {len(data['filled'])}，"
          f"空着 {len(data['missing'])}\n")
    by_kind = collections.Counter(k for k, _n, _s in data["missing"])
    for kind, count in by_kind.most_common():
        print(f"  {kind:20}{count:4}")
    print("\nDEXPI 2.0.1 规定 Shape 上必须有这个号（规范 p.110）。空着导出的"
          "\nShape 不完整，但编一个没人核对过的号，等于伪造一条对标准的引用。"
          "\n号只从两处来：C01 参考图，或按 ISO 10628-2 表 2 重绘时一并给出"
          "\n（tools/make_iso_symbols.py）。仍空着的，每一个的原因都写在"
          "\nmake_iso_symbols.NOT_NUMBERED 里：表 2 没有这个图样，或它的图样"
          "\n没说清楚管线怎么接。")
    if data["shapeless"]:
        print("\n没有几何却挂着登记号（应当清空）:")
        for name, number in data["shapeless"]:
            print(f"  {name}: {number}")
    if data["malformed"]:
        print("\n格式不合规:")
        for name, number in data["malformed"]:
            print(f"  {name}: {number}")
    print("\n拿到标准后：python tools/iso_symbols.py --set 类名=号 类名=号 …")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
