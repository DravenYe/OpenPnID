"""The rule set against HSG 253 itself.

The worked examples are the ones in Appendix 6, with the book's own answers.
"""
import json
import re
from pathlib import Path

import pytest

from eip.dexpi_io import load_drawing
from eip.plan import Plan, Point
from eip.rules import available_rule_sets, load_rules
from eip.topology import Topology
from openpnid import proteus
from openpnid.demo import methanol_transfer
from openpnid.model import Drawing

ROOT = Path(__file__).resolve().parents[2]
BIG, MID, SMALL = "≥20 cm", "5–20 cm", "≤5 cm"
HIGH, MEDIUM, LOW = ">50 barg", "10–50 barg", "≤10 barg"


@pytest.fixture(scope="module")
def rules():
    return load_rules()


def test_it_is_the_only_rule_set():
    assert [r["file"] for r in available_rule_sets()] == ["hsg253.json"]


@pytest.mark.parametrize("name, substance, line, pressure, location, release, outcome, code", [
    ("苯泵", "1", BIG, MEDIUM, "H", "H", "A", "R"),
    ("苯泵（易燃）", "2", BIG, MEDIUM, "H", "H", "A", "R"),
    ("烃和氢氟酸泵", "1", BIG, MEDIUM, "H", "H", "A", "R"),
    ("超高压蒸汽泵", "2", BIG, HIGH, "H", "H", "A", "R"),
    ("液化丁烷泵", "2", MID, MEDIUM, "H", "M", "B", "I"),
    ("消防水总管", "5", BIG, LOW, "L", "M", "C", "III"),
    ("汽油管线", "2", MID, LOW, "M", "L", "C", "II"),
    ("汽油管线（致癌）", "1", MID, LOW, "M", "L", "C", "I"),
    ("甲烷管线", "2", BIG, HIGH, "M", "H", "B", "I"),
])
def test_appendix_6_worked_examples(rules, name, substance, line, pressure, location,
                                    release, outcome, code):
    found = rules.qra_lookup(substance, line, pressure, location)
    assert (found["release_factor"], found["outcome_factor"], found["code"]) == (
        release, outcome, code), name


def test_the_steam_line_example_comes_out_the_same_either_way(rules):
    """The book gives release M for 20 cm at 15 barg where its Table D gives H.
    The table is what is implemented; the answer the book reaches does not move."""
    assert rules.qra_lookup("2", BIG, MEDIUM, "M")["code"] == "I"


def test_tables_f_and_g_cell_by_cell(rules):
    m = rules.qra_matrix
    assert m["outcome_factor_table"]["table"] == {
        "H": {"H": "A", "M": "B", "L": "B"}, "M": {"H": "B", "M": "B", "L": "C"},
        "L": {"H": "B", "M": "C", "L": "C"}}
    table = m["baseline_matrix"]["table"]
    assert [[table[c][o] for o in "ABC"] for c in "12345"] == [
        ["R", "I", "I"], ["R", "I", "II"], ["I", "II", "II"],
        ["II", "II", "II"], ["II", "III", "III"]]


def test_figure_4_is_the_whole_set_of_methods(rules):
    by_category = {}
    for method in rules.methods:
        if method.get("category"):
            by_category.setdefault(method["category"], set()).add(method["id"])
    assert by_category == {
        "positive": {"physical_disconnection", "dbb_and_spade", "sbb_and_spade"},
        "proved": {"dbb", "double_seals_single_body", "sbb"},
        "non_proved": {"double_valve", "single_valve"}}


def test_positive_isolation_is_not_called_positive_pressure():
    for path in (ROOT / "eip/rules/hsg253.json", ROOT / "eip/plan.py",
                 ROOT / "eip/web/index.html", ROOT / "eip/README.md"):
        assert "正压" not in path.read_text(encoding="utf-8"), path


def test_the_rules_cite_nothing_but_hsg_253():
    text = (ROOT / "eip/rules/hsg253.json").read_text(encoding="utf-8")
    assert not re.search(r"GB ?30871|OSHA|BASF", text)


def _topology(drawing, rules, tmp_path):
    return Topology(load_drawing(proteus.write(drawing, tmp_path / "t.xml"), "T"), rules)


def _line_from(source_class, tmp_path, rules):
    d = Drawing()
    k = d.place(source_class, 100, 100, tag="K-1")
    a = d.place("BallValve", 150, 100, tag="V-1")
    p = d.place("CentrifugalPump", 200, 100, tag="P-1")
    b = d.place("BallValve", 250, 100, tag="V-2")
    t = d.place("Tank", 300, 100, tag="T-1")
    d.connect(k.id, "out", a.id, "in")
    d.connect(a.id, "out", p.id, "suction")
    d.connect(p.id, "discharge", b.id, "in")
    d.connect(b.id, "out", t.id, "in")
    return _topology(d, rules, tmp_path)


