"""From runs and symbols to a `Drawing`, and the questions that only make sense
once the drawing is built.

Part of `cad_import`, which is where the rest of the code reads it from.
"""
from __future__ import annotations

import math
import re

from .. import expected
from ..catalog import spec as class_spec
from ..model import Drawing, Item, OffPageRef, Port, _minted
from .base import CHAMBERED, OFF_PAGE, UNKNOWN, _Symbol, _at, _clip, _dist, _project, _ref


def _landed(route: list, item: Item, port_name: str, spot) -> list:
    """Bring the start of a route onto its port. A tee or an open end is
    already there; equipment may need the pipe carried on to its outline."""
    if spot is not None:
        route[0] = spot
        return route
    target = item.xy(item.port(port_name))
    if item.kind != "equipment":
        route[0] = target
        return route
    start = route[0]
    if abs(start[0] - target[0]) < 1e-6 or abs(start[1] - target[1]) < 1e-6:
        return [target, *route]
    return [target, (target[0], start[1]), *route]


def _heading(toward, spot) -> float:
    """Degrees from `toward` to `spot`: the way a line leaves at this end."""
    return math.degrees(math.atan2(spot[1] - toward[1], spot[0] - toward[0])) % 360


def _tip(sym: _Symbol) -> tuple[float, float]:
    """The far end of an arrow drawn from its insertion point."""
    angle = math.radians(sym.rotation)
    reach = max(sym.box[2] - sym.box[0], sym.box[3] - sym.box[1])
    return (sym.origin[0] + reach * math.cos(angle),
            sym.origin[1] + reach * math.sin(angle))


def _conditions(drawing: Drawing, doc, sheets: list) -> None:
    """What the flow diagrams say about the lines leaving this sheet."""
    from ..cad_conditions import match, read_lines
    lines = [line for window in sheets for line in read_lines(doc, window)]
    found = {}
    for item in drawing.items:
        if item.off_page and item.tag:
            line = match(item.tag, lines)
            if line:
                found[item.tag] = line.to_dict()
    drawing.process_conditions = found


