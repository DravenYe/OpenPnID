"""Notes: words on the sheet that are nobody's attribute (pilot sheet A, item 7).

"注1 脱盐水注入口示意图" had nowhere to go. DEXPI 2.0.1 has an object for it,
Core/Note (specification p. 134): a number and the words, drawn as a
NoteTextLabel. Each output, each file format and the revision diff carry it.
"""
import pytest

from openpnid import server
from openpnid.demo import methanol_transfer
from openpnid.model import Drawing


def _sheet():
    d = methanol_transfer()
    one = d.add_note("脱盐水注入口示意图\n见 PID-022", 30, 120, number="1", size=3.5)
    two = d.add_note("设备附近严禁明火", 200, 60)
    return d, one, two


# --- the object --------------------------------------------------------------

def test_a_numbered_note_prints_its_number_first_and_keeps_its_lines():
    _, one, two = _sheet()
    assert one.lines() == ["注1：脱盐水注入口示意图", "见 PID-022"]
    assert two.lines() == ["设备附近严禁明火"]
    assert one.persistent_id and one.persistent_context == "OpenPnID"


def test_a_note_must_say_something_and_be_a_sensible_size():
    d, one, _ = _sheet()
    with pytest.raises(ValueError):
        d.update_note(one, text="  \n ")
    with pytest.raises(ValueError):
        d.update_note(one, size=60)
    with pytest.raises(ValueError):
        d.update_note(one, colour="red")
    d.update_note(one, number="", text="改过了\r\n第二行")
    assert one.number is None and one.text == "改过了\n第二行"


def test_a_note_survives_save_load_delete_and_copy():
    d, one, two = _sheet()
    back = Drawing.from_dict(d.to_dict())
    assert [(n.text, n.number, n.size, n.x, n.y) for n in back.notes] == \
        [(n.text, n.number, n.size, n.x, n.y) for n in d.notes]
    assert back.add_note("新的", 1, 1).id not in {one.id, two.id}
    copied = d.duplicate([one.id])
    copy = d.note(copied[0])
    assert copy.text == one.text and copy.number is None, "复制的注释不带编号，免得两个注1"
    assert d.remove(two.id)["notes"] == [two.id]
    assert two not in d.notes


# --- on paper ---------------------------------------------------------------

def test_every_output_prints_the_note(tmp_path):
    from openpnid import dxf, pdf
    from openpnid.svg import dumps
    d, _, _ = _sheet()
    for svg in (dumps(d), dumps(d, editor=True)):
        assert svg.count('data-role="note"') == 2 and "注1：脱盐水注入口示意图" in svg
    import ezdxf
    dxf.write(d, tmp_path / "n.dxf")
    texts = [e.dxf.text for e in ezdxf.readfile(tmp_path / "n.dxf").modelspace().query("TEXT")]
    assert "注1：脱盐水注入口示意图" in texts and "见 PID-022" in texts
    assert pdf.write(d, tmp_path / "n.pdf").stat().st_size > 0


def test_a_tag_is_not_put_on_a_note():
    from openpnid.layout import _box, _overlap, label_spots, note_box
    d = methanol_transfer()
    spots = label_spots(d)
    tank = next(i for i in d.items if i.tag == "T-101")
    spot = spots[tank.id]
    d.add_note("这里有一段很长很长的注释文字", spot.x - 15, spot.y + 1.5, size=3.0)
    moved = label_spots(d)[tank.id]
    w = len(tank.tag) * 3.4 * 0.62
    assert not _overlap(_box(moved.x, moved.y, w, 3.4), note_box(d.notes[0]))


# --- in the files -----------------------------------------------------------

@pytest.mark.parametrize("fmt", ["dexpi", "proteus"])
def test_notes_go_out_and_come_back(tmp_path, fmt):
    from openpnid import dexpi_xml_write, proteus
    from openpnid.importer import load
    d, _, _ = _sheet()
    path = tmp_path / f"n.{fmt}.xml"
    (dexpi_xml_write if fmt == "dexpi" else proteus).write(d, path)
    back = load(path)[0]
    got = sorted((n.text, n.number, n.size, round(n.x, 3), round(n.y, 3), n.persistent_id)
                 for n in back.notes)
    want = sorted((n.text, n.number, n.size, n.x, n.y, n.persistent_id) for n in d.notes)
    assert got == want


