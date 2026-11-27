"""DEXPI unit two: what the things on the drawing become in the exported file.

Each answer is derived again here from a fresh export (or a fresh experiment on a copy of the
sample), not from the unit's own numbers, so a change to the exporter that makes a lesson false
fails here and says which one."""
import copy
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from learn import server, units
from learn.units import dexpi_reading as rd
from openpnid import proteus
from openpnid.demo import distillation
from openpnid.dexpi_xml_write import build, dumps
from openpnid.layout import jump_points, signal_lines

ROOT = Path(__file__).resolve().parent.parent
UNIT = "dexpi-reading"
FACTS = json.loads((ROOT / "learn/units/dexpi_facts.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def client():
    return server.app.test_client()


@pytest.fixture(scope="module")
def fresh():
    """A new drawing and its export, independent of the unit's cached copy."""
    d = distillation()
    return d, dumps(d)


def item(n: str) -> dict:
    return next(i for i in units.unit(UNIT)["items"] if i["id"] == n)


def ident(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "_", text)


def by_id(text: str) -> dict:
    return {o.get("id"): o for o in ET.fromstring(text).iter("Object") if o.get("id")}


def test_the_unit_is_in_the_dexpi_track_and_has_seven_questions():
    u = units.unit(UNIT)
    assert u["track"] == "dexpi" and len(u["items"]) == 7 and u["review"] == "unreviewed"
    assert UNIT in [c["id"] for c in units.catalog() if c["track"] == "dexpi"]


def test_a_crossing_leaves_nothing_in_the_file(fresh):
    """No node of the export lies at any of the places the drawing hops over another line."""
    d, text = fresh
    nodes = []
    for o in ET.fromstring(text).iter("Object"):
        if o.get("type") == "Plant/Diagram.PipingNodePosition":
            xy = {x.get("property"): float(x.findtext("Double")) for x in o.iter("Data") if x.get("property") in ("X", "Y")}
            nodes.append((xy["X"], xy["Y"]))
    hops = [p for pts in jump_points(d).values() for p in pts]
    assert hops and nodes
    for hx, hy in hops:
        assert not [n for n in nodes if abs(n[0] - hx) <= 1.0 and abs(n[1] - hy) <= 1.0], (hx, hy)
    assert item("e1")["answer"] == rd.NONE
    rows = dict(map(tuple, item("e1")["facts"]))
    assert rows["红圈处导出文件里的节点数"] == "0" and rows["本图有小半圆的地方"] == f"{len({(round(x, 1), round(y, 1)) for x, y in hops})} 处"


def test_a_four_way_junction_goes_out_as_two_tees_of_three_ends(fresh):
    """The specification's PipeTee has three ends (page 356) and there is no cross (FINDINGS D-15)."""
    d, text = fresh
    assert "three piping ends" in FACTS["PipeTee"]["definition"] and FACTS["PipeTee"]["page"] == 356
    tee = next(i for i in d.items if i.dexpi_class == "PipeTee")
    degree = len([p for p in d.pipes if tee.id in (p.from_item, p.to_item)])
    assert degree == 4                                 # the sample really has four lines meeting
    tees = [o for o in ET.fromstring(text).iter("Object") if o.get("type") == "Plant/Piping.PipeTee"]
    assert len(tees) == 2
    assert all(len([n for n in t.iter("Object") if n.get("type") == "Plant/Piping.PipingNode"]) == 3
               for t in tees)
    ids = {"#" + t.get("id") for t in tees}
    joint = [o for o in ET.fromstring(text).iter("Object") if o.get("type") == "Plant/Piping.Pipe"
             and {r.get("objects") for r in o.findall("References") if r.get("property").endswith("Item")} == ids]
    assert len(joint) == 1
    rows = dict(map(tuple, item("e2")["facts"]))
    assert rows["本图这个汇合点导出成的 PipeTee"] == "2 个" and rows["每个 PipeTee 的接口数"] == "3、3"
    assert item("e2")["answer"] == rd.TEE and len(item("e2")["xml"]) == 2
    assert "D-15" in item("e2")["why"] and "两个 PipeTee" in item("e2")["why"]


def test_each_line_question_names_the_class_the_specification_gives_that_kind_of_line(fresh):
    d, text = fresh
    for n, (bubble, other) in (("e3", ("FC-201", "FE-201")), ("e4", ("FC-201", "FV-201"))):
        line = next(s for s in signal_lines(d) if s.bubble == bubble and s.other == other)
        want = {"measuring": "MeasuringLineFunction", "signal": "SignalLineFunction"}[line.kind]
        assert item(n)["answer"] == want
        # and the specification itself says which is which, in its own definitions
        definition = FACTS[want]["definition"]
        assert ("measured values" if line.kind == "measuring" else "signals") in definition
        assert FACTS[want]["supertypes"] == ["SignalConveyingFunction"]
    # the pipe is not a line of this kind, and the question never says the answer
    for n in ("e3", "e4"):
        assert not re.search(r"LineFunction|Pipe", item(n)["question"])


def test_both_exports_write_the_instrument_lines_with_their_ends(fresh):
    """FINDINGS D-11: the native file has the lines, Source and Target as page 293 has them."""
    d, text = fresh
    kinds = [s.kind for s in signal_lines(d)]
    tree = ET.fromstring(text)
    for cls, kind, source, target in (
            ("MeasuringLineFunction", "measuring", "ProcessSignalGeneratingFunction", "ProcessInstrumentationFunction"),
            ("SignalLineFunction", "signal", "ProcessInstrumentationFunction", "ActuatingFunction")):
        lines = [o for o in tree.iter("Object") if o.get("type") == f"Plant/Instrumentation.{cls}"]
        assert len(lines) == kinds.count(kind)
        types = {o.get("id"): o.get("type") for o in tree.iter("Object") if o.get("id")}
        for line in lines:
            refs = {r.get("property"): r.get("objects").lstrip("#") for r in line.findall("References")}
            assert types[refs["Source"]].endswith(source) and types[refs["Target"]].endswith(target)
    p = proteus.dumps(d)
    assert len(re.findall(r'ComponentClass="MeasuringLineFunction"', p)) == kinds.count("measuring") == 5
    assert len(re.findall(r'ComponentClass="SignalLineFunction"', p)) == kinds.count("signal") == 4
    assert 'ComponentClass="SignalConveyingFunction"' not in p
    assert ["本工具原生 XML 导出里的数量", "5 个"] in item("e3")["facts"] and ["本工具原生 XML 导出里的数量", "4 个"] in item("e4")["facts"]
    assert ["本工具 Proteus 导出里的数量", "5 个"] in item("e3")["facts"] and ["本工具 Proteus 导出里的数量", "4 个"] in item("e4")["facts"]


def test_the_relations_the_lines_stand_for_are_in_the_instrument_function(fresh):
    d, text = fresh
    pif = by_id(text)["FC_201"]
    refs = {(r.get("property"), r.get("objects")) for r in pif.iter("References")}
    assert ("SensingLocation", "#FE_201") in refs
    assert any(p == "Systems" for p, _ in refs)
    for n in ("e3", "e4"):
        assert 'id="FC_201"' in item(n)["xml"][0]["code"] and "SensingLocation" in item(n)["xml"][0]["code"]


def test_a_valves_neighbours_are_in_its_pipes_not_in_a_list_order(fresh):
    """Model route: the pipes that end at, and start at, V-201A. Export route: the Pipe objects that point at it."""
    d, text = fresh
    v = next(i for i in d.items if i.tag == "V-201A")
    up = {ident(p.from_item) for p in d.pipes if p.to_item == v.id}
    down = {ident(p.to_item) for p in d.pipes if p.from_item == v.id}
    objs = by_id(text)
    ins = [o for o in objs.values() if o.get("type") == "Plant/Piping.Pipe"
           and ("TargetItem", "#" + ident(v.id)) in {(r.get("property"), r.get("objects")) for r in o.findall("References")}]
    outs = [o for o in objs.values() if o.get("type") == "Plant/Piping.Pipe"
            and ("SourceItem", "#" + ident(v.id)) in {(r.get("property"), r.get("objects")) for r in o.findall("References")}]
    assert {next(r.get("objects") for r in o.findall("References") if r.get("property") == "SourceItem").lstrip("#") for o in ins} == up
    assert {next(r.get("objects") for r in o.findall("References") if r.get("property") == "TargetItem").lstrip("#") for o in outs} == down
    assert item("e5")["answer"] == rd.PIPES and len(item("e5")["xml"]) == 2
    rows = dict(map(tuple, item("e5")["facts"]))
    assert rows["V-201A 的上游"] in up and rows["V-201A 的下游"] in down
    assert rows["PipingNetworkSegment 的 Items"].startswith("Ordered: no") and rows["PipingNetworkSegment 的 Connections"].startswith("Ordered: no")


def test_the_pipe_may_sit_in_the_segment_of_its_end_and_not_its_start(fresh):
    """The note in the lesson: reading must follow the references, not the segment a Pipe is in."""
    d, text = fresh
    root = ET.fromstring(text)
    parent = {c: p for p in root.iter() for c in p}
    objs = {o.get('id'): o for o in root.iter('Object') if o.get('id')}
    def segment(obj):
        while obj is not None and obj.get("type") != "Plant/Piping.PipingNetworkSegment":
            obj = parent.get(obj)
        return obj
    out = next(o for o in objs.values() if o.get("type") == "Plant/Piping.Pipe"
               and ("SourceItem", "#V_201A") in {(r.get("property"), r.get("objects")) for r in o.findall("References")})
    assert segment(out) is not segment(objs["V_201A"]) and segment(out) is segment(objs["FE_201"])   # the end's segment
    note = item("e5")["why"]
    assert "FE-201 所在的段" in note and "不要看它放在哪个段里" in note


def test_clearing_a_tag_keeps_the_object_and_loses_the_name():
    d = distillation()
    before = dumps(d)
    for i in d.items:
        if i.tag == "V-205":
            i.tag = None
    after = dumps(d)
    obj = by_id(after)["V_205"]
    names = [x.get("property") for x in obj.findall("Data")]
    assert "PipingComponentNumber" not in names
    assert any(c.get("type") == "Core/PersistentIdentifier" for c in obj.iter("Object"))
    assert before.count(">V-205<") == 2 and after.count(">V-205<") == 0
    rows = dict(map(tuple, item("e6")["facts"]))
    assert rows["清空位号前，文件里「V-205」出现的次数"] == "2" and rows["清空位号后"] == "0"
    assert item("e6")["answer"] == rd.KEPT


def test_an_own_field_goes_to_its_standard_property_and_stays_generic_in_proteus():
    """FINDINGS D-14: the service is the description, the design pressure the chamber's."""
    d = distillation()
    for i in d.items:
        if i.tag == "T-201":
            i.attrs.update({"Service": "Distillation", "DesignP": "0.5 MegaPascal"})
    root, report = build(d)
    assert not [x for x in report.dropped if x.startswith("T-201.")]
    text = dumps(d)
    tower = by_id(text)["T_201"]
    assert tower.find("Data[@property='EquipmentDescription']//Data[@property='Value']/String").text == "Distillation"
    pressure = tower.find("Components[@property='Chambers']/Object/Data[@property='UpperLimitDesignPressure']")
    assert pressure.find(".//DataReference").get("data").endswith("PressureGaugeUnit.Megapascal")
    assert pressure.find(".//Double").text == "0.5"
    assert re.search(r'GenericAttribute Name="Service"[^>]*Value="Distillation"', proteus.dumps(d))
    assert item("e7")["answer"] == rd.STANDARD
    assert dict(map(tuple, item("e7")["facts"]))["导出报告里 T-201 的「放不进去的属性」"] == "无"


def test_the_experiments_do_not_change_the_sample():
    units.unit(UNIT)
    d = distillation()
    assert next(i for i in d.items if i.tag == "V-205") and not next(i for i in d.items if i.tag == "T-201").attrs.get("Service")


def test_every_xml_block_is_literally_part_of_the_file_it_came_from():
    texts = [rd.exported(), rd.tag_experiment()[0], rd.fields_experiment()[0]]
    for it in units.unit(UNIT)["items"]:
        for block in it.get("xml", []):
            body = [l.strip() for l in block["code"].splitlines()]
            assert any(
                [l.strip() for l in t.splitlines()][n:n + len(body)] == body
                for t in texts for n, l in enumerate(t.splitlines()) if l.strip() == body[0]), (it["id"], block["title"])
            if not block.get("partial"):
                ET.fromstring(block["code"])
    shown = item("e7")["xml"][0]
    assert shown["partial"] and shown["code"].rstrip().endswith("</Components>")
    assert "EquipmentDescription" in shown["code"] and "UpperLimitDesignPressure" in shown["code"]


def test_the_page_is_not_handed_the_answers_but_gets_each_questions_own_wording(client):
    body = client.get(f"/api/unit/{UNIT}").get_json()
    assert body["track"] == "dexpi"
    for it in body["items"]:
        assert set(it) <= {"id", "options", "question"} and it["question"]
    text = str(body["items"])
    for secret in ("xml", "facts", "why", "concepts", "answer", "Plant/"):
        assert secret not in text
    for it in body["items"]:
        assert "unsure" in [o["key"] for o in it["options"]]


def test_answering_returns_the_facts_and_the_xml(client):
    right = client.post("/api/answer", json={"unit": UNIT, "item": "e5", "choice": rd.PIPES}).get_json()
    assert right["correct"] and len(right["xml"]) == 2 and right["facts"] and right["why"]
    assert right["answer_label"].startswith("靠 Pipe 对象")
    wrong = client.post("/api/answer", json={"unit": UNIT, "item": "e5", "choice": rd.ORDER}).get_json()
    assert not wrong["correct"] and wrong["answer"] == rd.PIPES
    assert client.post("/api/answer", json={"unit": UNIT, "item": "e5", "choice": "hop"}).status_code == 400


def test_the_answer_moves_about_and_every_question_is_in_the_catalogue():
    spots = {[o["key"] for o in i["options"]].index(i["answer"]) for i in units.unit(UNIT)["items"]}
    assert len(spots) >= 3
    assert all(i["concepts"] and set(i["concepts"]) <= set(units.CONCEPTS) for i in units.unit(UNIT)["items"])


def test_the_new_knowledge_point_is_found_from_its_question(client):
    got = client.get("/api/concept/export.own-fields").get_json()
    assert [(i["unit"], i["item"]) for i in got["items"]] == [(UNIT, "e7")]
    both = client.get("/api/concept/connection.crossing").get_json()["items"]
    assert {i["track"] for i in both} == {"pid", "dexpi"}          # the P&ID unit and this one point at each other


def test_the_pictures_hide_the_text_where_it_would_give_the_answer(client):
    for n in ("e3", "e4", "e5", "e6", "e7"):
        svg = client.get(f"/api/unit/{UNIT}/{n}.svg").get_data(as_text=True)
        assert "text{display:none}" in svg and 'stroke="#d81e2c"' in svg
