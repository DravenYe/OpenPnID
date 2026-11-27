"""检修设备上没接管线的管嘴。

漏画一根管，或 CAD 漏识别一根管，那一侧的能量源就从方案里消失了，而方案看起来照样能完备。
一根都没接的已经由 topology_sanity() 阻断；接了一部分的只告警，因为备用口、排净口常常就是不接管的。
"""
import pytest

from eip.dexpi_io import load_drawing
from eip.plan import Plan
from eip.rules import load_rules
from eip.topology import Topology
from openpnid import proteus
from openpnid.demo import methanol_transfer
from openpnid.model import Drawing


@pytest.fixture(scope="module")
def rules():
    return load_rules()


def _plan(drawing, tag, rules, tmp_path):
    topo = Topology(load_drawing(proteus.write(drawing, tmp_path / "t.xml"), "T"), rules)
    return Plan(topo, rules, topo.find_by_tag(tag), work_type="intrusive", title=tag, plan_id="T")


def _line(tmp_path, rules, scope):
    """泵只接了出口：进口和排净口都空着。罐一根都没接。"""
    d = Drawing()
    d.place("Tank", 100, 100, tag="T-1")
    pump = d.place("CentrifugalPump", 300, 100, tag="P-1")
    valve = d.place("BallValve", 400, 100, tag="V-1")
    d.connect(pump.id, "discharge", valve.id, "in")
    return _plan(d, scope, rules, tmp_path)


def _warnings(plan):
    return [e for e in plan.validation_errors() if e.get("kind") == "scope_nozzle_unconnected"]


def test_a_pump_with_an_open_suction_is_reported(tmp_path, rules):
    plan = _line(tmp_path, rules, "P-1")
    [(label, nozzles)] = plan.unconnected_scope_nozzles()
    assert label == "P-1" and len(nozzles) == 2
    [warning] = _warnings(plan)
    assert warning["severity"] == "warning"
    assert "P-1" in warning["detail"] and "2 个管嘴" in warning["detail"]


def test_it_does_not_block_because_spare_nozzles_are_normal(tmp_path, rules):
    plan = _line(tmp_path, rules, "P-1")
    assert all(e["severity"] != "blocking" for e in _warnings(plan))
    assert not plan.topology_sanity()


def test_equipment_with_nothing_connected_is_blocked_instead(tmp_path, rules):
    plan = _line(tmp_path, rules, "T-1")
    assert not _warnings(plan)
    assert [i["kind"] for i in plan.topology_sanity()] == ["scope_not_connected"]
    assert not plan.completeness()["design_complete"]


def test_a_fully_connected_pump_says_nothing(tmp_path, rules):
    plan = _plan(methanol_transfer(), "P-101A", rules, tmp_path)
    assert not plan.unconnected_scope_nozzles()


def test_valves_in_scope_are_not_checked(tmp_path, rules):
    plan = _line(tmp_path, rules, "V-1")
    assert not plan.unconnected_scope_nozzles()


def test_a_nozzle_that_carries_a_tapping_point_is_not_open(tmp_path, rules):
    """Most open nozzles in the ChemE-as-Code packages were instrument taps:
    the file names them as an instrument's SensingLocation and they have no
    pipe on purpose. Counting them made 42 of 114 items warn; 11 did after."""
    from openpnid.model import Bubble
    plan = _line(tmp_path, rules, "P-1")
    [(_, before)] = plan.unconnected_scope_nozzles()
    plant = plan.topo.drawing.plant
    pump = next(i for i in plant.items if i.tag == "P-1")
    used = {(p.from_item, p.from_port) for p in plant.pipes} | {
        (p.to_item, p.to_port) for p in plant.pipes}
    tapped = next(p for p in pump.ports if (pump.id, p.name) not in used)
    plant.bubbles.append(Bubble(id="PI-1", tag="PI-1", first="P", succ="I", x=0, y=0,
                                attached_to=pump.id, attached_port=tapped.name))
    [(_, after)] = plan.unconnected_scope_nozzles()
    assert len(after) == len(before) - 1


def test_the_importer_keeps_which_nozzle_an_instrument_taps():
    from pathlib import Path
    from openpnid.importer import load
    d, _ = load(Path(__file__).resolve().parents[2] / "openpnid/samples/reference_pid.xml")
    tapped = [b for b in d.bubbles if b.attached_port]
    assert tapped
    for b in tapped:
        item = next(i for i in d.items if i.id == b.attached_to)
        assert b.attached_port in {p.name for p in item.ports}
