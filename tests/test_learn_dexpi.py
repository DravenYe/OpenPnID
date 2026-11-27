"""The DEXPI learning unit: classes come from the model, the XML shown is the exported file's own
text, and the facts are what the specification says. The page gets none of it before answering."""
import importlib.util
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from learn import server, units
from learn.units import dexpi_symbols as dx
from openpnid.demo import distillation

ROOT = Path(__file__).resolve().parent.parent
UNIT = "dexpi-symbols"


@pytest.fixture(scope="module")
def client():
    return server.app.test_client()


def _ident(tag: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "_", tag)


def test_every_class_answer_is_what_the_exported_file_says_that_object_is():
    """Re-derived by another route: from the exported XML, by the object's id, not from the
    model class the unit took the answer from."""
    root = ET.fromstring(dx.exported())
    by_id = {o.get("id"): o for o in root.iter("Object") if o.get("id")}
    by_tag = {i.tag: i for i in distillation().items if i.tag}
    for item in units.unit(UNIT)["items"]:
        written = by_id[_ident(item["tag"])].get("type")
        assert written == f"Plant/Piping.{item['answer']}", item["tag"]
        assert by_tag[item["tag"]].dexpi_class == item["answer"]


def test_the_six_questions_are_the_six_symbols_of_the_symbol_unit_in_the_same_order():
    mine = [(i["tag"], i["concepts"]) for i in units.unit(UNIT)["items"]]
    theirs = [(i["tag"], i["concepts"]) for i in units.unit("symbols")["items"]]
    assert mine == theirs                               # same objects, same knowledge points


def test_each_xml_snippet_is_a_literal_part_of_the_exported_file():
    text = dx.exported()
    for item in units.unit(UNIT)["items"]:
        for block in item["xml"]:
            body = block["code"].splitlines()
            lines = text.splitlines()
            at = next(n for n, l in enumerate(lines) if l.strip() == body[0])
            assert [l.strip() for l in lines[at:at + len(body)]] == [l.strip() for l in body], item["tag"]
            ET.fromstring(block["code"])                 # and it is a whole object, well formed
        assert f'id="{_ident(item["tag"])}"' in item["xml"][0]["code"]


def test_a_control_valve_comes_with_the_actuating_system_that_points_back_at_it():
    item = next(i for i in units.unit(UNIT)["items"] if i["tag"] == "FV-201")
    assert len(item["xml"]) == 2
    system = ET.fromstring(item["xml"][1]["code"])
    assert system.get("type") == "Plant/Instrumentation.ActuatingSystem"
    assert [r.get("objects") for r in system.iter("References")] == ["#FV_201"]
    assert all(len(i["xml"]) == 1 for i in units.unit(UNIT)["items"] if i["tag"] != "FV-201")
    assert ("配套的类", "Plant::Instrumentation::ActuatingSystem") in [tuple(r) for r in item["facts"]]


def test_the_tag_is_explained_by_the_property_that_actually_carries_it():
    for item in units.unit(UNIT)["items"]:
        prop = "PositionNumber" if item["answer"] == "SpringLoadedGlobeSafetyValve" else "PipingComponentNumber"
        assert f'<Data property="{prop}">' in item["xml"][0]["code"]
        assert f" {prop} " in item["why"], item["tag"]
    assert "D-05" in units.unit(UNIT)["items"][0]["why"]    # the earlier wrong spelling is owned up to


def test_facts_are_the_specifications_and_cover_every_answer():
    facts = json.loads((ROOT / "learn/units/dexpi_facts.json").read_text(encoding="utf-8"))
    for item in units.unit(UNIT)["items"]:
        f = facts[item["answer"]]
        rows = dict(map(tuple, item["facts"]))
        assert rows["DEXPI 类"] == f["full"] and rows["RDL 地址"] == f["rdl"]
        assert rows["规范页码"] == f"第 {f['page']} 页" and f["supertypes"]


def test_the_facts_snapshot_still_agrees_with_the_specification_pdf():
    spec = importlib.util.spec_from_file_location("make_facts", ROOT / "tools" / "make_learn_dexpi_facts.py")
    tool = importlib.util.module_from_spec(spec)
    sys.modules["make_facts"] = tool
    spec.loader.exec_module(tool)
    if tool.tool.find_pdf() is None:
        pytest.skip("the DEXPI specification PDF is a local file")
    assert json.loads(tool.OUT.read_text(encoding="utf-8")) == tool.facts()


def test_the_page_is_not_handed_the_class_the_xml_or_the_facts_before_answering(client):
    body = client.get(f"/api/unit/{UNIT}").get_json()
    for item in body["items"]:
        assert set(item) <= {"id", "options"}
    text = str(body["items"])
    for secret in ("xml", "facts", "why", "tag", "concepts", "Plant/"):
        assert secret not in text
    assert body["review"] == "unreviewed"


def test_answering_gives_back_the_xml_and_the_facts(client):
    item = units.unit(UNIT)["items"][0]
    got = client.post("/api/answer", json={"unit": UNIT, "item": item["id"], "choice": item["answer"]}).get_json()
    assert got["correct"] and got["xml"][0]["code"].startswith('<Object type="Plant/Piping.GateValve"')
    assert ["规范页码", "第 326 页"] in got["facts"]
    unsure = client.post("/api/answer", json={"unit": UNIT, "item": item["id"], "choice": units.UNSURE}).get_json()
    assert unsure["unsure"] and unsure["xml"] and unsure["tip"]        # unsure still gets to see the object


def test_a_choice_must_be_one_of_the_questions_options(client):
    item = units.unit(UNIT)["items"][0]
    absent = next(k for k in dx.LABELS if k not in [o["key"] for o in item["options"]])
    assert client.post("/api/answer", json={"unit": UNIT, "item": item["id"], "choice": absent}).status_code == 400


def test_the_picture_hides_the_text_and_the_options_move_about():
    positions = []
    for item in units.unit(UNIT)["items"]:
        assert "<style>text{display:none}</style>" in item["svg"]
        keys = [o["key"] for o in item["options"]]
        assert item["answer"] in keys and units.UNSURE in keys and len(set(keys)) == 5
        positions.append(keys.index(item["answer"]))
    assert len(set(positions)) > 1


def test_the_knowledge_point_lookup_finds_the_questions_of_every_unit(client):
    got = client.get("/api/concept/valve.gate").get_json()
    assert got["name"] == units.CONCEPTS["valve.gate"]
    assert {(i["unit"], i["item"], i["n"]) for i in got["items"]} == {("symbols", "s1", 1), ("loops", "l7", 7), (UNIT, "d1", 1)}
    assert all(set(i) == {"unit", "unit_title", "track", "track_label", "item", "n"} for i in got["items"])   # where, not what
    assert {i["unit"]: i["track"] for i in got["items"]} == {"symbols": "pid", "loops": "pid", UNIT: "dexpi"}
    every = {i["id"] for u in client.get("/api/units").get_json()
             for i in client.get(f"/api/unit/{u['id']}").get_json()["items"]}
    assert {i["item"] for c in units.CONCEPTS for i in client.get(f"/api/concept/{c}").get_json()["items"]} <= every
    assert client.get("/api/concept/nope").status_code == 404


def test_the_unit_is_listed(client):
    assert UNIT in [u["id"] for u in client.get("/api/units").get_json()]