def test_equipment_nobody_classified_counts_as_an_energy_source(tmp_path, rules):
    """The rule set says nothing about silos. Left out, its side of the pump is
    not a boundary and the plan calls itself complete with a path missing."""
    topo = _line_from("Silo", tmp_path, rules)
    plan = Plan(topo, rules, topo.find_by_tag("P-1"), work_type="no_break")
    plan.seed_from_algorithm()
    assert "K-1" in {b.source_label for b in plan.boundaries}
    assert {"V-1", "V-2"} <= {p.proteus_id if not p.tag else p.tag for p in plan.points}


def test_an_unclassified_source_says_so(tmp_path, rules):
    topo = _line_from("Silo", tmp_path, rules)
    plan = Plan(topo, rules, topo.find_by_tag("P-1"), work_type="no_break")
    boundary = next(b for b in plan.boundaries if b.source_label == "K-1")
    assert boundary.source_type == "unclassified"


@pytest.mark.parametrize("machine", ["ReciprocatingCompressor", "RotaryPump"])
def test_a_compressor_is_a_pressure_source_like_a_pump(machine, tmp_path, rules):
    """Appendix 7 paragraph 6 names pumps and compressors together as prime movers."""
    topo = _line_from(machine, tmp_path, rules)
    plan = Plan(topo, rules, topo.find_by_tag("P-1"), work_type="no_break")
    boundary = next(b for b in plan.boundaries if b.source_label == "K-1")
    assert boundary.source_type == "pressure_source"


def test_a_furnace_is_a_source_like_a_vessel(tmp_path, rules):
    """HSG 253 does not name furnaces; its coil holds fluid at high temperature
    and pressure (paragraph 17), as a vessel does. ChemE-as-Code's ammonia
    package has a reformer furnace that blocked every path through it."""
    topo = _line_from("Furnace", tmp_path, rules)
    plan = Plan(topo, rules, topo.find_by_tag("P-1"), work_type="no_break")
    boundary = next(b for b in plan.boundaries if b.source_label == "K-1")
    assert boundary.source_type == "static_head"
    assert not topo.unclassified_nodes()


# Subtypes of Vessel, Compressor, Pump, Blower, Fan, Heater, HeatExchanger, Flare and
# LoadingUnloadingSystem in DEXPI 2.0.1 that the
# rule set leaves to the engineer on purpose, so they come out as "unclassified":
# a silo holds solids, and the two ejectors have no moving parts (their energy
# comes in on the motive fluid line, which is a boundary of its own).
LEFT_TO_THE_ENGINEER = {"Silo", "AirEjector", "EjectorPump"}
FAMILIES = ("Vessel", "Compressor", "Pump", "Blower", "Fan", "Heater", "HeatExchanger",
            "Flare", "LoadingUnloadingSystem")


def _dexpi_subtypes(*names):
    import xml.etree.ElementTree as ET
    root = ET.parse(ROOT / "DEXPI 2.0.1/Dexpi.xmi").getroot()
    xmi = "{http://schema.omg.org/spec/XMI/2.1}"
    classes = {el.get(xmi + "id"): el for el in root.iter()
               if el.get(xmi + "type") == "uml:Class"}
    parents = {el.get("name"): {classes[g.get("general")].get("name")
                                for g in el.findall("generalization")
                                if g.get("general") in classes}
               for el in classes.values()}
    found, todo = set(names), list(names)
    while todo:
        name = todo.pop()
        for child, ps in parents.items():
            if name in ps and child not in found:
                found.add(child)
                todo.append(child)
    return found


def test_every_kind_of_vessel_and_machine_is_decided(rules):
    """Other people's DEXPI files use plain `Vessel` (ChemE-as-Code's methanol
    package does throughout). A class nobody decided blocks every path through it."""
    kinds = _dexpi_subtypes(*FAMILIES)
    assert {"Vessel", "PressureVessel", "Tank", "Compressor", "CentrifugalCompressor",
            "Pump", "CentrifugalPump", "Blower", "Fan", "RadialFan",
            "Heater", "Furnace", "Boiler", "SteamGenerator",
            "HeatExchanger", "AirCoolingSystem"} <= kinds
    undecided = kinds - rules.known_classes() - LEFT_TO_THE_ENGINEER
    assert not undecided
    assert not LEFT_TO_THE_ENGINEER & rules.known_classes()


@pytest.fixture
def pump(tmp_path, rules):
    topo = _topology(methanol_transfer(), rules, tmp_path)
    return topo, topo.find_by_tag("P-101A")


def _blocking(plan):
    return [e["detail"] for e in plan.validation_errors()
            if e["severity"] == "blocking" and e.get("stage") != "execution"]


def test_no_work_type_is_assumed(pump, rules):
    plan = Plan(pump[0], rules, pump[1])
    assert plan.work_type is None
    assert any("作业类型" in line for line in _blocking(plan))


