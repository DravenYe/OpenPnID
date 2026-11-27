"""Standard answers for one sheet, and how recognition scores against them.

The recogniser cannot mark its own work, so what counts here is what a person
said about the sheet: this one is right, that one is not, and here is one that
was missed. Anything nobody has looked at yet is reported as unchecked and is in
no figure. A rule that finds new things therefore shows up as unchecked work,
not as a better score.

Recall is the figure that matters most. A missed valve or pipe is a missed
energy path, and that fails silently; a false one only costs a person a click.
"""
from __future__ import annotations

import math

from .catalog import role_of
from .model import Drawing

TYPES = {"valve": "阀门", "check": "止回阀", "blind": "盲板", "relief": "安全阀",
         "connector": "跨图框", "equipment": "设备", "other": "其他元件"}
RADIUS = 6.0        # the same object, as far as a position can say


def type_of(item) -> str | None:
    """What kind of thing this is on the sheet. None: not something to score."""
    if (item.tag or "").startswith("待确认-") or item.dexpi_class == "PipeTee":
        return None
    if "Actuator" in item.dexpi_class:
        return None     # part of its valve, not a thing on the line
    if item.dexpi_class.endswith("PipeOffPageConnector"):
        return "connector"
    if item.kind == "equipment":
        return "equipment"
    if item.dexpi_class in ("LineBlind", "PipeFlangeSpade", "BlindFlange"):
        return "blind"
    role = role_of(item.dexpi_class)
    if role == "check":
        return "check"
    if role == "relief":
        return "relief"
    return "valve" if role in ("isolatable", "control") else "other"


def detections(drawing: Drawing) -> list[dict]:
    found = [(type_of(i), i) for i in drawing.items]
    return [{"type": t, "at": [round(i.x, 1), round(i.y, 1)], "tag": i.tag}
            for t, i in found if t]


def _near(at, marks: list[dict], kind: str | None = None) -> int | None:
    best, index = RADIUS, None
    for n, m in enumerate(marks):
        if kind is not None and m["type"] != kind:
            continue
        gap = math.dist(at, m["at"])
        if gap <= best:
            best, index = gap, n
    return index


def score(found: list[dict], truth: dict) -> dict:
    """Each answer can be matched once, so two detections of one valve count
    as one right and one false."""
    marks, rejected = truth.get("marks", []), truth.get("rejected", [])
    unused = list(range(len(marks)))
    table = {t: {"right": 0, "false": 0, "missed": 0} for t in TYPES}
    status, unchecked = [], 0
    for d in found:
        open_marks = [marks[i] for i in unused]
        hit = _near(d["at"], open_marks, d["type"])
        if hit is not None:
            unused.pop(hit)
            table[d["type"]]["right"] += 1
            status.append(d | {"state": "right"})
        elif _near(d["at"], rejected) is not None or _near(d["at"], marks) is not None:
            table[d["type"]]["false"] += 1
            status.append(d | {"state": "false"})
        else:
            unchecked += 1
            status.append(d | {"state": "unchecked"})
    missed = [marks[i] for i in unused]
    for m in missed:
        table[m["type"]]["missed"] += 1

    def rates(row: dict) -> dict:
        said, real = row["right"] + row["false"], row["right"] + row["missed"]
        return row | {"precision": round(row["right"] / said, 3) if said else None,
                      "recall": round(row["right"] / real, 3) if real else None}

    total = {k: sum(r[k] for r in table.values()) for k in ("right", "false", "missed")}
    return {"types": {t: rates(r) for t, r in table.items() if any(r.values())},
            "total": rates(total), "unchecked": unchecked, "status": status,
            "missed": missed, "done": bool(truth.get("done")) and not unchecked}


