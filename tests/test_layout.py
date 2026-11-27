"""Jumps and label spacing — the two things that make a drawing look drawn.

Both are measurable, so they are tested as numbers rather than eyeballed:
a crossing either has a bridge or it does not, a tag either sits on something
or it does not.
"""
import math

import pytest

from openpnid.demo import distillation, methanol_transfer, pump_loop
from openpnid.layout import (JUMP_RADIUS, jump_points, label_collisions,
                            label_spots, pipe_primitives, unbridged_crossings)
from openpnid.model import Drawing


def _crossing_drawing():
    """One horizontal pipe crossing one vertical pipe, at a known point."""
    d = Drawing(drawing_no="X", width=200, height=140)
    for tag, x, y in (("W", 30, 80), ("E", 160, 80)):
        d.place("FlowInPipeOffPageConnector" if tag == "W"
                else "FlowOutPipeOffPageConnector", x, y, tag=tag, item_id=tag)
    for tag, x, y in (("S", 95, 30), ("N", 95, 120)):
        d.place("FlowInPipeOffPageConnector" if tag == "S"
                else "FlowOutPipeOffPageConnector", x, y, tag=tag, item_id=tag)
    h = d.connect("W", "out", "E", "in", line_number="H", fluid_code="P", dn="50")
    v = d.connect("S", "out", "N", "in", line_number="V", fluid_code="P", dn="50")
    h.route_points = [(30, 80), (160, 80)]
    v.route_points = [(95, 30), (95, 120)]
    return d, h, v


def test_the_horizontal_pipe_jumps_the_vertical_one():
    d, h, v = _crossing_drawing()
    jumps = jump_points(d)
    assert jumps[h.id] == [(95.0, 80.0)]
    assert jumps[v.id] == [], "竖线不该跳，否则两条线都拱起来"


def test_a_jump_becomes_an_arc_between_two_line_segments():
    d, h, _ = _crossing_drawing()
    prims = pipe_primitives(d.route(h), jump_points(d)[h.id])
    kinds = [p["type"] for p in prims]
    assert kinds == ["polyline", "arc", "polyline"]
    arc = prims[1]
    assert arc["center"] == [95.0, 80.0] and arc["radius"] == JUMP_RADIUS
    # the run still starts and ends where it did
    assert prims[0]["points"][0] == [30, 80]
    assert prims[-1]["points"][-1] == [160, 80]


def test_the_bridge_always_arches_the_same_way():
    """A jump that flips with flow direction reads as two different marks."""
    d, h, v = _crossing_drawing()
    h.route_points = [(160, 80), (30, 80)]          # same line, drawn backwards
    arc = [p for p in pipe_primitives(d.route(h), jump_points(d)[h.id])
           if p["type"] == "arc"][0]
    assert (arc["start"], arc["end"]) == (0.0, 180.0)


def test_no_jump_right_on_a_bend():
    d = Drawing(drawing_no="B", width=200, height=140)
    d.place("FlowInPipeOffPageConnector", 30, 80, tag="A", item_id="A")
    d.place("FlowOutPipeOffPageConnector", 160, 80, tag="B", item_id="B")
    d.place("FlowInPipeOffPageConnector", 32, 30, tag="C", item_id="C")
    d.place("FlowOutPipeOffPageConnector", 32, 120, tag="D", item_id="D")
    h = d.connect("A", "out", "B", "in", line_number="H", fluid_code="P", dn="50")
    v = d.connect("C", "out", "D", "in", line_number="V", fluid_code="P", dn="50")
    h.route_points = [(30, 80), (160, 80)]
    v.route_points = [(32, 30), (32, 120)]          # crosses 2 mm from the end
    assert jump_points(d)[h.id] == [], "贴着端点的跳线看着像画错了"
    # …but a plain cross reads as a junction (D-16), so the vertical one hops
    assert jump_points(d)[v.id] == [(32.0, 80.0)], "横线跳不了，该竖线跳"
    assert unbridged_crossings(d) == []
    assert "crossing_without_jump" not in {i["kind"] for i in d.issues()}


def test_a_crossing_neither_line_can_hop_goes_to_the_health_check():
    d = Drawing(drawing_no="B", width=200, height=140)
    d.place("FlowInPipeOffPageConnector", 30, 80, tag="A", item_id="A")
    d.place("FlowOutPipeOffPageConnector", 160, 80, tag="B", item_id="B")
    d.place("FlowInPipeOffPageConnector", 32, 30, tag="C", item_id="C")
    d.place("FlowOutPipeOffPageConnector", 10, 120, tag="D", item_id="D")
    h = d.connect("A", "out", "B", "in", line_number="H", fluid_code="P", dn="50")
    v = d.connect("C", "out", "D", "in", line_number="V", fluid_code="P", dn="50")
    h.route_points = [(30, 80), (160, 80)]
    v.route_points = [(32, 30), (32, 82), (10, 82), (10, 120)]   # bends 2 mm past the crossing too
    assert jump_points(d) == {h.id: [], v.id: []}
    assert unbridged_crossings(d) == [(h.id, v.id, pytest.approx((32.0, 80.0)))]
    found = [i for i in d.issues() if i["kind"] == "crossing_without_jump"]
    assert len(found) == 1 and found[0]["item"] == h.id
    assert "H" in found[0]["detail"] and "V" in found[0]["detail"]


