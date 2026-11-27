"""管嘴管理：在设备外形的边上点一下加管嘴，改管口号和类型，删掉没用的；都能撤销。
加的仪表管嘴让测点有地方挂，两种导出都指到它（D-01）。"""
import xml.etree.ElementTree as ET

import pytest

from openpnid import dexpi_model, dexpi_xml_write, proteus, server


@pytest.fixture
def client():
    server._undo.clear(); server._redo.clear()
    server._review = server._imported = None
    c = server.app.test_client()
    c.post("/api/demo/methanol")
    server._undo.clear(); server._redo.clear()
    return c


def tank():
    return next(i for i in server._drawing.items if i.tag == "T-101")


def test_a_click_on_the_outline_adds_a_numbered_nozzle_on_that_edge(client):
    t = tank()
    out = client.post("/api/nozzle", json={"item": t.id, "action": "add", "x": t.x + 11, "y": t.y + 4})
    assert out.status_code == 200
    port = tank().port(out.get_json()["placed"])
    assert (port.side, port.dx, port.dy, port.nozzle_class, port.sub_tag) == \
        ("east", 10.0, 5.0, "InstrumentNozzle", "N1")
    card = client.get(f"/api/item/{t.id}").get_json()
    assert any(p["name"] == port.name and p["use"] == "" for p in card["ports"])
    again = client.post("/api/nozzle", json={"item": t.id, "action": "add", "x": t.x + 11, "y": t.y + 4})
    assert again.status_code == 400                          # one nozzle per spot
    client.post("/api/undo")
    assert not any(p.name == port.name for p in tank().ports)


def test_a_level_gauge_on_it_points_there_in_both_formats(client, tmp_path):
    t = tank()
    name = client.post("/api/nozzle", json={"item": t.id, "action": "add",
                                            "x": t.x + 11, "y": t.y + 4}).get_json()["placed"]
    client.post("/api/bubble/LG-101", json={"attached_port": name})
    nozzle_id = tank().port(name).nozzle_id
    xml = proteus.dumps(server._drawing)
    gen = next(p for p in ET.fromstring(xml).iter("ProcessInstrumentationFunction")
               if p.get("ID") == "LG-101").find("ProcessSignalGeneratingFunction")
    assert [a.get("ItemID") for a in gen.findall("Association")
            if a.get("Type") == "is located in"] == [nozzle_id]
    native = dexpi_xml_write.write(server._drawing, tmp_path / "n.xml")
    assert dexpi_model.errors(native) == []
    # in use now: it cannot be taken off
    assert client.post("/api/nozzle", json={"item": t.id, "action": "remove", "name": name}).status_code == 400


def test_numbering_typing_and_removing(client):
    t = tank()
    client.post("/api/nozzle", json={"item": t.id, "action": "update", "name": "manhole", "sub_tag": "M1"})
    client.post("/api/nozzle", json={"item": t.id, "action": "update", "name": "vent",
                                     "nozzle_class": "ProcessNozzle"})
    assert tank().port("manhole").sub_tag == "M1" and tank().port("vent").nozzle_class == "ProcessNozzle"
    bad = client.post("/api/nozzle", json={"item": t.id, "action": "update", "name": "vent",
                                           "nozzle_class": "Teapot"})
    assert bad.status_code == 400
    piped = client.post("/api/nozzle", json={"item": t.id, "action": "remove", "name": "out"})
    assert piped.status_code == 400 and "管线" in piped.get_json()["error"]
    assert client.post("/api/nozzle", json={"item": t.id, "action": "remove", "name": "manhole"}).status_code == 200
    assert not any(p.name == "manhole" for p in tank().ports)


def test_only_equipment_takes_a_nozzle(client):
    valve = next(i for i in server._drawing.items if i.dexpi_class == "BallValve")
    r = client.post("/api/nozzle", json={"item": valve.id, "action": "add", "x": valve.x, "y": valve.y})
    assert r.status_code == 400


def test_on_a_turned_vessel_the_edge_is_found_in_its_own_frame():
    from openpnid.model import Drawing
    d = Drawing()
    t = d.place("StorageTank", 100, 100, "T-1", rotation=90)
    side, dx, dy = d.nozzle_spot(t.id, 100, 112)          # above it on the sheet
    assert (side, dx) == ("east", 10.0)                     # its east side, turned up
