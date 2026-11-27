"""仪表回路两笔连线：从管线、管嘴或元件拉到仪表泡是测点，从仪表泡拉到阀是驱动。"""
import pytest

from openpnid import dexpi_xml_write, server


@pytest.fixture
def client():
    server._undo.clear(); server._redo.clear()
    server._review = server._imported = None
    c = server.app.test_client()
    c.post("/api/new", json={})
    for cls, tag, x in (("Tank", "V-1", 100), ("CentrifugalPump", "P-1", 300)):
        c.post("/api/place", json={"dexpi_class": cls, "x": x, "y": 100, "tag": tag})
    d = server._drawing
    tank, pump = (next(i for i in d.items if i.tag == t) for t in ("V-1", "P-1"))
    c.post("/api/connect", json={"from_item": tank.id, "from_port": "out",
                                 "to_item": pump.id, "to_port": "suction"})
    c.post("/api/bubble", json={"tag": "FIC-1", "first": "F", "succ": "IC", "x": 200, "y": 160})
    return c


def bubble():
    return server._drawing.bubbles[0]


def test_from_a_pipe_to_the_balloon_measures_on_that_segment(client):
    pipe = server._drawing.pipes[0]
    r = client.post("/api/wire", json={"bubble": "FIC-1", "kind": "measure", "pipe": pipe.id,
                                       "x": 180, "y": 103})
    assert r.status_code == 200
    assert bubble().attached_to == pipe.id and bubble().tap[0] == pytest.approx(180, abs=0.5)
    root, _ = dexpi_xml_write.build(server._drawing)
    seg = next(o for o in root.iter("Object") if o.get("type") == "Plant/Piping.PipingNetworkSegment")
    assert any(r.get("property") == "SensingLocation" and r.get("objects") == "#" + seg.get("id")
               for r in root.iter("References"))
    client.post("/api/undo")
    assert bubble().attached_to is None


def test_from_a_nozzle_to_the_balloon_measures_at_that_nozzle(client):
    tank = next(i for i in server._drawing.items if i.tag == "V-1")
    r = client.post("/api/wire", json={"bubble": "FIC-1", "kind": "measure", "item": tank.id,
                                       "port": "in"})
    assert r.status_code == 200
    assert (bubble().attached_to, bubble().attached_port) == (tank.id, "in")
    r = client.post("/api/wire", json={"bubble": "FIC-1", "kind": "measure", "item": tank.id,
                                       "port": "no-such"})
    assert r.status_code == 400 and bubble().attached_port == "in"


def test_from_the_balloon_to_a_plain_valve_makes_it_a_control_valve(client):
    pipe = server._drawing.pipes[0]
    out = client.post("/api/insert", json={"pipe": pipe.id, "dexpi_class": "GlobeValve",
                                           "x": 200, "y": 100, "tag": "FV-1"}).get_json()
    r = client.post("/api/wire", json={"bubble": "FIC-1", "kind": "signal", "item": out["placed"]})
    assert r.status_code == 200
    assert bubble().signal_to == out["placed"] and server._drawing.actuator_of(out["placed"])
    root, _ = dexpi_xml_write.build(server._drawing)
    types = {o.get("type") for o in root.iter("Object")}
    assert {"Plant/Instrumentation.ActuatingFunction", "Plant/Instrumentation.SignalLineFunction"} <= types


def test_dropping_on_the_actuator_drives_its_valve(client):
    pipe = server._drawing.pipes[0]
    valve = client.post("/api/insert", json={"pipe": pipe.id, "dexpi_class": "GlobeValve",
                                             "x": 200, "y": 100, "actuated": True}).get_json()["placed"]
    act = server._drawing.actuator_of(valve)
    client.post("/api/wire", json={"bubble": "FIC-1", "kind": "signal", "item": act})
    assert bubble().signal_to == valve


def test_a_pump_is_not_driven(client):
    pump = next(i for i in server._drawing.items if i.tag == "P-1")
    r = client.post("/api/wire", json={"bubble": "FIC-1", "kind": "signal", "item": pump.id})
    assert r.status_code == 400 and bubble().signal_to is None


def test_a_balloon_can_be_moved(client):
    r = client.post("/api/move", json={"item": "FIC-1", "x": 250, "y": 180})
    assert r.status_code == 200 and (bubble().x, bubble().y) == (250, 180)
