"""A drawing written by openpnid goes through eip, and survives revisions.

The two tests that call pyDEXPI directly are an independent reader of our
output. It is AGPL, so it stays out of the code and they skip without it.
"""
from pathlib import Path

import pytest

from openpnid.demo import methanol_transfer, pump_loop
from openpnid.proteus import write as write_xml
from openpnid.svg import write as write_svg

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def xml_path(tmp_path):
    d = pump_loop()
    p = write_xml(d, tmp_path / "pump-loop.xml")
    write_svg(d, tmp_path / "pump-loop.svg")
    return p


def test_pydexpi_loads_pump_loop(xml_path):
    pytest.importorskip("pydexpi")
    from pydexpi.loaders.proteus_serializer import ProteusSerializer
    model = ProteusSerializer().load(xml_path.parent, xml_path.name)
    tags = [getattr(i, "tagName", None) for i in model.conceptualModel.taggedPlantItems]
    assert "P-101" in tags


def test_eip_sees_isolatable_valves_and_boundaries(xml_path):
    from eip.dexpi_io import load_drawing
    from eip.plan import Plan
    from eip.rules import load_rules
    from eip.topology import Topology

    rules = load_rules()
    topo = Topology(load_drawing(xml_path, "PID-P101"), rules)
    assert topo.graph.number_of_edges() > 0
    isol = [topo.nodes[u].label() for u in topo.isolatable_nodes()]
    assert any("V-101" in s or "BallValve-1" in s for s in isol)
    assert any("V-102" in s or "BallValve-2" in s for s in isol)
    scope = topo.find_by_tag("P-101")
    plan = Plan(topo, rules, scope)
    assert len(plan.boundaries) >= 1
    assert plan.completeness().get("topology_trustworthy") is True


def test_eip_methanol_spare_and_control_valve(tmp_path):
    from eip.dexpi_io import load_drawing
    from eip.plan import Plan
    from eip.rules import load_rules
    from eip.topology import Topology

    xml = write_xml(methanol_transfer(), tmp_path / "methanol-transfer.xml")
    write_svg(methanol_transfer(), tmp_path / "methanol-transfer.svg")
    rules = load_rules()
    topo = Topology(load_drawing(xml, "PID-MeOH-101"), rules)
    assert topo.graph.number_of_edges() > 0
    labels = {topo.nodes[u].label() for u in topo.isolatable_nodes()}
    cv = {topo.nodes[u].label() for u in topo.control_valve_nodes()}
    assert any("FV-101" in s for s in cv)
    assert "FV-101" not in labels
    assert "V-102" in labels and "V-104" in labels and "V-REC" in labels
    scope = topo.find_by_tag("P-101A")
    plan = Plan(topo, rules, scope)
    src = [getattr(b, "source_label", None) or str(getattr(b, "source", ""))
           for b in plan.boundaries if getattr(b, "originally_connected", True)]
    joined = " ".join(src)
    assert "P-101B" in joined and "T-101" in joined
    assert len(plan.boundaries) >= 2
    assert plan.completeness().get("topology_trustworthy") is True


CASES = ROOT / "data/TrainingTestCases-master"
HEX = CASES / ("dexpi 1.2/example pids/C01 the complete DEXPI PnID/"
               "C01V01-HEX.EX03.xml")


def test_vendor_drawing_reaches_eip(tmp_path):
    """The whole point of the importer: someone else's drawing, analysed.

    pyDEXPI cannot read that export directly — it wants a DEXPI 1.3 version
    marker the file does not carry, and dies on `ver[0:3]`. Going through
    OpenPnID normalises it, so the chain that matters —

        vendor export → OpenPnID import → DEXPI → eip isolation plan

    — works without anyone redrawing anything.
    """
    if not HEX.exists():
        pytest.skip("没有 TrainingTestCases")
    from openpnid.importer import load
    from eip.dexpi_io import load_drawing
    from eip.plan import Plan
    from eip.rules import load_rules
    from eip.topology import Topology

    drawing, report = load(HEX)
    assert report.topology_fair >= 0.85, f"拓扑只有 {report.topology_fair:.0%}"
    assert drawing.actuations, "执行机构与阀的关联没导进来"

    xml = write_xml(drawing, tmp_path / "hex.xml")
    write_svg(drawing, tmp_path / "hex.svg")

    rules = load_rules()
    topo = Topology(load_drawing(xml, "HEX-C01"), rules)
    assert topo.graph.number_of_edges() > 10, "图几乎是空的"
    assert topo.isolatable_nodes(), "一个可隔离点都没有"

    scope = topo.find_by_tag("P4711")
    assert scope, "找不到检修对象 P4711"
    plan = Plan(topo, rules, scope)
    assert len(plan.boundaries) >= 1
    assert plan.completeness().get("topology_trustworthy") is True


