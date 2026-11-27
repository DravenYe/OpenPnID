"""Where a pipe runs: orthogonal, around equipment, and not on top of
another pipe.

One router serves every output — SVG, DXF, PDF and the Proteus CenterLine —
so a pipe runs the same way on the sheet as it does in the exported file.

Three rules, in order of how much they cost:

1. **Never cross a piece of equipment.** A line through a vessel reads as a
   connection that is not there.
2. **Never run collinear on top of another pipe.** Two pipes on one line are
   indistinguishable, and a reader counts one where there are two. This is
   the defect that prompted the router: in the distillation demo the reflux
   line ran 82.5 mm back along the pipe it had just arrived on.
3. Then prefer few bends, then short.

The plain L-route is always the first candidate, so a drawing with nothing
in the way routes exactly as it did before this module existed. That matters
beyond tidiness: routes go into the DEXPI file, so a router that reshuffled
clean drawings would show up as churn in every diff and every MOC review.

Two pipes leaving the *same* port share their first stub, and that overlap
is not a defect — it is a branch, and the tee is the point. Only overlap
between pipes that do not share an endpoint counts.
"""
from __future__ import annotations

from dataclasses import dataclass

Point = tuple[float, float]

# How far outside a box a detour passes. Below about 4 mm the line looks like
# it is touching the equipment at plotting scale.
CLEARANCE = 6.0
# Parallel lanes to try when a route would land on another pipe. 7.5 mm is
# three grid steps: close enough to read as the same run, far enough apart to
# count the lines.
LANES = (7.5, -7.5, 15.0, -15.0, 22.5, -22.5)
# A line that runs exactly along an edge is not inside the box, but on the
# sheet it touches the equipment and reads as connected to it. One grid step
# of tolerance turns grazing into a hit so the router finds real clearance.
GRAZE = 2.5
# Segments shorter than this are stubs; overlapping stubs are not worth a
# detour and are usually two branches off one nozzle.
STUB = 12.0

# Scores. An obstacle outweighs any amount of overlap, and any overlap
# outweighs any number of bends, so the three rules never trade against each
# other — only against their own kind.
HIT_OBSTACLE = 10_000.0
PER_MM_OVERLAP = 20.0
PER_BEND = 60.0
PER_MM_LENGTH = 0.05


@dataclass(frozen=True)
class Obstacle:
    """An axis-aligned box a pipe must not cross, and who owns it."""
    owner: str
    x0: float
    y0: float
    x1: float
    y1: float

    def hit_by(self, a: Point, b: Point) -> bool:
        x0, y0 = self.x0 - GRAZE, self.y0 - GRAZE
        x1, y1 = self.x1 + GRAZE, self.y1 + GRAZE
        if abs(a[1] - b[1]) < 1e-6:                      # horizontal
            return (y0 < a[1] < y1
                    and max(a[0], b[0]) > x0 and min(a[0], b[0]) < x1)
        if abs(a[0] - b[0]) < 1e-6:                      # vertical
            return (x0 < a[0] < x1
                    and max(a[1], b[1]) > y0 and min(a[1], b[1]) < y1)
        return False

    def entered_by(self, a: Point, b: Point) -> bool:
        """Whether the segment goes *inside* the box, not just along it.

        For the item a pipe is connected to. Its nozzle sits on the outline,
        so touching the outline is the connection; only crossing the inside
        is a line drawn through the equipment.
        """
        e = 0.3
        x0, y0, x1, y1 = self.x0 + e, self.y0 + e, self.x1 - e, self.y1 - e
        if abs(a[1] - b[1]) < 1e-6:
            return (y0 < a[1] < y1
                    and max(a[0], b[0]) > x0 and min(a[0], b[0]) < x1)
        if abs(a[0] - b[0]) < 1e-6:
            return (x0 < a[0] < x1
                    and max(a[1], b[1]) > y0 and min(a[1], b[1]) < y1)
        return False

    def exit_along(self, p: Point, u: tuple[int, int]) -> float:
        """How far from p, heading u, until the outline is behind us."""
        if u[0] > 0:
            return max(0.0, self.x1 - p[0])
        if u[0] < 0:
            return max(0.0, p[0] - self.x0)
        if u[1] > 0:
            return max(0.0, self.y1 - p[1])
        return max(0.0, p[1] - self.y0)