def test_the_native_file_has_a_core_note_and_its_label():
    from openpnid.dexpi_xml_write import build, dumps
    d, _, _ = _sheet()
    text = dumps(d)
    assert text.count('type="Core/Note"') == 2
    assert text.count('type="Plant/Diagram.NoteTextLabel"') == 2
    assert "LocalNoteIdentifier" in text
    assert not [x for x in build(d)[1].dropped if "注释" in x]


def test_the_proteus_file_still_validates_and_ties_the_text_to_the_note():
    from openpnid import proteus, validate
    import xml.etree.ElementTree as ET
    d, _, _ = _sheet()
    root = ET.fromstring(proteus.dumps(d).split("\n", 1)[1])
    labels = [l for l in root.iter("Label") if l.get("ComponentClass") == "NoteTextLabel"]
    assert len(labels) == 2
    for lab in labels:
        ref = lab.find("Text/TextStringFormatSpecification/ObjectAttributesReference")
        assert ref.get("ItemID") == lab.get("ID") and ref.get("DependantAttribute") == "NoteText"
    if validate.available():
        import tempfile, pathlib
        with tempfile.TemporaryDirectory() as tmp:
            path = proteus.write(d, pathlib.Path(tmp) / "n.xml")
            assert validate.errors(path) == []


@pytest.mark.parametrize("fmt", ["dexpi", "proteus"])
def test_the_revision_diff_sees_a_note_change(tmp_path, fmt):
    from openpnid import dexpi_xml_write, proteus
    from openpnid.diff import load_and_diff
    mod = dexpi_xml_write if fmt == "dexpi" else proteus
    d, one, two = _sheet()
    mod.write(d, tmp_path / "r0.xml")
    assert load_and_diff(tmp_path / "r0.xml", tmp_path / "r0.xml").to_dict()["same"]
    d.update_note(one, text="脱盐水注入口示意图\n见 PID-021")
    d.remove(two.id)
    mod.write(d, tmp_path / "r1.xml")
    changes = load_and_diff(tmp_path / "r0.xml", tmp_path / "r1.xml").changes
    assert {(c.kind, c.what) for c in changes} == {("changed", "note"), ("removed", "note")}
    text = next(c for c in changes if c.kind == "changed").text()
    assert "PID-021" in text and "\n" not in text


# --- in the editor ----------------------------------------------------------

def test_the_editor_places_edits_moves_and_deletes_a_note(monkeypatch):
    monkeypatch.setattr(server, "_drawing", Drawing())
    c = server.app.test_client()
    out = c.post("/api/note", json={"x": 51.2, "y": 80.1}).get_json()
    nid = out["placed"]
    card = c.get(f"/api/note/{nid}").get_json()
    assert card["text"] == "注释" and card["size"] == 3.0
    assert (server._drawing.note(nid).x, server._drawing.note(nid).y) == (50.0, 80.0)
    r = c.post(f"/api/note/{nid}", json={"text": "去 V6001", "number": "2", "size": 5})
    assert r.status_code == 200 and server._drawing.note(nid).lines() == ["注2：去 V6001"]
    assert c.post(f"/api/note/{nid}", json={"text": ""}).status_code == 400
    c.post("/api/move", json={"item": nid, "x": 101, "y": 99})
    assert (server._drawing.note(nid).x, server._drawing.note(nid).y) == (100.0, 100.0)
    c.post(f"/api/delete/{nid}")
    assert not server._drawing.notes
    assert "删除注释" in c.get("/api/history").get_json()["undo"]


def test_several_chosen_together_move_and_go_with_the_note():
    d, one, two = _sheet()
    tank = next(i for i in d.items if i.tag == "T-101")
    x0, y0 = one.x, one.y
    d.move_many([one.id, tank.id], 5, -5)
    assert (one.x, one.y) == (x0 + 5, y0 - 5)
    d.remove_many([one.id, two.id])
    assert not d.notes


