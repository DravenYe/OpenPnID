"""Which way the fluid goes in each pipe, and what is installed against it.

A pipe is drawn from the end clicked first to the end clicked second, and a
valve dropped into it turns to run with it. Drawn from the tee out to an
inlet connector, the line, its arrows and every valve put into it afterwards
point backwards: pilot sheet B ended with two safety valves blowing
into the process and five check valves shut against their own flow, and
nothing on screen said so (pilot sheet B record, not public).

The direction is read from the ends that cannot be wrong — an off-page
connector says which way it goes, a pump has a suction and a discharge, a
vessel an inlet and an outlet, a funnel only takes — and carried along the
line: through anything with two ends, and through a tee once all but one of
its branches are known to run the same way. Valves are not trusted as
evidence, since they are what is being checked.
"""
from __future__ import annotations

import re

from .catalog import spec as class_spec

# Port names that say which way the fluid crosses them. "out": it leaves the
# object there; "in": it enters.
_OUT = re.compile(r"^(out|discharge|overhead|bottoms|vent|drain|.*_out)$")
_IN = re.compile(r"^(in|suction|feed|reflux|reboiler_return|.*_in)$")

# On a nozzle: which way the fluid crosses it, when its name does not say.
FLOW_KEY = "FlowDirection"

# Components that work one way only. A gate valve can be turned round and
# still be a gate valve; a check valve turned round is a blind.
DIRECTIONAL = re.compile(
    r"CheckValve|SafetyValve|RuptureDisc|FlowMeasuringElement|FlowMeter|"
    r"FlowNozzle|VenturiTube|SteamTrap|Strainer|Filter$")


def port_role(item, port_name: str) -> str | None:
    """'out' if the fluid leaves `item` through this port, 'in' if it enters,
    None if the name does not say (a tee's ends, a nozzle added by hand)."""
    if item.dexpi_class == "PipeTee":
        return None
    # Said on the nozzle itself: a nozzle added by hand is called n1, n2 and
    # its name says nothing (pilot sheet B: the tower's feed and reflux).
    marked = next((p.attrs.get(FLOW_KEY) for p in getattr(item, "ports", []) if p.name == port_name), None)
    if marked in ("in", "out"):
        return marked
    if _OUT.match(port_name):
        return "out"
    if _IN.match(port_name):
        return "in"
    return None


def directional(item) -> bool:
    spec = class_spec(item.dexpi_class)
    names = {p.name for p in spec.ports}
    return spec.kind == "piping_component" and {"in", "out"} <= names \
        and bool(DIRECTIONAL.search(item.dexpi_class))


def _anchor(item) -> bool:
    """An end whose port names can be believed."""
    return item.kind in ("equipment", "off_page") or item.dexpi_class == "Funnel"


def infer(drawing) -> tuple[dict[str, int], set[str]]:
    """The flow in each pipe it can be worked out for: +1 from `from_item` to
    `to_item`, -1 the other way. Pipes the anchors disagree on are returned
    apart and left out of the answer."""
    items = {i.id: i for i in drawing.items}
    at: dict[str, list[tuple[object, str]]] = {}     # item -> [(pipe, which end)]
    for p in drawing.pipes:
        at.setdefault(p.from_item, []).append((p, "from"))
        at.setdefault(p.to_item, []).append((p, "to"))

    flow: dict[str, int] = {}
    clash: set[str] = set()

    def enters(p, end) -> int | None:
        """+1 if the fluid in `p` runs into the object at `end`, -1 out of it."""
        f = flow.get(p.id)
        if f is None:
            return None
        return f if end == "to" else -f

    def settle(p, end, into: bool) -> bool:
        want = (1 if into else -1) * (1 if end == "to" else -1)
        have = flow.get(p.id)
        if p.id in clash:
            return False
        if have is None:
            flow[p.id] = want
            return True
        if have != want:
            clash.add(p.id)
            flow.pop(p.id, None)
        return False

    for p in drawing.pipes:
        for end, item_id, port in (("from", p.from_item, p.from_port), ("to", p.to_item, p.to_port)):
            it = items.get(item_id)
            if it is None or not _anchor(it):
                continue
            role = port_role(it, port)
            if role:
                settle(p, end, into=(role == "in"))

    changed = True
    while changed:
        changed = False
        for item_id, ends in at.items():
            it = items.get(item_id)
            if it is None or it.kind != "piping_component" or _anchor(it):
                continue
            known = [(p, e, enters(p, e)) for p, e in ends]
            open_ = [(p, e) for p, e, d in known if d is None and p.id not in clash]
            got = [d for _, _, d in known if d is not None]
            if len(ends) == 2 and len(open_) == 1 and len(got) == 1:
                p, e = open_[0]
                changed |= settle(p, e, into=(got[0] < 0))
            elif len(ends) >= 3 and len(open_) == 1 and len(got) == len(ends) - 1 \
                    and len(set(got)) == 1:
                p, e = open_[0]
                changed |= settle(p, e, into=(got[0] < 0))
    return flow, clash


