"""Delete and undo.

Undo is snapshot based, which is only safe if the drawing round-trips through
`to_dict`/`from_dict` without losing anything — so that is pinned here first.
A lossy round-trip would make undo quietly corrupt the drawing instead of
restoring it, which is the worst possible failure for an undo button.
"""
import difflib

import pytest

from openpnid.demo import distillation, methanol_transfer
from openpnid.model import Drawing
from openpnid.proteus import dumps


def _rich_drawing():
    """Exercises the parts the demos do not: relations, nozzle subclasses."""
    d = Drawing(drawing_no="RT")
    d.place("Tank", 100, 100, tag="R-1", item_id="R-1")
    d.agitate("R-1", tag="M-1", item_id="M-1")
    d.place("StorageTank", 200, 100, tag="T-1", item_id="T-1")
    d.place("GlobeValve", 260, 100, tag="FV-1", item_id="FV-1")
    d.actuate("FV-1", tag="FV-1-YC")
    d.place("TubularHeatExchanger", 320, 100, tag="E-1", item_id="E-1")
    return d


@pytest.mark.parametrize("build", [methanol_transfer, distillation,
                                   _rich_drawing],
                         ids=["methanol", "distillation", "rich"])
def test_a_snapshot_restores_the_drawing_exactly(build):
    original = build()
    restored = Drawing.from_dict(original.to_dict())
    was, now = dumps(original), dumps(restored)
    # This has flaked twice. The first cause was real and fixed (datetime.now()
    # in dumps, now injectable), but it flaked again afterwards and 20 clean
    # runs would not reproduce it. Rather than guess at a second cause, print
    # the diff: an unreproducible failure that names the lines it disagrees
    # on is a bug report; one that only says "not equal" is a shrug.
    if was != now:
        diff = "\n".join(difflib.unified_diff(
            was.splitlines(), now.splitlines(),
            fromfile="original", tofile="restored", lineterm="", n=2))
        raise AssertionError("快照不无损，撤销会损坏图纸：\n" + diff[:4000])


def test_deleting_a_valve_takes_its_pipes_with_it():
    d = methanol_transfer()
    pipes = len(d.pipes)
    gone = d.remove("V-101")
    assert "V-101" in gone["items"]
    assert len(d.pipes) < pipes
    assert not any("V-101" in (p.from_item, p.to_item) for p in d.pipes)


def test_deleting_a_control_valve_takes_its_actuator():
    """An actuator with no valve is not a thing; it would export as an orphan."""
    d = methanol_transfer()
    gone = d.remove("FV-101")
    assert gone["actuations"], "执行机构关联没清"
    assert len(gone["items"]) == 2, gone["items"]
    assert not d.actuations


def test_deleting_a_measured_object_clears_the_bubble_signal():
    d = distillation()
    d.remove("FV-201")
    bubble = next(b for b in d.bubbles if b.id == "FC-201")
    assert bubble.signal_to is None, "仪表泡还指着已删除的阀"


def test_deleting_a_vessel_takes_what_is_composed_into_it():
    d = _rich_drawing()
    gone = d.remove("E-1")          # 换热器带腔室
    assert "E-1" in gone["items"]
    assert not any(r.owner == "E-1" for r in d.relations)


def test_a_deleted_drawing_still_exports():
    d = distillation()
    for victim in ("FV-201", "P-201A", "T-201"):
        d.remove(victim)
    assert dumps(d).startswith("<?xml")


def test_removing_something_that_is_not_there_raises():
    with pytest.raises(KeyError):
        methanol_transfer().remove("nope")


# --- the endpoints ---------------------------------------------------------

def _client():
    from openpnid import server
    c = server.app.test_client()
    c.post("/api/demo/methanol")
    server._undo.clear(); server._redo.clear()    # each test starts with no history
    return c


def test_undo_restores_what_delete_removed():
    c = _client()
    before = c.get("/api/drawing").get_json()
    n = len(before["items"])
    c.post("/api/delete/FV-101")
    assert len(c.get("/api/drawing").get_json()["items"]) == n - 2
    c.post("/api/undo")
    after = c.get("/api/drawing").get_json()
    assert len(after["items"]) == n
    assert {i["id"] for i in after["items"]} == {i["id"] for i in before["items"]}
    c.post("/api/demo/methanol")


