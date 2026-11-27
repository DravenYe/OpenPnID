"""The learning module: answers come from the sample's own model, the page is
never handed them, and nothing it does touches work data."""
import ast
import re
from pathlib import Path

import pytest

from learn import server, units
from openpnid.demo import distillation
from openpnid.layout import jump_points, signal_lines

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def client():
    return server.app.test_client()


def test_the_connect_unit_has_six_questions_split_evenly():
    answers = [i["answer"] for i in units.unit("connect")["items"]]
    assert len(answers) == 6
    assert answers.count(units.CONNECTED) == answers.count(units.NOT_CONNECTED) == 3


def test_every_connect_answer_agrees_with_the_drawing_it_was_cut_from():
    """The answers are not written by hand: each one is re-derived here from the
    model, by a different route from the one that produced it."""
    d = distillation()
    hops = {(round(x, 1), round(y, 1)) for pts in jump_points(d).values() for x, y in pts}
    tees = {(i.x, i.y) for i in d.items if i.dexpi_class == "PipeTee"}
    valves = {(i.x, i.y) for i in d.items if "Valve" in i.dexpi_class and i.kind != "equipment"}
    signal = [seg for s in signal_lines(d) if s.kind == "signal" for seg in zip(s.points, s.points[1:])]
    pipes = [seg for p in d.pipes for seg in zip(d.route(p), d.route(p)[1:])]
    for item in units.unit("connect")["items"]:
        at = item["at"]
        if item["kind"] == "crossing":
            assert (round(at[0], 1), round(at[1], 1)) in hops and item["answer"] == units.NOT_CONNECTED
        elif item["kind"] == "tee":
            assert tuple(at) in tees and item["answer"] == units.CONNECTED
        elif item["kind"] in ("valve", "check"):
            assert tuple(at) in valves and item["answer"] == units.CONNECTED
        elif item["kind"] == "signal":
            assert any(units._cross(a, b, c, e) == tuple(at) for a, b in signal for c, e in pipes)
            assert item["answer"] == units.NOT_CONNECTED


def test_every_symbol_answer_is_what_the_model_says_that_object_is():
    """The key for a symbol question comes from the object's own class, not from its tag."""
    d = distillation()
    by_tag = {i.tag: i for i in d.items if i.tag}
    controlled = {v for _, v in d.actuations}
    expected = {"GateValve": "gate", "BallValve": "ball", "SwingCheckValve": "check",
                "SpringLoadedGlobeSafetyValve": "relief", "LineBlind": "blind"}
    for item in units.unit("symbols")["items"]:
        obj = by_tag[item["tag"]]
        if obj.dexpi_class == "GlobeValve":
            assert obj.id in controlled and item["answer"] == "control"       # a globe valve with an actuator
        else:
            assert item["answer"] == expected[obj.dexpi_class], item["tag"]


def test_symbol_questions_offer_the_answer_among_distinct_choices_that_move_about():
    positions = []
    for item in units.unit("symbols")["items"]:
        keys = [o["key"] for o in item["options"]]
        assert item["answer"] in keys and units.UNSURE in keys
        assert len(set(keys)) == len(keys) == 5
        positions.append(keys.index(item["answer"]))
    assert len(set(positions)) > 1                     # not always the first button


def test_a_shape_question_does_not_print_the_tag(client):
    """`FV-201` and `FCV` give the answer away, so the picture must carry no text."""
    for item in units.unit("symbols")["items"]:
        assert "<style>text{display:none}</style>" in item["svg"], item["id"]
    assert "display:none" not in units.unit("connect")["items"][0]["svg"]   # the other unit keeps its labels


def test_the_page_is_not_handed_the_answers(client):
    for uid in ("connect", "symbols"):
        body = client.get(f"/api/unit/{uid}").get_json()
        for item in body["items"]:
            assert set(item) <= {"id", "options"}
            for o in item.get("options", []):
                assert set(o) == {"key", "label"}
        text = str(body["items"])
        for secret in ("answer", "why", "tag", "'at'"):
            assert secret not in text
        assert body["review"] == "unreviewed"           # and it says so