class _Building:

    # -- the drawing ---------------------------------------------------------
    def build(self, runs: list[dict]) -> Drawing:
        rep, fix = self.report, self.fix
        self._ask_crossings(runs)
        drop = set(fix.get("drop", []))
        d = Drawing(drawing_no=self.path.stem, width=round(self.size[0]),
                    height=round(self.size[1]))
        d.title_block.title = "由 CAD 图重建（待校核）"

        kept = []
        for run in runs:
            ends = [run["from"], run["to"]]
            open_refs = [_ref("open", self.position[e[0]]) for e in ends if e[1] == "open"]
            self.seen.update(open_refs)
            if len(open_refs) == 2:
                # A line under a label underlines it. That is the whole of what
                # this says: it is only ever a line that connects to nothing.
                if self._underlines(run["points"]):
                    rep.underlines += 1
                elif open_refs[0] not in drop:
                    length = sum(_dist(p, q) for p, q in zip(run["points"], run["points"][1:]))
                    rep.ask("stray", open_refs[0],
                            f"长 {length:.0f} 的一段线，两头都没接东西，没有带进图里", length=length)
            elif not drop.intersection(open_refs):
                signals = [e[2].ref for e in ends if e[1] == "symbol" and e[2].signal]
                self.seen.update(signals)
                if drop.intersection(signals):
                    continue        # 人说了这是信号线，不是管道
                kept.append(run)

        for run in kept:
            if run["from"][2] is not None and run["from"][2] is run["to"][2]:
                continue            # a symbol's own insides reach nothing
            for end, spot in ((run["from"], run["points"][0]),
                              (run["to"], run["points"][-1])):
                if end[1] == "symbol":
                    end[2].spots.append(spot)

        tees: dict[int, Item] = {}
        opens = 0
        used: set[tuple[str, str]] = set()
        made: dict[int, Item] = {}

        def end_item(end, run, at_start: bool) -> tuple[Item, str, tuple]:
            nonlocal opens
            v, kind, sym = end
            points = run["points"] if at_start else run["points"][::-1]
            spot, toward = points[0], points[1]
            line = run.get("line") or {}
            if kind == "tee":
                if v not in tees:
                    tees[v] = d.place("PipeTee", *self.position[v])
                    rep.tees += 1
                return tees[v], self._tee_port(tees[v], spot, toward, used), spot
            if kind == "open":
                opens += 1
                ref = _ref("open", spot)
                self.seen.add(ref)
                answer = fix.get("ends", {}).get(ref)
                name = (answer or {}).get("tag", f"待确认-{opens}")
                # The far end of a line that leaves the sheet is where it comes from.
                other = run["to"] if at_start else run["from"]
                feeds = other[1] == "symbol" and other[2].cls == OFF_PAGE and other[2].leaves
                kind = "FlowIn" if feeds else "FlowOut"
                item = d.place((answer or {}).get("class", f"{kind}PipeOffPageConnector"),
                               *spot, tag=name, rotation=_heading(toward, spot))
                item.off_page = OffPageRef(number=name)
                if answer is None:
                    near = self._where_it_might_go(spot)
                    length = sum(_dist(p, q) for p, q in zip(run["points"], run["points"][1:]))
                    other = run["to"] if at_start else run["from"]
                    start = {"tee": "从 T 接出来", "symbol": f"从 {(other[2].tag or '阀门') if other[2] else ''} 出来"}.get(other[1], "")
                    number = f"{line['fluid']}-{line['no']}" if line else "无管线号"
                    rep.ask("open_end", ref, f"{number}，{start}长 {length:.0f} 后断了。{near}",
                            near=bool(near), length=round(length, 1))
                return item, item.ports[0].name, spot
            item = self._item(d, sym, spot, toward)
            return item, self._port(d, sym, item, spot, toward, line, used), None

        for run in kept:
            # Both ends on one symbol: its own outline or insides, not a pipe.
            if run["from"][2] is not None and run["from"][2] is run["to"][2]:
                continue
            # Back to the junction it left: a little loop of lines, going nowhere.
            if run["from"][1] == "tee" and run["from"][0] == run["to"][0]:
                continue
            a, a_port, a_spot = end_item(run["from"], run, True)
            b, b_port, b_spot = end_item(run["to"], run, False)
            if a.id == b.id:
                continue
            points = list(run["points"])
            # A line runs into an outgoing connector and out of an incoming one.
            # The walk may have met them the other way round.
            if a.dexpi_class.startswith("FlowOut") or b.dexpi_class.startswith("FlowIn"):
                a, a_port, a_spot, b, b_port, b_spot = b, b_port, b_spot, a, a_port, a_spot
                points.reverse()
            line = run.get("line") or {}
            pipe = d.connect(a.id, a_port, b.id, b_port,
                             line_number=(f"{line['fluid']}-{line['no']}" if line else None),
                             fluid_code=line.get("fluid"), dn=line.get("dn"))
            route = _landed(points, a, a_port, a_spot)
            route = _landed(route[::-1], b, b_port, b_spot)[::-1]
            pipe.route_points = route
            rep.pipes += 1
            ref = _ref("pipe", route[len(route) // 2])
            self.seen.add(ref)
            label = re.match(self.m.line_pattern, fix.get("lines", {}).get(ref, ""))
            if label:
                part = label.groupdict()
                pipe.line_number = f"{part['fluid']}-{part['no']}"
                pipe.fluid_code, pipe.dn = part["fluid"], part["dn"]
            elif not line:
                rep.ask("no_line", ref, f"{a.tag or a.id} 到 {b.tag or b.id} 这段没有管线号")

        # 人说了是信号的跨图框，不是管道的，不上图。写着“信号”、又没有一根管线接到它的，
        # 也不上图，也不用问：图上没有可漏的管道，放进去只是一个哪里也不通的管线接头。
        idle = {s.ref for s in self.symbols if s.signal and s.item is None}
        self.symbols = [s for s in self.symbols if not (s.signal and (s.ref in drop or s.ref in idle))]
        rep.review = [q for q in rep.review
                      if not (q["kind"] == "signal_connector" and q["ref"] in idle)]
        rep.signal_boxes = len(idle)
        for sym in self.symbols:
            if sym.item is None:
                self._item(d, sym, sym.centre, None)
                rep.ask("unconnected", sym.ref, f"{sym.tag or sym.block or '符号'} 没有接到任何管线")
        rep.symbols = len(self.symbols)
        self._mixed_fluids(d)
        if self.fluids:
            d.fluid_names = self.fluids
            # A code the set's own table does not have is a misread line number
            # or a table out of date. Either way the fluid is not known.
            for code in sorted({p.fluid_code for p in d.pipes if p.fluid_code} - set(self.fluids)):
                rep.ask("unknown_fluid", f"fluid@{code}", f"管线号里的介质代号 {code} 图例里没有")
        for sym in self.symbols:
            if sym.item.dexpi_class in CHAMBERED and sym.tag not in fix.get("chambers", {}):
                lines = sorted({p.line_number for p in d.pipes if p.line_number and sym.item.id
                                in (p.from_item, p.to_item)})
                rep.ask("chambers", sym.ref, f"{sym.tag} 的壳程和管程图上分不出来，"
                        "不拆开的话会算出一条穿过设备的假通路", tag=sym.tag, lines=lines,
                        nozzles=sorted({_ref("at", p) for p in sym.spots}))
        self._half_open(d)
        self._expected(d)
        self._against_pipe_table(d)
        return d

    def _half_open(self, d: Drawing) -> None:
        """A valve with a pipe on one side and none on the other, where the
        sheet goes on drawing right past that end. Something there was not
        read — a blind, a fitting, a symbol — and the line is broken at it.
        Nothing else asks about this: no line end is left loose, the valve
        just looks like the last thing on its line."""
        reach = 3.5
        boxes = [s.box for s in self.symbols]
        for sym in self.symbols:
            it = sym.item
            if it is None or not sym.inline or it.kind == "equipment" \
                    or it.dexpi_class in ("PipeTee", UNKNOWN) or len(it.ports) < 2:
                continue        # an unknown part is asked about already
            pipes = [p for p in d.pipes if it.id in (p.from_item, p.to_item)]
            if len(pipes) != 1 or not pipes[0].route_points:
                continue
            # Which way the pipe leaves the valve: its first stretch, not its far
            # end — a pipe that turns a corner would point the wrong way.
            route = pipes[0].route_points
            if _dist(route[-1], sym.centre) < _dist(route[0], sym.centre):
                route = route[::-1]
            far = next((q for q in route[1:] if _dist(q, route[0]) > 0.5), None)
            if far is None:
                continue
            run = _dist(far, route[0])
            ux, uy = (route[0][0] - far[0]) / run, (route[0][1] - far[1]) / run
            half = abs(ux) * (sym.box[2] - sym.box[0]) / 2 + abs(uy) * (sym.box[3] - sym.box[1]) / 2
            end = (sym.centre[0] + ux * half, sym.centre[1] + uy * half)
            beyond = (end[0] + ux * reach, end[1] + uy * reach)

            def own(seg) -> bool:
                return all(sym.box[0] - 0.3 <= q[0] <= sym.box[2] + 0.3
                           and sym.box[1] - 0.3 <= q[1] <= sym.box[3] + 0.3 for q in seg)

            def ahead(q) -> bool:
                t, foot = _project(q, end, beyond)
                return 0.0 <= t <= 1.0 and _dist(q, foot) <= 1.0

            drawn = any(not own(seg) and (ahead(seg[0]) or ahead(seg[1])
                                          or _clip(seg[0], seg[1], (min(end[0], beyond[0]) - 0.5,
                                                                    min(end[1], beyond[1]) - 0.5,
                                                                    max(end[0], beyond[0]) + 0.5,
                                                                    max(end[1], beyond[1]) + 0.5))
                                          is not None)
                        for seg in self.drawn)
            drawn = drawn or any(b is not sym.box and _clip(end, beyond, b) is not None for b in boxes)
            if drawn:
                self.report.ask("half_open", sym.ref,
                                f"{sym.tag or class_spec(it.dexpi_class).label} 只有一侧接了管线，"
                                "另一侧紧挨着还画着东西，可能是没认出的符号把管线断开了")

    def _expected(self, d: Drawing) -> None:
        """What is drawn around a pump on practically every sheet and was not
        read here. A missed valve raises no question of its own, so ask from
        the machine's side. See `expected`."""
        at_pipe = {p.id: _ref("pipe", p.route_points[len(p.route_points) // 2])
                   for p in d.pipes if p.route_points}
        at_item = {s.item.id: s.ref for s in self.symbols if s.item is not None}
        asked = set()
        for f in expected.find(d):
            ref = at_item[f.machine.id] if f.kind == "no_check" else at_pipe.get(f.pipe)
            if ref is None or (f.kind, ref) in asked:
                continue
            asked.add((f.kind, ref))
            self.report.ask(f.kind, ref, f.detail, tag=f.machine.tag)

    def _ask_crossings(self, runs: list[dict]) -> None:
        """Two different fluids do not join at a crossing, so that one needs no
        answer. Anything less than that does."""
        def passes(run, spot) -> bool:
            return any(_dist(spot, _at(a, b, min(1.0, max(0.0, _project(spot, a, b)[0])))) <= 0.5
                       for a, b in zip(run["points"], run["points"][1:]))

        for ref, spot in self.open_crossings:
            fluids = {run["line"]["fluid"] for run in runs
                      if "line" in run and passes(run, spot)}
            if len(fluids) >= 2:
                self.report.crossings_by_fluid += 1
            else:
                self.report.ask("crossing", ref, "两条线十字交叉，没有断开，先按不相连算")

    def _mixed_fluids(self, d: Drawing) -> None:
        """One stretch of pipe with no valve in it carries one fluid. Two fluids
        in it usually means two lines were joined that are not: this is what a
        false connection looks like from outside. It can also be real, a purge
        line tied in, so it is a question."""
        owner = {p.id: p.id for p in d.pipes}

        def find(k):
            while owner[k] != k:
                owner[k] = owner[owner[k]]
                k = owner[k]
            return k

        plain = {i.id for i in d.items if i.dexpi_class == "PipeTee"}
        tees: dict[str, list] = {}
        for p in d.pipes:
            for end in (p.from_item, p.to_item):
                if end in plain:
                    tees.setdefault(end, []).append(p.id)
        for pipes in tees.values():
            for other in pipes[1:]:
                owner[find(other)] = find(pipes[0])
        groups: dict[str, list] = {}
        for p in d.pipes:
            groups.setdefault(find(p.id), []).append(p)
        for pipes in groups.values():
            fluids = sorted({p.fluid_code for p in pipes if p.fluid_code})
            if len(fluids) >= 2:
                spot = next(p.route_points[0] for p in pipes if p.route_points)
                self.report.ask("mixed_fluid", _ref("pipe", spot),
                                f"这段连通的管线（{len(pipes)} 段）里有 {'、'.join(fluids)} "
                                "几种介质，中间没有阀门，可能是接错了，也可能真的是接入", fluids=fluids)

    def settle(self) -> None:
        """Set aside what was seen and left, and say which answers hit nothing.

        Refs come from positions, but a run's midpoint moves when the tee next
        to it goes away. An answer lost like that must not vanish quietly."""
        rep, fix = self.report, self.fix
        keep = set(fix.get("keep", []))
        rep.kept = [r for r in rep.review if f"{r['kind']}|{r['ref']}" in keep]
        rep.review = [r for r in rep.review if f"{r['kind']}|{r['ref']}" not in keep]
        asked = {f"{r['kind']}|{r['ref']}" for r in rep.review + rep.kept}
        for key in ("join", "drop"):
            rep.stale += [{"key": key, "ref": r} for r in fix.get(key, [])
                          if r not in self.seen]
        for key in ("tags", "ends", "lines", "crossings"):
            rep.stale += [{"key": key, "ref": r} for r in fix.get(key, {})
                          if r not in self.seen]
        rep.stale += [{"key": "links", "ref": pair} for pair in fix.get("links", [])
                      if not self.seen.issuperset(pair)]
        rep.stale += [{"key": "classes", "ref": r} for r in fix.get("classes", {})
                      if r not in self.seen and not any(s.tag == r for s in self.symbols)]
        rep.stale += [{"key": "keep", "ref": k} for k in keep if k not in asked]

    def _underlines(self, points: list) -> bool:
        a, b = points[0], points[-1]
        if len(points) != 2 or abs(a[1] - b[1]) > 0.3:
            return False
        left, right = min(a[0], b[0]), max(a[0], b[0])
        for _, spots in self.texts:
            x0, x1 = spots[0][0], spots[2][0]
            if (0 <= spots[1][1] - a[1] <= 5 and left <= x1 and x0 <= right
                    and right - left <= (x1 - x0) * 1.8 + 4):
                return True
        return False

    def _where_it_might_go(self, spot) -> str:
        near = sorted((s.gap(spot), s.tag or s.ref) for s in self.symbols
                      if s.gap(spot) <= self.m.near_miss)
        return f"这头离 {near[0][1]} 只有 {near[0][0]:.1f}，可能是没画到；" if near else ""

    def _item(self, d: Drawing, sym: _Symbol, spot, toward) -> Item:
        if sym.item is not None:
            return sym.item
        classes = self.fix.get("classes", {})
        cls = classes.get(sym.ref) or classes.get(sym.tag) or sym.cls
        heading = _heading(toward, spot) if toward else 0.0
        if cls == OFF_PAGE:
            leaves = _dist(spot, sym.origin) <= _dist(spot, _tip(sym))
            kind = "FlowOut" if leaves else "FlowIn"
            if sym.leaves is not None:
                leaves, kind = sym.leaves, "FlowOut" if sym.leaves else "FlowIn"
            sym.item = d.place(f"{kind}PipeOffPageConnector", *spot, tag=sym.tag,
                               rotation=heading if leaves else heading + 180)
            # The connector number is where DEXPI keeps this name.
            sym.item.off_page = OffPageRef(number=sym.tag, ref_drawing=sym.sheet[0],
                                           ref_connector=sym.sheet[1])
            return sym.item
        if cls is None:
            cls = UNKNOWN
        x, y = sym.centre
        if class_spec(cls).kind == "equipment":
            sym.item = d.place(cls, x, y, tag=sym.tag)
            sym.item.ports = []
            return sym.item
        # A component sits where its line runs. The middle of a block is not
        # that: an actuator drawn into the block lifts it off the line.
        if len(sym.spots) >= 2:
            x = sum(p[0] for p in sym.spots) / len(sym.spots)
            y = sum(p[1] for p in sym.spots) / len(sym.spots)
        turned = toward is not None and abs(spot[0] - toward[0]) < abs(spot[1] - toward[1])
        sym.item = d.place(cls, x, y, tag=sym.tag, rotation=90.0 if turned else 0.0)
        if sym.block in self.m.actuated or sym.powered:
            d.actuate(sym.item.id)
        return sym.item

    def _port(self, d, sym, item, spot, toward, line, used) -> str:
        if item.kind == "equipment":
            sides = self.fix.get("chambers", {}).get(item.tag, {})
            number = f"{line.get('fluid')}-{line.get('no')}"
            # By line number, or by the nozzle itself where the line has none yet.
            chamber = next((k for k, lines in sides.items()
                            if number in lines or _ref("at", spot) in lines), None)
            name = f"{chamber or 'N'}{len(item.ports) + 1}"
            # Our symbol is not the size the draughtsman's was, so the nozzle
            # goes on our outline, in line with where the pipe came in.
            left, low, right, high = class_spec(item.dexpi_class).bbox()
            dx = min(max(spot[0] - item.x, left), right)
            dy = min(max(spot[1] - item.y, low), high)
            side = (("east" if dx > 0 else "west") if abs(dx) >= abs(dy)
                    else ("north" if dy > 0 else "south"))
            item.ports.append(Port(name, side, dx, dy, nozzle_id=d._next("Nozzle"),
                                   chamber_id=f"{item.id}-{chamber}" if chamber else None,
                                   **_minted()))
            return name
        free = [p for p in item.ports if (item.id, p.name) not in used]
        if not free:
            self.report.ask("extra_branch", sym.ref,
                            f"{item.tag or item.id} 接了比它的接口更多的管线")
            name = f"p{len(item.ports) + 1}"
            item.ports.append(Port(name, "east", 0.0, 0.0,
                                   nozzle_id=f"{item.id}-{name}"))
            used.add((item.id, name))
            return name
        best = min(free, key=lambda p: _dist(item.xy(p), spot))
        used.add((item.id, best.name))
        return best.name

    @staticmethod
    def _tee_port(tee: Item, spot, toward, used) -> str:
        heading = math.atan2(toward[1] - spot[1], toward[0] - spot[0])
        free = [p for p in tee.ports if (tee.id, p.name) not in used]
        if not free:
            name = f"p{len(tee.ports) + 1}"
            tee.ports.append(Port(name, "east", 0.0, 0.0, nozzle_id=f"{tee.id}-{name}"))
            used.add((tee.id, name))
            return name

        def off(port) -> float:
            turn = abs(math.atan2(port.dy, port.dx) - heading) % (2 * math.pi)
            return min(turn, 2 * math.pi - turn)

        best = min(free, key=off)
        used.add((tee.id, best.name))
        return best.name
