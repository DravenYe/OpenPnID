"""多图纸和工程文件。

一个工程几张图纸，各自有各自的撤销历史；工程能存成一个文件再打开；自动保存存的是
整个工程；跨页符在各张图之间配对；整套 PDF、整套清单、整套 DEXPI 都从全部图纸出。
"""
import io
import json
import zipfile

import pytest

from openpnid import server


@pytest.fixture
def client():
    server._review = server._imported = None
    c = server.app.test_client()
    c.post("/api/demo/methanol")
    server._undo.clear(); server._redo.clear()
    return c


def info(c):
    return c.get("/api/project").get_json()


def place(c, cls, tag, x=100, y=100):
    return c.post("/api/place", json={"dexpi_class": cls, "x": x, "y": y, "tag": tag}).get_json()


def test_a_new_sheet_joins_the_project_and_the_first_stays(client):
    first = info(client)["sheets"][0]
    d = client.post("/api/new", json={"title": "泵房"}).get_json()
    assert d["items"] == [] and d["drawing_no"] == "PID-001"
    p = info(client)
    assert [s["drawing_no"] for s in p["sheets"]] == [first["drawing_no"], "PID-001"] and p["current"] == 1
    assert client.post("/api/new", json={"drawing_no": "PID-001"}).status_code == 400   # numbers are unique
    client.post("/api/sheet", json={"action": "switch", "index": 0})
    assert len(client.get("/api/drawing").get_json()["items"]) == first["items"]


def test_each_sheet_keeps_its_own_undo(client):
    client.post("/api/delete/V-101")                  # on sheet 1
    client.post("/api/new", json={})
    place(client, "CentrifugalPump", "P-9")           # on sheet 2
    client.post("/api/sheet", json={"action": "switch", "index": 0})
    client.post("/api/undo")                          # undoes the delete, not the pump
    assert any(i["tag"] == "V-101" for i in client.get("/api/drawing").get_json()["items"])
    client.post("/api/sheet", json={"action": "switch", "index": 1})
    assert [i["tag"] for i in client.get("/api/drawing").get_json()["items"]] == ["P-9"]
    assert client.get("/api/history").get_json()["can_undo"]


def test_a_sheet_can_be_taken_out_but_not_the_last(client):
    assert client.post("/api/sheet", json={"action": "remove", "index": 0}).status_code == 400
    client.post("/api/new", json={"drawing_no": "PID-2"})
    client.post("/api/sheet", json={"action": "remove", "index": 0})
    p = info(client)
    assert [s["drawing_no"] for s in p["sheets"]] == ["PID-2"] and p["current"] == 0


def test_two_sheets_may_not_share_a_number(client):
    client.post("/api/new", json={"drawing_no": "PID-2"})
    first = info(client)["sheets"][0]["drawing_no"]
    assert client.post("/api/title_block", json={"drawing_no": first}).status_code == 400


def test_the_project_file_holds_every_sheet_and_opens_again(client):
    client.post("/api/sheet", json={"action": "rename", "name": "甲醇装置"})
    client.post("/api/new", json={"drawing_no": "PID-2"})
    place(client, "Tank", "T-9")
    saved = client.get("/api/project.openpnid.json")
    data = json.loads(saved.data)
    assert data["format"] == "openpnid-project" and len(data["sheets"]) == 2 and data["name"] == "甲醇装置"
    client.post("/api/project/new", json={})
    assert len(info(client)["sheets"]) == 1
    out = client.post("/api/project/open", data={"file": (io.BytesIO(saved.data), "x.openpnid.json")},
                      content_type="multipart/form-data")
    assert out.status_code == 200
    p = info(client)
    assert p["name"] == "甲醇装置" and [s["drawing_no"] for s in p["sheets"]][1] == "PID-2"
    bad = client.post("/api/project/open", data={"file": (io.BytesIO(b'{"a": 1}'), "x.json")},
                      content_type="multipart/form-data")
    assert bad.status_code == 400 and len(info(client)["sheets"]) == 2      # nothing replaced


def test_autosave_keeps_and_restores_every_sheet(client):
    client.post("/api/new", json={"drawing_no": "PID-2"})
    place(client, "Tank", "T-9")
    assert client.get("/api/autosave").get_json()["sheets"] == 2
    client.post("/api/project/new", json={})
    client.post("/api/autosave/restore")
    p = info(client)
    assert [s["drawing_no"] for s in p["sheets"]][1] == "PID-2" and p["current"] == 1


def test_connectors_pair_across_sheets_and_the_set_exports(client):
    client.post("/api/new", json={"drawing_no": "PID-A"})
    place(client, "FlowOutPipeOffPageConnector", "to-L-100", 200, 100)
    client.post("/api/new", json={"drawing_no": "PID-B"})
    place(client, "FlowInPipeOffPageConnector", "from-L-100", 50, 100)
    p = info(client)
    assert {(c["name"], c["out_sheet"], c["in_sheet"]) for c in p["crossings"]} == {("L-100", "PID-A", "PID-B")}
    # the drawings being edited are not written into by pairing
    assert all(i.off_page is None or not i.off_page.ref_drawing for i in server._drawing.items)
    pdf = client.get("/api/project.pdf")
    assert pdf.status_code == 200 and pdf.data[:4] == b"%PDF"
    lists = client.get("/api/project.xlsx")
    assert lists.status_code == 200 and lists.data[:2] == b"PK"
    z = zipfile.ZipFile(io.BytesIO(client.get("/api/project.zip").data))
    names = z.namelist()
    assert {"PID-A.dexpi.xml", "PID-B.proteus.xml"} <= set(names) and len(names) == 2 * len(p["sheets"])
    assert b"PID-B" in z.read("PID-A.proteus.xml")      # the connector names the sheet it continues on


def test_the_set_pdf_has_one_page_per_sheet(client):
    import fitz
    client.post("/api/new", json={})
    client.post("/api/new", json={})
    doc = fitz.open(stream=client.get("/api/project.pdf").data, filetype="pdf")
    assert doc.page_count == 3
