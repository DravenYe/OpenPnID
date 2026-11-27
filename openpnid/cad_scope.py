"""Which questions on a rebuilt sheet stand between one piece of equipment and
a plan for working on it.

A whole sheet raises dozens of questions, and most of them are far from the
job in hand. Someone isolating P-101A needs the ones on the lines around
P-101A answered first; the far corner of the sheet can wait. This puts every
question on the sheet at a distance from the target, counted in valves: how
many valves a person could shut lie between the target and the question.

It does not decide where the isolation is. Which valve is good enough to
isolate on is a judgement of the isolation module (HSG 253), and the core
knows nothing of it. So nothing here stops at a valve; the valve only adds
one to the count, and whoever uses the result decides how many layers to
look at.

The sheet as rebuilt is a draft, and the dangerous mistake on a draft is a
path that is not there. So every unsure thing is read in the direction that
makes the scope bigger, never smaller:

* an unanswered crossing joins the lines that cross;
* a valve with an open question on it (one side unconnected, an unreadable
  symbol) does not count as a valve, and nor does an unknown component, a
  check valve, a relief valve or an actuated control valve;
* where a line goes nowhere, nothing guesses where it would have gone: the
  question there is a frontier, and answering it is what lets the scope grow.
  Until those are answered the scope is reported as not closed;
* a question that cannot be put on the drawing at all (it names a fluid
  code, not a place) is listed as unplaced, never quietly left out.

Answering a question rebuilds the drawing, so the scope is simply worked out
again on the new one.

Not every name in scope is needed for the job. A plan names the valves it
shuts, so a valve without a tag is asked about. A line number is asked for
once per stretch of pipe, and only where the plan reads something from it:
the fluid, when no segment of the stretch carries one (this is where a
plan's list of hazards comes from), and the line that leaves the sheet, which
is how it is matched on the next one. Every other name can wait; it is still
on the list, marked as not needed for this job.
"""
from __future__ import annotations

import math
import re
from collections import deque
from dataclasses import dataclass, field

from .cad_truth import pipe_groups
from .catalog import role_of
from .model import Drawing, Item

# A question's place is in its ref: "sym@x,y", "pipe@x,y", "open@x,y" ...
# rounded to whole drawing units, so a match is allowed this much slack.
ON = 2.0
# A question that is not on anything in the drawing (a tag with no symbol, a
# loose line that was left out) takes the distance of the nearest thing it
# sits by, if anything is this close. Placing only: it never joins anything.
NEAR = 25.0
OPEN_PREFIX = "待确认"      # the connector cad_import puts where a line goes nowhere

# Why a name question is needed for the job.
VALVE = "valve"         # a valve a person could shut has no tag (or two possible ones)
LINE = "line"           # the stretch's fluid or its match on the next sheet hangs on it
FLUID = "fluid"         # a fluid code the legend does not have
NOWHERE = "unplaced"    # no place on the sheet, so no telling it is not needed
TAG_KINDS = ("no_tag", "ambiguous_tag")


@dataclass
class Scope:
    target: str | None                      # item id, None when it was not found
    layers: dict[str, int | None] = field(default_factory=dict)   # ref -> valves away
    asked: list[tuple[str, str]] = field(default_factory=list)   # (ref, kind), one per question
    connection_kinds: frozenset[str] = frozenset()
    needed: dict[tuple[str, str], str] = field(default_factory=dict)   # name questions the job needs, and why
    unplaced: list[str] = field(default_factory=list)   # refs with nowhere on the sheet
    frontier: list[str] = field(default_factory=list)   # unanswered connection questions in reach
    leaves_sheet: list[str] = field(default_factory=list)   # connectors in reach, by tag
    reason: str | None = None               # why there is no scope, when there is none

    @property
    def closed(self) -> bool:
        """Nothing in reach is still waiting on a connection answer."""
        return self.target is not None and not self.frontier

    def count(self, depth: int) -> int:
        """How many questions a person has to look at for `depth` layers of
        valves: everything within them, and everything that could not be placed."""
        return sum(1 for ref, _ in self.asked if self._within(ref, depth))

    def _within(self, ref: str, depth: int) -> bool:
        layer = self.layers.get(ref)
        return ref in self.unplaced or (layer is not None and layer <= depth)

    def for_job(self, depth: int) -> list[tuple[str, str]]:
        """The questions to answer before a plan for `depth` layers of valves:
        every connection question within them, and the names the plan needs.
        Nearest first; what has no place on the sheet comes last."""
        out = [(ref, kind) for ref, kind in self.asked if self._within(ref, depth)
               and (kind in self.connection_kinds or (ref, kind) in self.needed)]
        return sorted(out, key=lambda q: (self.layers.get(q[0]) is None,
                                          self.layers.get(q[0]) or 0,
                                          q[1] not in self.connection_kinds))


