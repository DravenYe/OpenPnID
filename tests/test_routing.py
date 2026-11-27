"""Where a pipe runs.

Two rules the router exists to keep, and one it exists *not* to break:

* a pipe never crosses equipment,
* a pipe never runs collinear on top of another pipe,
* and a drawing with nothing in the way routes exactly as it always did.

The third matters as much as the first two. Routes go into the DEXPI
CenterLine, so a router that reshuffled clean drawings would put noise into
every diff and every MOC review, and the real change would be lost in it.
"""
import pytest

from openpnid.catalog import spec
from openpnid.demo import distillation, methanol_transfer, pump_loop
from openpnid.model import Drawing
from openpnid.routing import Obstacle, _overlap, _segments

DEMOS = {"methanol": methanol_transfer, "distillation": distillation,
         "pump": pump_loop}


def _obstacles(drawing):
    out = []
    for it in drawing.items:
        x0, y0, x1, y1 = spec(it.dexpi_class).bbox()
        out.append(Obstacle(it.id, it.x + x0, it.y + y0, it.x + x1, it.y + y1))
    return out


@pytest.mark.parametrize("name", sorted(DEMOS))
def test_no_pipe_crosses_equipment(name):
    """A line through a vessel reads as a connection that is not there."""
    d = DEMOS[name]()
    routes = d.routes()
    mounted = {a: v for a, v in d.actuations}
    for pipe in d.pipes:
        ends = {pipe.from_item, pipe.to_item}
        for box in _obstacles(d):
            if box.owner in ends or mounted.get(box.owner) in ends:
                continue        # an actuator rides on the valve it drives
            for a, b in _segments(routes[pipe.id]):
                assert not box.hit_by(a, b), (
                    f"{pipe.id} 穿过 {box.owner}")


def _is_equipment(drawing, item_id):
    return spec(drawing.get(item_id).dexpi_class).kind == "equipment"


def _inside(box, a, b, eps=0.3):
    """The segment crosses the inside of the box, not just its outline."""
    x0, y0, x1, y1 = box.x0 + eps, box.y0 + eps, box.x1 - eps, box.y1 - eps
    if abs(a[1] - b[1]) < 1e-6:
        return y0 < a[1] < y1 and max(a[0], b[0]) > x0 and min(a[0], b[0]) < x1
    if abs(a[0] - b[0]) < 1e-6:
        return x0 < a[0] < x1 and max(a[1], b[1]) > y0 and min(a[1], b[1]) < y1
    return False


@pytest.mark.parametrize("name", sorted(DEMOS))
def test_no_pipe_runs_through_any_equipment_even_its_own(name):
    """A line meets equipment only at a nozzle.

    The test above leaves each pipe's own two items out, because the pipe
    has to reach them. That hid a line coming down through a whole heat
    exchanger to reach its bottom nozzle (CW-3001 through E-201), and one
    cutting along a vessel's centre line to its top nozzle (BZ-2003
    through V-201). So here every piece of equipment counts, the pipe's
    own included; only touching the outline, where the nozzle is, is
    allowed.
    """
    d = DEMOS[name]()
    routes = d.routes()
    boxes = [o for o in _obstacles(d) if _is_equipment(d, o.owner)]
    for pipe in d.pipes:
        for a, b in _segments(routes[pipe.id]):
            for box in boxes:
                assert not _inside(box, a, b), (
                    f"{pipe.line_number or pipe.id} 穿过 {box.owner}")


def test_a_pipe_leaves_its_nozzle_before_it_turns():
    """Fed from above into a bottom nozzle, the line goes round the
    exchanger and comes up into the nozzle, rather than through it."""
    d = Drawing(drawing_no="NOZZLE")
    d.place("BallValve", 100, 260, item_id="V-1")
    d.place("TubularHeatExchanger", 160, 200, item_id="E-1")
    d.connect("V-1", "out", "E-1", "shell_in", line_number="CW-1", dn=50)

    points = d.route(d.pipes[0])
    shell = next(o for o in _obstacles(d) if o.owner == "E-1")
    assert not any(_inside(shell, a, b) for a, b in _segments(points))
    # Last run comes straight up into the south-facing nozzle.
    (xa, ya), (xb, yb) = points[-2], points[-1]
    assert xa == xb and ya < yb, points
    # And the first leaves the valve's east-facing outlet heading east.
    (xa, ya), (xb, yb) = points[0], points[1]
    assert ya == yb and xb > xa, points


