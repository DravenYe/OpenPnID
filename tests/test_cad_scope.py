"""Questions ranked by how far they are from the equipment being worked on.

The rules under test are the ones that keep the scope from coming out too
small: a valve only counts, it never stops the search; a valve in doubt does
not count; an unanswered crossing joins; a line going nowhere is not guessed
onward; a question with no place is listed, not dropped.
"""
import importlib.util
import sys
from pathlib import Path

import pytest

from openpnid import cad_review
from openpnid.cad_review import Review
from openpnid.cad_scope import LINE, VALVE, scope
from openpnid.model import Drawing

ROOT = Path(__file__).resolve().parent.parent
LINKS = frozenset(k for k, (group, _) in cad_review.KINDS.items() if group == "link")


def q(kind, ref, **extra):
    return {"kind": kind, "ref": ref, "detail": "", **extra}


def chain(*classes, y=0.0):
    """Items in a row, 50 apart, each joined to the next."""
    d = Drawing()
    items = []
    for n, (cls, tag) in enumerate(classes):
        items.append(d.place(cls, 50.0 * n, y, tag=tag))
    def has(it, name):
        return any(p.name == name for p in it.ports)

    for a, b in zip(items, items[1:]):
        d.connect(a.id, "discharge" if has(a, "discharge") else "out",
                  b.id, "suction" if has(b, "suction") else "in"
                  ).route_points = [(a.x, a.y), (b.x, b.y)]
    return d, items


def test_a_valve_adds_a_layer_and_never_ends_the_search():
    d, _ = chain(("CentrifugalPump", "P-1"), ("GateValve", "V-1"),
                 ("GateValve", "V-2"), ("Tank", "T-1"))
    s = scope(d, [q("no_tag", "sym@50,0"), q("no_tag", "sym@100,0"),
                  q("no_tag", "sym@150,0")], "P-1", LINKS)
    assert s.layers == {"sym@50,0": 0, "sym@100,0": 1, "sym@150,0": 2}
    assert s.count(0) == 1 and s.count(2) == 3


def test_a_valve_with_a_connection_question_on_it_does_not_count():
    d, _ = chain(("CentrifugalPump", "P-1"), ("GateValve", "V-1"),
                 ("GateValve", "V-2"), ("Tank", "T-1"))
    s = scope(d, [q("half_open", "sym@50,0"), q("no_tag", "sym@150,0")], "P-1", LINKS)
    assert s.layers["sym@150,0"] == 1


def test_a_name_question_on_a_valve_leaves_it_counted():
    d, _ = chain(("CentrifugalPump", "P-1"), ("GateValve", None), ("Tank", "T-1"))
    s = scope(d, [q("no_tag", "sym@50,0"), q("no_tag", "sym@100,0")], "P-1", LINKS)
    assert s.layers["sym@100,0"] == 1


@pytest.mark.parametrize("cls", ["SwingCheckValve", "CustomPipingComponent",
                                 "SpringLoadedGlobeSafetyValve"])
def test_what_nobody_shuts_by_hand_is_passed_through(cls):
    d, _ = chain(("CentrifugalPump", "P-1"), (cls, "X-1"), ("Tank", "T-1"))
    assert scope(d, [q("no_tag", "sym@100,0")], "P-1", LINKS).layers["sym@100,0"] == 0


def test_an_actuated_control_valve_is_passed_through_and_a_hand_one_counts():
    d, items = chain(("CentrifugalPump", "P-1"), ("GlobeValve", "FV-1"), ("Tank", "T-1"))
    questions = [q("no_tag", "sym@100,0")]
    assert scope(d, questions, "P-1", LINKS).layers["sym@100,0"] == 1
    d.actuate(items[1].id)
    assert scope(d, questions, "P-1", LINKS).layers["sym@100,0"] == 0


