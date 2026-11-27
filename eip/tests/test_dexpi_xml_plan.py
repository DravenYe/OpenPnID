"""The same plant in either format has to give the same isolation answer."""
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from eip.dexpi_io import load_drawing
from eip.plan import Plan
from eip.rules import load_rules
from eip.topology import Topology
from eip import SAMPLE_C01

ROOT = Path(__file__).resolve().parents[2]
XML = ROOT / "openpnid/samples/reference_pid.xml"
PROTEUS = SAMPLE_C01


def _facts(path, rules):
    topo = Topology(load_drawing(path, "C01"), rules)

    def name(uuid):
        return re.sub(r"-(\d+)", r"\1", topo.nodes[uuid].proteus_id)

    facts = {"isolatable": sorted(map(name, topo.isolatable_nodes())),
             "control": sorted(map(name, topo.control_valve_nodes())),
             "sources": sorted(map(name, topo.energy_sources())),
             "dangling": len(topo.dangling), "edges": topo.graph.number_of_edges()}
    for tag in ("P4712", "P4711", "T4750", "H1007", "H1008"):
        plan = Plan(topo, rules, topo.find_by_tag(tag))
        plan.seed_from_algorithm()
        facts[tag] = sorted((name(b.source_uuid), b.originally_connected, b.covered)
                            for b in plan.boundaries)
    return facts


@pytest.mark.parametrize("rule_set", ["hsg253"])
def test_both_formats_give_the_same_answer(rule_set):
    if not PROTEUS.exists():
        pytest.skip("缺样本")
    rules = load_rules(ROOT / f"eip/rules/{rule_set}.json")
    assert _facts(XML, rules) == _facts(PROTEUS, rules)


def test_coordinates_land_on_the_published_drawing():
    drawing = load_drawing(XML, "C01")
    assert drawing.extent == (420.0, 297.0)
    assert drawing.svg_path is not None
    assert drawing.xy_svg("Tank1") is not None


def test_a_persistent_identifier_reaches_the_plan(tmp_path):
    tree = ET.parse(XML)
    valve = next(o for o in tree.getroot().iter("Object") if o.get("id") == "BallValve1")
    holder = ET.SubElement(valve, "Components", property="PersistentIdentifiers")
    ident = ET.SubElement(holder, "Object", type="Core/PersistentIdentifier")
    for name, text in (("Context", "cmms"), ("Value", "84187274")):
        ET.SubElement(ET.SubElement(ident, "Data", property=name), "String").text = text
    path = tmp_path / "with-id.xml"
    tree.write(path, encoding="utf-8")

    assert load_drawing(path, "C01").stable_ids == {"BallValve1": "cmms:84187274"}


def test_a_drawing_written_as_dexpi_xml_gives_the_same_plan(tmp_path):
    from openpnid import dexpi_xml_write, proteus
    from openpnid.demo import methanol_transfer

    drawing = methanol_transfer()
    rules = load_rules()

    def plan_of(path):
        topo = Topology(load_drawing(path, "U"), rules)
        plan = Plan(topo, rules, topo.find_by_tag("P-101A"))
        plan.seed_from_algorithm()
        return (sorted(p.tag for p in plan.points),
                sorted((b.source_label, b.originally_connected) for b in plan.boundaries))

    assert (plan_of(dexpi_xml_write.write(drawing, tmp_path / "a.dexpi.xml"))
            == plan_of(proteus.write(drawing, tmp_path / "a.xml")))


@pytest.mark.parametrize("fmt", ["proteus", "dexpi"])
def test_a_gap_is_still_reported_after_the_drawing_is_rewritten(tmp_path, fmt):
    """Rewriting a drawing must not make the plan look better than it was."""
    from openpnid import dexpi_xml_write, proteus
    from openpnid.importer import load

    writer = proteus.write if fmt == "proteus" else dexpi_xml_write.write
    path = writer(load(XML)[0], tmp_path / "rewritten.xml")
    rules = load_rules()
    topo = Topology(load_drawing(path, "C01"), rules)
    assert {d["line_number"] for d in topo.dangling} == {"47130", "47131", "47140", "47141"}
    plan = Plan(topo, rules, topo.find_by_tag("P4712"), work_type="intrusive")
    assert sum(g["reason"] == "dangling_connection" for g in plan.known_gaps()) == 4