def test_a_rotated_items_box_turns_with_it():
    """Turned a quarter, a horizontal exchanger stands upright, and the
    router has to see it that way or it routes through it."""
    d = Drawing(drawing_no="ROT")
    d.place("TubularHeatExchanger", 100, 100, item_id="E-1")
    flat = next(o for o in d._obstacles() if o.owner == "E-1")
    d.get("E-1").rotation = 90
    up = next(o for o in d._obstacles() if o.owner == "E-1")
    assert (up.x1 - up.x0, up.y1 - up.y0) == pytest.approx(
        (flat.y1 - flat.y0, flat.x1 - flat.x0))


@pytest.mark.parametrize("name", sorted(DEMOS))
def test_no_two_pipes_run_on_the_same_line(name):
    """Two pipes on one line are indistinguishable, and a reader counts one
    where there are two.

    Pipes off the *same nozzle* are exempt: that shared stub is a branch,
    and the tee is the point. Sharing an item is not enough — a line into a
    vessel and a line out of it are separate runs.
    """
    d = DEMOS[name]()
    routes = d.routes()
    ports = {p.id: {(p.from_item, p.from_port), (p.to_item, p.to_port)}
             for p in d.pipes}
    segs = [(p.id, a, b) for p in d.pipes
            for a, b in _segments(routes[p.id])]
    for i, (pi, a, b) in enumerate(segs):
        for pj, c, e in segs[i + 1:]:
            if pi == pj or ports[pi] & ports[pj]:
                continue
            assert _overlap(a, b, c, e) <= 1.0, f"{pi} 与 {pj} 共线重叠"


@pytest.mark.parametrize("name", sorted(DEMOS))
def test_a_clear_run_keeps_the_plain_route(name):
    """No churn where nothing was wrong.

    The router may only change a route it had a reason to change. Anything
    else is noise in the exported file.
    """
    d = DEMOS[name]()
    routes = d.routes()
    for pipe in d.pipes:
        if pipe.route_points:
            continue
        (x1, y1), (x2, y2) = d.endpoints(pipe)
        plain = ([(x1, y1), (x2, y2)]
                 if abs(x1 - x2) < 0.8 or abs(y1 - y2) < 0.8
                 else [(x1, y1), (x2, y1), (x2, y2)])
        got = routes[pipe.id]
        # The stub into a tee is added after routing, and is not a detour.
        got = got[d.get(pipe.from_item).dexpi_class == "PipeTee":]
        got = got[:len(got) - (d.get(pipe.to_item).dexpi_class == "PipeTee")]
        if got == plain:
            continue
        # It differs, so the plain route had to have been unusable.
        ends = {pipe.from_item, pipe.to_item}
        mounted = {a for a, v in d.actuations if v in ends}
        boxes = [o for o in _obstacles(d)
                 if o.owner not in ends and o.owner not in mounted]
        others = [s for p in d.pipes if p.id != pipe.id
                  for s in _segments(routes[p.id])]
        bad = any(box.hit_by(a, b) for a, b in _segments(plain)
                  for box in boxes)
        bad = bad or any(_overlap(a, b, c, e) > 1.0
                         for a, b in _segments(plain) for c, e in others)
        bad = bad or any(_inside(own, a, b) for a, b in _segments(plain)
                         for own in _obstacles(d)
                         if own.owner in ends and _is_equipment(d, own.owner))
        assert bad, f"{pipe.id} 的走线被改了，但原来的走线并没有问题"


def test_a_pipe_goes_round_something_in_its_way():
    """The demos are laid out to avoid this, so it takes a deliberate case:
    a column standing between the two ends, at their height."""
    d = Drawing(drawing_no="AVOID")
    d.place("StorageTank", 70, 170, item_id="T-1")
    d.place("ProcessColumn", 210, 170, item_id="C-1")
    d.place("CentrifugalPump", 350, 170, item_id="P-1")
    d.connect("T-1", "out", "P-1", "suction", line_number="L-001", dn=80)

    points = d.route(d.pipes[0])
    column = next(o for o in _obstacles(d) if o.owner == "C-1")
    assert not any(column.hit_by(a, b) for a, b in _segments(points))
    assert len(points) > 3, "应当绕行，而不是直穿"


