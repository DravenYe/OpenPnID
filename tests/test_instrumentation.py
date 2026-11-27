"""The instrumentation layer: read from DEXPI, drawn, edited, written back.

Until this worked, the whole loop layer went one way only. The exporter
could write a three-part loop and the importer read none of it, so a
drawing that came from somewhere else arrived with its instruments gone —
and nothing said so, because instruments are not connections and the
topology still measured 100%.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from openpnid.model import CENTRAL, Drawing, FIELD
from openpnid.proteus import dumps
from eip import SAMPLE_C01

CASES = Path(__file__).resolve().parent.parent / "data/TrainingTestCases-master"
HEX = (CASES / "dexpi 1.2/example pids/C01 the complete DEXPI PnID"
       / "C01V01-HEX.EX03.xml")
REF = SAMPLE_C01


def _loop() -> Drawing:
    d = Drawing(width=841, height=594)
    d.place("StorageTank", 120, 400, tag="T-101", item_id="T-1")
    d.place("GlobeValve", 320, 400, tag="LV-101", item_id="V-1")
    d.add_bubble("LIC-101", "L", "IC", 220, 470, attached_to="T-1",
                 signal_to="V-1", loop="101", location=CENTRAL)
    return d


# --- placing and wiring one by hand -----------------------------------------

def test_a_balloon_refuses_to_point_at_something_that_is_not_there():
    """A link to an object off the sheet exports as a reference nothing can
    resolve. Refused where the message can still name what was meant."""
    d = Drawing(width=841, height=594)
    d.place("StorageTank", 120, 400, tag="T-101", item_id="T-1")
    with pytest.raises(ValueError, match="不在图上"):
        d.add_bubble("LI-101", "L", "I", 200, 200, attached_to="T-9")
    with pytest.raises(ValueError, match="不在图上"):
        d.add_bubble("LI-101", "L", "I", 200, 200, signal_to="V-9")


def test_two_balloons_cannot_share_a_tag():
    d = _loop()
    with pytest.raises(ValueError, match="已经有位号"):
        d.add_bubble("LIC-101", "L", "I", 500, 500)


def test_the_control_room_balloon_is_a_different_symbol():
    """ISA 5.1 puts a line across anything mounted in the control room, and
    that line is how a reader tells what an operator can reach."""
    d = _loop()
    b = d.bubbles[0]
    assert b.panel and b.symbol.endswith("central")
    d.update_bubble(b.id, location=FIELD)
    assert not b.panel and b.symbol.endswith("field")


def test_the_sheet_draws_whichever_balloon_it_is():
    from openpnid.svg import dumps as svg

    d = _loop()
    assert "LIC-101" in svg(d)
    central = svg(d)
    d.update_bubble(d.bubbles[0].id, location=FIELD)
    assert svg(d) != central, "现场泡和控制室泡画出来一模一样"


def test_unwiring_a_balloon_leaves_it_on_the_sheet():
    d = _loop()
    d.update_bubble("LIC-101", signal_to="")
    assert d.bubbles[0].signal_to is None
    assert d.bubbles[0].attached_to == "T-1"


# --- what lands in the file -------------------------------------------------

def test_a_hand_placed_loop_exports_as_three_dexpi_parts():
    root = ET.fromstring(dumps(_loop()))
    pif = next(e for e in root.iter("ProcessInstrumentationFunction")
               if e.get("ID") == "LIC-101")
    assert pif.get("ComponentName").endswith("CENTRAL")
    named = {g.get("Name"): g.get("Value")
             for g in pif.iter("GenericAttribute")}
    assert named["ProcessInstrumentationFunctionCategoryAssignmentClass"] == "L"
    # D-17: the succeeding letters are ProcessInstrumentationFunctions (spec p. 280)
    assert named["ProcessInstrumentationFunctionsAssignmentClass"] == "IC"
    assert "ProcessInstrumentationFunctionModifierAssignmentClass" not in named
    assert named["LocationSpecialization"] == CENTRAL
    assert pif.find("ProcessSignalGeneratingFunction") is not None
    assert pif.find("ActuatingFunction") is not None
    assert len(pif.findall("InformationFlow")) == 2
    loop = next(e for e in root.iter("InstrumentationLoopFunction"))
    assert loop.find("Association").get("Type") == "is a collection including"


def test_the_location_value_is_an_rdl_concept_not_a_word():
    root = ET.fromstring(dumps(_loop()))
    ga = next(g for g in root.iter("GenericAttribute")
              if g.get("Name") == "LocationSpecialization")
    assert ga.get("Format") == "anyURI"
    assert ga.get("ValueURI", "").endswith("/" + CENTRAL)


def test_the_export_still_validates_with_instruments_on_it(tmp_path):
    from openpnid import validate

    if not validate.available():
        pytest.skip("没有 lxml")
    out = tmp_path / "loop.xml"
    out.write_text(dumps(_loop()), encoding="utf-8")
    assert validate.errors(out) == []


# --- reading somebody else's ------------------------------------------------

@pytest.mark.skipif(not CASES.exists(), reason="没有 DEXPI TrainingTestCases")
def test_the_vendor_loops_come_in_whole():
    from openpnid.importer import load
    from openpnid.shapes import forget_runtime

    if not HEX.exists():
        pytest.skip("缺样本")
    forget_runtime()
    try:
        d, rep = load(HEX)
        assert rep.bubbles == 4, [b.tag for b in d.bubbles]
        by_tag = {b.tag: b for b in d.bubbles}
        assert set(by_tag) == {"H-4750.01", "P-4712.01",
                               "P-4712.02", "T-4750.03"}

        # A shape catalogue holds four more balloons that are symbol
        # definitions, not instruments. Counting elements gives eight.
        assert len(d.bubbles) == 4

        t = by_tag["T-4750.03"]
        assert t.first == "T" and t.succ == "ICSA"
        assert t.loop == "T-4750.03"
        assert t.location == CENTRAL
        # Its sensing end names a *nozzle* — the thermowell's connection —
        # so it has to resolve to the vessel the nozzle belongs to.
        assert d.get(t.attached_to).tag == "T4750"
        # Its actuating end names the pipe segment the valve sits in; the
        # valve itself comes through the actuating system.
        assert d.get(t.signal_to).tag == "TV 4750.03"
        # The two ends have tags of their own — the transmitter is not the
        # indicator.
        assert t.sensor_tag == "TT-4750.03"
        assert t.actuator_tag == "TV-4750.03"

        assert not [s for s in rep.skipped if "仪表" in s], rep.skipped
    finally:
        forget_runtime()


@pytest.mark.skipif(not CASES.exists(), reason="没有 DEXPI TrainingTestCases")
def test_the_loops_go_back_out_as_they_came_in(tmp_path):
    from openpnid import proteus
    from openpnid.importer import load
    from openpnid.shapes import forget_runtime

    if not HEX.exists():
        pytest.skip("缺样本")
    forget_runtime()
    try:
        d, _ = load(HEX)
        out = tmp_path / "back.xml"
        proteus.write(d, out)
        root = ET.parse(out).getroot()
        drawn = [e for e in root.iter("ProcessInstrumentationFunction")
                 if e.get("ID", "").startswith("SP")]
        assert len(drawn) == 4
        assert len(list(root.iter("InstrumentationLoopFunction"))) == 4
        assert len(list(root.iter("ProcessSignalGeneratingFunction"))) == 3
        assert len(list(root.iter("ActuatingFunction"))) == 3

        # the two ends keep their own numbers rather than all becoming the
        # balloon's
        numbers = {g.get("Value") for g in root.iter("GenericAttribute")
                   if g.get("Name") == "ProcessSignalGeneratingFunction"
                                       "NumberAssignmentClass"}
        assert "TT-4750.03" in numbers
    finally:
        forget_runtime()


@pytest.mark.skipif(not CASES.exists(), reason="没有 DEXPI TrainingTestCases")
def test_the_dexpi_reference_drawing_too():
    from openpnid.importer import load
    from openpnid.shapes import forget_runtime

    if not REF.exists():
        pytest.skip("缺样本")
    forget_runtime()
    try:
        d, rep = load(REF)
        assert rep.bubbles >= 3, [b.tag for b in d.bubbles]
        assert any(b.attached_to for b in d.bubbles)
    finally:
        forget_runtime()


# --- through the endpoints --------------------------------------------------

def test_placing_and_wiring_a_balloon_through_the_api():
    from openpnid.server import app

    with app.test_client() as c:
        c.post("/api/demo/methanol")
        drawing = c.get("/api/drawing").get_json()
        eq = next(i for i in drawing["items"] if i["kind"] == "equipment")
        valve = next(i for i in drawing["items"]
                     if i["kind"] == "piping_component")

        res = c.post("/api/bubble", json={
            "tag": "PIC-901", "first": "p", "succ": "ic",
            "x": 300, "y": 300, "loop": "901", "panel": True})
        assert res.status_code == 200 and res.get_json()["placed"] == "PIC-901"

        card = c.get("/api/bubble/PIC-901").get_json()
        assert card["function"] == "PIC"       # letters are upper-cased
        assert card["panel"] is True
        assert card["targets"], "接线下拉没有可选对象"

        assert c.post("/api/bubble/PIC-901",
                      json={"attached_to": eq["id"],
                            "signal_to": valve["id"]}).status_code == 200
        card = c.get("/api/bubble/PIC-901").get_json()
        assert card["attached_label"] == eq["tag"]
        assert card["signal_label"] == valve["tag"]

        xml = c.get("/api/export.xml").get_data(as_text=True)
        assert 'ID="PIC-901"' in xml


def test_the_api_refuses_a_nameless_or_impossible_balloon():
    from openpnid.server import app

    with app.test_client() as c:
        c.post("/api/demo/methanol")
        assert c.post("/api/bubble", json={"x": 1, "y": 1}).status_code == 400
        bad = c.post("/api/bubble", json={"tag": "X-1", "first": "X",
                                          "x": 1, "y": 1,
                                          "attached_to": "没这个"})
        assert bad.status_code == 400
        assert "不在图上" in bad.get_json()["error"]
        # and the refused attempt left no half-made state behind
        assert not any(b["tag"] == "X-1"
                       for b in c.get("/api/drawing").get_json()["bubbles"])
        assert c.get("/api/bubble/X-1").status_code == 404


def test_a_refused_edit_does_not_burn_an_undo_step():
    from openpnid.server import app

    with app.test_client() as c:
        c.post("/api/demo/methanol")
        c.post("/api/bubble", json={"tag": "FI-1", "first": "F", "succ": "I",
                                    "x": 200, "y": 200})
        before = c.get("/api/history").get_json()["undo"]
        c.post("/api/bubble/FI-1", json={"attached_to": "没这个"})
        assert c.get("/api/history").get_json()["undo"] == before