def test_redo_puts_it_back():
    c = _client()
    n = len(c.get("/api/drawing").get_json()["items"])
    c.post("/api/delete/V-101")
    c.post("/api/undo")
    c.post("/api/redo")
    assert len(c.get("/api/drawing").get_json()["items"]) < n
    c.post("/api/demo/methanol")


def test_placing_and_connecting_are_undoable():
    c = _client()
    n = len(c.get("/api/drawing").get_json()["items"])
    c.post("/api/place", json={"dexpi_class": "GateValve", "x": 50, "y": 50})
    assert len(c.get("/api/drawing").get_json()["items"]) == n + 1
    c.post("/api/undo")
    assert len(c.get("/api/drawing").get_json()["items"]) == n
    c.post("/api/demo/methanol")


def test_loading_a_demo_can_be_undone():
    """Changed 2026-11-24, like 新建: a sample clicked by mistake used to take
    the open drawing with it, with no way back."""
    from openpnid import server
    c = _client()
    c.post("/api/delete/V-101")
    before = c.get("/api/drawing").get_json()
    c.post("/api/demo/pump")
    assert c.get("/api/history").get_json()["can_undo"]
    assert not server._worth_keeping()          # an untouched sample is not saved over work
    assert c.post("/api/undo").get_json()["items"] == before["items"]
    c.post("/api/demo/methanol")


def test_undo_with_nothing_to_undo_says_so():
    c = _client()
    res = c.post("/api/undo")
    assert res.status_code == 400
    assert "没有可撤销" in res.get_json()["error"]


def test_the_export_is_reproducible_given_a_timestamp():
    """Two runs must differ only where the drawing differs.

    Without this you cannot diff two revisions of a sheet — every byte looks
    changed because of the clock. It first showed up as a snapshot test that
    failed only when the two exports straddled a second.
    """
    from datetime import datetime, timezone
    from openpnid.proteus import dumps as real_dumps
    when = datetime(2026, 1, 1, tzinfo=timezone.utc)
    d = distillation()
    assert real_dumps(d, when) == real_dumps(d, when)
    other = datetime(2026, 1, 2, tzinfo=timezone.utc)
    assert real_dumps(d, when) != real_dumps(d, other), "时间戳没写进文件"


def test_moving_and_hand_routing_are_undoable():
    """Both go through the same checkpoint as everything else, or the one
    action a drawing gets most of would be the one you cannot take back.
    """
    from openpnid import server

    client = server.app.test_client()
    client.post("/api/demo/methanol")
    before = client.get("/api/drawing").get_json()
    item = before["items"][0]["id"]
    pipe = before["pipes"][0]["id"]

    client.post("/api/move", json={"item": item, "x": 137.3, "y": 211.9})
    moved = client.get("/api/drawing").get_json()
    placed = next(i for i in moved["items"] if i["id"] == item)
    # 2.5 mm grid: free placement looks fine and then does not line up.
    assert (placed["x"], placed["y"]) == (137.5, 212.5)

    client.post("/api/route", json={
        "pipe": pipe, "points": [[65, 222.5], [65, 260], [105, 260],
                                 [105, 222.5]]})
    pinned = next(p for p in client.get("/api/drawing").get_json()["pipes"]
                  if p["id"] == pipe)
    assert pinned["route_points"], "手工走线没存下"
    assert pinned["route_anchor"], "没记下布线时的管口位置"

    history = client.get("/api/history").get_json()
    assert history["undo"][:2] == ["布管 1001", f"移动 {item}"], history["undo"]

    client.post("/api/undo")
    client.post("/api/undo")
    back = client.get("/api/drawing").get_json()
    restored = next(i for i in back["items"] if i["id"] == item)
    assert (restored["x"], restored["y"]) == (before["items"][0]["x"],
                                              before["items"][0]["y"])
    assert not next(p for p in back["pipes"]
                    if p["id"] == pipe)["route_points"]