# How far a pipe leaves its nozzle, straight out, before it may turn. Three
# grid steps: clear of the outline's graze band and of a detour's clearance.
NOZZLE_STUB = 7.5


def through_own(points: list[Point], box: Obstacle,
                ends: list[tuple[int, tuple[int, int] | None]]) -> bool:
    """Whether a route crosses the inside of an item it is connected to.

    `ends` says which ends of the route (0 = first point, -1 = last) sit on
    this item, and which way each nozzle faces. The run straight out of a
    nozzle is the nozzle's own line even where the nozzle is drawn a little
    inside the symbol's box, so it does not count.
    """
    segs = list(zip(points, points[1:]))
    for i, (a, b) in enumerate(segs):
        own_stub = False
        for idx, u in ends:
            if u is None:
                continue
            if idx == 0 and i == 0:
                p, q = a, b
            elif idx == -1 and i == len(segs) - 1:
                p, q = b, a
            else:
                continue
            dx, dy = q[0] - p[0], q[1] - p[1]
            if dx * u[0] + dy * u[1] > 0 and abs(dx * u[1] - dy * u[0]) < 1e-6:
                own_stub = True
        if not own_stub and box.entered_by(a, b):
            return True
    return False


def _overlap(a: Point, b: Point, c: Point, e: Point) -> float:
    """Length two segments share while lying on the same line."""
    horizontal = abs(a[1] - b[1]) < 1e-6
    if horizontal != (abs(c[1] - e[1]) < 1e-6):
        return 0.0
    if horizontal:
        if abs(a[1] - c[1]) > 1e-6:
            return 0.0
        k = 0
    else:
        if abs(a[0] - c[0]) > 1e-6:
            return 0.0
        k = 1
    lo1, hi1 = sorted((a[k], b[k]))
    lo2, hi2 = sorted((c[k], e[k]))
    return max(0.0, min(hi1, hi2) - max(lo1, lo2))


def _segments(points: list[Point]):
    return [(a, b) for a, b in zip(points, points[1:])
            if abs(a[0] - b[0]) > 1e-9 or abs(a[1] - b[1]) > 1e-9]


def _candidates(start: Point, end: Point) -> list[list[Point]]:
    """Every shape worth considering, cheapest and most familiar first.

    The order is the tie-break: with nothing in the way the first candidate
    wins, and the first candidate is the L-route this tool has always drawn.
    """
    (x1, y1), (x2, y2) = start, end
    if abs(x1 - x2) < 0.8 or abs(y1 - y2) < 0.8:
        out = [[start, end]]
        # A straight run can still be wrong — something may sit on it — so
        # offer the two detours that keep both ends' directions.
        for lane in LANES:
            if abs(y1 - y2) < 0.8:
                out.append([start, (x1, y1 + lane), (x2, y2 + lane), end])
            else:
                out.append([start, (x1 + lane, y1), (x2 + lane, y2), end])
        return out

    out = [[start, (x2, y1), end],            # horizontal first: the old one
           [start, (x1, y2), end]]            # vertical first
    mx, my = (x1 + x2) / 2, (y1 + y2) / 2
    for lane in (0.0,) + LANES:
        out.append([start, (mx + lane, y1), (mx + lane, y2), end])
        out.append([start, (x1, my + lane), (x2, my + lane), end])
    return out


def _nearby(start: Point, end: Point,
            obstacles: list[Obstacle]) -> list[Obstacle]:
    """Only the boxes inside the pipe's own bounding rectangle can matter.

    An orthogonal route between two points never leaves that rectangle
    except by the clearance a detour adds, so everything outside it is not
    worth scoring — and on a full sheet that is almost everything.
    """
    x0, x1 = sorted((start[0], end[0]))
    y0, y1 = sorted((start[1], end[1]))
    pad = max(LANES) + CLEARANCE
    return [o for o in obstacles
            if o.x1 >= x0 - pad and o.x0 <= x1 + pad
            and o.y1 >= y0 - pad and o.y0 <= y1 + pad]


def _detours(start: Point, end: Point,
             obstacles: list[Obstacle]) -> list[list[Point]]:
    """Routes that go round the boxes in the way, rather than near them.

    Offsetting by a fixed lane only helps when the thing in the way is
    small. Taking the candidate mid-line from the obstacle's own edges is
    what gets a pipe past a column.
    """
    out: list[list[Point]] = []
    (x1, y1), (x2, y2) = start, end
    for box in obstacles:
        for x in (box.x0 - CLEARANCE, box.x1 + CLEARANCE):
            out.append([start, (x, y1), (x, y2), end])
        for y in (box.y0 - CLEARANCE, box.y1 + CLEARANCE):
            out.append([start, (x1, y), (x2, y), end])
    return out