def _crossing_sheet():
    d = Drawing()
    pump, t1 = d.place("CentrifugalPump", 0, 50, tag="P-1"), d.place("Tank", 200, 50, tag="T-1")
    t2, t3 = d.place("Tank", 100, 0, tag="T-2"), d.place("Tank", 100, 100, tag="T-3")
    d.connect(pump.id, "discharge", t1.id, "in").route_points = [(0, 50), (200, 50)]
    d.connect(t2.id, "out", t3.id, "in").route_points = [(100, 0), (100, 100)]
    return d


def test_an_unanswered_crossing_joins_the_lines_that_cross():
    d = _crossing_sheet()
    far = q("no_tag", "sym@100,100")
    assert scope(d, [far], "P-1", LINKS).layers["sym@100,100"] is None
    s = scope(d, [far, q("crossing", "cross@100,50")], "P-1", LINKS)
    assert s.layers == {"sym@100,100": 0, "cross@100,50": 0}
    assert s.frontier == ["cross@100,50"] and not s.closed


def test_a_line_going_nowhere_is_a_frontier_and_is_not_guessed_onward():
    d = Drawing()
    pump = d.place("CentrifugalPump", 0, 0, tag="P-1")
    end = d.place("FlowOutPipeOffPageConnector", 80, 0, tag="待确认-1")
    d.place("Tank", 86, 0, tag="T-9")               # right by the loose end, not joined
    out = d.place("FlowOutPipeOffPageConnector", 0, 80, tag="去 C-201")
    d.connect(pump.id, "discharge", end.id, "in")
    d.connect(pump.id, "suction", out.id, "in")
    s = scope(d, [q("open_end", "open@80,0"), q("no_tag", "sym@86,0")], "P-1", LINKS)
    assert s.layers == {"open@80,0": 0, "sym@86,0": None}
    assert s.frontier == ["open@80,0"] and not s.closed
    assert s.leaves_sheet == ["去 C-201"]


def test_a_question_with_no_place_is_listed_and_counted():
    d, _ = chain(("CentrifugalPump", "P-1"), ("Tank", "T-1"))
    s = scope(d, [q("unknown_fluid", "fluid@XX")], "P-1", LINKS)
    assert s.unplaced == ["fluid@XX"] and s.count(0) == 1 and s.closed


def test_a_question_off_the_drawing_is_placed_by_what_it_sits_next_to():
    d, _ = chain(("CentrifugalPump", "P-1"), ("GateValve", "V-1"), ("Tank", "T-1"))
    s = scope(d, [q("orphan_line", "text@105,8"), q("orphan_line", "text@400,400")],
              "P-1", LINKS)
    assert s.layers == {"text@105,8": 1, "text@400,400": None}


def test_a_target_left_unboxed_is_asked_about_first():
    d, _ = chain(("CentrifugalPump", "P-1"), ("Tank", "T-1"))
    s = scope(d, [q("orphan_tag", "text@300,300", tag="P-404"), q("no_tag", "sym@50,0")],
              "P-404", LINKS)
    assert s.target is None and s.reason == "unboxed"
    assert s.layers == {"text@300,300": 0, "sym@50,0": None}


def test_on_the_sample_sheet_the_pumps_open_discharge_comes_first():
    spec = importlib.util.spec_from_file_location("cad_sample", ROOT / "examples" / "cad_sample.py")
    sample = importlib.util.module_from_spec(spec)
    sys.modules["cad_sample"] = sample
    spec.loader.exec_module(sample)
    import tempfile
    tmp = Path(tempfile.mkdtemp())
    dxf = sample.write(tmp)[0]
    r = Review.open(dxf, dxf.name, root=tmp / "review")
    r.start(sample.MAPPING)
    questions = r.report.review
    s = scope(r.drawing, questions, "P-101A", LINKS)
    # Past the check valve and the tee, nothing to shut: the line that breaks off is layer 0.
    assert s.layers["open@300,330"] == 0 and s.frontier[0] == "open@300,330"
    # The other pump's suction valve is one shut-able valve away, through the tee.
    assert s.layers["sym@195,160"] == 1
    assert all(s.layers[x["ref"]] is not None for x in questions if x["kind"] == "no_block")
    assert 0 < s.count(0) < len(questions)


