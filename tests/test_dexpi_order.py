"""FINDINGS-DEXPI D-12：读 DEXPI 文件不依赖元件在列表里的先后。

规范第 365 页起，PipingNetworkSegment 的 Connections、Items 都是 Ordered: no；
谁和谁相邻靠 Pipe 的 SourceItem / SourceNode / TargetItem / TargetNode。所以把文件里
段内的元件、管子、管段、节点的顺序随便打乱，读回来的连接必须一模一样（连到哪个口都一样）。
"""
import random
import xml.etree.ElementTree as ET

import pytest

from openpnid import dexpi_xml_write
from openpnid.demo import distillation, methanol_transfer
from openpnid.importer import load

UNORDERED = ("Items", "Connections", "Segments", "Nodes")


def wiring(d):
    tag = {i.id: i.tag or i.dexpi_class for i in d.items}
    return sorted(tuple(sorted([(tag[p.from_item], p.from_port), (tag[p.to_item], p.to_port)]))
                  for p in d.pipes)


@pytest.mark.parametrize("drawing", [methanol_transfer, distillation])
@pytest.mark.parametrize("seed", range(3))
def test_shuffled_lists_read_back_wired_the_same(drawing, seed, tmp_path):
    text = dexpi_xml_write.dumps(drawing())
    (tmp_path / "a.xml").write_text(text, encoding="utf-8")
    base = load(tmp_path / "a.xml")[0]
    root = ET.fromstring(text)
    rnd = random.Random(seed)
    shuffled = 0
    for holder in root.iter("Components"):
        if holder.get("property") in UNORDERED and len(holder) > 1:
            kids = list(holder)
            rnd.shuffle(kids)
            for k in kids:
                holder.remove(k)
                holder.append(k)
            shuffled += 1
    assert shuffled > 20
    (tmp_path / "b.xml").write_bytes(ET.tostring(root, encoding="utf-8"))
    back = load(tmp_path / "b.xml")[0]
    assert wiring(back) == wiring(base)
