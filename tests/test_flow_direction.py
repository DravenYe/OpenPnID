"""Lines run the way the fluid does, and a one-way component put in against
it is caught.

pilot sheet B (pilot sheet B record, not public): a pipe ran from the end
clicked first, and a valve put into it followed the pipe. Eight utility inlets
drawn from the header tee out to the inlet connector came out backwards, with
their check valves, and the two safety valves to the flare were wired outlet
first. Nothing on screen or in the health check said so.
"""
import pytest

from openpnid import flow, server
from openpnid.demo import distillation, methanol_transfer, pump_loop
from openpnid.model import Drawing


def _header():
    """A pump discharging into a vessel, with a tee on the line for a utility."""
    d = Drawing()
    pump = d.place("CentrifugalPump", 0, 0, tag="P-1")
    drum = d.place("PressureVessel", 200, 0, tag="V-1")
    main = d.connect(pump.id, "discharge", drum.id, "in", line_number="P-1")
    tee, _ = d.insert_on_pipe(main.id, "PipeTee", 100, 0)
    n2 = d.place("FlowInPipeOffPageConnector", 100, 80, tag="N2-IN")
    return d, tee, n2


def test_a_branch_drawn_from_the_tee_to_an_inlet_runs_from_the_inlet():
    d, tee, n2 = _header()
    pipe = d.connect(tee.id, "c", n2.id, "out", line_number="N-1", follow_flow=True)
    assert (pipe.from_item, pipe.to_item) == (n2.id, tee.id)
    check, _ = d.insert_on_pipe(pipe.id, "SwingCheckValve", 100, 40)
    into = next(p for p in d.pipes if p.to_item == check.id)
    assert into.to_port == "in" and into.from_item == n2.id
    assert not [i for i in d.issues() if i["kind"] in ("installed_backwards", "pipes_against_flow")]


def test_scripts_and_imports_keep_the_order_they_give():
    d, tee, n2 = _header()
    pipe = d.connect(tee.id, "c", n2.id, "out", line_number="N-1")
    assert (pipe.from_item, pipe.to_item) == (tee.id, n2.id)


def test_the_editor_draws_with_the_flow():
    server._undo.clear(); server._redo.clear()
    server._review = server._imported = None
    c = server.app.test_client()
    assert c.post("/api/project/new", json={}).status_code == 200
    tank = c.post("/api/place", json={"dexpi_class": "PressureVessel", "x": 0, "y": 0}).get_json()["placed"]
    inlet = c.post("/api/place", json={"dexpi_class": "FlowInPipeOffPageConnector",
                                       "x": -80, "y": 0}).get_json()["placed"]
    out = c.post("/api/connect", json={"from_item": tank, "from_port": "in",
                                       "to_item": inlet, "to_port": "out"}).get_json()
    pipe = out["pipes"][-1]
    assert (pipe["from_item"], pipe["from_port"]) == (inlet, "out")


def _backwards_check_valve():
    """The pilot sheet B way: tee first, inlet second, check valve put in after."""
    d, tee, n2 = _header()
    pipe = d.connect(tee.id, "c", n2.id, "out", line_number="N-1")
    check, _ = d.insert_on_pipe(pipe.id, "SwingCheckValve", 100, 40, tag="CV-1")
    return d, check


def test_a_check_valve_against_the_flow_is_reported():
    d, check = _backwards_check_valve()
    found = [i for i in d.issues() if i["kind"] == "installed_backwards"]
    assert [i["item"] for i in found] == [check.id]
    assert "CV-1" in found[0]["detail"] and "N-1" in found[0]["detail"]


def test_reverse_turns_the_valve_and_its_pipes_round():
    d, check = _backwards_check_valve()
    was = check.mirrored
    turned = d.reverse(check.id)
    assert len(turned) == 2 and check.mirrored != was
    assert not [i for i in d.issues() if i["kind"] == "installed_backwards"]
    into = next(p for p in d.pipes if p.to_item == check.id)
    assert into.to_port == "in"


def test_reverse_keeps_a_control_valve_s_actuator_on_top():
    d = Drawing()
    a = d.place("FlowInPipeOffPageConnector", 0, 0)
    b = d.place("FlowOutPipeOffPageConnector", 100, 0)
    pipe = d.connect(a.id, "out", b.id, "in")
    valve, _ = d.insert_on_pipe(pipe.id, "GlobeValve", 50, 0)
    act = d.actuate(valve.id)
    where = (act.x, act.y)
    d.reverse(valve.id)
    assert (act.x, act.y) == where


def test_an_angle_valve_is_not_reversed_by_guesswork():
    d = Drawing()
    a = d.place("FlowInPipeOffPageConnector", 0, 0)
    b = d.place("FlowOutPipeOffPageConnector", 100, 0)
    pipe = d.connect(a.id, "out", b.id, "in")
    valve, _ = d.insert_on_pipe(pipe.id, "AngleGlobeValve", 50, 0)
    with pytest.raises(ValueError, match="角阀"):
        d.reverse(valve.id)


