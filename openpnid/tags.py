"""The next tag for an object placed in the editor.

An object placed without a tag used to arrive with none, and every one of
them was a to-do on the health check. Now the editor numbers it: P-101, then
P-102, the way the sheet is already numbered.

The sheet's own habit wins: if its tanks are TK-101 and TK-102, the next tank
is TK-103. Only when the sheet has nothing of that kind yet does a default
apply, and the defaults below are **this tool's**, picked by the DEXPI class
family — not quoted from a standard. Equipment only: valves and fittings are
numbered only when the sheet already numbers that class, because many
drawings leave them without tags.
"""
from __future__ import annotations

import re

from .catalog import spec as class_spec
from .dexpi_model import model

# DEXPI class (or an ancestor) -> the letters a new tag starts with.
DEFAULT_LETTERS = {
    "Pump": "P", "Compressor": "C", "Blower": "C", "Fan": "C",
    "HeatExchanger": "E", "CoolingTower": "E", "ProcessColumn": "T",
    "Vessel": "V", "Heater": "F", "Filter": "S", "Separator": "S",
    "Centrifuge": "S", "Mixer": "M", "Agitator": "M",
}
FALLBACK = "X"
FIRST = 101
TAG = re.compile(r"^([A-Z]+)(-?)(\d+)([A-Z]*)$")


def family(dexpi_class: str) -> str:
    """The default letters for this class, from the class or its ancestors."""
    m = model()
    qualified = m.qualified(dexpi_class)
    for name in (m.lineage(qualified) if qualified else [dexpi_class]):
        short = name.rsplit(".", 1)[-1]
        if short in DEFAULT_LETTERS:
            return DEFAULT_LETTERS[short]
    return FALLBACK


def next_tag(drawing, dexpi_class: str, actuated: bool = False) -> str | None:
    """`actuated`: the new valve is a control valve. A hand valve and a
    control valve of the same class are numbered apart: a globe valve put in
    as a bypass beside TV-6307 is not TV-6308 (pilot sheet B)."""
    kind = class_spec(dexpi_class).kind
    if kind == "equipment":
        mine = family(dexpi_class)
        alike = [i for i in drawing.items
                 if i.kind == "equipment" and family(i.dexpi_class) == mine]
    else:
        alike = [i for i in drawing.items if i.dexpi_class == dexpi_class
                 and (drawing.actuator_of(i.id) is not None) == actuated]
    numbered = [TAG.match(i.tag or "") for i in alike]
    numbered = [m for m in numbered if m]
    if numbered:
        letters, sep = numbered[-1].group(1), numbered[-1].group(2)
    elif kind == "equipment":
        letters, sep = mine, "-"
    else:
        return None
    used = [int(m.group(3)) for m in (TAG.match(i.tag or "") for i in drawing.items)
            if m and m.group(1) == letters and m.group(2) == sep]
    return f"{letters}{sep}{max(used) + 1 if used else FIRST}"


def taken(drawing, tag: str, but: str | None = None) -> str | None:
    """The object that already has this tag, if any (other than `but`)."""
    tag = (tag or "").strip()
    if not tag:
        return None
    return next((i.id for i in drawing.items if i.id != but and (i.tag or "") == tag), None)


# -- numbering the valves a drawing left without tags --------------------------
# Hand valves usually carry no tag on a P&ID, and the drawing is still a good
# drawing. An isolation plan is different: every valve it closes has to be
# named on the permit. pilot sheet B had 73 such valves and no way to name them
# except one at a time. These are this tool's numbers, not the plant's: each
# one is marked to be checked against the label on the valve in the field.

TAG_NOTE = "TagNote"
TAG_NOTE_TEXT = "自动编号，待现场确认"
PREFIX = {"isolatable": "V", "control": "V", "check": "CK", "relief": "SV"}


def _prefix(drawing, item) -> str | None:
    """The letters for an untagged object that a permit would have to name."""
    from .catalog import role_of
    if item.tag or item.kind != "piping_component":
        return None
    role = role_of(item.dexpi_class)
    if role == "control" and drawing.actuator_of(item.id) is not None:
        return None          # a control valve takes its loop's tag, not a number
    if item.dexpi_class == "LineBlind":
        return "LB"
    return PREFIX.get(role)


def _line_of(drawing, item) -> str | None:
    """The line the object sits on: the pipe into it first, then any."""
    ends = [(p, port) for p in drawing.pipes
            for owner, port in ((p.to_item, p.to_port), (p.from_item, p.from_port))
            if owner == item.id]
    ends.sort(key=lambda e: e[1] != "in")
    return next((p.line_number for p, _ in ends if p.line_number), None)


def number_untagged_valves(drawing, dry_run: bool = False) -> tuple[list[tuple[str, str]], list[str]]:
    """Give every untagged hand valve, line blind, check valve and safety
    valve a tag "<letters>-<line>-<nn>": V-P6023-01, CK-N6016-01. Numbered
    along each line in reading order, after any such tag already there.
    Returns (item id, new tag) for those numbered and the ids left alone
    because they sit on no numbered line."""
    todo: dict[tuple[str, str], list] = {}
    skipped: list[str] = []
    for item in drawing.items:
        prefix = _prefix(drawing, item)
        if not prefix:
            continue
        line = _line_of(drawing, item)
        if not line:
            skipped.append(item.id)
            continue
        todo.setdefault((prefix, line), []).append(item)
    tags = {i.tag for i in drawing.items if i.tag}
    done: list[tuple[str, str]] = []
    for (prefix, line), items in sorted(todo.items()):
        head = f"{prefix}-{line}-"
        used = [int(t[len(head):]) for t in tags if t.startswith(head) and t[len(head):].isdigit()]
        n = max(used, default=0)
        for item in sorted(items, key=lambda i: (-round(i.y, 1), round(i.x, 1))):
            n += 1
            while f"{head}{n:02d}" in tags:
                n += 1
            tag = f"{head}{n:02d}"
            tags.add(tag)
            done.append((item.id, tag))
            if not dry_run:
                item.tag = tag
                item.attrs["Ident"] = tag
                item.attrs[TAG_NOTE] = TAG_NOTE_TEXT
    return done, skipped