@pytest.mark.parametrize("work_type", ["confined_space", "extended_term"])
def test_a_closed_valve_is_not_enough_where_the_tool_does_not_apply(pump, rules, work_type):
    plan = Plan(pump[0], rules, pump[1], work_type=work_type)
    plan.seed_from_algorithm()
    req = plan.category_requirement()
    assert req["required_category"]["id"] == "positive"
    assert req["meets_requirement"] is False


def _assess(plan, **inputs):
    for b in plan.boundaries:
        if b.originally_connected:
            plan.boundary_qra[b.boundary_id] = dict(inputs)


def test_every_connected_boundary_needs_a_baseline(pump, rules):
    plan = Plan(pump[0], rules, pump[1], work_type="intrusive")
    plan.seed_from_algorithm()
    assert any("基线评估" in line for line in _blocking(plan))
    assert not any("cw" in line.lower() for line in _blocking(plan)), \
        "连不到检修对象的边界不用评估"


def test_the_worse_of_two_substance_categories_decides(pump, rules):
    plan = Plan(pump[0], rules, pump[1], work_type="intrusive")
    boundary = next(b for b in plan.boundaries if b.originally_connected)
    plan.boundary_qra[boundary.boundary_id] = {
        "substance_category": "2", "substance_category_2": "1",
        "pressure_bucket": LOW, "location_factor": "M"}
    assert plan.boundary_requirement(boundary)["code"] == "I"


def test_the_line_size_comes_from_the_drawing(pump, rules):
    plan = Plan(pump[0], rules, pump[1], work_type="intrusive")
    boundary = next(b for b in plan.boundaries if b.source_label == "T-101")
    assert plan.line_size_bucket(boundary) == MID      # DN80 on the way from the tank


def test_below_baseline_needs_an_independent_approval(pump, rules):
    plan = Plan(pump[0], rules, pump[1], work_type="intrusive")
    plan.seed_from_algorithm()
    _assess(plan, substance_category="1", pressure_bucket=LOW, location_factor="M")
    assert any("低于基线" in line for line in _blocking(plan))

    _assess(plan, substance_category="1", pressure_bucket=LOW, location_factor="M",
            variation_reason="短时作业", variation_approved_by="技术负责人")
    assert not any("基线（物质类别" in line for line in _blocking(plan))
    assert any("variation" in e["detail"] for e in plan.validation_errors()
               if e["severity"] == "warning")


def test_sbb_on_a_hazardous_substance_needs_the_same_justification(pump, rules):
    plan = Plan(pump[0], rules, pump[1], work_type="intrusive")
    plan.seed_from_algorithm()
    for point in plan.points:
        plan.update_point(point.point_id, method="sbb")
    _assess(plan, substance_category="3", pressure_bucket=LOW, location_factor="L")
    assert any("第 120 段" in line for line in _blocking(plan))


def test_a_result_of_r_cannot_be_passed_without_a_conclusion(pump, rules):
    plan = Plan(pump[0], rules, pump[1], work_type="intrusive")
    _assess(plan, substance_category="1", line_size_bucket=BIG,
            pressure_bucket=MEDIUM, location_factor="H")
    assert any("需进一步考虑" in line for line in _blocking(plan))


def test_a_saved_plan_keeps_having_no_work_type(pump, rules, tmp_path):
    plan = Plan(pump[0], rules, pump[1])
    path = plan.save(tmp_path / "plan.json")
    assert json.loads(path.read_text(encoding="utf-8"))["work_type"] is None


def test_the_methodology_shows_the_tables_the_rules_use(rules):
    """The guide and the rule file are read side by side, so they have to agree."""
    page = (ROOT / "docs/HSG253-方法论.html").read_text(encoding="utf-8")
    cells = re.compile(r'<td class="c">([A-Z]+)</td>')
    rows = {re.search(r"<tr><td>(.+?)</td>", row).group(1): cells.findall(row)
            for row in page.split("\n")
            if row.startswith("<tr><td>") and row.count('class="c"') == 3}
    release = rules.qra_matrix["release_factor_table"]["table"]
    for line, values in (("≥20 cm", release["≥20 cm"]), ("5–20 cm", release["5–20 cm"]),
                         ("≤5 cm", release["≤5 cm"])):
        assert rows[line] == list(values.values())
    baseline = rules.qra_matrix["baseline_matrix"]["table"]
    for category, values in baseline.items():
        assert rows[category] == [values[o] for o in "ABC"]
    for work_type in rules.work_types.values():
        assert work_type["label"].split("（")[0] in page
    assert "正压隔离" not in page.replace("不要译成“正压隔离”", "")


def test_the_methodology_is_reachable_from_the_tool():
    from eip import server

    assert server.app.test_client().get("/method").status_code == 200
