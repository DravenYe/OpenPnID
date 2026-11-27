"""Filling the open drawing from an Excel list, through the editor's endpoint."""
import io

import pytest
from openpyxl import Workbook

from openpnid import server


def _xlsx(rows):
    wb = Workbook()
    ws = wb.active
    ws.append(["位号", "阀门类型", "管径", "介质"])
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


@pytest.fixture
def client():
    c = server.app.test_client()
    c.post("/api/demo/methanol")
    return c


def _send(client, rows, name="valves.xlsx"):
    return client.post("/api/backfill", data={"file": (_xlsx(rows), name)},
                       content_type="multipart/form-data")


def test_the_list_fills_what_the_drawing_lacks_and_reports_the_rest(client):
    r = _send(client, [["V-101", "球阀", "80", "MeOH"],
                       ["V-102", "闸阀", "80", ""],            # drawing says ball valve
                       ["X-999", "球阀", "", ""]])             # not on the drawing
    body = r.get_json()
    assert r.status_code == 200 and body["rows"] == 3
    assert "V-101" in body["filled"]
    assert any("V-102" in line for line in body["conflicts"])
    assert body["not_on_drawing"] == ["X-999"]
    assert "V-103" in body["not_in_list"]
    item = next(i for i in server._drawing.items if i.tag == "V-101")
    assert item.attrs["Size"] == "DN80"                 # the drawing already said so; "80" is the same size
    assert item.attrs["Fluid"] == "MeOH"                # the list adds what was missing


def test_a_different_size_is_reported_not_written_over(client):
    body = _send(client, [["V-101", "球阀", "50", ""]]).get_json()
    assert any("V-101" in c and "DN80" in c and "50" in c for c in body["conflicts"])
    item = next(i for i in server._drawing.items if i.tag == "V-101")
    assert item.attrs["Size"] == "DN80"


def test_one_undo_takes_the_whole_fill_back(client):
    _send(client, [["V-101", "球阀", "80", "MeOH"]])
    assert client.post("/api/undo").status_code == 200
    item = next(i for i in server._drawing.items if i.tag == "V-101")
    assert not item.attrs.get("Fluid")


def test_a_list_that_changes_nothing_leaves_no_undo_step(client):
    before = len(server._undo)
    _send(client, [["X-999", "球阀", "", ""]])
    assert len(server._undo) == before


@pytest.mark.parametrize("name,rows,why", [("valves.csv", [["V-101", "球阀", "", ""]], "xlsx"),
                                           ("valves.xlsx", [], "没有带位号")])
def test_bad_lists_are_refused_with_a_reason(client, name, rows, why):
    r = _send(client, rows, name)
    assert r.status_code == 400 and why in r.get_json()["error"]
