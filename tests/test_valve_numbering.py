"""Untagged valves numbered by their line, the whole health list on request,
and insulation among a new line's defaults.

pilot sheet B (pilot sheet B record, not public, G3–G5): 73 hand valves
without tags blocked the isolation check with no way to name them except one
by one; the list stopped at "另有 40 处"; and with no insulation in the new
line's defaults, both pilot sheets came out with none at all.
"""
import pytest

from openpnid import quality, server
from openpnid.model import Drawing
from openpnid.tags import TAG_NOTE, number_untagged_valves


def _line():
    """N2 in through a line blind, a check valve and a hand valve, past a
    control valve with a hand bypass globe, to a drum with a safety valve."""
    d = Drawing()
    n2 = d.place("FlowInPipeOffPageConnector", 0, 0, tag="N2-IN")
    drum = d.place("PressureVessel", 400, 0, tag="V-1")
    pipe = d.connect(n2.id, "out", drum.id, "in", line_number="N6016")
    made = {}
    for cls, x in (("LineBlind", 40), ("SwingCheckValve", 80), ("GateValve", 120), ("GlobeValve", 200)):
        item, _ = d.insert_on_pipe(pipe.id, cls, x, 0)
        made[cls] = item
        pipe = next(p for p in d.pipes if p.from_item == item.id)
    d.actuate(made["GlobeValve"].id)
    d.update_item(made["GlobeValve"].id, tag="PV-6301")
    flare = d.place("FlowOutPipeOffPageConnector", 400, 100, tag="FL-OUT")
    sv = d.place("SpringLoadedGlobeSafetyValve", 400, 50, rotation=90)
    d.connect(drum.id, "vent", sv.id, "in", line_number="FL6028")
    d.connect(sv.id, "out", flare.id, "in", line_number="FL6028")
    made["SV"] = sv
    return d, made


def test_each_kind_gets_its_letters_and_its_line():
    d, made = _line()
    done, skipped = number_untagged_valves(d)
    tags = {i.id: i.tag for i in d.items}
    assert tags[made["LineBlind"].id] == "LB-N6016-01"
    assert tags[made["SwingCheckValve"].id] == "CK-N6016-01"
    assert tags[made["GateValve"].id] == "V-N6016-01"
    assert tags[made["SV"].id] == "SV-FL6028-01"
    assert tags[made["GlobeValve"].id] == "PV-6301"          # a control valve keeps its loop tag
    assert not skipped and len(done) == 4


def test_numbers_are_marked_for_the_field_and_a_hand_edit_clears_the_mark():
    d, made = _line()
    number_untagged_valves(d)
    gate = made["GateValve"]
    assert gate.attrs[TAG_NOTE] == "自动编号，待现场确认" and gate.attrs["Ident"] == gate.tag
    d.update_item(gate.id, tag="HV-101")
    assert TAG_NOTE not in gate.attrs


def test_a_hand_bypass_globe_valve_is_numbered_a_control_valve_is_not():
    d, made = _line()
    bypass = d.place("GlobeValve", 200, 40)
    up = next(p for p in d.pipes if p.to_item == made["GlobeValve"].id)
    d.connect(bypass.id, "in", up.from_item, "out", line_number="N6016")
    number_untagged_valves(d)
    # read top to bottom: the bypass drawn above the line comes first
    assert (bypass.tag, made["GateValve"].tag) == ("V-N6016-01", "V-N6016-02")
    assert made["GlobeValve"].tag == "PV-6301"


def test_numbering_goes_on_from_what_is_there_and_dry_run_changes_nothing():
    d, made = _line()
    d.update_item(made["GateValve"].id, tag="V-N6016-01")
    extra = d.place("GateValve", 300, 0)
    last = next(p for p in d.pipes if p.to_item.startswith("PressureVessel"))
    d.insert_on_pipe(last.id, None, 300, 0, item_id=extra.id)
    preview, _ = number_untagged_valves(d, dry_run=True)
    assert extra.tag is None and (extra.id, "V-N6016-02") in preview
    number_untagged_valves(d)
    assert extra.tag == "V-N6016-02"


def test_a_valve_on_no_numbered_line_is_left_and_said():
    d = Drawing()
    a = d.place("FlowInPipeOffPageConnector", 0, 0)
    b = d.place("FlowOutPipeOffPageConnector", 100, 0)
    pipe = d.connect(a.id, "out", b.id, "in")
    v, _ = d.insert_on_pipe(pipe.id, "GateValve", 50, 0)
    done, skipped = number_untagged_valves(d)
    assert done == [] and skipped == [v.id] and v.tag is None


def test_the_isolation_check_stops_blocking_on_tags():
    d, _ = _line()
    assert quality.tag_report(d, "isolation").blocking
    number_untagged_valves(d)
    assert not quality.tag_report(d, "isolation").blocking


@pytest.fixture
def client():
    server._undo.clear(); server._redo.clear()
    server._review = server._imported = None
    c = server.app.test_client()
    assert c.post("/api/project/new", json={}).status_code == 200
    return c


def test_the_editor_numbers_in_one_step_that_undoes(client):
    d, _ = _line()
    server._drawing.__dict__.update(d.__dict__)
    assert client.get("/api/check?profile=isolation").get_json()["numberable"] == 4
    out = client.post("/api/number_valves").get_json()
    assert len(out["numbered"]) == 4 and out["skipped"] == []
    assert client.get("/api/check?profile=isolation").get_json()["numberable"] == 0
    assert client.post("/api/number_valves").status_code == 400
    client.post("/api/undo")
    assert client.get("/api/check?profile=isolation").get_json()["numberable"] == 4


def test_the_whole_check_list_on_request(client):
    d = Drawing()
    for k in range(60):
        a = d.place("FlowInPipeOffPageConnector", 0, 10 * k)
        b = d.place("FlowOutPipeOffPageConnector", 100, 10 * k)
        pipe = d.connect(a.id, "out", b.id, "in", line_number=f"L{k}")
        d.insert_on_pipe(pipe.id, "GateValve", 50, 10 * k)
    server._drawing.__dict__.update(d.__dict__)
    cut = client.get("/api/check?profile=isolation").get_json()
    full = client.get("/api/check?profile=isolation&all=1").get_json()
    assert cut["extra_actions"] > 0
    assert full["extra_actions"] == 0
    assert len(full["actions"]) == len(cut["actions"]) + cut["extra_actions"]


def test_insulation_from_the_defaults_reaches_the_pipe(client):
    a = client.post("/api/place", json={"dexpi_class": "FlowInPipeOffPageConnector", "x": 0, "y": 0}).get_json()["placed"]
    b = client.post("/api/place", json={"dexpi_class": "FlowOutPipeOffPageConnector", "x": 100, "y": 0}).get_json()["placed"]
    out = client.post("/api/connect", json={"from_item": a, "from_port": "out", "to_item": b, "to_port": "in",
                                            "line_number": "P6018", "insulation": "H.70"}).get_json()
    assert out["pipes"][-1]["insulation"] == "H.70"
