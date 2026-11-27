"""Around a pump: block valves on every line, a check valve on one of them.

A rebuilt drawing that misses a valve looks finished, so these ask from the
pump's side. They only ask — what the plant has is not decided by a rule."""
import ezdxf

from openpnid import cad_import, expected
from openpnid.cad_import import Mapping
from openpnid.cad_review import KINDS
from openpnid.model import Drawing


def pump_between(*suction, discharge=("SwingCheckValve", "GateValve")):
    """Tank -> suction parts -> pump -> discharge parts -> off the sheet."""
    d = Drawing()
    tank = d.place("Tank", 0, 0, tag="T-1")
    pump = d.place("CentrifugalPump", 100, 0, tag="P-1")
    out = d.place("FlowOutPipeOffPageConnector", 200, 0, tag="去 E-1")
    last, port = tank, "out"
    for cls in suction:
        it = d.place(cls, 50, 0)
        d.connect(last.id, port, it.id, "in")
        last, port = it, "out"
    d.connect(last.id, port, pump.id, "suction")
    last, port = pump, "discharge"
    for cls in discharge:
        it = d.place(cls, 150, 0)
        d.connect(last.id, port, it.id, "in")
        last, port = it, "out"
    d.connect(last.id, port, out.id, "in")
    return d


def found(d):
    return sorted((f.kind, f.machine.tag) for f in expected.find(d))


def test_a_pump_with_its_valves_raises_nothing():
    assert found(pump_between("GateValve")) == []


def test_a_line_with_no_valve_is_asked_about():
    d = pump_between()
    assert found(d) == [("no_block", "P-1")]
    assert "T-1" in expected.find(d)[0].detail


def test_both_lines_without_valves_are_two_questions():
    d = pump_between(discharge=())
    assert found(d) == [("no_block", "P-1"), ("no_block", "P-1"), ("no_check", "P-1")]


def test_no_check_valve_is_asked_about():
    assert found(pump_between("GateValve", discharge=("GateValve",))) == [("no_check", "P-1")]


def test_a_check_valve_just_past_the_block_valve_still_counts():
    assert found(pump_between("GateValve", discharge=("GateValve", "SwingCheckValve"))) == []


def test_an_actuated_control_valve_is_not_a_block_valve():
    d = pump_between("GateValve", discharge=("SwingCheckValve", "GlobeValve"))
    assert found(d) == []            # a hand globe valve is a valve that was read
    globe = next(i for i in d.items if i.dexpi_class == "GlobeValve")
    d.actuate(globe.id)
    assert found(d) == [("no_block", "P-1")]


def test_an_unread_part_on_the_way_is_named_as_the_likely_valve():
    d = pump_between("CustomPipingComponent")
    f = expected.find(d)
    assert [x.kind for x in f] == ["no_block"] and "认不出" in f[0].detail


def test_the_walk_goes_through_tees():
    d = pump_between("GateValve", discharge=("SwingCheckValve", "GateValve"))
    pump = next(i for i in d.items if i.tag == "P-1")
    tee = d.place("PipeTee", 120, 0)
    vessel = d.place("Tank", 120, 50, tag="T-2")
    # a branch straight off the pump's drain to a second tank, through a tee
    d.connect(pump.id, "drain", tee.id, "a")
    d.connect(tee.id, "b", vessel.id, "in")
    assert found(d) == [("no_block", "P-1")]
    assert "T-2" in expected.find(d)[0].detail


def test_a_compressor_is_held_to_the_same():
    assert expected.is_machine("CentrifugalCompressor")
    assert expected.is_machine("ReciprocatingPump")
    assert not expected.is_machine("Tank")


def test_a_pump_on_no_line_is_left_to_the_unconnected_question():
    d = Drawing()
    d.place("CentrifugalPump", 0, 0, tag="P-9")
    assert found(d) == []


def test_the_questions_have_a_place_in_the_review_list():
    assert {"no_block", "no_check"} <= set(KINDS)
    assert KINDS["no_block"][0] == KINDS["no_check"][0] == "link"


def test_a_rebuilt_sheet_asks_them(tmp_path):
    """A pump block wired straight to an off-sheet arrow and a tank, no valves."""
    doc = ezdxf.new()
    pump = doc.blocks.new("PUMP")
    pump.add_circle((0, 0), 4)
    tank = doc.blocks.new("TANK")
    tank.add_lwpolyline([(-8, -10), (8, -10), (8, 10), (-8, 10)], close=True)
    msp = doc.modelspace()
    msp.add_blockref("TANK", (40, 100))
    msp.add_blockref("PUMP", (100, 100))
    msp.add_line((48, 100), (96, 100))
    msp.add_line((104, 100), (200, 100))
    msp.add_text("P-10001", dxfattribs={"insert": (96, 92), "height": 2})
    msp.add_text("T-10001", dxfattribs={"insert": (36, 80), "height": 2})
    path = tmp_path / "pump.dxf"
    doc.saveas(path)
    _, report = cad_import.load(path, Mapping(
        pipe_layers=["0"], line_pattern=r"^(?P<dn>\d+)-(?P<fluid>[A-Z]+)(?P<no>\d+)",
        tag_pattern=r"^[A-Z]{1,3}-\d{5}$", window=[0, 0, 400, 300],
        blocks={"PUMP": "CentrifugalPump", "TANK": "Tank"}))
    asked = [r for r in report.review if r["kind"] in ("no_block", "no_check")]
    assert {r["kind"] for r in asked} == {"no_block", "no_check"}
    assert all(r["ref"] for r in asked)
