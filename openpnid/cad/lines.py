"""Lines into a topology: where they cross, where they meet at a tee, where they
end at a symbol, and the runs of pipe between.

Part of `cad_import`, which is where the rest of the code reads it from.
"""
from __future__ import annotations

import math

from .base import OFF_PAGE, _Symbol, _at, _clip, _dist, _project, _ref


class _Lines:

    def _linked(self) -> None:
        """Two loose ends somebody said are one pipe: a reducer, an orifice or
        some other small thing stands between them that nothing here reads."""
        tol = self.m.tolerance

        def spot(ref: str):
            x, y = ref.split("@")[1].split(",")
            return float(x), float(y)

        for pair in self.fix.get("links", []):
            a, b = spot(pair[0]), spot(pair[1])
            if all(any(_dist(p, q) <= tol for seg in self.segments for q in seg) for p in (a, b)):
                self.segments.append([a, b])
                self.seen.update(pair)

    def _crossings(self) -> None:
        """Where two pipes cross without joining, one is drawn broken around the
        other. Left alone, both broken ends read as branches of the line they
        stop at: a connection that is not there, and a line cut in two. Two ends
        facing each other across a line are one pipe going over it."""
        tol = self.m.tolerance

        def free_end(k: int, i: int) -> bool:
            p = self.segments[k][i]
            return self.attached(p) is None and not any(
                j != k and _dist(p, q) <= tol for j, seg in enumerate(self.segments) for q in seg)

        ends = [(k, i) for k in range(len(self.segments)) for i in (0, 1) if free_end(k, i)]
        joined: dict[int, list] = {}
        taken: set[int] = set()
        for n, (k, i) in enumerate(ends):
            p, far = self.segments[k][i], self.segments[k][1 - i]
            run = _dist(p, far)
            if k in taken or run < 1e-6:
                continue
            ux, uy = (p[0] - far[0]) / run, (p[1] - far[1]) / run
            for m, j in ends[n + 1:]:
                q, other = self.segments[m][j], self.segments[m][1 - j]
                gap = _dist(p, q)
                if m == k or m in taken or not 0.5 <= gap <= self.m.near_miss:
                    continue
                along = (q[0] - p[0]) * ux + (q[1] - p[1]) * uy
                back = _dist(q, other) or 1.0
                facing = ((q[0] - other[0]) * ux + (q[1] - other[1]) * uy) / back
                if along < gap * 0.99 or facing > -0.99:
                    continue
                # Something has to run through the gap, or it is just a gap.
                mid = _at(p, q, 0.5)
                # And both ends stand off it: an end that reaches it is a branch.
                def off(r, a, b) -> float:
                    return _dist(r, _at(a, b, min(1.0, max(0.0, _project(r, a, b)[0]))))

                over = any(c != k and c != m and off(mid, a, b) <= gap / 2 + 0.5
                           and off(p, a, b) >= 0.5 and off(q, a, b) >= 0.5
                           and abs((b[0] - a[0]) * ux + (b[1] - a[1]) * uy) <= 0.1 * _dist(a, b)
                           for c, (a, b) in enumerate(self.segments) if _dist(a, b) > gap)
                if over:
                    joined[k] = [far, other]
                    taken |= {k, m}
                    self.over.append((mid, gap / 2 + tol))
                    break
        self.segments = [seg for k, seg in enumerate(self.segments)
                         if k not in taken] + list(joined.values())

    # -- pipes to a graph ----------------------------------------------------
    def cut_at_symbols(self) -> None:
        """A valve drawn on top of an unbroken line sits in that line."""
        for sym in self.symbols:
            if not sym.inline:
                continue
            kept = []
            for a, b in self.segments:
                span = _clip(a, b, sym.box)
                if span is None or span[1] - span[0] < 1e-9 \
                        or (span[0] <= 0 and span[1] >= 1):
                    kept.append([a, b])
                    continue
                if span[0] > 0:
                    kept.append([a, _at(a, b, span[0])])
                if span[1] < 1:
                    kept.append([_at(a, b, span[1]), b])
            self.segments = kept

    def attached(self, p) -> _Symbol | None:
        # Somebody looked at this one and said the line does reach it.
        joined = _ref("open", p) in self.fix.get("join", [])
        if joined:
            self.seen.add(_ref("open", p))
        reach = self.m.near_miss if joined else self.m.tolerance
        near = [(s.gap(p), not s.inline, i) for i, s in enumerate(self.symbols)
                if s.gap(p) <= reach]
        return self.symbols[min(near)[2]] if near else None

    def split_tees(self) -> None:
        """An end landing on the middle of another line is a branch there.

        One pass: every cut a line needs is collected first. Starting over after
        each cut takes minutes on a real sheet with a thousand lines.
        """
        free = [p for seg in self.segments for p in seg if self._loose(p)]
        tol = self.m.tolerance
        split = []
        through = self._joined_crossings()
        for n, (a, b) in enumerate(self.segments):
            left, right = min(a[0], b[0]) - tol, max(a[0], b[0]) + tol
            low, high = min(a[1], b[1]) - tol, max(a[1], b[1]) + tol
            cuts = []
            for p in free:
                if not (left <= p[0] <= right and low <= p[1] <= high):
                    continue
                t, foot = _project(p, a, b)
                if (0 < t < 1 and _dist(p, foot) <= tol
                        and min(_dist(foot, a), _dist(foot, b)) > tol
                        and not any(_dist(foot, mid) <= reach and _project(mid, a, b)[0] > 0
                                    and _dist(mid, _project(mid, a, b)[1]) <= 0.5
                                    for mid, reach in self.over)):
                    cuts.append((t, foot))
            cuts += through.get(n, [])
            points = [a, *[foot for _, foot in sorted(cuts)], b]
            split += [[p, q] for p, q in zip(points, points[1:]) if _dist(p, q) > 1e-6]
        self.segments = split

    def _joined_crossings(self) -> dict[int, list]:
        """Where a set draws real crossings broken, an unbroken one is a question.
        Joined by mistake it makes an energy path that is not there, and left
        apart it loses one that is, so nobody here gets to guess."""
        if not self.m.broken_crossings:
            return {}
        out: dict[int, list] = {}
        tol = self.m.tolerance
        for i, (a, b) in enumerate(self.segments):
            for j in range(i + 1, len(self.segments)):
                c, d = self.segments[j]
                if max(a[0], b[0]) < min(c[0], d[0]) or max(c[0], d[0]) < min(a[0], b[0]) \
                        or max(a[1], b[1]) < min(c[1], d[1]) or max(c[1], d[1]) < min(a[1], b[1]):
                    continue
                ex, ey, fx, fy = b[0] - a[0], b[1] - a[1], d[0] - c[0], d[1] - c[1]
                det = ex * fy - ey * fx
                if abs(det) < 1e-9:
                    continue
                t = ((c[0] - a[0]) * fy - (c[1] - a[1]) * fx) / det
                u = ((c[0] - a[0]) * ey - (c[1] - a[1]) * ex) / det
                spot = _at(a, b, t)
                if not (0 < t < 1 and 0 < u < 1):
                    continue
                if min(_dist(spot, p) for p in (a, b, c, d)) <= tol:
                    continue        # an end landing there is a tee already
                if any(_dist(spot, mid) <= reach for mid, reach in self.over):
                    continue
                ref = _ref("cross", spot)
                self.seen.add(ref)
                said = self.fix.get("crossings", {}).get(ref)
                if said is None:
                    self.open_crossings.append((ref, spot))
                if said:
                    out.setdefault(i, []).append((t, spot))
                    out.setdefault(j, []).append((u, spot))
        return out

    def vertices(self) -> None:
        """Ends within tolerance of each other are one point of the graph."""
        points = [p for seg in self.segments for p in seg]
        parent = list(range(len(points)))

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        # Only points in the same or a neighbouring grid cell can be that close.
        size = self.m.tolerance or 1.0
        cells: dict[tuple[int, int], list[int]] = {}
        for i, p in enumerate(points):
            cx, cy = int(p[0] // size), int(p[1] // size)
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for j in cells.get((cx + dx, cy + dy), ()):
                        if _dist(p, points[j]) <= self.m.tolerance:
                            parent[find(i)] = find(j)
            cells.setdefault((cx, cy), []).append(i)
        self.vertex_of = [find(i) for i in range(len(points))]
        groups: dict[int, list] = {}
        for i, root in enumerate(self.vertex_of):
            groups.setdefault(root, []).append(points[i])
        self.position: dict[int, tuple[float, float]] = {
            root: (sum(p[0] for p in g) / len(g), sum(p[1] for p in g) / len(g))
            for root, g in groups.items()}
        self.links: dict[int, list[int]] = {}
        for k in range(len(self.segments)):
            for v in (self.vertex_of[2 * k], self.vertex_of[2 * k + 1]):
                self.links.setdefault(v, []).append(k)

    def other(self, k: int, v: int) -> int:
        a, b = self.vertex_of[2 * k], self.vertex_of[2 * k + 1]
        return b if v == a else a

    def runs(self) -> list[dict]:
        """Walk from every place a line stops to the next one."""
        stops = {}
        for v, segs in self.links.items():
            sym = self.attached(self.position[v])
            if sym is not None and (len(segs) < 3 or not self._loose(self.position[v])):
                stops[v] = ("symbol", sym)
            elif len(segs) >= 3:
                stops[v] = ("tee", None)
            elif len(segs) == 1:
                stops[v] = ("open", None)
        walked: set[int] = set()
        out = []
        for start, (kind, sym) in stops.items():
            for first in self.links[start]:
                if first in walked:
                    continue
                walked.add(first)
                points, v, k = [self.position[start]], start, first
                while True:
                    v = self.other(k, v)
                    points.append(self.position[v])
                    if v in stops:
                        break
                    k = next(s for s in self.links[v] if s != k)
                    walked.add(k)
                out.append({"from": (start, *stops[start]),
                            "to": (v, *stops[v]), "points": points})
        return self._shared_ends(out) + self._back_to_back()

    def _shared_ends(self, runs: list[dict]) -> list[dict]:
        """Two pipes ending at one spot of an in-line symbol are not both its
        connection: it has one per side. They meet just outside it, closer than
        the tolerance can tell apart, and go on to the symbol together."""
        spots: dict[tuple, list] = {}
        boxes: dict[int, list] = {}
        for run in runs:
            for key, at in (("from", 0), ("to", -1)):
                end = run[key]
                if end[1] == "symbol" and end[2].cls == OFF_PAGE:
                    boxes.setdefault(id(end[2]), []).append((run, key, at))
                elif end[1] == "symbol" and end[2].inline:
                    p = run["points"][at]
                    spots.setdefault((id(end[2]), round(p[0], 1), round(p[1], 1)), []).append(
                        (run, key, at))
        # An off-page box takes one line, here and in DEXPI. Two reaching it have
        # met just before it, wherever on the box they happen to land.
        for ends in boxes.values():
            if len(ends) >= 2:
                first = ends[0][0]["points"][ends[0][2]]
                spots[(id(ends[0][0][ends[0][1]][2]), round(first[0], 1), round(first[1], 1))] = ends
                for run, _, at in ends[1:]:
                    run["points"] = run["points"] + [first] if at == -1 else [first] + run["points"]
        out = list(runs)
        for (_, x, y), ends in spots.items():
            if len(ends) < 2:
                continue
            sym = ends[0][0][ends[0][1]][2]
            v = max(self.position) + 1
            self.position[v] = (x, y)
            for run, key, _ in ends:
                run[key] = (v, "tee", None)
            # The tee sits on the outline; the last stretch is to the symbol itself.
            out.append({"from": (v, "tee", None), "to": (None, "symbol", sym),
                        "points": [(x, y), sym.centre]})
        return out

    def _back_to_back(self) -> list[dict]:
        """Symbols drawn touching have no pipe between them, and are connected
        all the same. Two valves in one body-to-body pair are the usual case.
        They have to sit on the line each one runs along, so that two valves
        side by side on parallel lines stay apart."""
        out = []
        reach = self.m.tolerance * 2

        def along(sym: _Symbol, flat: bool) -> bool:
            width, height = sym.box[2] - sym.box[0], sym.box[3] - sym.box[1]
            if max(width, height) < 1.3 * min(width, height):
                return True         # about square: says nothing about direction
            return width >= height if flat else height >= width

        pieces = [s for s in self.symbols if s.inline]
        for i, a in enumerate(pieces):
            for b in pieces[i + 1:]:
                if a.cls == OFF_PAGE and b.cls == OFF_PAGE:
                    continue        # two tables stacked: nothing runs between them
                dx = max(a.box[0] - b.box[2], b.box[0] - a.box[2], 0.0)
                dy = max(a.box[1] - b.box[3], b.box[1] - a.box[3], 0.0)
                (ax, ay), (bx, by) = a.centre, b.centre
                flat = abs(ax - bx) >= abs(ay - by)
                aligned = abs(ay - by) <= 1.5 if flat else abs(ax - bx) <= 1.5
                if math.hypot(dx, dy) <= reach and aligned and along(a, flat) and along(b, flat):
                    out.append({"from": (None, "symbol", a), "to": (None, "symbol", b),
                                "points": [a.centre, b.centre]})
        return out

    @staticmethod
    def _straight_through(runs: list[dict]) -> dict[int, list[int]]:
        """Which runs carry straight on from each other at a tee."""
        at: dict[object, list] = {}
        for n, run in enumerate(runs):
            for key, here, there in (("from", 0, 1), ("to", -1, -2)):
                if run[key][1] == "tee":
                    a, b = run["points"][here], run["points"][there]
                    gap = _dist(a, b) or 1.0
                    at.setdefault(run[key][0], []).append(
                        (n, (b[0] - a[0]) / gap, (b[1] - a[1]) / gap))
        out: dict[int, list[int]] = {}
        for legs in at.values():
            for i, (n, ax, ay) in enumerate(legs):
                for m, bx, by in legs[i + 1:]:
                    if ax * bx + ay * by < -0.98:
                        out.setdefault(n, []).append(m)
                        out.setdefault(m, []).append(n)
        return out

    @staticmethod
    def _share_inline(a: dict, b: dict) -> bool:
        ends = [e[2] for e in (a["from"], a["to"]) if e[1] == "symbol" and e[2].inline]
        return any(e[2] in ends for e in (b["from"], b["to"]) if e[1] == "symbol")
