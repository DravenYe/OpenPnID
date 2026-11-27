"""Interlocks: the diamond, the vote, the signals between functions, the trips.

Built on what pilot sheet A draws: FT-6103A/B/C vote 2oo3 into FAS-6103, which
trips IS-1, which with push button PB-6101 and C6001's shutdown signal trips I,
which closes XCV-6103 and stops P6001A. DEXPI 2.0.1 has a place for each part
(docs/联锁-设计.md); nothing here is drawn without being data.
"""
import pytest

from openpnid import server
from openpnid.model import INTERLOCK, Drawing


def interlock_sheet():
    d = Drawing(drawing_no="IL", width=297, height=210)
    for tag, x in (("FT-6103A", 50), ("FT-6103B", 80), ("FT-6103C", 110)):
        d.add_bubble(tag, "F", "T", x, 75)
    d.add_bubble("FAS-6103", "F", "AS", 80, 115)
    d.update_bubble("FAS-6103", voting="三取二", sil="SIL2")
    d.add_bubble("IS-1", "I", "S", 80, 150, kind=INTERLOCK)
    d.add_bubble("I", "I", "", 150, 150, kind=INTERLOCK)
    d.add_bubble("PB-6101", "P", "B", 150, 185)
    for tag in ("FT-6103A", "FT-6103B", "FT-6103C"):
        d.add_signal(tag, "FAS-6103")
    d.add_signal("FAS-6103", "IS-1")
    d.add_signal("IS-1", "I")
    d.add_signal("PB-6101", "I")
    trip = d.add_trip("停泵 P6001A", 215, 150)
    d.add_signal("I", trip.id)
    conn = d.place("FlowInSignalOffPageConnector", 200, 185, tag="C6001")
    d.add_signal(conn.id, "I")
    valve = d.place("GlobeValve", 200, 110, tag="XCV-6103")
    d.add_signal("I", valve.id)
    return d


def _names(d):
    return ({b.id: b.tag for b in d.bubbles} | {t.id: t.text for t in d.trips}
            | {i.id: i.tag or (i.off_page.number if i.off_page else i.id) for i in d.items})


def _links(d):
    name = _names(d)
    return sorted((name[s], name[z]) for s, z, _ in d.signal_links())


EXPECTED = [("C6001", "I"), ("FAS-6103", "IS-1"), ("FT-6103A", "FAS-6103"),
            ("FT-6103B", "FAS-6103"), ("FT-6103C", "FAS-6103"), ("I", "XCV-6103"),
            ("I", "停泵 P6001A"), ("IS-1", "I"), ("PB-6101", "I")]


# --- the model ---------------------------------------------------------------

def test_an_interlock_drives_its_first_valve_and_signals_the_rest():
    d = interlock_sheet()
    i = next(b for b in d.bubbles if b.tag == "I")
    assert i.interlock and d.get(i.signal_to).tag == "XCV-6103"
    assert d.actuator_of(i.signal_to), "被驱动的阀要有执行机构"
    second = d.place("GateValve", 230, 110, tag="XV-6104")
    sig = d.add_signal("I", second.id)
    assert sig is not None and sig.target == second.id, "第二个阀是一根信号线"
    assert _links(d) == sorted(EXPECTED + [("I", "XV-6104")])


def test_signals_are_refused_where_they_mean_nothing():
    d = interlock_sheet()
    tank = d.place("Tank", 30, 30, tag="T-1")
    for source, target in (("I", "I"), (tank.id, "I"), ("I", tank.id), ("FAS-6103", "IS-1")):
        with pytest.raises(ValueError):
            d.add_signal(source, target)
    with pytest.raises(ValueError):
        d.add_trip("  ", 0, 0)


def test_deleting_a_function_takes_its_signals_and_the_check_sees_loose_ends():
    d = interlock_sheet()
    assert not [i for i in d.issues() if i["kind"].startswith(("interlock", "trip"))]
    gone = d.remove(next(b.id for b in d.bubbles if b.tag == "I"))
    assert len(gone["signals"]) == 4          # IS-1, PB-6101, C6001 in; the trip out
    kinds = {i["kind"] for i in d.issues()}
    assert {"interlock_without_output", "trip_without_input"} <= kinds
    back = Drawing.from_dict(d.to_dict())
    assert [(s.source, s.target) for s in back.signals] == [(s.source, s.target) for s in d.signals]
    assert [t.text for t in back.trips] == ["停泵 P6001A"]


# --- on paper ---------------------------------------------------------------