def test_two_questions_at_one_place_are_two_to_answer():
    d, _ = chain(("CentrifugalPump", "P-1"), ("GateValve", None), ("Tank", "T-1"))
    s = scope(d, [q("no_tag", "sym@50,0"), q("half_open", "sym@50,0"),
                  q("unknown_fluid", "fluid@XX"), q("unknown_fluid", "fluid@XX")], "P-1", LINKS)
    assert s.count(0) == 4 and s.frontier == ["sym@50,0"] and s.unplaced == ["fluid@XX"]



def test_a_valve_without_a_tag_is_needed_and_other_symbols_can_wait():
    d, _ = chain(("CentrifugalPump", "P-1"), ("GateValve", None), ("SwingCheckValve", None),
                 ("CustomPipingComponent", None), ("Tank", "T-1"))
    s = scope(d, [q("no_tag", "sym@50,0"), q("no_tag", "sym@100,0"), q("no_tag", "sym@150,0")],
              "P-1", LINKS)
    assert s.needed == {("sym@50,0", "no_tag"): VALVE}
    assert s.for_job(1) == [("sym@50,0", "no_tag")]


def test_a_valve_in_doubt_still_needs_its_tag():
    d, _ = chain(("CentrifugalPump", "P-1"), ("GateValve", None), ("Tank", "T-1"))
    s = scope(d, [q("half_open", "sym@50,0"), q("no_tag", "sym@50,0")], "P-1", LINKS)
    assert s.for_job(0) == [("sym@50,0", "half_open"), ("sym@50,0", "no_tag")]


def test_one_line_number_per_stretch_and_only_where_the_fluid_hangs_on_it():
    d = Drawing()
    pump, tee = d.place("CentrifugalPump", 0, 0, tag="P-1"), d.place("PipeTee", 25, 0)
    v1, drain = d.place("GateValve", 50, 0, tag="V-1"), d.place("BallValve", 25, 30, tag="V-2")
    tank = d.place("Tank", 100, 0, tag="T-1")
    for a, ap, b, bp in ((pump, "discharge", tee, "a"), (tee, "b", v1, "in"),
                         (tee, "c", drain, "in"), (v1, "out", tank, "in")):
        d.connect(a.id, ap, b.id, bp).route_points = [(a.x, a.y), (b.x, b.y)]
    d.pipes[3].fluid_code = "MeOH"        # the stretch to the tank already says what is in it
    questions = [q("no_line", "pipe@10,0"), q("no_line", "pipe@40,0"), q("no_line", "pipe@75,0")]
    s = scope(d, questions, "P-1", LINKS)
    # From the pump through the tee is one stretch: one answer, asked once.
    assert s.needed == {("pipe@10,0", "no_line"): LINE}
    assert s.count(1) == 3 and s.for_job(1) == [("pipe@10,0", "no_line")]


def test_a_line_leaving_the_sheet_needs_its_number_to_be_matched_on_the_next():
    d, items = chain(("CentrifugalPump", "P-1"), ("GateValve", "V-1"),
                     ("FlowOutPipeOffPageConnector", "去 C-201"))
    for pipe in d.pipes:
        pipe.fluid_code = "MeOH"
    s = scope(d, [q("no_line", "pipe@25,0"), q("no_line", "pipe@75,0")], "P-1", LINKS)
    assert s.needed == {("pipe@75,0", "no_line"): LINE}


def test_the_job_list_puts_connections_first_and_the_nearest_first():
    d, _ = chain(("CentrifugalPump", "P-1"), ("GateValve", None), ("GateValve", None),
                 ("Tank", "T-1"))
    questions = [q("no_tag", "sym@100,0"), q("no_tag", "sym@50,0"), q("open_end", "open@0,0"),
                 q("unknown_fluid", "fluid@XX"), q("no_tag", "sym@150,0")]
    s = scope(d, questions, "P-1", LINKS)
    assert s.for_job(1) == [("open@0,0", "open_end"), ("sym@50,0", "no_tag"),
                            ("sym@100,0", "no_tag"), ("fluid@XX", "unknown_fluid")]
