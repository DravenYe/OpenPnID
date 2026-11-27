"""Small faults pilot sheet B ran into (pilot sheet B record, not public, B2–B5).

The two that live only in the page — the "接着做" bar outliving a new
project, the interlock box staying ticked — are checked in the browser."""
import pytest

from openpnid import server
from openpnid.model import Drawing
from openpnid.tags import next_tag


@pytest.fixture
def client():
    server._undo.clear(); server._redo.clear()
    server._review = server._imported = None
    c = server.app.test_client()
    assert c.post("/api/project/new", json={}).status_code == 200
    return c


def _place(c, cls, x, y, **kw):
    return c.post("/api/place", json={"dexpi_class": cls, "x": x, "y": y, **kw}).get_json()["placed"]


def test_a_branch_joined_to_its_own_tee_is_refused_not_a_crash(client):
    """B2: two clicks on the new tee sent tee.d → tee.d; the server answered
    with a 500 page the browser could not read."""
    a = _place(client, "FlowInPipeOffPageConnector", 0, 0)
    b = _place(client, "FlowOutPipeOffPageConnector", 100, 0)
    pipe = client.post("/api/connect", json={"from_item": a, "from_port": "out",
                                             "to_item": b, "to_port": "in"}).get_json()["pipes"][0]
    tee = client.post("/api/branch", json={"pipe": pipe["id"], "x": 50, "y": 0}).get_json()["placed"]
    r = client.post("/api/connect", json={"from_item": tee, "from_port": "d",
                                          "to_item": tee, "to_port": "d"})
    assert r.status_code == 400 and r.is_json and r.get_json()["error"]
    assert client.get("/api/history").get_json()["undo"][0] == "从管线引支管"    # no empty step left


def test_a_connection_to_nothing_is_refused_too(client):
    a = _place(client, "FlowInPipeOffPageConnector", 0, 0)
    r = client.post("/api/connect", json={"from_item": a, "from_port": "out",
                                          "to_item": "Nothing-1", "to_port": "in"})
    assert r.status_code == 400 and r.is_json


def _globe_valves():
    d = Drawing()
    a = d.place("FlowInPipeOffPageConnector", 0, 0)
    b = d.place("FlowOutPipeOffPageConnector", 200, 0)
    pipe = d.connect(a.id, "out", b.id, "in")
    cv, _ = d.insert_on_pipe(pipe.id, "GlobeValve", 100, 0, tag="TV-6307")
    d.actuate(cv.id)
    return d


def test_a_hand_valve_beside_a_control_valve_takes_no_instrument_tag():
    """B4: the bypass globe valve beside TV-6307 came in as TV-6308."""
    d = _globe_valves()
    assert next_tag(d, "GlobeValve") is None
    assert next_tag(d, "GlobeValve", actuated=True) == "TV-6308"


def test_hand_valves_keep_their_own_sequence():
    d = _globe_valves()
    hand = d.place("GlobeValve", 50, 50, tag="HV-201")
    assert hand.tag == "HV-201"
    assert next_tag(d, "GlobeValve") == "HV-202"
    assert next_tag(d, "GlobeValve", actuated=True) == "TV-6308"


def test_the_editor_numbers_by_what_is_dropped(client):
    a = _place(client, "FlowInPipeOffPageConnector", 0, 0)
    b = _place(client, "FlowOutPipeOffPageConnector", 300, 0)
    pipe = client.post("/api/connect", json={"from_item": a, "from_port": "out",
                                             "to_item": b, "to_port": "in"}).get_json()["pipes"][0]
    out = client.post("/api/insert", json={"dexpi_class": "GlobeValve", "actuated": True, "tag": "TV-6307",
                                           "pipe": pipe["id"], "x": 100, "y": 0}).get_json()
    left = next(p for p in out["pipes"] if p["to_item"] == out["placed"])
    hand = client.post("/api/insert", json={"dexpi_class": "GlobeValve", "pipe": left["id"],
                                            "x": 50, "y": 0}).get_json()
    again = client.post("/api/place", json={"dexpi_class": "GlobeValve", "actuated": True,
                                            "x": 200, "y": 80}).get_json()
    tags = {i["id"]: i["tag"] for i in again["items"]}
    assert tags[hand["placed"]] in (None, "")
    assert tags[again["placed"]] == "TV-6308"


def test_a_copied_control_valve_still_counts_on_from_its_own_kind():
    d = _globe_valves()
    cv = next(i for i in d.items if i.tag == "TV-6307")
    made = d.duplicate([cv.id])
    assert {i.tag for i in d.items if i.id in made} >= {"TV-6308"}