def test_the_vote_is_a_box_under_its_function_and_inputs_land_on_its_bottom():
    from openpnid.layout import signal_lines, voting_box
    d = interlock_sheet()
    fas = next(b for b in d.bubbles if b.tag == "FAS-6103")
    x0, y0, x1, y1 = voting_box(fas)
    assert y1 < fas.y - 5, "表决框在功能下方"
    ins = [s for s in signal_lines(d) if s.other == fas.id]
    assert len(ins) == 3
    for line in ins:
        ex, ey = line.points[-1]
        assert ey == pytest.approx(y0) and x0 < ex < x1, "输入线落在表决框底边上"
    assert len({line.points[-1][0] for line in ins}) == 3, "三根线不挤在一点"


def test_every_output_draws_the_diamond_the_vote_and_the_trip(tmp_path):
    import ezdxf
    from openpnid import dxf, pdf
    from openpnid.svg import dumps
    d = interlock_sheet()
    svg = dumps(d)
    assert svg.count('data-role="trip"') == 1 and "三取二" in svg and ">IS-1<" in svg
    dxf.write(d, tmp_path / "il.dxf")
    texts = {e.dxf.text for e in ezdxf.readfile(tmp_path / "il.dxf").modelspace().query("TEXT")}
    assert {"三取二", "IS-1", "停泵 P6001A"} <= texts
    assert pdf.write(d, tmp_path / "il.pdf").stat().st_size > 0


# --- in the files -----------------------------------------------------------

@pytest.mark.parametrize("fmt", ["dexpi", "proteus"])
def test_an_interlock_goes_out_and_comes_back(tmp_path, fmt):
    from openpnid import dexpi_xml_write, proteus
    from openpnid.importer import load
    d = interlock_sheet()
    path = tmp_path / f"il.{fmt}.xml"
    (dexpi_xml_write if fmt == "dexpi" else proteus).write(d, path)
    back = load(path)[0]
    assert _links(back) == EXPECTED
    by_tag = {b.tag: b for b in back.bubbles}
    assert by_tag["IS-1"].interlock and by_tag["I"].interlock and not by_tag["FAS-6103"].interlock
    assert (by_tag["FAS-6103"].voting, by_tag["FAS-6103"].sil) == ("三取二", "SIL2")
    assert [(t.text, round(t.x), round(t.y)) for t in back.trips] == [("停泵 P6001A", 215, 150)]


def test_the_native_file_uses_the_standard_classes():
    from openpnid.dexpi_xml_write import build, dumps
    text = dumps(interlock_sheet())
    for cls in ("ProcessSafetyFunction", "SignalLineFunction", "ActuatingElectricalFunction"):
        assert f'type="Plant/Instrumentation.{cls}"' in text, cls
    assert 'property="VotingSystemRepresentation"' in text
    assert 'property="SafetyRelevanceClass"' in text
    # a signal connector lives in the function it is joined to, numbered
    assert 'property="SignalConnectors"' in text and "C6001" in text
    assert not build(interlock_sheet())[1].dropped


def test_the_proteus_file_validates():
    from openpnid import proteus, validate
    import tempfile, pathlib
    if not validate.available():
        pytest.skip("没有 XSD 校验")
    with tempfile.TemporaryDirectory() as tmp:
        path = proteus.write(interlock_sheet(), pathlib.Path(tmp) / "il.xml")
        assert validate.errors(path) == []


def test_a_trip_no_interlock_drives_is_named_in_the_export_report():
    from openpnid.dexpi_xml_write import build
    d = interlock_sheet()
    d.add_trip("停风机 K-1", 30, 30)
    assert any("停风机 K-1" in x for x in build(d)[1].dropped)


# --- lists and revisions ----------------------------------------------------

def test_the_interlock_list_reads_like_cause_and_effect():
    from openpnid.reports import build
    tables = {t.key: t for t in build(interlock_sheet())}
    rows = {r[0]: r for r in tables["interlock"].rows}
    assert rows["I"][3] == "IS-1、PB-6101、C6001"
    assert rows["I"][4] == "XCV-6103、停泵 P6001A"
    index = tables["instrument"]
    fas = dict(zip(index.columns, next(r for r in index.rows if r[0] == "FAS-6103")))
    assert (fas["表决"], fas["SIL"]) == ("三取二", "SIL2")


def test_the_diff_sees_a_vote_a_signal_and_a_trip(tmp_path):
    from openpnid.dexpi_xml_write import write
    from openpnid.diff import load_and_diff
    d = interlock_sheet()
    write(d, tmp_path / "r0.xml")
    d.update_bubble("FAS-6103", voting="2oo3")
    d.remove(next(s.id for s in d.signals if d._end_label(s.source) == "PB-6101"))
    trip = d.add_trip("停泵 P6001B", 215, 140)
    d.add_signal("I", trip.id)
    write(d, tmp_path / "r1.xml")
    text = load_and_diff(tmp_path / "r0.xml", tmp_path / "r1.xml").text()
    assert "表决 三取二 → 2oo3" in text
    assert "PB-6101 → I" in text and "停泵 P6001B" in text