def mark(truth: dict, op: str, at: list[float], kind: str | None = None) -> None:
    """One thing a person said. Saying something new about a spot replaces what
    was said about it before."""
    marks = truth.setdefault("marks", [])
    rejected = truth.setdefault("rejected", [])
    for pile in (marks, rejected):
        hit = _near(at, pile)
        if hit is not None:
            pile.pop(hit)
    truth["done"] = False
    if op == "right" or op == "add":
        if kind not in TYPES:
            raise ValueError(f"不认识的类型 {kind}")
        marks.append({"type": kind, "at": at})
    elif op == "wrong":
        rejected.append({"type": kind, "at": at})
    elif op != "clear":
        raise ValueError(f"不认识的操作 {op}")


# --- connections --------------------------------------------------------------

def pipe_groups(drawing: Drawing) -> list[dict]:
    """The rebuilt drawing as stretches of plain pipe between scored objects:
    what a person can follow with a finger. A stretch runs through tees, and
    stops at anything that has a type here. Numbered from the top left, the way
    a sheet is read, and keyed by what it joins so an answer outlives a rerun."""
    typed = {i.id: type_of(i) for i in drawing.items}
    items = {i.id: i for i in drawing.items}
    owner = {p.id: p.id for p in drawing.pipes}

    def find(k):
        while owner[k] != k:
            owner[k] = owner[owner[k]]
            k = owner[k]
        return k

    through: dict[str, list] = {}
    for p in drawing.pipes:
        for end in (p.from_item, p.to_item):
            if not typed.get(end):
                through.setdefault(end, []).append(p.id)
    for pipes in through.values():
        for other in pipes[1:]:
            owner[find(other)] = find(pipes[0])
    stretches: dict[str, dict] = {}
    for p in drawing.pipes:
        g = stretches.setdefault(find(p.id), {"pipes": [], "members": {}, "ends": 0,
                                              "lines": set(), "fluids": set()})
        g["pipes"].append(p.id)
        if p.line_number:
            g["lines"].add(p.line_number)
        if p.fluid_code:
            g["fluids"].add(drawing.fluid_label(p.fluid_code))
        for end in (p.from_item, p.to_item):
            item = items[end]
            if typed.get(end):
                g["members"][end] = {"id": end, "type": typed[end], "tag": item.tag,
                                     "at": [round(item.x, 1), round(item.y, 1)]}
            elif (item.tag or "").startswith("待确认-"):
                g["ends"] += 1
    out = []
    for g in stretches.values():
        members = sorted(g["members"].values(), key=lambda m: (-m["at"][1], m["at"][0]))
        key = "|".join(f"{m['type']}@{round(m['at'][0])},{round(m['at'][1])}" for m in members)
        out.append({"key": key or f"ends@{g['pipes'][0]}", "pipes": g["pipes"], "members": members,
                    "ends": g["ends"], "lines": sorted(g["lines"]), "fluids": sorted(g["fluids"])})
    out.sort(key=lambda g: (-(g["members"][0]["at"][1] if g["members"] else 0),
                            g["members"][0]["at"][0] if g["members"] else 0))
    for n, g in enumerate(out, 1):
        g["no"] = f"G{n}"
    return out


def score_links(groups: list[dict], truth: dict) -> dict:
    """How the connections hold up against what a person said. A stretch called
    wrong has at least one join in it that is not there; a join that was missed
    is one the person named. Only stretches joining two things can be judged."""
    said = truth.get("groups", {})
    missing = truth.get("missing", [])
    judged = [g for g in groups if len(g["members"]) >= 2]
    right = [g for g in judged if said.get(g["key"]) == "right"]
    wrong = [g for g in judged if said.get(g["key"]) == "wrong"]
    joins = sum(len(g["members"]) * (len(g["members"]) - 1) // 2 for g in right)
    return {"total": len(judged), "right": len(right), "wrong": len(wrong),
            "unchecked": len(judged) - len(right) - len(wrong), "missing": len(missing),
            "precision": round(len(right) / (len(right) + len(wrong)), 3) if right or wrong else None,
            "recall": round(joins / (joins + len(missing)), 3) if joins or missing else None}
