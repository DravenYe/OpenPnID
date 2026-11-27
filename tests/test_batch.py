"""目标 3：表格批量改、多选移动删除、复制一份，都是一步撤销，出错就一处都不改。"""
import pytest

from openpnid import server


@pytest.fixture
def client():
    server._undo.clear(); server._redo.clear()
    server._review = server._imported = None
    c = server.app.test_client()
    c.post("/api/demo/methanol")
    server._undo.clear(); server._redo.clear()
    return c


def by_tag(tag):
    return next(i for i in server._drawing.items if i.tag == tag)


def test_table_edits_are_one_step_and_reach_every_kind(client):
    d = server._drawing
    pipes = d.pipes[:3]
    changes = [{"kind": "pipe", "id": p.id, "set": {"dn": "150", "piping_class": "B1A",
                                                       "insulation": "H", "design_p": "1.6 MPa",
                                                       "design_t": "120 ℃"}} for p in pipes]
    changes += [{"kind": "item", "id": by_tag("P-101A").id, "set": {"tag": "P-201A", "DesignP": "2.5 MPa"}},
                {"kind": "bubble", "id": "LG-101", "set": {"loop": "L-9"}}]
    out = client.post("/api/batch", json={"changes": changes})
    assert out.status_code == 200
    assert all((p.dn, p.piping_class, p.insulation, p.design_p, p.design_t)
               == ("150", "B1A", "H", "1.6 MPa", "120 ℃") for p in pipes)
    assert by_tag("P-201A").attrs["DesignP"] == "2.5 MPa"
    assert next(b for b in d.bubbles if b.id == "LG-101").loop == "L-9"
    assert len(server._undo) == 1
    client.post("/api/undo")
    assert any(i.tag == "P-101A" for i in server._drawing.items)


def test_a_refused_batch_changes_nothing(client):
    before = client.get("/api/drawing").get_json()
    out = client.post("/api/batch", json={"changes": [
        {"kind": "pipe", "id": server._drawing.pipes[0].id, "set": {"dn": "999"}},
        {"kind": "item", "id": by_tag("P-101A").id, "set": {"tag": "P-101B"}}]})   # duplicate
    assert out.status_code == 400 and "P-101B" in out.get_json()["error"]
    assert client.get("/api/drawing").get_json() == before and not server._undo


def test_several_move_and_go_as_one_step(client):
    a, b = by_tag("P-101A"), by_tag("P-101B")
    start = [(a.x, a.y), (b.x, b.y)]
    client.post("/api/move_many", json={"ids": [a.id, b.id, "LG-101"], "dx": 5, "dy": -2.5})
    a, b = by_tag("P-101A"), by_tag("P-101B")
    assert [(a.x, a.y), (b.x, b.y)] == [(x + 5, y - 2.5) for x, y in start]
    client.post("/api/delete_many", json={"ids": [a.id, b.id]})
    assert not any(i.tag in ("P-101A", "P-101B") for i in server._drawing.items)
    client.post("/api/undo")
    assert by_tag("P-101A") and len(server._undo) == 1


def test_a_copy_keeps_attributes_numbers_tags_on_and_brings_its_pipes(client):
    v = by_tag("FV-101")
    pump = by_tag("P-101A")
    ids = [pump.id, v.id] + [p.id for p in server._drawing.pipes if {p.from_item, p.to_item} == {pump.id, v.id}]
    out = client.post("/api/duplicate", json={"ids": ids}).get_json()
    new = [server._drawing.get(i) for i in out["placed"] if any(x.id == i for x in server._drawing.items)]
    copies = {i.dexpi_class: i for i in new}
    assert copies["CentrifugalPump"].tag not in ("P-101A", "P-101B")
    assert copies["CentrifugalPump"].attrs.get("Fluid") == pump.attrs.get("Fluid")
    assert server._drawing.actuator_of(copies["GlobeValve"].id)       # still a control valve
    client.post("/api/undo")
    assert not any(i.id in out["placed"] for i in server._drawing.items)


def test_a_copied_instrument_gets_the_next_number(client):
    out = client.post("/api/duplicate", json={"ids": ["FT-101"]}).get_json()
    assert "FT-102" in out["placed"]
    assert client.post("/api/duplicate", json={"ids": ["nothing"]}).status_code == 400


def test_a_copied_spare_takes_the_next_letter(client):
    pump = by_tag("P-101A")                       # P-101B is already there
    out = client.post("/api/duplicate", json={"ids": [pump.id]}).get_json()
    assert any(server._drawing.get(i).tag == "P-101C" for i in out["placed"]
               if any(x.id == i for x in server._drawing.items))
