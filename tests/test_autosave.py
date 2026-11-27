"""Hand work survives closing the browser: saved after every edit, offered on
return, never restored without being asked."""
import pytest

from openpnid import server


@pytest.fixture
def client():
    server._undo.clear(); server._redo.clear()
    server._review = server._imported = None
    c = server.app.test_client()
    c.post("/api/demo/methanol")
    return c


def test_the_untouched_example_is_not_saved(client):
    assert client.get("/api/autosave").get_json() == {"exists": False}


def test_an_edit_is_saved_and_can_be_restored(client):
    item = client.get("/api/drawing").get_json()["items"][0]
    r = client.post(f"/api/delete/{item['id']}")
    assert r.status_code == 200
    info = client.get("/api/autosave").get_json()
    assert info["exists"] and info["items"] == len(r.get_json()["items"])
    client.post("/api/demo/pump")                      # something else is open now
    restored = client.post("/api/autosave/restore").get_json()
    assert item["id"] not in [i["id"] for i in restored["items"]]
    assert len(restored["items"]) == info["items"]


def test_restoring_starts_a_clean_undo_history(client):
    item = client.get("/api/drawing").get_json()["items"][0]
    client.post(f"/api/delete/{item['id']}")
    client.post("/api/autosave/restore")
    assert server._undo == []


def test_discard_forgets_it(client):
    item = client.get("/api/drawing").get_json()["items"][0]
    client.post(f"/api/delete/{item['id']}")
    client.post("/api/autosave/discard")
    assert client.get("/api/autosave").get_json() == {"exists": False}


def test_a_failed_edit_is_not_saved(client):
    client.post("/api/delete/no-such-object")
    assert client.get("/api/autosave").get_json() == {"exists": False}


def test_a_damaged_file_is_ignored_not_fatal(client):
    server.AUTOSAVE.mkdir(parents=True, exist_ok=True)
    (server.AUTOSAVE / "modeler.json").write_text("{broken", encoding="utf-8")
    assert client.get("/api/autosave").get_json() == {"exists": False}
    assert client.post("/api/autosave/restore").status_code == 400


def test_undoing_every_edit_saves_the_undone_state(client):
    """Undone back to nothing, the drawing looked untouched and the save was
    skipped: "接着做" then offered the edit that had just been taken back."""
    drawing = client.get("/api/drawing").get_json()
    opened = client.post("/api/project/open", json={
        "format": "openpnid-project", "name": "t", "current": 0, "sheets": [drawing]})
    assert opened.status_code == 200                     # a fresh history
    client.post(f"/api/delete/{drawing['items'][0]['id']}")
    client.post("/api/undo")
    info = client.get("/api/autosave").get_json()
    assert info["items"] == len(drawing["items"])