# --- what a note is about -----------------------------------------------------

def _about_sheet():
    d, one, two = _sheet()
    tank = next(i for i in d.items if i.tag == "T-101")
    line = next(p for p in d.pipes if p.line_number == "1001")
    gauge = d.bubbles[0]
    d.update_note(one, about=[tank.id, line.id, gauge.id])
    return d, one, tank, line, gauge


def test_a_note_says_what_it_is_about_and_forgets_what_is_deleted():
    d, one, tank, line, gauge = _about_sheet()
    card = d.note_card(one.id)
    assert [t["id"] for t in card["about"]] == [tank.id, line.id, gauge.id]
    assert card["about"][0]["label"] == "T-101" and card["about"][1]["label"].startswith("1001：")
    with pytest.raises(ValueError):
        d.update_note(one, about=["NoSuchThing"])
    d.remove(gauge.id)
    assert one.about == [tank.id, line.id]
    assert Drawing.from_dict(d.to_dict()).note(one.id).about == [tank.id, line.id]


def test_the_native_file_hangs_the_note_on_what_it_is_about(tmp_path):
    from openpnid.dexpi_xml_write import dumps
    from openpnid.importer import load
    d, one, tank, line, gauge = _about_sheet()
    text = dumps(d)
    assert text.count('property="ReferencedNotes"') == 3
    path = tmp_path / "n.xml"
    path.write_text(text, encoding="utf-8")
    back = load(path)[0]
    note = next(n for n in back.notes if n.number == "1")
    tags = {i.id: i.tag for i in back.items} | {b.id: b.tag for b in back.bubbles}
    lines = {p.id: p.line_number for p in back.pipes}
    assert sorted(tags.get(x) or lines.get(x) for x in note.about) == ["1001", gauge.tag, "T-101"]


def test_the_proteus_file_says_the_note_is_about_them(tmp_path):
    from openpnid import proteus, validate
    from openpnid.importer import load
    d, one, tank, line, gauge = _about_sheet()
    path = proteus.write(d, tmp_path / "n.xml")
    if validate.available():
        assert validate.errors(path) == []
    back = load(path)[0]
    note = next(n for n in back.notes if n.number == "1")
    tags = {i.id: i.tag for i in back.items} | {b.id: b.tag for b in back.bubbles}
    lines = {p.id: p.line_number for p in back.pipes}
    assert sorted(tags.get(x) or lines.get(x) for x in note.about) == ["1001", gauge.tag, "T-101"]


def test_the_diff_reports_what_a_note_is_about(tmp_path):
    from openpnid.dexpi_xml_write import write
    from openpnid.diff import load_and_diff
    d, one, tank, line, gauge = _about_sheet()
    write(d, tmp_path / "r0.xml")
    d.update_note(one, about=[tank.id])
    write(d, tmp_path / "r1.xml")
    text = load_and_diff(tmp_path / "r0.xml", tmp_path / "r1.xml").text()
    assert "关于" in text and "T-101" in text


def test_the_editor_sets_what_a_note_is_about(monkeypatch):
    d, one, tank, line, gauge = _about_sheet()
    monkeypatch.setattr(server, "_drawing", d)
    c = server.app.test_client()
    assert c.post(f"/api/note/{one.id}", json={"about": [line.id]}).status_code == 200
    assert d.note(one.id).about == [line.id]
    assert c.post(f"/api/note/{one.id}", json={"about": ["nope"]}).status_code == 400


def test_a_blind_flange_turns_to_its_pipe():
    from openpnid.demo import methanol_transfer
    d = methanol_transfer()
    turn = {i.tag: i.rotation for i in d.items if i.dexpi_class == "BlindFlange"}
    assert turn == {"BF-101": 0.0, "BF-102": 180.0, "BF-103": 90.0, "BF-T101": 270.0}


def test_measuring_lines_run_under_the_symbols():
    from openpnid.demo import methanol_transfer
    from openpnid.svg import dumps
    svg = dumps(methanol_transfer(), editor=True)
    assert svg.index('class="signal') < svg.index('data-item="FV-101"')
