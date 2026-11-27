"""从空白图开始画：新建图纸、改图头。"""
import pytest

from openpnid import server
from openpnid.model import Drawing


@pytest.fixture
def client():
    server._undo.clear(); server._redo.clear()
    server._review = server._imported = None
    c = server.app.test_client()
    c.post("/api/demo/methanol")
    server._undo.clear(); server._redo.clear()
    return c


def test_a_new_sheet_is_blank_with_its_number_size_and_title(client):
    d = client.post("/api/new", json={"drawing_no": "PID-100-01", "title": "原料泵",
                                      "size": "A2"}).get_json()
    assert d["items"] == [] and d["pipes"] == [] and d["bubbles"] == []
    assert (d["drawing_no"], d["width"], d["height"]) == ("PID-100-01", 594.0, 420.0)
    assert (d["title_block"]["drawing_no"], d["title_block"]["title"]) == ("PID-100-01", "原料泵")


def test_the_sheet_that_was_open_stays_in_the_project(client):
    """Changed 2026-11-24: 新建 adds a sheet instead of replacing the open one
    (which needed an undo to get back)."""
    before = len(client.get("/api/drawing").get_json()["items"])
    client.post("/api/new", json={})
    client.post("/api/sheet", json={"action": "switch", "index": 0})
    assert len(client.get("/api/drawing").get_json()["items"]) == before


def test_an_unknown_size_is_refused(client):
    r = client.post("/api/new", json={"size": "B5"})
    assert r.status_code == 400 and not server._undo


def test_the_title_block_is_edited_and_the_number_follows(client):
    d = client.post("/api/title_block", json={"drawing_no": "PID-7", "revision": "B",
                                              "designer": "张三", "checker": "李四"}).get_json()
    assert d["drawing_no"] == "PID-7"
    assert {k: d["title_block"][k] for k in ("drawing_no", "revision", "designer", "checker")} == \
        {"drawing_no": "PID-7", "revision": "B", "designer": "张三", "checker": "李四"}


@pytest.mark.parametrize("body", [{"drawing_no": "  "}, {"nonsense": "x"}])
def test_a_bad_title_block_change_changes_nothing(client, body):
    before = client.get("/api/drawing").get_json()["title_block"]
    r = client.post("/api/title_block", json=body)
    assert r.status_code == 400
    assert client.get("/api/drawing").get_json()["title_block"] == before
    assert not server._undo


def test_the_title_block_reaches_the_export():
    from openpnid import dexpi_xml_write, proteus
    d = Drawing()
    d.set_title_block(drawing_no="PID-9", title="试验图", revision="C")
    assert 'Name="PID-9"' in proteus.dumps(d) and 'Revision="C"' in proteus.dumps(d)
    assert "PID-9" in dexpi_xml_write.dumps(d)


def test_a_placed_object_turns_a_quarter_at_a_time_and_its_pipes_follow(client):
    d = client.get("/api/drawing").get_json()
    pump = next(i for i in d["items"] if i["tag"] == "P-101A")
    before = server._drawing.endpoints(next(p for p in server._drawing.pipes
                                            if p.to_item == pump["id"] or p.from_item == pump["id"]))
    after = client.post("/api/rotate", json={"item": pump["id"]}).get_json()
    assert next(i for i in after["items"] if i["id"] == pump["id"])["rotation"] == \
        (pump["rotation"] + 90) % 360
    moved = server._drawing.endpoints(next(p for p in server._drawing.pipes
                                           if p.to_item == pump["id"] or p.from_item == pump["id"]))
    assert moved != before                                   # the nozzle went round with it
    client.post("/api/rotate", json={"item": pump["id"], "by": 270})
    assert server._drawing.get(pump["id"]).rotation == pump["rotation"] % 360
    client.post("/api/undo"); client.post("/api/undo")
    assert server._drawing.get(pump["id"]).rotation == pump["rotation"]


def test_a_balloon_is_not_turned(client):
    r = client.post("/api/rotate", json={"item": "LG-101"})
    assert r.status_code == 400 and not server._undo


def place(client, cls, tag=None):
    out = client.post("/api/place", json={"dexpi_class": cls, "x": 100, "y": 100,
                                          "tag": tag}).get_json()
    return next(i for i in out["items"] if i["id"] == out["placed"])["tag"] if "placed" in out else out


def test_an_untagged_object_is_numbered_on_from_the_sheet(client):
    client.post("/api/new", json={})
    assert place(client, "CentrifugalPump") == "P-101"
    assert place(client, "ReciprocatingPump") == "P-102"       # the same family
    assert place(client, "Tank") == "V-101"
    assert place(client, "Tank", "TK-201") == "TK-201"
    assert place(client, "PressureVessel") == "TK-202"         # the sheet's own letters win
    assert place(client, "TubularHeatExchanger") == "E-101"