def test_pydexpi_alone_cannot_read_the_vendor_file():
    """Why the importer is not duplicating eip's dexpi_io.

    If this ever starts passing, pyDEXPI has learned to read it directly
    and the normalising step is worth re-examining.
    """
    if not HEX.exists():
        pytest.skip("没有 TrainingTestCases")
    pytest.importorskip("pydexpi")
    from pydexpi.loaders.proteus_serializer import ProteusSerializer
    with pytest.raises(Exception):
        ProteusSerializer().load(HEX.parent, HEX.name)


def _valve_id() -> str:
    return next(i.id for i in pump_loop().items if i.tag == "V-101")


def _plan_on_pump_loop(xml_path):
    """Saved plan for P-101, plus what it takes to load it against a revision."""
    from eip.dexpi_io import load_drawing
    from eip.plan import Plan, Point
    from eip.rules import load_rules
    from eip.topology import Topology

    rules = load_rules()
    topo = Topology(load_drawing(xml_path, "PID-P101"), rules)
    plan = Plan(topo, rules, topo.find_by_tag("P-101"))
    valve = next(n for n in topo.nodes.values() if n.proteus_id == _valve_id())
    plan.add_point(Point(
        point_id="T-01", method="single_valve", origin="manual",
        component_type=valve.dexpi_class, node_uuid=valve.uuid,
        proteus_id=valve.proteus_id,
        stable_id=getattr(valve, "stable_id", None),
        tag=valve.tag, drawing_no=valve.drawing_no))
    saved = plan.save(xml_path.parent / "plan.json")

    def reload(path):
        fresh = Topology(load_drawing(path, "PID-P101"), rules)
        return Plan.load(saved, fresh, rules), fresh
    return reload


def _point(plan):
    return next(p for p in plan.points if p.point_id == "T-01")


def test_a_plan_survives_the_file_renumbering_its_objects(xml_path, tmp_path):
    """`ID` is only unique within a file. Same valve under a different `ID` in
    the next revision: the plan must still find it."""
    reload = _plan_on_pump_loop(xml_path)

    rev = tmp_path / "rev2.xml"
    rev.write_text(xml_path.read_text(encoding="utf-8")
                   .replace(f'"{_valve_id()}', '"Renumbered-7'), encoding="utf-8")
    plan, topo = reload(rev)

    assert not [w for w in plan.load_warnings
                if w["kind"] == "reference_unresolved"]
    assert topo.nodes[_point(plan).node_uuid].proteus_id.startswith("Renumbered-7")


def test_a_plan_is_not_carried_onto_a_replacement_valve(xml_path, tmp_path):
    """V-101 is taken out and a new valve lands on the same `ID`. The file
    looks just as it did, and a plan going by `ID` would lock out a valve
    nobody assessed. It has to say it lost the point instead."""
    from openpnid.importer import load
    from openpnid.proteus import write as write_xml

    reload = _plan_on_pump_loop(xml_path)
    drawing, _ = load(xml_path)
    old = drawing.get(_valve_id())
    ends = [(p.from_item, p.from_port, p.to_item, p.to_port)
            for p in drawing.pipes if old.id in (p.from_item, p.to_item)]
    drawing.remove(old.id)
    new = drawing.place("BallValve", old.x, old.y, tag="V-999", item_id=old.id)
    assert new.id == old.id
    for port, (a, a_port, b, b_port) in zip(new.ports, ends):
        drawing.connect(a, port.name if a == old.id else a_port,
                        b, port.name if b == old.id else b_port)
    rev = write_xml(drawing, tmp_path / "rev2.xml")

    plan, topo = reload(rev)

    assert _point(plan).node_uuid is None
    assert _point(plan).ref_unresolved
    assert any(w["kind"] == "reference_unresolved"
               and w["severity"] == "blocking" for w in plan.load_warnings)


def test_a_bubble_measuring_and_signalling_the_same_valve_keeps_both(tmp_path):
    """FT-101 对 FV-101 既有测量线又有信号线：两种关系都在，都进 known_gaps 的排除边。

    plant_graph 是简单图，原来后加的信号线会把测量线盖掉（和 pyDEXPI 连接图对比时查出来的）。
    """
    from eip.dexpi_io import load_drawing
    from eip.rules import load_rules
    from eip.topology import Topology, plant_graph

    xml = write_xml(methanol_transfer(), tmp_path / "methanol.xml")
    drawing = load_drawing(xml, "methanol")
    graph = plant_graph(drawing)
    tags = {n: d.get("tagName") for n, d in graph.nodes(data=True)}
    pair = [d for a, b, d in graph.edges(data=True)
            if {tags[a], tags[b]} == {"FT-101", "FV-101"}
            and "ProcessInstrumentationFunction" in (graph.nodes[a]["dexpi_class"],
                                                     graph.nodes[b]["dexpi_class"])]
    assert len(pair) == 1
    assert set(pair[0]["dexpi_classes"]) == {"MeasuringLineFunction", "SignalConveyingFunction"}

    topo = Topology(drawing, load_rules())
    excluded = {c for a, b, c in topo.excluded_edges
                if {topo.nodes[a].tag, topo.nodes[b].tag} == {"FT-101", "FV-101"}}
    assert excluded == {"MeasuringLineFunction", "SignalConveyingFunction"}
