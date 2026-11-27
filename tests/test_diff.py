"""改版对比：两版图之间改了什么。

对象按 PersistentID 认，不按文件里的 ID，也不按位置。没有 PersistentID 的
按位号或两端管嘴认，并且说明是这样认的；都认不了的列出来，不猜。
"""
import copy
import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from openpnid.__main__ import main
from openpnid.demo import methanol_transfer, pump_loop
from openpnid.diff import diff, load_and_diff
from openpnid.dexpi_xml_write import write as write_dexpi
from openpnid.proteus import write as write_proteus
from eip import SAMPLE_C01

C01 = SAMPLE_C01


@pytest.fixture
def rev1():
    return pump_loop()


@pytest.fixture
def rev2(rev1):
    return copy.deepcopy(rev1)


def key_of(drawing, item_id):
    item = drawing.get(item_id)
    return f"{item.persistent_context}:{item.persistent_id}"


def kinds(result):
    return [(c.kind, c.what, c.label) for c in result.changes]


def test_a_copy_has_no_changes(rev1, rev2):
    result = diff(rev1, rev2)
    assert result.same
    assert "没有变化" in result.text()


def test_a_changed_class_and_attribute_are_reported(rev1, rev2):
    rev2.get("BallValve-2").dexpi_class = "GateValve"
    rev2.get("Tank-1").attrs["DesignPressure"] = "6 bar"
    result = diff(rev1, rev2)
    changed = {c.label: c.fields for c in result.changes if c.kind == "changed"}
    assert changed["V-102"]["class"] == ["BallValve", "GateValve"]
    assert changed["T-101"]["DesignPressure"] == [None, "6 bar"]
    assert result.affected() == {key_of(rev1, "BallValve-2"), key_of(rev1, "Tank-1")}


def test_a_pipe_attribute_touches_both_its_ends(rev1, rev2):
    rev2.pipes[2].dn = "80"
    [change] = diff(rev1, rev2).changes
    assert (change.kind, change.what, change.fields) == ("changed", "pipe",
                                                         {"dn": ["50", "80"]})
    assert set(change.touches) == {key_of(rev1, "ReciprocatingPump-1"),
                                   key_of(rev1, "BallValve-2")}


def test_moving_is_not_a_change_of_meaning(rev1, rev2):
    rev2.move("Tank-1", 90, 150)
    result = diff(rev1, rev2)
    assert kinds(result) == [("moved", "item", "T-101")]
    assert result.affected() == set()


def test_a_replaced_valve_shows_what_went_and_what_came(rev1, rev2):
    rev2.remove("BallValve-1")
    v = rev2.place("GlobeValve", 140, 148, tag="V-103")
    rev2.connect("Tank-1", "out", v.id, "in")
    rev2.connect(v.id, "out", "ReciprocatingPump-1", "suction")
    result = diff(rev1, rev2)
    counts = result.counts()
    assert counts == {"removed": 3, "added": 3}
    assert ("removed", "item", "V-101") in kinds(result)
    assert ("added", "item", "V-103") in kinds(result)
    # 罐和泵本身没改，但它们的连接改了
    assert {key_of(rev1, "Tank-1"),
            key_of(rev1, "ReciprocatingPump-1")} <= result.affected()


def test_a_pipe_moved_to_another_nozzle_is_reconnected(rev1, rev2):
    pipe = rev2.pipes[3]
    rev2.place("Tank", 400, 100, tag="T-102")
    pipe.to_item, pipe.to_port = "Tank-2", "in"
    result = diff(rev1, rev2)
    reconnected = [c for c in result.changes if c.kind == "reconnected"]
    assert len(reconnected) == 1
    assert key_of(rev1, "FlowOutPipeOffPageConnector-1") in reconnected[0].touches
    assert key_of(rev2, "Tank-2") in reconnected[0].touches


