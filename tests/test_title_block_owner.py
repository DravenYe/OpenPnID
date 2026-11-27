"""The title block's owner and project number (pilot gap G12): a real
package has 业主 / 项目 / 项目号, and the dialog had no place for two of them."""
import pytest

from openpnid import server
from openpnid.model import Drawing
from openpnid.sheet import TitleBlock, primitives


def _texts(tb, lang="zh"):
    return [p["s"] for p in primitives(841, 594, tb, lang) if p["type"] == "text"]


def test_owner_and_project_number_can_be_set_and_are_drawn():
    d = Drawing(width=841, height=594)
    d.set_title_block(owner="业主公司", project="示例工程", project_no="PRJ")
    tb = d.title_block
    assert (tb.owner, tb.project, tb.project_no) == ("业主公司", "示例工程", "PRJ")
    texts = _texts(tb)
    assert "业主公司" in texts and "PRJ" in texts and "示例工程" in texts
    assert "业主 Owner" in texts and "项目号 Project no." in texts
    assert "Owner" in _texts(tb, "en")


def test_the_tool_is_no_longer_printed_as_the_owner():
    assert "OpenPnID" not in _texts(TitleBlock(drawing_no="X-1"))


def test_a_sheet_saved_with_the_old_default_owner_reads_back_empty():
    assert TitleBlock.from_dict({"owner": "OpenPnID", "drawing_no": "X"}).owner == ""
    assert TitleBlock.from_dict({"owner": "业主公司"}).owner == "业主公司"


def test_they_round_trip_through_the_project_file():
    d = Drawing(width=841, height=594)
    d.set_title_block(owner="业主公司", project_no="PRJ")
    back = Drawing.from_dict(d.to_dict()).title_block
    assert (back.owner, back.project_no) == ("业主公司", "PRJ")


def test_the_dialog_endpoint_takes_them():
    c = server.app.test_client()
    assert c.post("/api/project/new", json={}).status_code == 200
    r = c.post("/api/title_block", json={"owner": "业主公司", "project_no": "PRJ"})
    assert r.status_code == 200
    assert r.get_json()["title_block"]["project_no"] == "PRJ"