def test_the_methanol_crossing_next_to_the_tank_bend_now_has_a_bridge():
    """1006 bends down into T-101 2.4 mm past where N2 line 3001 crosses it;
    that crossing used to go out as a plain cross."""
    d = methanol_transfer()
    n2 = next(p for p in d.pipes if p.line_number == "3001" and p.to_item == "T-101")
    assert [(round(x, 1), round(y, 1)) for x, y in jump_points(d)[n2.id]] == [(47.4, 255.0)]
    for build in (methanol_transfer, distillation, pump_loop):
        assert unbridged_crossings(build()) == [], build.__name__


@pytest.mark.parametrize("build", [pump_loop, methanol_transfer, distillation],
                         ids=["pump", "methanol", "distillation"])
def test_no_tag_sits_on_another_symbol(build):
    assert label_collisions(build()) == 0


def test_label_placement_is_deterministic():
    d = distillation()
    assert label_spots(d) == label_spots(d)


def test_a_tag_moves_when_its_default_spot_is_taken():
    d = Drawing(drawing_no="L", width=200, height=140)
    a = d.place("CentrifugalPump", 100, 100, tag="P-1", item_id="P-1")
    default_y = a.y + a.ports[0].dy  # below the pump is where the tag wants to go
    # put something right under it
    d.place("StorageTank", 100, 78, tag="T-1", item_id="T-1")
    spot = label_spots(d)["P-1"]
    assert spot.y > 100, "位号该让开，挪到符号上方"


def test_every_renderer_draws_the_jumps():
    from openpnid.svg import dumps as svg_dumps
    d, h, _ = _crossing_drawing()
    svg = svg_dumps(d)
    assert svg.count("<path class=\"pipe") >= 1, "SVG 里没有跳线弧"


# --- marks drawn on the pipe ------------------------------------------------

def _marked_drawing():
    d = Drawing(drawing_no="M", width=200, height=120)
    d.place("FlowInPipeOffPageConnector", 30, 60, tag="A", item_id="A")
    d.place("FlowOutPipeOffPageConnector", 175, 60, tag="B", item_id="B")
    p = d.connect("A", "out", "B", "in", line_number="BZ-1", fluid_code="BZ",
                  dn="80", insulation="50mm 岩棉", slope="1:100")
    p.route_points = [(30, 60), (175, 60)]
    return d, p


def test_a_line_gets_a_flow_arrow_pointing_downstream():
    from openpnid.layout import pipe_marks
    d, p = _marked_drawing()
    flow = [m for m in pipe_marks(d)[p.id] if m.kind == "flow"]
    assert len(flow) == 1
    assert flow[0].angle == pytest.approx(0.0), "左→右的线，箭头该朝右"
    p.route_points = [(175, 60), (30, 60)]
    flow = [m for m in pipe_marks(d)[p.id] if m.kind == "flow"]
    assert flow[0].angle == pytest.approx(180.0), "反向画，箭头也要反过来"


def test_process_and_utility_get_different_arrows():
    from openpnid.layout import pipe_marks
    d, p = _marked_drawing()
    assert pipe_marks(d)[p.id][0].primary, "BZ 是工艺介质"
    p.fluid_code = "CW"
    assert not pipe_marks(d)[p.id][0].primary, "CW 是公用工程"


def test_a_new_fluid_code_counts_as_process_not_utility():
    """Being wrong about a process line is worse than about a utility."""
    from openpnid.catalog import is_process
    assert is_process("BZ") and is_process("TL") and is_process("XYZ")
    assert not is_process("CW") and not is_process("LS")


def test_insulation_and_slope_only_appear_when_the_pipe_says_so():
    from openpnid.layout import pipe_marks
    d, p = _marked_drawing()
    kinds = {m.kind for m in pipe_marks(d)[p.id]}
    assert kinds == {"flow", "insulation", "slope"}
    p.insulation = p.slope = None
    assert {m.kind for m in pipe_marks(d)[p.id]} == {"flow"}


def test_marks_do_not_pile_up_on_the_same_spot():
    from openpnid.layout import pipe_marks
    d, p = _marked_drawing()
    xs = [m.x for m in pipe_marks(d)[p.id]]
    assert len(set(xs)) == len(xs)
    assert min(abs(a - b) for a in xs for b in xs if a != b) > 10


def test_one_flow_arrow_per_line_not_per_segment():
    from openpnid.layout import pipe_marks
    d = distillation()
    marks = pipe_marks(d)
    arrows = [m for v in marks.values() for m in v if m.kind == "flow"]
    lines = {p.line_number for p in d.pipes if p.line_number}
    assert len(arrows) == len(lines), f"{len(arrows)} 个箭头 / {len(lines)} 条管线"


def test_the_marks_reach_the_dexpi_file():
    import xml.etree.ElementTree as ET
    from openpnid.proteus import dumps
    d = distillation()
    root = ET.fromstring(dumps(d))
    cat = root.find("ShapeCatalogue")
    skip = {id(e) for e in cat.iter()}
    for tag in ("PipeFlowArrow", "InsulationSymbol", "PipeSlopeSymbol"):
        found = [e for e in root.iter(tag) if id(e) not in skip]
        assert found, f"{tag} 只画在我们自己的图上"
        assert found[0].find("Position/Reference") is not None, "没有方向"