def test_an_actuator_added_to_a_valve_is_a_relation(rev1, rev2):
    rev2.actuate("BallValve-2")
    result = diff(rev1, rev2)
    assert ("added", "relation") in {(c.kind, c.what) for c in result.changes}
    assert key_of(rev1, "BallValve-2") in result.affected()


def test_without_persistent_ids_tags_are_used_and_said_so(rev1, rev2):
    for d in (rev1, rev2):
        for obj in (*d.items, *d.pipes):
            obj.persistent_id = None
    rev2.get("BallValve-2").attrs["Size"] = "DN65"
    [change] = diff(rev1, rev2).changes
    assert change.matched_by == "tag"
    assert "按位号对上的" in change.text()


def test_an_untagged_object_without_identity_is_listed_not_guessed(rev1, rev2):
    for d in (rev1, rev2):
        valve = d.get("BallValve-1")
        valve.persistent_id, valve.tag = None, None
    result = diff(rev1, rev2)
    assert result.unidentified_old == result.unidentified_new == ["BallValve"]
    assert not result.same


def test_one_identity_on_two_objects_settles_nothing(rev1, rev2):
    for d in (rev1, rev2):
        d.get("BallValve-2").persistent_id = d.get("BallValve-1").persistent_id
        d.get("BallValve-1").tag = d.get("BallValve-2").tag = None
    result = diff(rev1, rev2)
    assert sorted(result.unidentified_old) == ["BallValve", "BallValve"]


@pytest.mark.parametrize("write", [write_proteus, write_dexpi])
def test_two_files_compare_like_two_drawings(tmp_path, write):
    rev1 = methanol_transfer()
    rev2 = copy.deepcopy(rev1)
    rev2.pipes[3].dn = "999"
    write(rev1, tmp_path / "rev1.xml")
    write(rev2, tmp_path / "rev2.xml")
    assert load_and_diff(tmp_path / "rev1.xml", tmp_path / "rev1.xml").same
    [change] = load_and_diff(tmp_path / "rev1.xml", tmp_path / "rev2.xml").changes
    assert change.fields["dn"] == ["50", "999"]


@pytest.mark.skipif(not C01.exists(), reason="官方测试用例不在本地")
def test_renumbering_every_local_id_changes_nothing(tmp_path):
    """文件里的 ID 全部换掉，PersistentID 不变：还是同一张图。"""
    tree = ET.parse(C01)
    root = tree.getroot()
    for el in root.iter():
        if el.get("ID") and el.find("Position") is not None:
            ET.SubElement(el, "PersistentID", Identifier=f"id-{el.get('ID')}",
                          Context="test")
    tree.write(tmp_path / "rev1.xml", encoding="utf-8", xml_declaration=True)
    renamed = {i: f"X{n}" for n, i in enumerate(
        sorted({el.get("ID") for el in root.iter() if el.get("ID")}))}
    for el in root.iter():
        for name, value in list(el.attrib.items()):
            if value in renamed and name != "Identifier":
                el.set(name, renamed[value])
    tree.write(tmp_path / "rev2.xml", encoding="utf-8", xml_declaration=True)
    assert load_and_diff(tmp_path / "rev1.xml", tmp_path / "rev2.xml").same


def test_command_line(tmp_path, capsys):
    rev1 = pump_loop()
    rev2 = copy.deepcopy(rev1)
    rev2.get("BallValve-2").dexpi_class = "GateValve"
    write_proteus(rev1, tmp_path / "a.xml")
    write_proteus(rev2, tmp_path / "b.xml")

    assert main(["diff", str(tmp_path / "a.xml"), str(tmp_path / "a.xml")]) == 0
    assert "没有变化" in capsys.readouterr().out
    assert main(["diff", str(tmp_path / "a.xml"), str(tmp_path / "b.xml")]) == 1
    assert "BallValve → GateValve" in capsys.readouterr().out
    assert main(["diff", "--json", str(tmp_path / "a.xml"),
                 str(tmp_path / "b.xml")]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["counts"] == {"changed": 1}
