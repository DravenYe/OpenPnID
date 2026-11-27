"""Telling the symbols apart: blocks read from the legend, bowties, spectacle
blinds, reducers, flanges, leaders and off-page connectors, and what is left as
a loose symbol nobody could name.

Part of `cad_import`, which is where the rest of the code reads it from.
"""
from __future__ import annotations

import math
import re

from .base import LEGEND_ACTUATED, OFF_PAGE, _Symbol, _at, _dist, _project, _ref
from .sheet import legend_doc, read_legend


class _Symbols:

    def _legend_symbols(self) -> None:
        """Find the legend's symbols among the loose lines, turned or mirrored.

        A symbol counts when nearly all of its length lies along lines on the
        sheet. A bare line through the same spot does not make one, since the
        strokes that make the shape have to be there too."""
        if not self.m.legend:
            return
        symbols, self.codes, self.fluids = read_legend(legend_doc(self.path, self.m, self.doc),
                                                       self.m.legend)
        slack = 0.4

        def lies_on_sheet(a, b) -> bool:
            for p, q in self.segments:
                if max(a[0], b[0]) < min(p[0], q[0]) - slack \
                        or min(a[0], b[0]) > max(p[0], q[0]) + slack \
                        or max(a[1], b[1]) < min(p[1], q[1]) - slack \
                        or min(a[1], b[1]) > max(p[1], q[1]) + slack:
                    continue
                if all(_dist(r, _at(p, q, min(1.0, max(0.0, _project(r, p, q)[0])))) <= slack
                       for r in (a, b)):
                    return True
            return False

        def placed(lines, turn: int, mirror: int) -> list:
            cos, sin = {0: (1, 0), 90: (0, 1), 180: (-1, 0), 270: (0, -1)}[turn]
            return [tuple((mirror * x * cos - y * sin, mirror * x * sin + y * cos)
                          for x, y in line) for line in lines]

        def round_found(centre, sx, sy, dx, dy, turn, mirror) -> bool:
            """A circle the symbol draws has to be there too, loose or a balloon."""
            (x, y), = placed([(centre,)], turn, mirror)[0]
            spot = (x * sx + dx, y * sy + dy)
            return any(_dist(spot, c) <= r + 2 for c, r in self.circles) or any(
                b[0] - 2 <= spot[0] <= b[2] + 2 and b[1] - 2 <= spot[1] <= b[3] + 2
                for b in self.balloons)

        for symbol in symbols:
            found: list[tuple] = []
            for turn in (0, 90, 180, 270):
                for mirror in (1, -1):
                    lines = placed(symbol["lines"], turn, mirror)
                    # A sheet draws a symbol stretched a little from its legend.
                    # A slanted stroke gives the stretch both ways; without one
                    # the size has to be the legend's own.
                    slanted = [line for line in lines if abs(line[0][0] - line[1][0]) > 0.3
                               and abs(line[0][1] - line[1][1]) > 0.3]
                    first = max(slanted or lines, key=lambda line: _dist(*line))
                    fx, fy = first[1][0] - first[0][0], first[1][1] - first[0][1]
                    for seg in list(self.segments):
                        for p, q in ((seg[0], seg[1]), (seg[1], seg[0])):
                            gx, gy = q[0] - p[0], q[1] - p[1]
                            if slanted:
                                if abs(gx) < 0.2 or abs(gy) < 0.2:
                                    continue
                                sx, sy = gx / fx, gy / fy
                            else:
                                sx = sy = 1.0
                                if math.hypot(gx - fx, gy - fy) > slack:
                                    continue
                            if not (0.85 <= sx <= 1.5 and 0.85 <= sy <= 1.5):
                                continue
                            dx, dy = p[0] - first[0][0] * sx, p[1] - first[0][1] * sy
                            there = [((a[0] * sx + dx, a[1] * sy + dy),
                                      (b[0] * sx + dx, b[1] * sy + dy)) for a, b in lines]
                            hit = sum(_dist(*line) for line in there if lies_on_sheet(*line))
                            # A short symbol differs from its neighbour by one
                            # stroke, so every stroke has to be there. A long one
                            # is drawn with some freedom, spring caps most of all.
                            need = 1.0 if len(there) <= 6 else 0.8
                            if hit >= sum(_dist(*line) for line in there) * need - 0.01 \
                                    and all(round_found(c, sx, sy, dx, dy, turn, mirror)
                                            for c in symbol["rounds"]):
                                found += self._legend_found(symbol, there)
                                break
            # Only now: two valves back to back share a side, and taking the
            # first one's lines at once would leave the second incomplete.
            self.segments = [seg for seg in self.segments if not any(
                all(b[0] - 0.3 <= p[0] <= b[2] + 0.3 and b[1] - 0.3 <= p[1] <= b[3] + 0.3
                    for p in seg) for b in found)]

    def _legend_found(self, symbol: dict, there: list) -> list[tuple]:
        xs = [p[0] for line in there for p in line]
        ys = [p[1] for line in there for p in line]
        box = (min(xs), min(ys), max(xs), max(ys))
        centre = ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
        if any(s.box[0] <= centre[0] <= s.box[2] and s.box[1] <= centre[1] <= s.box[3]
               for s in self.symbols):
            return []               # the same one, found from another turn
        caption, cls = symbol["caption"], symbol["cls"]
        powered = caption in LEGEND_ACTUATED
        if cls == "SwingCheckValve":
            # A disc on a spindle looks the same from the outside. A check valve
            # has nothing at its centre: no pivot circle, no stem to an actuator.
            pivot = any(_dist(centre, c) <= 2 for c, _ in self.circles)
            stem = any(_dist(*seg) >= 2 and min(_dist(p, centre) for p in seg) <= 1.0
                       for seg in self.segments)
            if pivot or stem:
                caption, cls, powered = "蝶阀（有阀轴或执行杆）", "ButterflyValve", stem
        self.report.from_legend[caption] = self.report.from_legend.get(caption, 0) + 1
        self.symbols.append(_Symbol(box, cls, None, _ref("sym", centre),
                                    caption=caption, powered=powered))
        return [box]

    def _reducers(self) -> None:
        """A trapezoid: two equal slanted sides, closing in from a wide end to a
        narrow one. The pipe is cut at it, so without this the line stops there."""
        if not self.m.reducer:
            return
        sides = [s for s in self.segments if 3 <= _dist(*s) <= 16
                 and abs(s[0][0] - s[1][0]) > 0.3 and abs(s[0][1] - s[1][1]) > 0.3]
        found = []
        for i, s in enumerate(sides):
            for t in sides[i + 1:]:
                if abs(_dist(*s) - _dist(*t)) > 0.5:
                    continue
                for a, b in ((t[0], t[1]), (t[1], t[0])):
                    wide, narrow = _dist(s[0], a), _dist(s[1], b)
                    big, small = max(wide, narrow), min(wide, narrow)
                    if not (2.0 <= small < big <= 24):
                        continue
                    # The two ends are parallel, and the sides mirror each other.
                    ex, ey = a[0] - s[0][0], a[1] - s[0][1]
                    fx, fy = b[0] - s[1][0], b[1] - s[1][1]
                    if abs(ex * fy - ey * fx) > 0.1 * wide * narrow or ex * fx + ey * fy <= 0:
                        continue
                    m1, m2 = _at(s[0], a, 0.5), _at(s[1], b, 0.5)
                    axis = (m2[0] - m1[0], m2[1] - m1[1])
                    if abs(axis[0] * ex + axis[1] * ey) > 0.1 * math.hypot(*axis) * wide:
                        continue
                    corners = [s[0], s[1], a, b]
                    found.append((min(p[0] for p in corners), min(p[1] for p in corners),
                                  max(p[0] for p in corners), max(p[1] for p in corners)))
                    break
        for box in found:
            centre = ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
            if any(s.box[0] <= centre[0] <= s.box[2] and s.box[1] <= centre[1] <= s.box[3]
                   for s in self.symbols):
                continue
            self.segments = [seg for seg in self.segments if not all(
                box[0] - 0.3 <= p[0] <= box[2] + 0.3 and box[1] - 0.3 <= p[1] <= box[3] + 0.3
                for p in seg)]
            self.symbols.append(_Symbol(box, self.m.reducer, None, _ref("sym", centre),
                                        caption="大小头"))
            self.report.reducers += 1

    def _hatching(self) -> None:
        """Lines wholly inside a circle shade it. Crossing each other they look
        like tiny valves, and they are nothing to do with the pipe."""
        round_ = [c for c in self.circles if c[1] >= 0.5]
        self.segments = [seg for seg in self.segments if not any(
            _dist(seg[0], c) <= r + 0.15 and _dist(seg[1], c) <= r + 0.15
            for c, r in round_)]

    def _spectacles(self) -> None:
        """Spectacle blinds: a pipe broken by two flanges, and between them the
        stem of two touching discs. Without this the pipe just stops there,
        and a blind is the one thing an isolation most needs to find."""
        if not self.m.spectacle:
            return
        discs = [c for c in self.circles if c[1] >= 1.0]
        pairs = [(a, b) for i, a in enumerate(discs) for b in discs[i + 1:]
                 if abs(_dist(a[0], b[0]) - a[1] - b[1]) <= 0.5]
        for a, b in pairs:
            stems = [seg for seg in self.segments if _dist(*seg) >= 2 and any(
                abs(_dist(p, c) - r) <= 0.5 for p in seg for c, r in (a, b))]
            spot = _at(a[0], b[0], 0.5)
            ref = _ref("sym", spot)
            if not stems:
                self.report.ask("loose_symbol", ref, "像 8 字盲板，但找不到它的手柄")
                continue
            stem = stems[0]
            run = _dist(*stem)
            ux, uy = (stem[1][0] - stem[0][0]) / run, (stem[1][1] - stem[0][1]) / run
            sides: dict[int, tuple] = {}
            near = []
            for seg in self.segments:
                if seg is stem or abs((seg[1][0] - seg[0][0]) * uy
                                      - (seg[1][1] - seg[0][1]) * ux) > 0.05 * _dist(*seg):
                    continue
                off = (seg[0][0] - stem[0][0]) * uy - (seg[0][1] - stem[0][1]) * ux
                along = sorted(((p[0] - stem[0][0]) * ux + (p[1] - stem[0][1]) * uy)
                               for p in seg)
                if 0.5 <= abs(off) <= 6 and along[0] < run and along[1] > 0:
                    near.append((off, along, seg))
                    side = 1 if off > 0 else -1
                    if side not in sides or abs(off) < abs(sides[side][0]):
                        sides[side] = (off, along, seg)
            # A flange the pipe runs into is often drawn as two halves, one each
            # side of where the pipe meets it. One flange, so both halves go.
            pieces = {side: [n for n in near if abs(n[0] - off) <= 0.1]
                      for side, (off, _, _) in sides.items()}
            sides = {side: (off, [min(p[1][0] for p in pieces[side]),
                                  max(p[1][1] for p in pieces[side])], seg)
                     for side, (off, _, seg) in sides.items()}
            if len(sides) < 2:
                self.report.ask("loose_symbol", ref, "像 8 字盲板，但两边的法兰对不上")
                continue
            short = min(sides.values(), key=lambda s: s[1][1] - s[1][0])
            mid, half = sum(short[1]) / 2, min((short[1][1] - short[1][0]) / 2, 2.6)
            corners = [(stem[0][0] + ux * t + uy * off, stem[0][1] + uy * t - ux * off)
                       for t in (mid - half, mid + half)
                       for off in (sides[1][0], sides[-1][0])]
            box = (min(p[0] for p in corners), min(p[1] for p in corners),
                   max(p[0] for p in corners), max(p[1] for p in corners))
            # A blind bolted straight onto a valve shares its flange with the
            # valve's end line. Taking that line would leave a bowtie with one
            # end open — no valve, and the pipe silently broken there.
            gone = [stem] + [p[2] for side in pieces for p in pieces[side]
                             if _dist(*p[2]) <= 8 and not self._closes_bowtie(p[2])]
            self.segments = [seg for seg in self.segments
                             if not any(seg is g for g in gone)]
            self.symbols.append(_Symbol(box, self.m.spectacle, None,
                                        _ref("sym", ((box[0] + box[2]) / 2,
                                                     (box[1] + box[3]) / 2))))

    def _closes_bowtie(self, seg) -> bool:
        """Does a slanted line of a bowtie's size end on this one's end?"""
        size = self.m.bowtie_size
        for other in self.segments:
            run = _dist(*other)
            if other is seg or not size / 5 <= run <= size \
                    or not 0.15 < abs(other[0][0] - other[1][0]) / run < 0.99:
                continue
            # The valve's own end line meets its slanted lines exactly. A flange
            # drawn over it, a little longer, comes close but is not one.
            if any(_dist(p, q) <= 0.05 for p in seg for q in other):
                return True
        return False

    def _bowties(self) -> None:
        """Find valves drawn as lines: two equal diagonals crossing at their
        middles, closed by two short lines at the ends. Everything in that
        shape comes out of the pipes; what is left runs through the valve."""
        size = self.m.bowtie_size

        def slanted(seg) -> bool:
            run = _dist(*seg)
            return size / 5 <= run <= size and 0.15 < abs(seg[0][0] - seg[1][0]) / run < 0.99

        def closed(a, b) -> bool:
            """Straight lines run between these two ends. A pipe meeting the
            middle of the valve often splits that side in two."""
            gap = _dist(a, b)
            if gap < 0.5:
                return False
            covered = 0.0
            for p, q in self.segments:
                if not (min(p[0], q[0]) <= max(a[0], b[0]) + 0.3
                        and max(p[0], q[0]) >= min(a[0], b[0]) - 0.3):
                    continue
                t1, f1 = _project(p, a, b)
                t2, f2 = _project(q, a, b)
                if (_dist(p, f1) < 0.3 and _dist(q, f2) < 0.3
                        and -0.1 <= t1 <= 1.1 and -0.1 <= t2 <= 1.1):
                    covered += _dist(p, q)
            return covered >= gap * 0.8

        diagonals = [seg for seg in self.segments if slanted(seg)]
        used: set[int] = set()
        found = []
        for i, s in enumerate(diagonals):
            if i in used:
                continue
            for j in range(i + 1, len(diagonals)):
                t = diagonals[j]
                if j in used or abs(_dist(*s) - _dist(*t)) > 0.5:
                    continue
                if _dist(_at(s[0], s[1], 0.5), _at(t[0], t[1], 0.5)) > 0.5:
                    continue
                # Two pairs of ends. Whichever way round, the bowtie is the pair
                # of opposite sides that are both drawn.
                if not ((closed(s[0], t[0]) and closed(s[1], t[1]))
                        or (closed(s[0], t[1]) and closed(s[1], t[0]))):
                    continue
                used |= {i, j}
                found.append((s, t))
                break
        for s, t in found:
            corners = [*s, *t]
            box = (min(p[0] for p in corners), min(p[1] for p in corners),
                   max(p[0] for p in corners), max(p[1] for p in corners))
            self.segments = [seg for seg in self.segments if not all(
                box[0] - 0.2 <= p[0] <= box[2] + 0.2 and box[1] - 0.2 <= p[1] <= box[3] + 0.2
                for p in seg)]
            ref = _ref("sym", ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2))
            if self.m.bowtie is None:
                self.report.ask("loose_symbol", ref, "蝴蝶结形状的阀门，类型待定")
            self.symbols.append(_Symbol(box, self.m.bowtie, None, ref))
        self.report.bowties = len(found)

    def _leaders(self) -> None:
        """A stem from a balloon to the pipe would read as a branch, and the
        balloon end as a pipe going nowhere."""
        def on_balloon(p) -> bool:
            return any(max(b[0] - p[0], p[0] - b[2], b[1] - p[1], p[1] - b[3])
                       <= self.m.tolerance for b in self.balloons)

        kept = []
        for seg in self.segments:
            if _dist(*seg) <= self.m.leader_length and (on_balloon(seg[0]) or on_balloon(seg[1])):
                self.report.leaders += 1
            else:
                kept.append(seg)
        self.segments = kept

    def _flanges(self) -> None:
        """A short bar with a pipe ending at its middle is a flange, not two
        little branches. Two facing each other are a joint, and the pipe goes on
        through it: the bars come out and the two ends are joined. Only a bar
        with both its own ends free counts, so a real tee is left alone."""
        tol = self.m.tolerance
        ends: dict[tuple, list] = {}
        for k, seg in enumerate(self.segments):
            for p in seg:
                ends.setdefault((round(p[0] / tol), round(p[1] / tol)), []).append(k)

        def touching(p, skip: int) -> bool:
            cx, cy = round(p[0] / tol), round(p[1] / tol)
            return any(k != skip and _dist(p, q) <= tol
                       for dx in (-1, 0, 1) for dy in (-1, 0, 1)
                       for k in ends.get((cx + dx, cy + dy), ())
                       for q in self.segments[k])

        bars = []       # (bar index, pipe index, the pipe's end on the bar)
        for k, (a, b) in enumerate(self.segments):
            run = _dist(a, b)
            if not 1.0 <= run <= self.m.tick_length or touching(a, k) or touching(b, k):
                continue
            # A short pipe between two symbols with a branch off its middle looks
            # just like this, and taking it out cuts a real connection.
            if self.attached(a) is not None or self.attached(b) is not None:
                continue
            middle = _at(a, b, 0.5)
            ux, uy = (b[0] - a[0]) / run, (b[1] - a[1]) / run
            reaching = []
            for j, seg in enumerate(self.segments):
                if j == k or _dist(*seg) < 1e-6:
                    continue
                for here, there in ((seg[0], seg[1]), (seg[1], seg[0])):
                    # Square on to the bar, ending within its middle third.
                    if _dist(here, middle) > run / 3 + tol / 2:
                        continue
                    across = abs((there[0] - here[0]) * ux + (there[1] - here[1]) * uy)
                    if across <= 0.1 * _dist(here, there):
                        reaching.append((_dist(here, middle), j, here))
            if reaching:        # the pipe of the bar opposite can be in reach too
                _, j, here = min(reaching)
                bars.append((k, j, here, middle))
        drop: set[int] = set()
        bridges = []
        used: set[int] = set()
        for n, (k, _, here, middle) in enumerate(bars):
            drop.add(k)
            if n in used:
                continue
            for m, (k2, _, there, other) in enumerate(bars):
                if m == n or k2 == k or m in used:
                    continue
                if _dist(middle, other) <= self.m.flange_gap and _dist(here, there) > 0.1:
                    bridges.append([here, there])
                    used |= {n, m}
                    self.report.flanges += 1
                    break
        self.segments = [s for i, s in enumerate(self.segments) if i not in drop] + bridges

    def _class_breaks(self) -> None:
        """A class break is written beside the pipe with a little bracket. Being
        short, solid and touching the pipe, it reads as a branch going nowhere,
        or worse, as a branch joining two lines. A line between two symbols is
        pipe whatever is written next to it."""
        if not self.m.spec_pattern:
            return
        wanted = re.compile(self.m.spec_pattern)
        marks = [b for value, b in self.text_boxes if wanted.match(value)]
        pad = 3.0

        def in_mark(p) -> bool:
            return any(b[0] - pad <= p[0] <= b[2] + pad and b[1] - pad <= p[1] <= b[3] + pad
                       for b in marks)

        self.segments = [seg for seg in self.segments
                         if not (_dist(*seg) <= 20 and in_mark(seg[0]) and in_mark(seg[1])
                                 and not (self.attached(seg[0]) and self.attached(seg[1])))]

    def _connectors(self) -> None:
        """Off-page boxes: a line stops at a table saying where it goes next."""
        if not self.m.sheet_ref:
            return
        wanted = re.compile(self.m.sheet_ref)
        drawn = self.segments + self.other_lines   # the box may be on any layer
        rows = [s for s in drawn if abs(s[0][1] - s[1][1]) < 0.2]
        cols = [s for s in drawn if abs(s[0][0] - s[1][0]) < 0.2]

        def across(lines, axis, at) -> list[float]:
            """Where lines of this direction pass the position `at`."""
            other = 1 - axis
            return sorted(s[0][axis] for s in lines
                          if min(s[0][other], s[1][other]) - 0.2 <= at
                          <= max(s[0][other], s[1][other]) + 0.2)

        def spanned(lines, axis, low, high) -> list[float]:
            """Where lines of this direction cover low..high, even in pieces."""
            cover: dict[float, float] = {}
            other = 1 - axis
            for s in lines:
                left = max(min(s[0][other], s[1][other]), low)
                right = min(max(s[0][other], s[1][other]), high)
                if right > left:
                    key = round(s[0][axis], 1)
                    cover[key] = cover.get(key, 0.0) + right - left
            return sorted(k for k, v in cover.items() if v >= (high - low) * 0.9)

        def grow(lines, walls, axis, low, high, span, reach):
            """Move both edges out over the neighbouring cells of this table.
            A wall has to run on to the next edge, or that is another table
            that happens to stand close by."""
            def joined(a, b) -> bool:
                return any(abs(w - edge) <= 0.5 for w in spanned(walls, 1 - axis, a, b)
                           for edge in span)

            edges = spanned(lines, axis, *span)
            for edge in edges:
                if high < edge <= high + reach and joined(high, edge):
                    high = edge
            for edge in reversed(edges):
                if low - reach <= edge < low and joined(edge, low):
                    low = edge
            return low, high

        def says_where(text: str) -> bool:
            return text[0] in "至去到自" or text.endswith("来")

        boxes = set()
        for value, spots in self.texts:
            if not value or not (wanted.match(value) or says_where(value)):
                continue
            x, y = spots[1]
            ups = [v for v in across(rows, 1, x) if v > y]
            downs = [v for v in across(rows, 1, x) if v < y]
            lefts = [v for v in across(cols, 0, y) if v < x]
            rights = [v for v in across(cols, 0, y) if v > x]
            if not (ups and downs and lefts and rights):
                continue
            low, high, left, right = downs[-1], ups[0], lefts[-1], rights[0]
            thin = min(high - low, right - left)
            if thin > 12 or max(high - low, right - left) > 80:
                continue
            if high - low <= right - left:      # rows of text, zone at the side
                low, high = grow(rows, cols, 1, low, high, (left, right), thin * 1.5)
                left, right = grow(cols, rows, 0, left, right, (low, high), thin * 2.0)
            else:                               # the same table stood on end
                left, right = grow(cols, rows, 0, left, right, (low, high), thin * 1.5)
                low, high = grow(rows, cols, 1, low, high, (left, right), thin * 2.0)
            boxes.add((left, low, right, high))
        # Started from two different cells, the same table can come out twice.
        merged: list[list] = []
        for box in sorted(boxes):
            for other in merged:
                if box[0] < other[2] and other[0] < box[2] and box[1] < other[3] and other[1] < box[3]:
                    other[:] = [min(box[0], other[0]), min(box[1], other[1]),
                                max(box[2], other[2]), max(box[3], other[3])]
                    break
            else:
                merged.append(list(box))
        boxes = merged
        for box in boxes:
            inside = [t for t, spots in self.texts if t and
                      box[0] <= spots[1][0] <= box[2] and box[1] <= spots[1][1] <= box[3]]
            where = next((t for t in inside if says_where(t)), None)
            sheet = next((t for t in inside if wanted.match(t)), None)
            zone = next((t for t in inside if re.fullmatch(r"\d+[A-Z]", t)), None)
            self.segments = [s for s in self.segments if not all(
                box[0] - 0.2 <= p[0] <= box[2] + 0.2 and box[1] - 0.2 <= p[1] <= box[3] + 0.2
                for p in s)]
            ref = _ref("sym", ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2))
            sym = _Symbol(box, OFF_PAGE, None, ref, tag=where or sheet, sheet=(sheet, zone))
            if where:
                sym.leaves = where[0] in "至去到"
            else:
                self.report.ask("connector", ref, f"跨图框 {sheet} 没写流向，先按流出算")
            # “联锁信号来”“停机信号至”：框是信号的，接它的线多半是信号线。
            # 先照管道画——漏一根真管道比多一根假的更糟——由人说了算：
            # 答“是信号线”记进 drop，接它的线不画，框也不上图。
            sym.signal = any("信号" in t for t in inside)
            if sym.signal:
                self.seen.add(ref)
            if sym.signal and ref not in self.fix.get("drop", []):
                self.report.ask("signal_connector", ref,
                                f"跨图框写着“{where or sheet}”，接它的线可能是信号线，先按管道画了")
            self.symbols.append(sym)
        self.report.connectors = len(boxes)

    def _loose_symbols(self, lines: list) -> None:
        """Lines on a symbol layer that touch each other are one lost symbol."""
        groups: list[list] = []
        for line in lines:
            touching = [g for g in groups if any(
                _dist(p, q) <= self.m.tolerance
                for other in g for p in other for q in line)]
            merged = [line]
            for g in touching:
                merged += g
                groups.remove(g)
            groups.append(merged)
        for group in groups:
            xs = [p[0] for line in group for p in line]
            ys = [p[1] for line in group for p in line]
            box = (min(xs), min(ys), max(xs), max(ys))
            ref = _ref("sym", ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2))
            if ref not in self.fix.get("classes", {}):
                self.report.ask("loose_symbol", ref,
                                f"{len(group)} 条散线组成的符号，认不出类型，按未知元件留在线上")
            self.symbols.append(_Symbol(box, None, None, ref))

    def _loose(self, p) -> bool:
        """Not on a symbol. Near one is not the same as on it: a branch can
        leave a short pipe just below a valve, inside the tolerance."""
        sym = self.attached(p)
        return sym is None or sym.gap(p) > 0.3
