"""Tags and line numbers: which text names which symbol, and which line number
belongs to which run.

Part of `cad_import`, which is where the rest of the code reads it from.
"""
from __future__ import annotations

import math
import re

from .base import EQUIPMENT_TAG, OFF_PAGE, _at, _dist, _project, _ref
from .tables import listed_name


class _Naming:

    # -- names ---------------------------------------------------------------
    def assign_tags(self) -> None:
        pattern, line = re.compile(self.m.tag_pattern), re.compile(self.m.line_pattern)
        given = self.fix.get("tags", {})
        free = [t for t in self.texts if pattern.match(t[0]) and not line.match(t[0])]
        pairs = []
        named = set(given.values())
        for i, sym in enumerate(self.symbols):
            self.seen.add(sym.ref)
            if sym.ref in given:
                sym.tag = given[sym.ref]
                continue
            if sym.tag:                 # drawn round and named by a person
                named.add(sym.tag)
                continue
            if sym.cls == OFF_PAGE:
                continue
            for j, (value, spots) in enumerate(free):
                # The first thing a tag says is what kind of thing it names.
                if value.startswith(EQUIPMENT_TAG) == sym.inline:
                    continue
                gap = min(sym.gap(p) for p in spots)
                if gap <= self.m.tag_radius:
                    pairs.append((gap, i, j))
        used: set[int] = set()
        taken: dict[int, float] = {}
        for gap, i, j in sorted(pairs):
            if i in taken or j in used:
                continue
            self.symbols[i].tag = free[j][0]
            taken[i] = gap
            used.add(j)
        for gap, i, j in pairs:
            if i in taken and j not in used and gap <= taken[i] * 1.25 + 0.5:
                self.report.ask("ambiguous_tag", self.symbols[i].ref,
                                f"定为 {self.symbols[i].tag}，但 {free[j][0]} 也一样近")
        # A sheet often lists its equipment along the top as well: one question.
        placed = {free[j][0] for j in used}
        outlines = self._outlines([v for j, (v, _) in enumerate(free)
                                   if v not in placed and v not in named])
        for j, (value, spots) in enumerate(free):
            if value not in placed and value not in named:
                placed.add(value)
                near = outlines.get(value)
                extra = {"suggest": near} if near else {}
                listed = listed_name(self._listed(), value)
                self.report.ask("orphan_tag", _ref("text", spots[0]),
                                f"文字 {value} 附近没有对应的符号" + ("，有候选框" if near else "")
                                + (f"，设备表写的是 {listed}" if listed else ""),
                                tag=value, **extra)
        for sym in self.symbols:
            if sym.tag is None and sym.cls != OFF_PAGE:
                self.report.ask("no_tag", sym.ref,
                                f"{sym.caption or sym.block or '散线符号'} 没有位号")
        # Whatever is written by an arrow says where the line goes.
        notes = [t for t in self.texts if not pattern.match(t[0])
                 and not line.match(t[0])]
        for sym in self.symbols:
            if sym.cls == OFF_PAGE and notes and not sym.tag:
                near = min(notes, key=lambda t: min(sym.gap(p) for p in t[1]))
                if min(sym.gap(p) for p in near[1]) <= self.m.tag_radius:
                    sym.tag = near[0]

    def assign_lines(self, runs: list[dict]) -> None:
        pattern = re.compile(self.m.line_pattern)

        def gap(spot, points) -> float:
            best = math.inf
            for a, b in zip(points, points[1:]):
                t, _ = _project(spot, a, b)
                best = min(best, _dist(spot, _at(a, b, min(1.0, max(0.0, t)))))
            return best

        def beside(spots, points) -> bool:
            """The text is written along a straight piece of this line: parallel
            to it, with its middle level with that piece."""
            first, middle, last = spots
            tx, ty = last[0] - first[0], last[1] - first[1]
            size = math.hypot(tx, ty)
            if not size:
                return False
            for a, b in zip(points, points[1:]):
                sx, sy = b[0] - a[0], b[1] - a[1]
                length = math.hypot(sx, sy)
                if length and abs(tx * sy - ty * sx) / (size * length) < 0.1:
                    t, _ = _project(middle, a, b)
                    if 0.0 <= t <= 1.0:
                        return True
            return False

        for (value, spots), wide in zip(self.texts, self.text_widths):
            found = pattern.match(value)
            if not found or not runs:
                continue
            # Narrowed text (width factor 0.7 is common) ends well short of
            # where full-width text would: a number written along a branch
            # would otherwise reach the header the branch joins.
            first, _, last = spots
            last = (first[0] + (last[0] - first[0]) * wide, first[1] + (last[1] - first[1]) * wide)
            spots = (first, _at(first, last, 0.5), last)
            # A line number is written along its line. Where it is as near a
            # line it runs across (the header a branch joins, which its end
            # can reach), the one it runs along has it.
            near = [r for r in runs if min(gap(p, r["points"]) for p in spots) <= self.m.line_radius]
            if near:
                nearest = min(near, key=lambda r: (not beside(spots, r["points"]),
                                                   min(gap(p, r["points"]) for p in spots)))
                nearest["line"] = found.groupdict()
            else:
                self.report.ask("orphan_line", _ref("text", spots[0]),
                                f"管线号 {value} 附近没有管线")
        # A line number holds along the line, through whatever stands in it,
        # and straight on through a branch. The branch gets a number of its own.
        straight = self._straight_through(runs)
        changed = True
        while changed:
            changed = False
            for n, run in enumerate(runs):
                if "line" in run:
                    continue
                for other in [runs[k] for k in straight.get(n, ())] + runs:
                    if "line" in other and (other is not run) and (
                            self._share_inline(run, other)
                            or any(runs[k] is other for k in straight.get(n, ()))):
                        run["line"] = other["line"]
                        changed = True
                        break