def test_valves_are_numbered_only_where_the_sheet_numbers_them(client):
    client.post("/api/new", json={})
    assert place(client, "GateValve") is None
    place(client, "GateValve", "HV-12")
    assert place(client, "GateValve") == "HV-13"


def test_a_tag_already_on_the_sheet_is_refused(client):
    r = client.post("/api/place", json={"dexpi_class": "CentrifugalPump", "x": 1, "y": 1,
                                        "tag": "P-101A"})
    assert r.status_code == 400 and "P-101A" in r.get_json()["error"]
    pump = next(i for i in server._drawing.items if i.tag == "P-101B")
    r = client.post(f"/api/item/{pump.id}", json={"tag": "P-101A"})
    assert r.status_code == 400 and pump.tag == "P-101B"
    assert client.post(f"/api/item/{pump.id}", json={"tag": "P-101B"}).status_code == 200


def test_a_valve_becomes_a_control_valve_and_a_loop_can_drive_it(client):
    from openpnid import dexpi_xml_write
    client.post("/api/new", json={})
    place(client, "GlobeValve", "FV-301")
    valve = next(i for i in server._drawing.items if i.tag == "FV-301")
    card = client.get(f"/api/item/{valve.id}").get_json()
    assert card["can_actuate"] and card["actuator"] is None
    client.post("/api/actuate", json={"valve": valve.id})
    card = client.get(f"/api/item/{valve.id}").get_json()
    assert card["actuator"]["tag"] == "FV-301-YC" and not card["can_actuate"]
    assert client.post("/api/actuate", json={"valve": valve.id}).status_code == 400
    client.post("/api/bubble", json={"tag": "FC-301", "first": "F", "succ": "C", "x": 50, "y": 50,
                                     "signal_to": valve.id})
    root, _ = dexpi_xml_write.build(server._drawing)
    assert any(o.get("type") == "Plant/Instrumentation.ActuatingFunction" for o in root.iter("Object"))
    client.post(f"/api/delete/{card['actuator']['id']}")
    assert client.get(f"/api/item/{valve.id}").get_json()["can_actuate"]


def test_an_actuator_dropped_next_to_a_valve_is_that_valve_s(client):
    client.post("/api/new", json={})
    client.post("/api/place", json={"dexpi_class": "GlobeValve", "x": 100, "y": 100, "tag": "LV-1"})
    valve = next(i for i in server._drawing.items if i.tag == "LV-1")
    out = client.post("/api/place", json={"dexpi_class": "ControlledActuator",
                                          "x": 104, "y": 110}).get_json()
    assert {"actuator": out["placed"], "valve": valve.id} in out["actuations"]
    far = client.post("/api/place", json={"dexpi_class": "ControlledActuator",
                                          "x": 300, "y": 300}).get_json()
    assert far["placed"] not in [a["actuator"] for a in far["actuations"]]


def test_a_gate_valve_takes_an_actuator_but_a_tee_does_not(client):
    client.post("/api/new", json={})
    place(client, "GateValve", "HV-1"); place(client, "PipeTee", "TEE-1")
    gate, tee = (next(i for i in server._drawing.items if i.tag == t) for t in ("HV-1", "TEE-1"))
    assert client.get(f"/api/item/{gate.id}").get_json()["can_actuate"]
    assert not client.get(f"/api/item/{tee.id}").get_json()["can_actuate"]
    assert client.post("/api/actuate", json={"valve": tee.id}).status_code == 400


def pipe_between(tag_a, tag_b):
    d = server._drawing
    tags = {i.id: i.tag for i in d.items}
    return next(p for p in d.pipes if {tags[p.from_item], tags[p.to_item]} == {tag_a, tag_b})


def test_a_valve_dropped_on_a_line_goes_into_it(client):
    pipe = pipe_between("V-102", "P-101A")
    before = len(server._drawing.pipes)
    out = client.post("/api/insert", json={"pipe": pipe.id, "dexpi_class": "BallValve",
                                           "x": 180, "y": 302, "tag": "V-900"}).get_json()
    valve = server._drawing.get(out["placed"])
    assert (valve.x, valve.y) == (180.0, 300.0)            # on the line, not where clicked
    assert len(server._drawing.pipes) == before + 1
    up, down = pipe_between("V-102", "V-900"), pipe_between("V-900", "P-101A")
    assert (up.to_port, down.from_port) == ("in", "out")    # turned to run with the flow
    assert up.line_number == down.line_number == pipe.line_number
    assert up.fluid_code == down.fluid_code and up.dn == down.dn
    assert up.persistent_id != down.persistent_id
    client.post("/api/undo")
    assert len(server._drawing.pipes) == before