def spot(ref: str) -> tuple[float, float] | None:
    found = re.search(r"@(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)$", ref)
    return (float(found[1]), float(found[2])) if found else None


def _seg_dist(p, a, b) -> float:
    ax, ay = a
    dx, dy = b[0] - ax, b[1] - ay
    length = dx * dx + dy * dy
    t = 0.0 if length == 0 else max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / length))
    return math.dist(p, (ax + t * dx, ay + t * dy))


def _line_dist(p, points) -> float:
    if len(points) == 1:
        return math.dist(p, points[0])
    return min(_seg_dist(p, a, b) for a, b in zip(points, points[1:]))


class _Sheet:
    def __init__(self, d: Drawing):
        self.d = d
        self.items = {it.id: it for it in d.items}
        self.routes = {}
        for p in d.pipes:
            try:
                self.routes[p.id] = p.route_points or list(d.endpoints(p))
            except KeyError:
                self.routes[p.id] = [(self.items[p.from_item].x, self.items[p.from_item].y),
                                     (self.items[p.to_item].x, self.items[p.to_item].y)]
        self.near: dict[str, set[str]] = {i: set() for i in self.items}
        for p in d.pipes:
            self.near[p.from_item].add(p.to_item)
            self.near[p.to_item].add(p.from_item)
        self.driven = {valve for _, valve in d.actuations}

    def items_at(self, at) -> list[str]:
        return [i for i, it in self.items.items() if math.dist(at, (it.x, it.y)) <= ON]

    def pipes_at(self, at, within: float = ON) -> list[str]:
        return [p for p, pts in self.routes.items() if _line_dist(at, pts) <= within]

    def shut(self, it: Item) -> bool:
        """A valve a person could shut by hand. The same reading as the
        missed-valve check in `expected`: an actuated control valve is driven
        by its loop, a check or relief valve is not shut by anyone."""
        role = role_of(it.dexpi_class)
        if role == "isolatable":
            return True
        return role == "control" and it.id not in self.driven