def _sides(drawing, item) -> dict[str, set[str]]:
    """What each end of a one-way component leads to: for its "in" and its
    "out", the set of 'source' / 'sink' ends reached along the pipes.

    The walk goes through valves, tees and fittings and stops at equipment,
    connectors and funnels (whose port says which way they go) and at other
    one-way components, which are themselves in question. Stopping there is
    what lets a pair of safety valves be judged: the two sit in a loop, and
    walked through, each would see the whole sheet from both ends.
    """
    items = {i.id: i for i in drawing.items}
    at: dict[str, list[tuple[str, str, str]]] = {}   # item -> [(port, other item, other port)]
    for p in drawing.pipes:
        at.setdefault(p.from_item, []).append((p.from_port, p.to_item, p.to_port))
        at.setdefault(p.to_item, []).append((p.to_port, p.from_item, p.from_port))
    out: dict[str, set[str]] = {}
    for start in ("in", "out"):
        found: set[str] = set()
        seen = {item.id}
        todo = [(o, op) for port, o, op in at.get(item.id, []) if port == start]
        while todo:
            other, oport = todo.pop()
            it = items.get(other)
            if it is None or other in seen:
                continue
            if _anchor(it):
                role = port_role(it, oport)
                if role:
                    found.add("source" if role == "out" else "sink")
                continue
            seen.add(other)
            if directional(it):
                continue
            todo += [(o, op) for port, o, op in at.get(other, []) if port != oport]
        out[start] = found
    return out


def _into(sides: dict[str, set[str]]) -> str | None:
    """The end the fluid comes in by, if the two sides settle it."""
    a, b = sides["in"], sides["out"]
    if (a == {"source"} and "sink" in b) or (b == {"sink"} and "source" in a):
        return "in"
    if (b == {"source"} and "sink" in a) or (a == {"sink"} and "source" in b):
        return "out"
    return None


def backwards(drawing, flow: dict[str, int] | None = None) -> list[tuple[str, str]]:
    """One-way components installed against the flow: (item id, line number).

    Two readings: the flow carried along the pipes, and what each end of the
    component leads to. Either is enough; when they disagree, nothing is said.
    """
    if flow is None:
        flow, _ = infer(drawing)
    by_pipe: dict[str, bool] = {}     # item -> installed the wrong way round
    line: dict[str, str] = {}
    for p in drawing.pipes:
        f = flow.get(p.id)
        for end, item_id, port in (("from", p.from_item, p.from_port),
                                   ("to", p.to_item, p.to_port)):
            if port in ("in", "out"):
                line.setdefault(item_id, p.line_number or "")
            if f is None or port not in ("in", "out"):
                continue
            into = (f > 0) == (end == "to")
            by_pipe.setdefault(item_id, into != (port == "in"))
    out = []
    for it in drawing.items:
        if not directional(it):
            continue
        came = _into(_sides(drawing, it))
        by_ends = None if came is None else came == "out"
        votes = {v for v in (by_pipe.get(it.id), by_ends) if v is not None}
        if votes == {True}:
            out.append((it.id, line.get(it.id, "")))
    return out


def against_flow(drawing, flow: dict[str, int] | None = None) -> list[str]:
    """Pipes drawn the opposite way to the fluid: their arrows point back."""
    if flow is None:
        flow, _ = infer(drawing)
    return [p.id for p in drawing.pipes if flow.get(p.id) == -1]