def test_only_a_component_with_a_way_through_goes_into_a_line(client):
    pipe = pipe_between("V-102", "P-101A")
    r = client.post("/api/insert", json={"pipe": pipe.id, "dexpi_class": "Tank", "x": 180, "y": 300})
    assert r.status_code == 400 and not server._undo


def test_a_branch_starts_from_a_tee_put_into_the_line(client):
    from openpnid import dexpi_xml_write
    pipe = pipe_between("V-102", "P-101A")
    out = client.post("/api/branch", json={"pipe": pipe.id, "x": 190, "y": 300}).get_json()
    tee = server._drawing.get(out["placed"])
    assert tee.dexpi_class == "PipeTee" and len(out["ports"]) == 2
    client.post("/api/connect", json={"from_item": tee.id, "from_port": out["ports"][0],
                                      "to_item": next(i.id for i in server._drawing.items
                                                      if i.tag == "P-101B"),
                                      "to_port": "suction"})
    on_tee = [p for p in server._drawing.pipes if tee.id in (p.from_item, p.to_item)]
    assert len(on_tee) == 3
    root, _ = dexpi_xml_write.build(server._drawing)
    assert root is not None


def test_an_inserted_valve_takes_the_line_s_size_and_class(client):
    pipe = pipe_between("V-102", "P-101A")
    pipe.dn, pipe.piping_class = "80", "A1B"
    out = client.post("/api/insert", json={"pipe": pipe.id, "dexpi_class": "GateValve",
                                           "x": 180, "y": 300}).get_json()
    valve = server._drawing.get(out["placed"])
    assert (valve.attrs.get("Size"), valve.attrs.get("PipingClass")) == ("80", "A1B")


def test_a_control_valve_from_the_palette_is_valve_and_actuator_in_one_drop(client):
    pipe = pipe_between("V-102", "P-101A")
    out = client.post("/api/insert", json={"pipe": pipe.id, "dexpi_class": "GlobeValve",
                                           "x": 180, "y": 300, "tag": "FV-500",
                                           "actuated": True}).get_json()
    valve = server._drawing.get(out["placed"])
    act = server._drawing.actuator_of(valve.id)
    assert act and server._drawing.get(act).tag == "FV-500-YC"
    off = lambda: (server._drawing.get(act).x - valve.x, server._drawing.get(act).y - valve.y)
    before = off()
    client.post("/api/move", json={"item": valve.id, "x": valve.x + 20, "y": valve.y})
    assert off() == before                          # moves as one
    client.post("/api/rotate", json={"item": valve.id})
    assert off() == pytest.approx((-before[1], before[0]))   # turns as one
    out = client.post("/api/place", json={"dexpi_class": "GlobeValve", "x": 50, "y": 50,
                                          "actuated": True}).get_json()
    assert server._drawing.actuator_of(out["placed"])


def test_a_loose_valve_dragged_onto_a_line_goes_into_it(client):
    pipe = pipe_between("V-102", "P-101A")
    loose = client.post("/api/place", json={"dexpi_class": "BallValve", "x": 20, "y": 20,
                                            "tag": "V-777"}).get_json()["placed"]
    out = client.post("/api/insert", json={"pipe": pipe.id, "item": loose, "x": 180, "y": 300})
    assert out.status_code == 200
    assert pipe_between("V-102", "V-777") and pipe_between("V-777", "P-101A")
    assert server._drawing.get(loose).y == 300.0
    again = client.post("/api/insert", json={"pipe": pipe_between("V-777", "P-101A").id,
                                             "item": loose, "x": 195, "y": 300})
    assert again.status_code == 400                 # already piped


def test_a_reducer_s_small_end_runs_down_the_line(client):
    client.post("/api/new", json={})
    d = server._drawing
    t = d.place("Tank", 50, 100, "T-1")
    v = d.place("GateValve", 150, 100, "V-1")
    p = d.place("CentrifugalPump", 250, 100, "P-1")
    up, down = d.connect(t.id, "out", v.id, "in", dn="100"), d.connect(v.id, "out", p.id, "suction", dn="100")
    v.attrs["Size"] = "100"
    out = client.post("/api/insert", json={"pipe": up.id, "dexpi_class": "PipeReducer", "x": 100, "y": 100}).get_json()
    reducer = d.get(out["placed"])
    assert reducer.attrs["SizeIn"] == "100"
    client.post(f"/api/item/{reducer.id}", json={"attrs": {"SizeOut": "80"}})
    after = [q for q in d.pipes if reducer.id in (q.from_item, q.to_item) and q.from_item == reducer.id]
    assert after[0].dn == "80" and down.dn == "80" and v.attrs["Size"] == "80"     # through the valve
    assert next(q for q in d.pipes if q.to_item == reducer.id).dn == "100"        # upstream untouched