def scope(d: Drawing, questions: list[dict], target: str,
          connection_kinds: set[str] | frozenset[str]) -> Scope:
    """Put every question on the sheet at a distance from `target` (an item id
    or a tag), in valves. `connection_kinds` are the kinds of question whose
    answer can change what joins what."""
    sheet = _Sheet(d)
    found = target if target in sheet.items else next(
        (i for i, it in sheet.items.items() if it.tag == target), None)
    out = Scope(found, asked=[(q["ref"], q["kind"]) for q in questions],
                connection_kinds=frozenset(connection_kinds))
    if found is None:
        unboxed = [q["ref"] for q in questions
                   if q["kind"] == "orphan_tag" and q.get("tag") == target]
        out.reason = "unboxed" if unboxed else "not_found"
        # The first thing to do is box it: that is the one question in scope.
        out.layers = {q["ref"]: (0 if q["ref"] in unboxed else None) for q in questions}
        return out

    # Where each question sits: on items, on pipes, at a crossing, or nowhere yet.
    on_items: dict[str, list[str]] = {}
    on_pipes: dict[str, list[str]] = {}
    crossings: dict[str, list[str]] = {}
    loose: dict[str, tuple[float, float]] = {}
    for q in questions:
        ref, at = q["ref"], spot(q["ref"])
        if at is None:
            if ref not in out.unplaced:
                out.unplaced.append(ref)
            continue
        head = ref.split("@", 1)[0]
        if head == "cross":
            crossings[ref] = sheet.pipes_at(at)
            continue
        if head in ("sym", "open"):
            hit = sheet.items_at(at)
            if hit:
                on_items[ref] = hit
                continue
        if head in ("pipe", "open", "sym"):
            hit = sheet.pipes_at(at)
            if hit:
                on_pipes[ref] = hit
                continue
        loose[ref] = at

    # A valve with an open connection question on it is not counted as one.
    doubtful = {i for q in questions if q["kind"] in connection_kinds
                for i in on_items.get(q["ref"], [])}

    def costs(item_id: str) -> int:
        it = sheet.items[item_id]
        return int(item_id != found and item_id not in doubtful and sheet.shut(it))

    # Crossings not yet answered join the lines through them.
    near = {i: set(n) for i, n in sheet.near.items()}
    pipe_ends = {p.id: (p.from_item, p.to_item) for p in d.pipes}
    for ref, pipes in crossings.items():
        node = f"cross:{ref}"
        near[node] = set()
        for p in pipes:
            for end in pipe_ends[p]:
                near[node].add(end)
                near[end].add(node)

    # Valves away, by a 0-1 search: passing through a shut-able valve costs one.
    layer: dict[str, int] = {found: 0}
    todo = deque([found])
    while todo:
        at = todo.popleft()
        step = layer[at] + (costs(at) if at in sheet.items else 0)
        for nxt in near[at]:
            if nxt not in layer or step < layer[nxt]:
                layer[nxt] = step
                (todo.appendleft if step == layer[at] else todo.append)(nxt)

    def pipe_layer(p: str) -> int | None:
        ends = [layer[e] + costs(e) for e in pipe_ends[p] if e in layer]
        return min(ends) if ends else None

    def least(values) -> int | None:
        values = [v for v in values if v is not None]
        return min(values) if values else None

    for ref, hit in on_items.items():
        out.layers[ref] = least(layer.get(i) for i in hit)
    for ref, hit in on_pipes.items():
        out.layers[ref] = least(pipe_layer(p) for p in hit)
    for ref in crossings:
        out.layers[ref] = layer.get(f"cross:{ref}")
    for ref, at in loose.items():
        # Placed by what it sits next to, the nearest first.
        best = None
        for i, it in sheet.items.items():
            dist = math.dist(at, (it.x, it.y))
            if dist <= NEAR and i in layer and (best is None or dist < best[0]):
                best = (dist, layer[i])
        for p, pts in sheet.routes.items():
            dist = _line_dist(at, pts)
            lay = pipe_layer(p)
            if dist <= NEAR and lay is not None and (best is None or dist < best[0]):
                best = (dist, lay)
        out.layers[ref] = best[1] if best else None
    for ref in out.unplaced:
        out.layers[ref] = None

    reach = {ref for ref, v in out.layers.items() if v is not None}
    out.frontier = sorted(dict.fromkeys(q["ref"] for q in questions
                                        if q["kind"] in connection_kinds and q["ref"] in reach),
                          key=lambda r: out.layers[r])
    out.needed = _needed(d, sheet, questions, on_items, on_pipes, doubtful,
                         set(connection_kinds), out.unplaced)
    out.leaves_sheet = sorted(
        {it.tag or it.id for i, it in sheet.items.items()
         if i in layer and it.dexpi_class.endswith("OffPageConnector")
         and not (it.tag or "").startswith(OPEN_PREFIX)})
    return out



def _needed(d: Drawing, sheet: _Sheet, questions: list[dict], on_items: dict, on_pipes: dict,
            doubtful: set[str], connection_kinds: set[str],
            unplaced: list[str]) -> dict[tuple[str, str], str]:
    """Which name questions a plan for this job cannot do without."""
    stretch_of, line_matters = {}, {}
    for n, g in enumerate(pipe_groups(d)):
        leaves = any(m["type"] == "connector" for m in g["members"])
        for p in g["pipes"]:
            stretch_of[p] = n
        line_matters[n] = leaves or not g["fluids"]

    def valve(i: str) -> bool:
        it = sheet.items[i]
        # One in doubt is still a valve that may be shut and named in the plan.
        return sheet.shut(it) or (i in doubtful and role_of(it.dexpi_class) in ("isolatable", "control"))

    out: dict[tuple[str, str], str] = {}
    asked_for: set[int] = set()         # one line number answers the whole stretch
    for q in questions:
        ref, kind = q["ref"], q["kind"]
        if kind in connection_kinds:
            continue
        if kind == "unknown_fluid":
            out[(ref, kind)] = FLUID
        elif ref in unplaced:
            out[(ref, kind)] = NOWHERE      # cannot tell what it touches: not left out
        elif kind in TAG_KINDS and any(valve(i) for i in on_items.get(ref, [])):
            out[(ref, kind)] = VALVE
        elif kind == "no_line":
            fresh = {stretch_of[p] for p in on_pipes.get(ref, []) if p in stretch_of} - asked_for
            fresh = {n for n in fresh if line_matters[n]}
            if fresh:
                asked_for |= fresh
                out[(ref, kind)] = LINE
    return out