def test_safety_valves_wired_outlet_first_are_caught_inside_their_loop():
    """The pair to the flare is a loop: each valve would see the whole sheet
    from both ends if the walk went through the other valve."""
    d = Drawing()
    col = d.place("ProcessColumn", 0, 0, tag="T-1")
    cooler = d.place("AirCoolingSystem", 300, 0, tag="A-1")
    flare = d.place("FlowOutPipeOffPageConnector", 150, 200, tag="FL-OUT")
    main = d.connect(col.id, "overhead", cooler.id, "in", line_number="P-1")
    t1, _ = d.insert_on_pipe(main.id, "PipeTee", 150, 0)
    t2 = d.place("PipeTee", 150, 150)
    d.connect(t2.id, "a", flare.id, "in", line_number="FL-1")
    svs = []
    for x, port in ((130, "c"), (170, "d")):
        sv = d.place("SpringLoadedGlobeSafetyValve", x, 80, rotation=90)
        # wired the pilot sheet B way: outlet to the process, inlet to the flare
        d.connect(t1.id, port, sv.id, "out", line_number="FL-1")
        d.connect(sv.id, "in", t2.id, port, line_number="FL-1")
        svs.append(sv.id)
    assert sorted(i["item"] for i in d.issues() if i["kind"] == "installed_backwards") == sorted(svs)


def test_pipes_against_the_flow_are_counted_and_can_be_turned_in_one_go():
    d, tee, n2 = _header()
    d.connect(tee.id, "c", n2.id, "out", line_number="N-1")
    found = [i for i in d.issues() if i["kind"] == "pipes_against_flow"]
    assert len(found) == 1 and "N-1" in found[0]["detail"]
    assert len(d.align_to_flow()) == 1
    assert not [i for i in d.issues() if i["kind"] == "pipes_against_flow"]


@pytest.mark.parametrize("drawing", [pump_loop, methanol_transfer, distillation])
def test_the_samples_raise_no_false_alarm(drawing):
    d = drawing()
    assert not [i for i in d.issues() if i["kind"] in ("installed_backwards", "pipes_against_flow")]


def test_the_endpoints_reverse_and_align():
    server._undo.clear(); server._redo.clear()
    server._review = server._imported = None
    c = server.app.test_client()
    assert c.post("/api/project/new", json={}).status_code == 200
    server._drawing.__dict__.update(_backwards_check_valve()[0].__dict__)
    check = next(i for i in server._drawing.items if i.tag == "CV-1")
    kinds = lambda: [i["kind"] for i in c.get("/api/drawing").get_json()["issues"]]
    assert c.post("/api/reverse", json={"id": "nothing"}).status_code == 400
    assert c.post("/api/align_flow").status_code == 200      # the line's arrows
    assert c.post("/api/align_flow").status_code == 400      # nothing left to turn
    assert "installed_backwards" in kinds()                  # the valve is still a question
    assert c.post("/api/reverse", json={"id": check.id}).status_code == 200
    assert "installed_backwards" not in kinds()
    c.post("/api/undo")
    assert "installed_backwards" in kinds()


def _column_with_a_hand_nozzle():
    """pilot sheet B's FE-6302: reflux into a tower nozzle added by hand (n1), whose
    name says nothing, so the flow element in front of it went unchecked."""
    d = Drawing()
    pump = d.place("CentrifugalPump", 0, 0, tag="P-1")
    col = d.place("ProcessColumn", 300, 0, tag="T-1")
    nz = d.add_nozzle(col.id, "n1", "west", -10, 20).name
    t = d.place("PipeTee", 150, 0)
    d.connect(pump.id, "discharge", t.id, "a", line_number="R-1")
    d.connect(t.id, "b", col.id, nz, line_number="R-1")
    back = d.place("FlowOutPipeOffPageConnector", 150, -80, tag="MIN-OUT")
    d.connect(t.id, "d", back.id, "in", line_number="R-2")
    fe = d.place("FlowMeasuringElement", 220, 0, tag="FE-1")
    up = next(p for p in d.pipes if p.to_item == col.id)
    d.insert_on_pipe(up.id, None, 220, 0, item_id=fe.id)
    d.reverse(fe.id)                         # put in against the flow
    return d, col, nz, fe


def test_a_hand_added_nozzle_marked_in_lets_the_check_see_through():
    d, col, nz, fe = _column_with_a_hand_nozzle()
    assert fe.id not in [i for i, _ in flow.backwards(d)]      # n1 says nothing yet
    d.update_nozzle(col.id, nz, flow="in")
    assert fe.id in [i for i, _ in flow.backwards(d)]
    d.update_nozzle(col.id, nz, flow="")
    assert "FlowDirection" not in col.port(nz).attrs


def test_a_nozzle_direction_is_in_or_out_only():
    d, col, nz, _ = _column_with_a_hand_nozzle()
    with pytest.raises(ValueError):
        d.update_nozzle(col.id, nz, flow="both")


def test_the_nozzle_direction_is_set_from_the_editor_and_kept_in_proteus(tmp_path):
    from openpnid import importer, proteus
    d, col, nz, fe = _column_with_a_hand_nozzle()
    server._undo.clear(); server._redo.clear()
    server._review = server._imported = None
    c = server.app.test_client()
    assert c.post("/api/project/new", json={}).status_code == 200
    server._drawing.__dict__.update(d.__dict__)
    r = c.post("/api/nozzle", json={"item": col.id, "action": "update", "name": nz, "flow": "in"})
    assert r.status_code == 200
    card = c.get(f"/api/item/{col.id}").get_json()
    assert next(p for p in card["ports"] if p["name"] == nz)["flow"] == "in"
    back, _ = importer.load(proteus.write(server._drawing, tmp_path / "n.xml"))
    col2 = next(i for i in back.items if i.tag == "T-1")
    assert any(p.attrs.get("FlowDirection") == "in" for p in col2.ports)
