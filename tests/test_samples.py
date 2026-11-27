"""The samples the editor offers are DEXPI's own reference P&ID."""
from openpnid import server
from openpnid.paths import C01, DEXPI_REFERENCE


def _client():
    server._undo.clear(); server._redo.clear()
    c = server.app.test_client()
    assert c.post("/api/project/new", json={}).status_code == 200
    return c


def test_both_sample_files_come_with_the_tool():
    assert DEXPI_REFERENCE.is_file() and C01.is_file()
    assert (DEXPI_REFERENCE.parent / "README.md").read_text(encoding="utf-8").count("CC BY 4.0")


def test_the_dexpi_reference_opens_and_can_be_undone():
    c = _client()
    r = c.post("/api/sample/dexpi-reference")
    assert r.status_code == 200
    d = r.get_json()
    assert d["drawing_no"] == "DEXPI Example C01" and len(d["items"]) > 20 and d["pipes"]
    assert d["title_block"]["title"] == "DEXPI 2.0.1 reference P&ID"
    assert c.post("/api/undo").get_json()["items"] == []        # back to the blank sheet


def test_c01_opens_from_proteus():
    d = _client().post("/api/sample/c01").get_json()
    assert d["drawing_no"] == "DEXPI Example C01" and len(d["items"]) > 20


def test_an_unknown_sample_is_refused():
    assert _client().post("/api/sample/methanol").status_code == 404


def test_the_page_offers_no_home_made_samples():
    page = (server.WEB / "index.html").read_text(encoding="utf-8")
    assert "/api/sample/" in page and "/api/demo/" not in page
