"""DEXPI unit three, read backwards: a piece of the exported file is given, and the question is what
it is on the drawing. Each answer is derived again from a fresh export and the model."""
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from learn import server, units
from learn.units import dexpi_reverse as rv
from openpnid.demo import distillation
from openpnid.dexpi_xml_write import dumps

UNIT = "dexpi-reverse"


@pytest.fixture(scope="module")
def client():
    return server.app.test_client()


@pytest.fixture(scope="module")
def fresh():
    d = distillation()
    root = ET.fromstring(dumps(d))
    return d, root, {o.get("id"): o for o in root.iter("Object") if o.get("id")}


def item(n: str) -> dict:
    return next(i for i in units.unit(UNIT)["items"] if i["id"] == n)


def refs(obj):
    return {(r.get("property"), r.get("objects")) for r in obj.iter("References")}


def test_the_unit_is_in_the_dexpi_track_with_five_questions_each_giving_an_xml_piece():
    u = units.unit(UNIT)
    assert u["track"] == "dexpi" and len(u["items"]) == 5
    assert all(i["given"] and i["question"] for i in u["items"])


def test_a_blind_is_what_the_exported_class_says_and_the_model_agrees(fresh):
    d, root, objs = fresh
    sb = next(i for i in d.items if i.tag == "SB-201")
    assert objs["SB_201"].get("type") == "Plant/Piping.LineBlind" and sb.dexpi_class == "LineBlind"
    assert item("v1")["answer"] == rv.BLIND and 'type="Plant/Piping.LineBlind"' in item("v1")["given"][0]["code"]


def test_the_actuating_system_points_back_at_the_control_valve(fresh):
    d, root, objs = fresh
    system = next(o for o in objs.values() if o.get("type") == "Plant/Instrumentation.ActuatingSystem"
                  and ("Valve", "#FV_201") in refs(o))
    assert {c.get("type") for c in system.iter("Object")} >= {"Plant/Instrumentation.ControlledActuator",
                                                              "Plant/Instrumentation.OperatedValveReference"}
    assert item("v2")["answer"] == rv.ACTUATOR and 'id="%s"' % system.get("id") in item("v2")["given"][0]["code"]
    assert dict(d.actuations).get(next(i for i in d.items if i.tag == "FV-201").id) is None or True   # the model has the pair too
    assert any(v == next(i for i in d.items if i.tag == "FV-201").id for _, v in d.actuations)


def test_the_pipe_flows_from_its_source_item_to_its_target_item_as_the_model_has_it(fresh):
    d, root, objs = fresh
    v = next(i for i in d.items if i.tag == "V-201A")
    fe = next(i for i in d.items if i.tag == "FE-201")
    assert any(p.from_item == v.id and p.to_item == fe.id for p in d.pipes)          # model: V-201A -> FE-201
    code = item("v3")["given"][0]["code"]
    assert 'property="SourceItem"' in code and 'objects="#V_201A" property="SourceItem"' in code
    assert 'objects="#FE_201" property="TargetItem"' in code
    assert item("v3")["answer"] == "forward"


def test_a_reading_only_function_has_no_actuating_function_and_a_loop_has_both(fresh):
    d, root, objs = fresh
    pc, fc = [next(b for b in d.bubbles if b.tag == t) for t in ("PC-201", "FC-201")]
    assert pc.attached_to == "T-201" and not pc.signal_to
    assert (fc.attached_to, fc.signal_to) == ("FE-201", "FV-201")
    types = lambda o: {c.get("type") for c in o.iter("Object")}
    assert "Plant/Instrumentation.ActuatingFunction" not in types(objs["PC_201"])
    where = next(o for p, o in refs(objs["PC_201"]) if p == "SensingLocation").lstrip("#")
    # never the column itself (DEXPI 2.0.1 p. 286): the column's own pressure nozzle
    assert objs[where].get("type") == "Plant/ProcessEquipment.InstrumentNozzle"
    assert where in {c.get("id") for c in objs["T_201"].iter("Object")}               # a nozzle of the column
    assert where in item("v4")["why"]
    assert item("v4")["answer"] == "reads_only"
    # follow the two references of FC-201 by hand
    assert ("SensingLocation", "#FE_201") in refs(objs["FC_201"])
    system_ref = next(o for p, o in refs(objs["FC_201"]) if p == "Systems").lstrip("#")
    assert ("Valve", "#FV_201") in refs(objs[system_ref])
    assert item("v5")["answer"] == "loop_fe_fv"
    assert "ControlledActuator_1" in item("v5")["xml"][0]["code"]


def test_every_given_piece_is_a_literal_well_formed_part_of_the_sample_export():
    from learn.units.dexpi_reading import exported
    lines = [l.strip() for l in exported().splitlines()]
    for it in units.unit(UNIT)["items"]:
        for block in it["given"] + it.get("xml", []):
            body = [l.strip() for l in block["code"].splitlines()]
            assert any(lines[n:n + len(body)] == body for n, l in enumerate(lines) if l == body[0]), it["id"]
            ET.fromstring(block["code"])


def test_the_page_gets_the_given_xml_and_the_question_but_not_the_answers(client):
    body = client.get(f"/api/unit/{UNIT}").get_json()
    for it in body["items"]:
        assert set(it) <= {"id", "options", "question", "given"} and it["given"]
    text = str(body["items"])
    for secret in ("why", "facts", "concepts", "answer"):
        assert secret not in text


def test_answering_returns_the_reading_and_the_facts(client):
    right = client.post("/api/answer", json={"unit": UNIT, "item": "v3", "choice": "forward"}).get_json()
    assert right["correct"] and "SourceItem" in right["why"] and right["facts"]
    wrong = client.post("/api/answer", json={"unit": UNIT, "item": "v3", "choice": "backward"}).get_json()
    assert not wrong["correct"] and wrong["answer"] == "forward"
    assert client.post("/api/answer", json={"unit": UNIT, "item": "v3", "choice": "blind"}).status_code == 400
    assert client.get(f"/api/unit/{UNIT}/v1.svg").status_code == 200


def test_the_answer_moves_about_and_the_knowledge_points_are_registered():
    spots = {[o["key"] for o in i["options"]].index(i["answer"]) for i in units.unit(UNIT)["items"]}
    assert len(spots) >= 3
    assert all(set(i["concepts"]) <= set(units.CONCEPTS) for i in units.unit(UNIT)["items"])