def _score(points: list[Point], obstacles: list[Obstacle],
           taken: list[tuple[Point, Point]]) -> float:
    segs = _segments(points)
    score = PER_BEND * max(0, len(segs) - 1)
    for a, b in segs:
        score += PER_MM_LENGTH * (abs(a[0] - b[0]) + abs(a[1] - b[1]))
        for box in obstacles:
            if box.hit_by(a, b):
                score += HIT_OBSTACLE
        if abs(a[0] - b[0]) + abs(a[1] - b[1]) < STUB:
            continue
        for c, e in taken:
            score += PER_MM_OVERLAP * _overlap(a, b, c, e)
    return score


def _penalty(points: list[Point], obstacles: list[Obstacle],
             taken: list[tuple[Point, Point]]) -> float:
    """Just the two things that are not allowed, without the preferences."""
    total = 0.0
    for a, b in _segments(points):
        for box in obstacles:
            if box.hit_by(a, b):
                total += HIT_OBSTACLE
        if abs(a[0] - b[0]) + abs(a[1] - b[1]) < STUB:
            continue
        for c, e in taken:
            total += PER_MM_OVERLAP * _overlap(a, b, c, e)
    return total


def route(start: Point, end: Point, obstacles: list[Obstacle],
          taken: list[tuple[Point, Point]]) -> list[Point]:
    """The best orthogonal path from start to end.

    Deterministic: same inputs, same path, every time. Routes are written
    into the DEXPI CenterLine, so a router that wandered would make every
    re-export differ from the last for no reason.

    The plain route is tried first and taken whole if nothing is in its way,
    which is the ordinary case on a drawing laid out with any care. Scoring
    the full candidate set every time cost about half a second per sheet for
    an answer that was already in hand.
    """
    near = _nearby(start, end, obstacles)
    plain = _tidy(_candidates(start, end)[0])
    if _penalty(plain, near, taken) == 0.0:
        return plain

    best, best_score = None, None
    for points in _candidates(start, end) + _detours(start, end, near):
        points = _tidy(points)
        value = _score(points, near, taken)
        if best_score is None or value < best_score - 1e-9:
            best, best_score = points, value
    return best or plain


def reattach(points: list[Point], start: Point, end: Point) -> list[Point]:
    """Keep a hand-placed route's shape while pinning it back to its nozzles.

    A pinned route survives the object it connects being dragged somewhere
    else, and then it no longer starts at the nozzle. Throwing the route
    away on every move would make hand-routing useless; leaving it detached
    would draw a pipe ending in mid-air, which exports as a connection that
    is not where the drawing says it is.

    So the ends move to where the nozzles now are, and a corner is inserted
    if that would have left a diagonal.
    """
    if not points:
        return [start, end]
    out = [list(p) for p in points]
    out[0], out[-1] = list(start), list(end)
    if len(out) >= 2:
        a, b = out[0], out[1]
        if abs(a[0] - b[0]) > 1e-6 and abs(a[1] - b[1]) > 1e-6:
            out.insert(1, [a[0], b[1]])
        a, b = out[-2], out[-1]
        if abs(a[0] - b[0]) > 1e-6 and abs(a[1] - b[1]) > 1e-6:
            out.insert(len(out) - 1, [b[0], a[1]])
    return _tidy([tuple(p) for p in out])


def _tidy(points: list[Point]) -> list[Point]:
    """Drop zero-length steps and merge runs that carry straight on."""
    out: list[Point] = []
    for p in points:
        if out and abs(out[-1][0] - p[0]) < 1e-9 and abs(out[-1][1] - p[1]) < 1e-9:
            continue
        out.append(p)
    i = 1
    while i < len(out) - 1:
        a, b, c = out[i - 1], out[i], out[i + 1]
        straight = ((abs(a[1] - b[1]) < 1e-9 and abs(b[1] - c[1]) < 1e-9)
                    or (abs(a[0] - b[0]) < 1e-9 and abs(b[0] - c[0]) < 1e-9))
        if straight:
            del out[i]
        else:
            i += 1
    return out
