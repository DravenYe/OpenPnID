"""Faults pilot sheet C ran into (pilot sheet C record, not public, B7–B9).

B6 — a select-all and Backspace meant for a text box reaching the drawing —
lives only in the page and is checked in the browser."""
import pytest

from openpnid import server
from openpnid.model import Drawing


@pytest.fixture
def client():
    server._undo.clear(); server._redo.clear()
    server._review = server._imported = None
    c = server.app.test_client()
    assert c.post("/api/project/new", json={}).status_code == 200
    return c


def _control_valve(tag="TV-6145", actuator_tag="TV-6145-YC"):
    d = Drawing()
    a = d.place("FlowInPipeOffPageConnector", 50, 50)
    b = d.place("FlowOutPipeOffPageConnector", 250, 50)
    pipe = d.connect(a.id, "out", b.id, "in")
    cv, _ = d.insert_on_pipe(pipe.id, "GlobeValve", 150, 50, tag=tag)
    act = d.actuate(cv.id, tag=actuator_tag)
    return d, cv, act


# --- B7: Ident follows the tag ------------------------------------------------

def test_renaming_from_the_properties_form_moves_ident_too():
    """The form sends Ident back as it showed it, i.e. the old tag. In
    pilot sheet C that left TV-6150 with Ident TV-6145."""
    d, cv, _ = _control_valve()
    d.update_item(cv.id, tag="TV-6150", attrs={"Ident": "TV-6145", "FailPosition": "F.O"})
    assert cv.tag == "TV-6150" and cv.attrs["Ident"] == "TV-6150"
    assert cv.attrs["FailPosition"] == "F.O"


def test_an_ident_typed_in_differently_is_kept():
    d, cv, _ = _control_valve()
    d.update_item(cv.id, tag="TV-6150", attrs={"Ident": "TV-6150/A"})
    assert cv.attrs["Ident"] == "TV-6150/A"


def test_the_table_renames_the_same_way():
    d, cv, _ = _control_valve()
    d.apply_batch([{"kind": "item", "id": cv.id, "set": {"tag": "TV-6150", "Ident": "TV-6145"}}])
    assert cv.attrs["Ident"] == "TV-6150"


# --- B8: the actuator follows its valve -----------------------------------------

def test_renaming_a_control_valve_renames_its_actuator():
    d, cv, act = _control_valve()
    d.update_item(cv.id, tag="TV-6150")
    assert act.tag == "TV-6150-YC" and act.attrs["Ident"] == "TV-6150-YC"


def test_an_actuator_with_no_tag_takes_the_valves():
    d, cv, act = _control_valve(tag=None, actuator_tag=None)
    d.update_item(cv.id, tag="XCV-6101")
    assert act.tag == "XCV-6101-YC"


def test_an_actuator_numbered_on_purpose_is_left_alone():
    d, cv, act = _control_valve(actuator_tag="HY-6145")
    d.update_item(cv.id, tag="TV-6150")
    assert act.tag == "HY-6145"


def test_the_same_tag_again_does_not_touch_the_actuator():
    d, cv, act = _control_valve(actuator_tag="HY-6145")
    d.update_item(cv.id, tag="TV-6145", attrs={"FailPosition": "F.C"})
    assert act.tag == "HY-6145"


# --- B9: nothing goes off the paper ------------------------------------------

def _bubble(c, tag, x, y):
    return c.post("/api/bubble", json={"tag": tag, "first": tag[0], "succ": tag[1:2],
                                       "x": x, "y": y}).get_json()


def test_a_balloon_dropped_past_the_edge_stops_at_the_frame(client):
    """pilot sheet C: TIAS-6003A was dragged out to (1108, -413) on an 841 sheet."""
    _bubble(client, "TI-1", 300, 300)
    d = client.post("/api/move", json={"item": "TI-1", "x": 1107.7, "y": -413.2}).get_json()
    b = next(b for b in d["bubbles"] if b["tag"] == "TI-1")
    assert 0 < b["x"] < d["width"] and 0 < b["y"] < d["height"]
    assert not [i for i in d["issues"] if i["kind"] == "off_sheet"]


def test_an_item_dropped_past_the_edge_stops_at_the_frame(client):
    vid = client.post("/api/place", json={"dexpi_class": "GateValve", "x": 300, "y": 300}).get_json()["placed"]
    d = client.post("/api/move", json={"item": vid, "x": -50, "y": 5000}).get_json()
    v = next(i for i in d["items"] if i["id"] == vid)
    assert 0 < v["x"] < d["width"] and 0 < v["y"] < d["height"]


def test_moving_several_stops_short_of_the_edge(client):
    a = client.post("/api/place", json={"dexpi_class": "GateValve", "x": 300, "y": 300}).get_json()["placed"]
    b = client.post("/api/place", json={"dexpi_class": "GateValve", "x": 400, "y": 300}).get_json()["placed"]
    d = client.post("/api/move_many", json={"ids": [a, b], "dx": 2000, "dy": 0}).get_json()
    xs = {i["id"]: i["x"] for i in d["items"]}
    assert xs[b] <= d["width"] and xs[b] - xs[a] == 100      # moved together, as far as fits


def test_the_check_reports_what_is_off_the_paper_and_brings_it_back(client):
    """A drawing saved with a balloon already out there, like pilot sheet C's."""
    _bubble(client, "TI-1", 300, 300)
    server._drawing.bubbles[0].x, server._drawing.bubbles[0].y = 1107.5, -412.5
    d = server._drawing.to_dict()
    lost = [i for i in d["issues"] if i["kind"] == "off_sheet"]
    assert len(lost) == 1 and "TI-1" in lost[0]["detail"] and "挪回图框" in lost[0]["detail"]
    r = client.post("/api/pull_in").get_json()
    assert r["moved"] == ["TI-1"]
    b = r["bubbles"][0]
    assert 0 < b["x"] < r["width"] and 0 < b["y"] < r["height"]
    assert not [i for i in r["issues"] if i["kind"] == "off_sheet"]
    assert client.get("/api/history").get_json()["undo"][0] == "挪回图框"


def test_bringing_back_when_nothing_is_out_is_refused(client):
    before = client.get("/api/history").get_json()["undo"]
    r = client.post("/api/pull_in")
    assert r.status_code == 400
    assert client.get("/api/history").get_json()["undo"] == before


def test_a_control_valve_brought_back_brings_its_actuator():
    d, cv, act = _control_valve()
    d.move(cv.id, 2000, 50)
    assert [n for _, n in d.off_sheet()] == ["TV-6145"]          # the actuator rides on it
    d.pull_onto_sheet()
    assert cv.x < d.width and abs(act.x - cv.x) < 1


def test_one_brought_back_past_the_corner_lands_above_the_title_block():
    """TIAS-6003A was out past the bottom-right corner, where the title block is."""
    from openpnid.sheet import title_block_box
    d = Drawing(width=841.0, height=594.0)
    x, y = d.on_sheet(1107.5, -412.5)
    tx, ty, tw, th = title_block_box(d.width, d.height, d.title_block)
    assert x < d.width and y > ty + th


def test_a_point_inside_the_frame_is_left_where_it_is():
    d = Drawing(width=841.0, height=594.0)
    assert d.on_sheet(800.0, 30.0) == (800.0, 30.0)