def test_routing_is_deterministic():
    """Routes are written into the DEXPI CenterLine. A router that wandered
    would make every re-export differ from the last for no reason."""
    first = distillation().routes()
    second = distillation().routes()
    assert first == second


def test_a_manual_route_is_left_alone():
    d = Drawing(drawing_no="MAN")
    d.place("StorageTank", 70, 170, item_id="T-1")
    d.place("ProcessColumn", 210, 170, item_id="C-1")
    d.place("CentrifugalPump", 350, 170, item_id="P-1")
    pipe = d.connect("T-1", "out", "P-1", "suction", dn=80)
    pipe.route_points = [(80, 162), (80, 260), (342, 260), (342, 170)]
    assert d.route(pipe) == [(80, 162), (80, 260), (342, 260), (342, 170)]


def test_moving_an_item_reroutes_its_pipes():
    """The routes are cached on a fingerprint rather than invalidated by
    hand, because the one mutation that forgot to invalidate would leave
    pipes hanging off the old positions."""
    d = Drawing(drawing_no="MOVE")
    d.place("StorageTank", 70, 170, item_id="T-1")
    d.place("CentrifugalPump", 350, 170, item_id="P-1")
    d.connect("T-1", "out", "P-1", "suction", dn=80)
    before = d.route(d.pipes[0])
    d.get("P-1").y = 250
    after = d.route(d.pipes[0])
    assert after != before
    assert after[-1][1] == pytest.approx(250)


# --- hand routing -----------------------------------------------------------

def _pinned():
    d = Drawing(drawing_no="PIN")
    d.place("StorageTank", 70, 170, item_id="T-1")
    d.place("CentrifugalPump", 350, 170, item_id="P-1")
    pipe = d.connect("T-1", "out", "P-1", "suction", dn=80)
    pipe.route_points = [(80, 162.5), (80, 260), (342.5, 260), (342.5, 170)]
    pipe.route_anchor = d.endpoints(pipe)
    return d, pipe


def test_a_pinned_route_follows_the_object_it_is_pinned_to():
    """Drag the pump and the hand-placed line has to come with it.

    Dropping the route on every move would make hand-routing pointless;
    leaving it behind would draw a pipe ending in mid-air, which exports as
    a connection somewhere the drawing does not say.
    """
    d, pipe = _pinned()
    d.get("P-1").x, d.get("P-1").y = 300, 120

    points = d.route(pipe)
    assert points[-1] == d.endpoints(pipe)[1], "末端没跟上管口"
    assert points[0] == d.endpoints(pipe)[0], "起端没跟上管口"
    assert any(abs(y - 260) < 1e-6 for _x, y in points), "形状丢了"
    for a, b in zip(points, points[1:]):
        assert abs(a[0] - b[0]) < 1e-6 or abs(a[1] - b[1]) < 1e-6, "出现斜线"


def test_an_imported_route_is_never_quietly_redrawn():
    """A centre line that came out of someone else's file is their geometry.

    It carries no anchor, so nothing reattaches it — even where it does not
    quite meet the nozzle we computed. One real vendor export starts its run
    10 mm from where we place the nozzle; rewriting that silently is the
    thing this tool promises not to do.
    """
    d = Drawing(drawing_no="IMP")
    d.place("StorageTank", 70, 170, item_id="T-1")
    d.place("CentrifugalPump", 350, 170, item_id="P-1")
    pipe = d.connect("T-1", "out", "P-1", "suction", dn=80)
    odd = [(95.0, 200.0), (300.0, 200.0), (300.0, 185.0)]
    pipe.route_points = odd          # no anchor: this came from a file
    assert d.route(pipe) == odd


def test_a_pinned_route_survives_undo():
    """Both the points and the anchor have to round-trip, or undoing a move
    would restore the shape without restoring what it is pinned against."""
    d, pipe = _pinned()
    back = Drawing.from_dict(d.to_dict())
    other = back.pipes[0]
    assert other.route_points == pipe.route_points
    assert other.route_anchor == pipe.route_anchor


def test_reattach_inserts_a_corner_rather_than_a_diagonal():
    from openpnid.routing import reattach

    points = [(80, 160), (80, 260), (340, 260), (340, 170)]
    out = reattach(points, (60, 100), (340, 170))
    assert out[0] == (60, 100)
    for a, b in zip(out, out[1:]):
        assert abs(a[0] - b[0]) < 1e-6 or abs(a[1] - b[1]) < 1e-6
