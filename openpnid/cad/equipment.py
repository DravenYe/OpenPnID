"""Finding equipment bodies: the shapes near an equipment tag that may be its
outline, offered as candidate boxes for a person to confirm.

Part of `cad_import`, which is where the rest of the code reads it from.
"""
from __future__ import annotations

import math
import re

from .base import OFF_PAGE, SHEET_REF_BESIDE, EQUIPMENT_NAMES, EQUIPMENT_TAG, OUTLINE_BODY, OUTLINE_BODY_THIN, OUTLINE_COLUMN, OUTLINE_LOOKS, OUTLINE_NEAR, OUTLINE_SMALL, _boxes_touch, _dist, _joined, _names_a_group
from .sheet import equipment_code
from .tables import equipment_class, listed_name


class _Equipment:

    def _shapes(self) -> list[tuple]:
        """Outlines worth offering as equipment: curved ends together with the
        straight sides that leave them in pairs. A single line leaving a curve
        is a pipe on a nozzle; shells, tubes and vessel walls come at least two
        of a length."""
        arcs, groups = list(self.arcs), []
        while arcs:
            group, arcs = [arcs[0]], arcs[1:]
            grew = True
            while grew:
                grew = False
                for a in list(arcs):
                    if any(_dist(p, q) <= 2.0 or _boxes_touch(a[2], g[2])
                           for g in group for p in a[:2] for q in g[:2]):
                        group.append(a)
                        arcs.remove(a)
                        grew = True
            groups.append(group)
        out = []
        for group in groups:
            box = [min(g[2][0] for g in group), min(g[2][1] for g in group),
                   max(g[2][2] for g in group), max(g[2][3] for g in group)]
            if box[2] - box[0] < 6 and box[3] - box[1] < 6:
                continue            # a bend or a small symbol, not a body
            ends = [p for g in group for p in g[:2]]
            done: set[int] = set()
            for _ in range(3):      # shell, then channel, then what closes it
                sides: dict[tuple, list] = {}
                for k, seg in enumerate(self.segments):
                    if k not in done and any(_dist(p, q) <= 1.0 for p in seg for q in ends):
                        level = abs(seg[0][1] - seg[1][1]) < 0.3
                        sides.setdefault((level, round(_dist(*seg))), []).append(k)
                pairs = [ks for ks in sides.values() if len(ks) >= 2]
                if not pairs:
                    break
                for ks in pairs:
                    for k in ks:
                        done.add(k)
                        for p in self.segments[k]:
                            ends.append(p)
                            box = [min(box[0], p[0]), min(box[1], p[1]),
                                   max(box[2], p[0]), max(box[3], p[1])]
            out.append(box)
        # A vessel's two heads are two curves with its walls between them: the
        # same width, one above the other.
        merged: list[list] = []
        for box in sorted(out, key=lambda b: b[1]):
            for other in merged:
                if abs(box[0] - other[0]) <= 3 and abs(box[2] - other[2]) <= 3 \
                        and box[1] - other[3] <= 150:
                    other[:] = [min(box[0], other[0]), min(box[1], other[1]),
                                max(box[2], other[2]), max(box[3], other[3])]
                    break
            else:
                merged.append(list(box))
        found = [("curve", [tuple(b) for b in merged]), ("box", self._rectangles()),
                 ("coil", self._zigzags()), ("wheel", self._wheels())]
        self._shape_kinds = [kind for kind, boxes in found for _ in boxes]
        return [b for _, boxes in found for b in boxes]

    def _zigzags(self) -> list[tuple]:
        """Coils: slanted lines end to end, turning back on themselves."""
        slanted = [s for s in self.segments if _dist(*s) >= 6
                   and abs(s[0][0] - s[1][0]) > 1 and abs(s[0][1] - s[1][1]) > 1]
        groups: list[list] = []
        for seg in slanted:
            touching = [g for g in groups if any(
                _dist(p, q) <= 1.0 for other in g for p in other for q in seg)]
            merged = [seg]
            for g in touching:
                merged += g
                groups.remove(g)
            groups.append(merged)
        out = []
        for group in groups:
            if len(group) >= 2:
                xs = [p[0] for seg in group for p in seg]
                ys = [p[1] for seg in group for p in seg]
                out.append((min(xs), min(ys), max(xs), max(ys)))
        return out

    def _wheels(self) -> list[tuple]:
        """Fans and pumps: a circle too big for a balloon's stem, with another
        inside it or with nothing written in it."""
        big = [(c, r) for c, r in self.circles if r >= 3]
        # Drawn as a plain circle, a pump is told from an instrument balloon by
        # what is written in it: a balloon always says what it measures.
        written = [s[1] for _, s in self.texts]
        return [(c[0] - r, c[1] - r, c[0] + r, c[1] + r) for c, r in big
                if any(_dist(c, o) <= 1 and q < r for o, q in self.circles)
                or not any(_dist(c, t) < r for t in written)]

    def _rectangles(self) -> list[tuple]:
        """Bodies drawn in straight lines only: two lines of one span facing each
        other with sides between them. Thin ones are the off-page tables and the
        like, so a body has some size both ways."""
        # A pipe meeting a side cuts it in two: put the pieces back together.
        flat = [s for s in _joined(self.segments, 1) if _dist(*s) >= 8]
        tall = [s for s in _joined(self.segments, 0) if _dist(*s) >= 8]

        def reach(x, low, high) -> bool:
            return any(abs(s[0][0] - x) <= 1.5
                       and min(s[0][1], s[1][1]) <= low + 1.5
                       and max(s[0][1], s[1][1]) >= high - 1.5 for s in tall)

        out = []
        for i, a in enumerate(flat):
            left, right = sorted(p[0] for p in a)
            for b in flat[i + 1:]:
                x0, x1 = sorted(p[0] for p in b)
                low, high = sorted((a[0][1], b[0][1]))
                # 3 either way: an open tank's lid overhangs its walls a little.
                if abs(left - x0) <= 3 and abs(right - x1) <= 3 and 8 <= high - low <= 90 \
                        and right - left <= 90 \
                        and (reach(left, low, high) or reach(x0, low, high)) \
                        and (reach(right, low, high) or reach(x1, low, high)):
                    out.append((min(left, x0), low, max(right, x1), high))
        return out

    def _outlines(self, tags: list[str]) -> dict[str, dict]:
        """A shape for each equipment tag, or the rectangle it is written in.
        Only ever a suggestion: a person still says yes.

        Near the tag first. Failing that, straight above or below it: many sets
        list their equipment in a row along the top or bottom of the sheet, each
        name over its own column. One body is one piece of equipment, so a shape
        goes to the closest tag; a tag with nothing that fits gets no box rather
        than somebody else's."""
        out: dict[str, dict] = {}
        options = []
        tags = list(dict.fromkeys(tags))
        for tag in tags:
            name = self.codes.get(equipment_code(tag))
            # The equipment table says what this one is; the legend only what
            # its letters usually stand for.
            listed = equipment_class(listed_name(self._listed(), tag))
            if not listed and name not in EQUIPMENT_NAMES and not tag.startswith(EQUIPMENT_TAG):
                continue
            if _names_a_group(tag, tags):
                continue        # P-101 beside P-101A and P-101B: the pair's name
            cls = listed or EQUIPMENT_NAMES.get(name)
            spots = [s[1] for value, s in self.texts if value == tag]
            if spots and all(self._on_off_page(spot) for spot in spots):
                continue        # written in an off-page box: it is on another sheet
            cell = next((c for c in map(self._cell_round, spots) if c), None)
            if cell:
                out[tag] = {"box": [round(v, 1) for v in cell], "class": cls}
                continue
            for spot in spots:
                column = []
                for k, shape in enumerate(self._shape_list):
                    dx = max(shape[0] - spot[0], 0, spot[0] - shape[2])
                    dy = max(shape[1] - spot[1], 0, spot[1] - shape[3])
                    gap = math.hypot(dx, dy)
                    if gap <= OUTLINE_NEAR:
                        # A box with other writing in it is a table, a station,
                        # a class break: something with a name of its own.
                        if not self._names_other(shape, tag) and not self._labelled(k, tag):
                            options.append((gap, tag, k, cls))
                    # The body can be anywhere up the column: a name along the
                    # bottom edge for an exchanger drawn in the top half.
                    elif dx <= OUTLINE_COLUMN:
                        column.append((dy, dx, k))
                # Far off, only the first thing down the column can be it, and it
                # has to look like the kind of thing named: a coil is no vessel, a
                # vessel head no furnace, a fitting-sized box no drum.
                if column and not any(o[1] == tag and o[0] <= OUTLINE_NEAR for o in options):
                    dy, dx, k = min(column)
                    shape = self._shape_list[k]
                    w, h = shape[2] - shape[0], shape[3] - shape[1]
                    # A thin box is an internal or a fitting; a vessel with heads
                    # may be drawn as thin as it likes.
                    big = max(w, h) >= OUTLINE_BODY and (
                        min(w, h) >= OUTLINE_BODY_THIN or self._shape_kinds[k] != "box")
                    if self._shape_kinds[k] in OUTLINE_LOOKS.get(cls, ()) \
                            and (big or cls in OUTLINE_SMALL) \
                            and not self._names_other(shape, tag) and not self._labelled(k, tag) \
                            and not (cls in OUTLINE_SMALL and self._shape_kinds[k] == "box"
                                     and self._written_in(shape, tag)):
                        options.append((OUTLINE_NEAR + 3 * dx + 0.1 * dy, tag, k, cls))
        taken: set[int] = set()
        for cost, tag, k, cls in sorted(options, key=lambda o: o[0]):
            # Written on the body itself it is that body's, whoever else is near.
            if tag in out or (k in taken and cost > 0):
                continue
            out[tag] = {"box": [round(v, 1) for v in self._shape_list[k]], "class": cls}
            taken.add(k)
        return out

    def _on_off_page(self, spot) -> bool:
        """Is this writing a reference to another sheet? Inside an off-page box,
        or written with a sheet number beside it ("V6010 00/17"), a tag names
        where the line goes: equipment drawn on another sheet."""
        if any(sym.cls == OFF_PAGE and sym.box[0] - 1 <= spot[0] <= sym.box[2] + 1
               and sym.box[1] - 1 <= spot[1] <= sym.box[3] + 1 for sym in self.symbols):
            return True
        if not self.m.sheet_ref:
            return False
        sheet = re.compile(self.m.sheet_ref)
        return any(sheet.match(value) and any(_dist(spot, q) <= SHEET_REF_BESIDE for q in where)
                   for value, where in self.texts)

    def _written_in(self, box, tag: str) -> bool:
        """Is anything but this tag written inside the outline? A pump's box far
        from its name has to be empty: an orifice's box says RO in it."""
        return any(value != tag
                   and any(box[0] <= q[0] <= box[2] and box[1] <= q[1] <= box[3] for q in s)
                   for value, s in self.texts)

    def _labelled(self, k: int, tag: str) -> bool:
        """Is this outline something with a name of its own written in it? A box
        that says 软管站 or 便携泵 in words is a station or a note; sizes and
        line numbers inside a vessel's box are only drawn across it. A coil with
        anything in it is the cross of a class break, not a coil."""
        box, kind = self._shape_list[k], self._shape_kinds[k]
        if kind not in ("box", "coil"):
            return False
        return any(value != tag and (kind == "coil" or not value.isascii())
                   and any(box[0] <= q[0] <= box[2] and box[1] <= q[1] <= box[3] for q in s)
                   for value, s in self.texts)

    def _names_other(self, box, tag: str) -> bool:
        """Is another equipment tag written inside this outline?"""
        pattern = re.compile(self.m.tag_pattern)
        return any(value != tag and pattern.match(value)
                   and any(box[0] <= q[0] <= box[2] and box[1] <= q[1] <= box[3] for q in s)
                   for value, s in self.texts)

    def _cell_round(self, spot) -> tuple | None:
        """The rectangle a piece of writing sits in: two lines of the same span
        above and below it. Sides often stop short where a pipe meets them."""
        x, y = spot
        rows = [s for s in self.segments if abs(s[0][1] - s[1][1]) < 0.2
                and min(s[0][0], s[1][0]) <= x <= max(s[0][0], s[1][0])]
        ups = [s for s in rows if 0 < s[0][1] - y <= 30]
        downs = [s for s in rows if 0 < y - s[0][1] <= 30]
        if not ups or not downs:
            return None
        up = min(ups, key=lambda s: s[0][1])
        down = max(downs, key=lambda s: s[0][1])

        def whole(line) -> list[float]:
            """A pipe meeting the line splits it: take the pieces back together."""
            level = line[0][1]
            left, right = sorted(p[0] for p in line)
            pieces = [sorted(p[0] for p in s) for s in self.segments
                      if abs(s[0][1] - level) < 0.2 and abs(s[1][1] - level) < 0.2]
            grew = True
            while grew:
                grew = False
                for a, b in pieces:
                    if a < left <= b + 0.5 or a - 0.5 <= right < b:
                        left, right = min(left, a), max(right, b)
                        grew = True
            return [left, right]

        span = whole(up)
        if any(abs(a - b) > 1.5 for a, b in zip(span, whole(down))) or span[1] - span[0] > 60:
            return None
        return span[0], down[0][1], span[1], up[0][1]