def test_answering_right_wrong_and_unsure(client):
    first = units.unit("connect")["items"][0]       # a crossing: not connected
    ask = lambda choice: client.post("/api/answer", json={"unit": "connect", "item": first["id"], "choice": choice}).get_json()
    ok = ask(units.NOT_CONNECTED)
    assert ok["correct"] and not ok["unsure"] and ok["why"] and ok["answer_label"] == "不相连"
    wrong = ask(units.CONNECTED)
    assert not wrong["correct"] and wrong["answer"] == units.NOT_CONNECTED
    unsure = ask(units.UNSURE)
    assert unsure["unsure"] and not unsure["correct"] and unsure["tip"]


def test_a_symbol_choice_must_be_one_of_that_questions_options(client):
    item = units.unit("symbols")["items"][2]            # a control valve; its options do not include a ball valve
    assert "ball" not in [o["key"] for o in item["options"]]
    bad = client.post("/api/answer", json={"unit": "symbols", "item": item["id"], "choice": "ball"})
    assert bad.status_code == 400
    good = client.post("/api/answer", json={"unit": "symbols", "item": item["id"], "choice": "control"}).get_json()
    assert good["correct"] and good["answer_label"] == "调节阀"


@pytest.mark.parametrize("body", [{"unit": "connect", "item": "nope", "choice": "connected"},
                                  {"unit": "connect", "item": "c1", "choice": "maybe"},
                                  {"unit": "nope", "item": "c1", "choice": "connected"}, {}])
def test_nonsense_is_refused(client, body):
    assert client.post("/api/answer", json=body).status_code == 400


def test_each_picture_is_a_cut_of_the_sample_with_a_ring_on_the_spot(client):
    full = float(re.search(r'viewBox="0 0 ([\d.]+)', units.dumps(distillation())).group(1))
    for uid in ("connect", "symbols"):
        for item in units.unit(uid)["items"]:
            r = client.get(f"/api/unit/{uid}/{item['id']}.svg")
            assert r.status_code == 200 and r.mimetype == "image/svg+xml"
            svg = r.get_data(as_text=True)
            w = float(re.search(r'viewBox="[\d.]+ [\d.]+ ([\d.]+)', svg).group(1))
            assert w < full / 5 and 'stroke="#d81e2c"' in svg
    assert client.get("/api/unit/connect/nope.svg").status_code == 404
    assert client.get("/api/unit/nope").status_code == 404


def test_every_question_names_the_knowledge_points_it_teaches_and_only_registered_ones(client):
    """The P&ID units and the DEXPI units point at each other through these ids."""
    for uid in ("connect", "symbols"):
        for item in units.unit(uid)["items"]:
            assert item["concepts"] and set(item["concepts"]) <= set(units.CONCEPTS), (uid, item["id"])
    first = units.unit("symbols")["items"][0]
    got = client.post("/api/answer", json={"unit": "symbols", "item": first["id"], "choice": first["answer"]}).get_json()
    assert got["concepts"] == [{"id": "valve.gate", "name": units.CONCEPTS["valve.gate"]}]


def test_the_page_is_not_handed_the_knowledge_points_before_answering(client):
    """valve.gate would give the answer to a symbol question away."""
    assert "concepts" not in str(client.get("/api/unit/symbols").get_json()["items"])


def test_the_catalogue_lists_the_pid_units_first(client):
    assert [u["id"] for u in client.get("/api/units").get_json()][:2] == ["connect", "symbols"]


def test_the_module_touches_neither_the_editor_nor_the_isolation_module():
    for path in (ROOT / "learn").glob("*.py"):
        text = path.read_text(encoding="utf-8")
        for node in ast.walk(ast.parse(text)):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                    [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            for name in names:
                assert not name.startswith("eip") and name not in ("openpnid.server", "openpnid.cad_review"), (path, name)


def test_the_suite_lists_it_and_serves_it():
    from werkzeug.test import Client

    from suite import server as suite_server
    c = Client(suite_server.create_app())
    assert "learn" in [m["id"] for m in c.get("/api/modules").get_json()]
    assert c.get("/m/learn/").status_code == 200
    assert c.get("/m/learn/api/units").status_code == 200
