"""What an instrument tag's letters say, for the hint shown while typing one.

The letters come from `docs/ISA5.1-HGT20505-仪表代号速查表.md`, read at run
time so the table and the hint never drift. That file is a public quick
reference compiled for this project, not the text of ISA-5.1 or HG/T 20505
(it says so itself), and the hint says where it comes from.

Reading a tag's letters is not mechanical in ISA 5.1: `PSV` is a safety
valve (S modifies P) while `PSH` is a high pressure switch (S is a switch).
`split()` uses the usual readings below; anything it cannot place is shown
as unread rather than guessed.

Field or control room: `default_panel()` is this tool's rule of thumb, not a
rule of the standard — a function that controls, alarms or records usually
lives in the control room (DCS), a gauge, transmitter, element or switch in
the field. The drawer can always tick the box the other way.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from .paths import docs_dir

SOURCE = docs_dir() / "ISA5.1-HGT20505-仪表代号速查表.md"
COLUMNS = ("variable", "first_modifier", "readout", "output", "modifier")
FIRST_MODIFIERS = set("DFQKJ")       # PD, FF, FQ, TK, PJ — the usual readings
TAIL_MODIFIERS = set("HLM")          # high, low, middle after a function letter
CONTROL_ROOM = set("CAR")            # controls, alarms, records


@lru_cache(maxsize=1)
def letters() -> dict[str, dict[str, str]]:
    """Letter -> its meaning in each column of section 二 of the reference."""
    if not SOURCE.exists():
        return {}
    out: dict[str, dict[str, str]] = {}
    for line in SOURCE.read_text(encoding="utf-8").splitlines():
        row = re.match(r"^\|\s*\*\*([A-Z])\*\*\s*\|(.*)\|\s*$", line)
        if not row:
            continue
        cells = [c.strip() for c in row.group(2).split("|")]
        if len(cells) == len(COLUMNS):
            out[row.group(1)] = {k: ("" if v in ("—", "-") else v.replace("`", ""))
                                 for k, v in zip(COLUMNS, cells)}
    return out


def split(tag: str) -> dict:
    """The letters of a tag, read: first letter, its modifier, the rest."""
    head = re.match(r"\s*([A-Za-z]+)", tag or "")
    code = head.group(1).upper() if head else ""
    if not code:
        return {"code": "", "first": "", "modifier": "", "succ": ""}
    first, rest = code[0], code[1:]
    modifier = ""
    if rest[:1] in FIRST_MODIFIERS or (rest[:1] == "S" and rest[1:2] in ("V", "E")):
        modifier, rest = rest[0], rest[1:]
    return {"code": code, "first": first, "modifier": modifier, "succ": rest}


def explain(tag: str) -> dict:
    """The tag read letter by letter, with each letter's meaning."""
    parts = split(tag)
    table = letters()
    out = []
    if parts["first"]:
        out.append({"letter": parts["first"], "role": "被测变量",
                    "meaning": table.get(parts["first"], {}).get("variable", "")})
    if parts["modifier"]:
        out.append({"letter": parts["modifier"], "role": "首位修饰",
                    "meaning": table.get(parts["modifier"], {}).get("first_modifier", "")})
    previous = ""
    for letter in parts["succ"]:
        row = table.get(letter, {})
        if letter in TAIL_MODIFIERS and previous or (letter in "OC" and previous == "S"):
            role, meaning = "后继修饰", row.get("modifier", "")
        else:
            role = "读出" if row.get("readout") else "输出"
            meaning = row.get("readout") or row.get("output", "")
        out.append({"letter": letter, "role": role, "meaning": meaning})
        previous = letter
    return parts | {"letters": out, "panel": default_panel(parts["succ"]),
                    "source": "docs/ISA5.1-HGT20505-仪表代号速查表.md（速查整理，非标准原文）"}


def default_panel(succ: str) -> bool:
    """This tool's rule of thumb: controllers, alarms and recorders sit in the
    control room. A trailing C after S is "close" (ZSC), not control."""
    succ = re.sub(r"S[OC]", "S", succ or "")
    return any(letter in CONTROL_ROOM for letter in succ)
