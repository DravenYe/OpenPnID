"""What a drawing should have around a pump or compressor, and does not show.

A rebuilt drawing is only as good as what was read off the sheet. A valve
that was not recognised does not raise any question of its own: the line
runs straight through where it was, joins cleanly at both ends, and looks
finished. Missed is worse than wrong here — a missing block valve is an
isolation point the plan never offers, and the boundary moves out to the
next one without anyone being told why.

So this asks from the other side: what is drawn around rotating machinery
on practically every P&ID, and is it there?

* every line leaving a pump or compressor has a block valve before it
  reaches other equipment or leaves the sheet;
* a pump or compressor has a check valve on one of its lines.

Both come from the rule-based autocorrection work on P&ID graphs
(Schulze Balhorn et al., arXiv:2502.18493, rules 21 and 19). There they
*correct* a design by inserting what is missing. Here they only **ask**:
a rebuilt drawing records what the plant has, so a design rule cannot
decide what is on it. When the answer is "the sheet really has none", that
is a fact to keep, not an error to fix.

Pipe flow direction is not known on a rebuilt drawing, and a nozzle is just
N1, N2… — so "suction" and "discharge" are not used. Each line is walked on
its own, and the check valve is looked for on all of them together.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from functools import lru_cache

from .catalog import role_of
from .dexpi_model import model
from .model import Drawing, Item

MACHINES = ("Pump", "Compressor")
UNKNOWN = "CustomPipingComponent"
CHECK_REACH = 1          # how many valves past the machine a check valve may sit


@lru_cache(maxsize=None)
def is_machine(dexpi_class: str) -> bool:
    m = model()
    name = m.qualified(dexpi_class)
    return bool(name) and any(m.is_a(name, m.qualified(p)) for p in MACHINES)


@dataclass
class Branch:
    """One line leaving a machine, followed until a valve stops it."""
    machine: Item
    pipe: str                       # the first segment, at the machine
    reaches: list[Item] = field(default_factory=list)    # got there with no valve
    unknown: list[Item] = field(default_factory=list)    # unread parts on the way


@dataclass
class Finding:
    kind: str                       # no_block | no_check
    machine: Item
    pipe: str
    detail: str


def _name(it: Item) -> str:
    return it.tag or it.dexpi_class


def _terminal(it: Item) -> bool:
    return it.kind == "equipment" or it.dexpi_class.endswith("OffPageConnector")


class _Graph:
    def __init__(self, d: Drawing):
        self.items = {it.id: it for it in d.items}
        self.near: dict[str, list[tuple[str, str]]] = defaultdict(list)  # item -> (pipe, other)
        for p in d.pipes:
            self.near[p.from_item].append((p.id, p.to_item))
            self.near[p.to_item].append((p.id, p.from_item))
        self.driven = {valve for _, valve in d.actuations}

    def stops(self, it: Item) -> bool:
        """A valve somebody could shut by hand: what a block valve looks like
        on the sheet. An actuated control valve is not one, a relief valve
        ends the line there."""
        role = role_of(it.dexpi_class)
        if role == "isolatable":
            return True
        if role == "control":
            return it.id not in self.driven
        return False

    def walk(self, machine: Item, pipe: str, first: str) -> Branch:
        out = Branch(machine, pipe)
        seen = {machine.id}
        todo = [first]
        while todo:
            at = todo.pop()
            if at in seen:
                continue
            seen.add(at)
            it = self.items[at]
            if self.stops(it) or role_of(it.dexpi_class) == "relief":
                continue
            if _terminal(it):
                out.reaches.append(it)
                continue
            if it.dexpi_class == UNKNOWN:
                out.unknown.append(it)
            todo += [other for _, other in self.near[at] if other not in seen]
        return out

    def checks_near(self, machine: Item) -> bool:
        """Is a check valve within reach of the machine on any of its lines?"""
        seen = {machine.id}
        todo = [(other, 0) for _, other in self.near[machine.id]]
        while todo:
            at, valves = todo.pop()
            if at in seen:
                continue
            seen.add(at)
            it = self.items[at]
            if role_of(it.dexpi_class) == "check":
                return True
            if _terminal(it):
                continue
            if self.stops(it):
                valves += 1
                if valves > CHECK_REACH:
                    continue
            todo += [(other, valves) for _, other in self.near[at] if other not in seen]
        return False


def find(d: Drawing) -> list[Finding]:
    g = _Graph(d)
    out: list[Finding] = []
    for m in [it for it in d.items if is_machine(it.dexpi_class)]:
        lines = g.near[m.id]
        if not lines:
            continue        # not on any line: asked about already, as unconnected
        for pipe, first in lines:
            b = g.walk(m, pipe, first)
            if not b.reaches:
                continue
            where = "、".join(dict.fromkeys(_name(t) for t in b.reaches))
            detail = f"{_name(m)} 的这根管线到 {where} 之间没读到阀门"
            if b.unknown:
                detail += f"，途中有 {len(b.unknown)} 个认不出的元件，可能就是阀门"
            out.append(Finding("no_block", m, pipe, detail +
                               "。图上确实没有就点“看过，不改”"))
        if len(lines) >= 2 and not g.checks_near(m):
            out.append(Finding("no_check", m, lines[0][0],
                               f"{_name(m)} 附近没读到止回阀。可能是止回阀没认出来，"
                               "或读成了别的阀；图上确实没有就点“看过，不改”"))
    return out