# --- in the editor ----------------------------------------------------------

def test_the_editor_places_wires_and_trips(monkeypatch):
    monkeypatch.setattr(server, "_drawing", Drawing())
    c = server.app.test_client()
    for tag, first, succ, x, kind in (("FAS-1", "F", "AS", 50, "instrument"),
                                      ("IS-9", "I", "S", 100, "interlock")):
        assert c.post("/api/bubble", json={"tag": tag, "first": first, "succ": succ,
                                           "x": x, "y": 60, "kind": kind}).status_code == 200
    assert server._drawing.bubbles[1].interlock
    assert c.post("/api/wire", json={"bubble": "FAS-1", "kind": "link", "target": "IS-9"}).status_code == 200
    conn = server._drawing.place("FlowInSignalOffPageConnector", 150, 60, tag="C1")
    c.post("/api/wire", json={"bubble": "IS-9", "kind": "link", "target": conn.id})
    assert (conn.id, "IS-9") in {(s.source, s.target) for s in server._drawing.signals}, \
        "跨页符进来的信号送进联锁"
    out = c.post("/api/trip", json={"text": "停泵 P-1", "x": 130, "y": 60, "from": "IS-9"}).get_json()
    trip = out["placed"]
    assert c.get(f"/api/trip/{trip}").get_json()["from"][0]["label"] == "IS-9"
    card = c.get("/api/bubble/IS-9").get_json()
    assert {l["label"] for l in card["links_in"]} == {"FAS-1", "C1"}
    assert [l["label"] for l in card["links_out"]] == ["停泵 P-1"]
    c.post("/api/move", json={"item": trip, "x": 141, "y": 61})
    assert (server._drawing.trips[0].x, server._drawing.trips[0].y) == (140.0, 60.0)
    assert c.post(f"/api/delete/{card['links_in'][0]['id']}").status_code == 200
    assert len(server._drawing.signals) == 2


def test_the_vote_sits_on_the_side_its_inputs_come_from():
    """pilot sheet A: FIA-6103A/B/C above 三取二, FAS-6103 below it. Inputs from
    above put the box above and land on its top edge; none crosses it."""
    from openpnid.layout import signal_lines, vote_side, voting_box
    d = Drawing(drawing_no="UP", width=297, height=210)
    for tag, x in (("FT-1A", 60), ("FT-1B", 75), ("FT-1C", 90)):
        d.add_bubble(tag, "F", "T", x, 150)
    d.add_bubble("FAS-1", "F", "AS", 75, 100)
    d.update_bubble("FAS-1", voting="2oo3")
    for tag in ("FT-1A", "FT-1B", "FT-1C"):
        d.add_signal(tag, "FAS-1")
    fas = d.bubbles[-1]
    assert vote_side(d, fas) == "above"
    x0, y0, x1, y1 = voting_box(fas, d)
    assert y0 > fas.y + 5, "框在功能上方"
    for line in (s for s in signal_lines(d) if s.other == fas.id):
        assert line.points[-1][1] == pytest.approx(y1), "落在框的顶边"
        assert all(not (x0 < x < x1 and y0 < y < y1) for x, y in line.points), "不穿框"


def test_a_measuring_line_never_runs_back_through_its_balloon():
    """pilot sheet A rev0: FT-6103B's line came in at the bottom through the top."""
    from openpnid.layout import BUBBLE_R, signal_lines
    d = Drawing(drawing_no="M", width=297, height=210)
    d.place("FlowInPipeOffPageConnector", 30, 100, tag="A", item_id="A")
    d.place("FlowOutPipeOffPageConnector", 200, 100, tag="B", item_id="B")
    p = d.connect("A", "out", "B", "in", line_number="L", fluid_code="P", dn="50")
    p.route_points = [(30, 100), (200, 100)]
    fe, _ = d.insert_on_pipe(p.id, "FlowMeasuringElement", 100, 100, tag="FE-1")
    for tag, x in (("FT-1A", 110), ("FT-1B", 130), ("FT-1C", 150)):
        d.add_bubble(tag, "F", "T", x, 70, attached_to=fe.id)
    for b in d.bubbles:
        line = next(s for s in signal_lines(d) if s.bubble == b.id and s.kind == "measuring")
        inside = [pt for pt in line.points[:-1]
                  if abs(pt[0] - b.x) < BUBBLE_R - 0.1 and abs(pt[1] - b.y) < BUBBLE_R - 0.1]
        assert not inside, f"{b.tag} 的测量线穿过了自己"
