"""D-15：Proteus 导出不再写四个接口的三通。

规范第 356 页：PipeTee 是三个管端的 T 形，DEXPI 没有四通。官方测试用例里的 Proteus 文件，
56 个三通没有一个是四个接口。四根线的汇合点和原生 DEXPI XML 一样写成两个三通、中间一根
无长度的管子；读回时两个三通在同一点、中间管子长度为零，就并回一个汇合点。
"""
import xml.etree.ElementTree as ET

import pytest

from openpnid import importer, proteus, validate
from openpnid.demo import distillation, methanol_transfer


def neighbours(d, tee_id):
    return sorted(p.from_item if p.to_item == tee_id else p.to_item
                  for p in d.pipes if tee_id in (p.from_item, p.to_item))


@pytest.mark.parametrize("drawing", [methanol_transfer, distillation])
def test_no_tee_has_more_than_three_ends(drawing):
    root = ET.fromstring(proteus.dumps(drawing()))
    tees = [el for el in root.iter("PipingComponent") if el.get("ComponentClass") == "PipeTee"]
    assert tees
    for el in tees:
        nodes = [n for n in el.findall("ConnectionPoints/Node") if n.get("Type") == "process"]
        assert len(nodes) <= 3, el.get("ID")


def test_a_cross_is_two_tees_joined_by_a_pipe_of_no_length():
    d = distillation()
    assert sum(1 for p in d.pipes if "TEE-201" in (p.from_item, p.to_item)) == 4
    root = ET.fromstring(proteus.dumps(d))
    seg = next(s for s in root.iter("PipingNetworkSegment")
               if s.find("PipingComponent[@ID='TEE-201-second']") is not None)
    assert [c.tag for c in seg if c.tag != "Connection"] == \
        ["PipingComponent", "CenterLine", "PipingComponent"]
    points = {(c.get("X"), c.get("Y")) for c in seg.find("CenterLine")}
    assert len(points) == 1
    conn = seg.find("Connection")
    assert (conn.get("FromID"), conn.get("FromNode"), conn.get("ToID"), conn.get("ToNode")) == \
        ("TEE-201", "2", "TEE-201-second", "1")


def test_the_joint_is_the_drawn_tee_s_second_node():
    """A reader joins two components in a row in one segment from the first
    one's second node to the next one's first. With the joint third, pyDEXPI
    joined the drawn tee's second line to the other tee too: "TEE-101-b is
    referenced by 2 connection endpoints", on every cross."""
    root = ET.fromstring(proteus.dumps(methanol_transfer()))
    for el in root.iter("PipingComponent"):
        if el.get("ComponentClass") == "PipeTee" and el.get("ID") + "-second" in {
                x.get("ID") for x in root.iter("PipingComponent")}:
            nodes = [n.get("ID") for n in el.findall("ConnectionPoints/Node")
                     if n.get("Type") == "process"]
            assert nodes[1].endswith("-joint-1"), (el.get("ID"), nodes)


@pytest.mark.parametrize("drawing", [methanol_transfer, distillation])
def test_it_comes_back_as_one_junction_wired_as_before(drawing, tmp_path):
    d = drawing()
    path = tmp_path / "x.xml"
    path.write_text(proteus.dumps(d), encoding="utf-8")
    back, _ = importer.load(path)
    assert not any(i.id.endswith("-second") for i in back.items)
    assert len(back.pipes) == len(d.pipes)
    for tee in (i for i in d.items if i.dexpi_class == "PipeTee"):
        assert neighbours(back, tee.id) == neighbours(d, tee.id)


@pytest.mark.skipif(not validate.available(), reason="没有 XSD 校验器")
def test_the_split_still_satisfies_the_schema(tmp_path):
    path = tmp_path / "x.xml"
    path.write_text(proteus.dumps(methanol_transfer()), encoding="utf-8")
    assert validate.errors(path) == []


# --- a three-way tee writes three ends (试点图 A第 6 条) ----------------

def _three_way():
    """A tee on a branch, and a tee that two lines run into and one leaves —
    the second is held in a segment of its own (T-P6039 on pilot sheet A)."""
    from openpnid.model import Drawing
    d = Drawing(drawing_no="T", width=240, height=160)
    for name, x, y, cls in (("A", 20, 80, "FlowInPipeOffPageConnector"),
                            ("B", 220, 80, "FlowOutPipeOffPageConnector"),
                            ("C", 100, 140, "FlowOutPipeOffPageConnector"),
                            ("D", 20, 30, "FlowInPipeOffPageConnector"),
                            ("E", 20, 10, "FlowInPipeOffPageConnector"),
                            ("F", 220, 20, "FlowOutPipeOffPageConnector")):
        d.place(cls, x, y, tag=name, item_id=name)
    p = d.connect("A", "out", "B", "in", line_number="L1")
    d.branch_from_pipe(p.id, 100, 80, tag="T-1")
    tee = next(i for i in d.items if i.tag == "T-1")
    d.connect(tee.id, next(n for n in ("c", "d") if not any(
        (q.from_item, q.from_port) == (tee.id, n) or (q.to_item, q.to_port) == (tee.id, n)
        for q in d.pipes)), "C", "in", line_number="L1")
    t2 = d.place("PipeTee", 100, 20, tag="T-2")
    d.connect("D", "out", t2.id, "d", line_number="L2")
    d.connect("E", "out", t2.id, "b", line_number="L2")
    d.connect(t2.id, "a", "F", "in", line_number="L2")
    return d


def test_a_three_way_tee_writes_only_the_ends_in_use():
    root = ET.fromstring(proteus.dumps(_three_way()))
    tees = [el for el in root.iter("PipingComponent") if el.get("ComponentClass") == "PipeTee"]
    assert len(tees) == 2
    for el in tees:
        nodes = [n for n in el.findall("ConnectionPoints/Node") if n.get("Type") == "process"]
        assert len(nodes) == 3, (el.get("ID"), [n.get("ID") for n in nodes])


def test_a_three_way_tee_comes_back_wired_to_the_same_ends(tmp_path):
    d = _three_way()
    path = tmp_path / "t.xml"
    path.write_text(proteus.dumps(d), encoding="utf-8")
    back, _ = importer.load(path)

    def tee_ends(dr):
        """(tee, which end, what is on it). A port read back is named after
        its node, <tee>-a; the end it names is what has to match."""
        out = []
        for p in dr.pipes:
            for tee, port, other in ((p.from_item, p.from_port, p.to_item),
                                     (p.to_item, p.to_port, p.from_item)):
                if tee.startswith("PipeTee"):
                    out.append((tee, port.removeprefix(tee + "-"), other))
        return sorted(out)
    assert tee_ends(back) == tee_ends(d)
