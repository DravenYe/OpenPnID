"""Pilot timing: with OPENPNID_ACTION_LOG set, every edit lands in the log as one line."""
import json

from openpnid import server


def _lines(path):
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]


def test_edits_and_downloads_are_logged_when_asked(tmp_path, monkeypatch):
    log = tmp_path / "actions.jsonl"
    monkeypatch.setenv("OPENPNID_ACTION_LOG", str(log))
    c = server.app.test_client()
    assert c.post("/api/place", json={"dexpi_class": "CentrifugalPump", "x": 100, "y": 100}).status_code == 200
    c.post("/api/place", json={"dexpi_class": "NoSuchThing", "x": 1, "y": 1})       # a failed edit counts too
    c.get("/api/canvas.svg")                                                       # redrawing is not an action
    c.get("/api/export.svg")
    rows = _lines(log)
    assert [r["path"] for r in rows] == ["/api/place", "/api/place", "/api/export.svg"]
    first, failed = rows[0], rows[1]
    assert first["status"] == 200 and first["body"]["dexpi_class"] == "CentrifugalPump"
    assert first["items"] == len(server._drawing.items) and first["ms"] is not None
    assert failed["status"] >= 400


def test_nothing_is_written_without_the_setting(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPNID_ACTION_LOG", raising=False)
    monkeypatch.chdir(tmp_path)
    server.app.test_client().post("/api/place", json={"dexpi_class": "CentrifugalPump", "x": 100, "y": 100})
    assert [p.name for p in tmp_path.iterdir()] == ["autosave"]       # the usual autosave, nothing else


def test_long_bodies_are_cut_down():
    body = {"text": "x" * 500, "list": list(range(20)), "deep": {"a": {"b": {"c": {"d": 1}}}}}
    short = server._short(body)
    assert len(short["text"]) == 81 and short["list"][-1] == "…" and short["deep"]["a"] == {"b": "{…}"}
