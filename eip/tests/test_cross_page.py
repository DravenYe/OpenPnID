"""跨页匹配。

不做这件事，工具就只是单张图上的电子记号笔：管线一画到图纸边界就断，
邻图上的能量源一个也看不见。

DEXPI 的跨页符**不带**目标图纸号，也不带连接符编号——只有一个每次加载都变的 id。
唯一可用的配对依据是管线号，这也正是工厂里的做法。

没有现成的成对官方图纸（C08 目录里没有 XML），所以这里用 C01 造一张邻图：
把其中一条线改号，让它的进口跨页符与 C01 出口跨页符的管线号对上。
"""
import shutil

import pytest

from eip.dexpi_io import load_drawing
from eip.plan import Plan
from eip.rules import load_rules
from eip.topology import Topology, match_off_page
from eip import SAMPLE_C01

C01 = str(SAMPLE_C01)


@pytest.fixture(scope="module")
def rules():
    return load_rules()


@pytest.fixture(scope="module")
def neighbour(tmp_path_factory):
    """邻图：把 47121 改号成 47126，于是它的 FlowIn 与 C01 的 FlowOut 同号。"""
    import pathlib
    src = pathlib.Path(C01)
    out = tmp_path_factory.mktemp("cross") / "C01B-VER.EX01.xml"
    out.write_text(src.read_text(encoding="utf-8")
                   .replace('Value="47121"', 'Value="47126"'), encoding="utf-8")
    if src.with_suffix(".svg").exists():
        shutil.copy(src.with_suffix(".svg"), out.with_suffix(".svg"))
    return out


def test_matching_needs_line_number_direction_and_two_drawings():
    """配对条件：同管线号、分属不同图纸、一进一出。差一条都不配。"""
    def c(cid, drawing, line, direction):
        return {"id": cid, "drawing_no": drawing, "line_number": line,
                "direction": direction, "type": "x", "fluid_code": "MNb", "dn": "DN 80"}

    matched, unmatched = match_off_page([
        c("a", "D1", "100", "out"), c("b", "D2", "100", "in"),      # 该配上
        c("cc", "D1", "200", "out"), c("d", "D2", "300", "in"),     # 管线号不同
        c("e", "D1", "400", "out"), c("f", "D1", "400", "in"),      # 同一张图
        c("g", "D1", "500", "out"), c("h", "D2", "500", "out"),     # 方向都是出
        c("i", "D1", None, "out"), c("j", "D2", None, "in"),        # 没有管线号，不许猜
    ])
    assert len(matched) == 1
    assert matched[0]["line_number"] == "100"
    assert {e["id"] for e in matched[0]["ends"]} == {"a", "b"}
    assert {u["id"] for u in unmatched} == {"cc", "d", "e", "f", "g", "h", "i", "j"}


def test_single_drawing_leaves_connectors_unmatched_and_blocking(rules):
    """只载入一张图时，跨页符配不上是正常的——但必须报出来，不能当没有。"""
    topo = Topology(load_drawing(C01, "C01V04"), rules)
    assert topo.off_page_matched == []
    assert len(topo.off_page_unmatched) == 2

    gaps = Plan(topo, rules, topo.find_by_tag("P4712")).known_gaps()
    unmatched = [g for g in gaps if g["reason"] == "unmatched_connector"]
    assert len(unmatched) == 2
    assert any("图纸边界上断了" in g["detail"] for g in unmatched)


def test_loading_the_neighbour_connects_energy_paths_across_drawings(rules, neighbour):
    """载入邻图后，管线号对得上的跨页符接通，邻图上的能量源才看得见。"""
    a = load_drawing(C01, "C01V04")
    b = load_drawing(neighbour, "C01B")

    single = Topology(a, rules)
    both = Topology(a, rules, extra_drawings=[b])

    assert len(both.off_page_matched) == 1
    match = both.off_page_matched[0]
    assert match["line_number"] == "47126"
    assert {e["drawing_no"] for e in match["ends"]} == {"C01V04", "C01B"}
    # 接通处真的成了一条边
    x, y = (e["id"] for e in match["ends"])
    assert both.graph.has_edge(x, y)
    assert both.edge_info(x, y)["connection_type"] == "CrossPageLink"

    plan_one = Plan(a and single, rules, single.find_by_tag("P4712")[:1])
    plan_two = Plan(both, rules, both.find_by_tag("P4712")[:1])
    real_one = [x for x in plan_one.boundaries if x.originally_connected]
    real_two = [x for x in plan_two.boundaries if x.originally_connected]
    assert len(real_two) > len(real_one), "邻图上的能量源应当被看见"

    crossing = [x for x in real_two
                if any(both.nodes[u].drawing_no != "C01V04"
                       for path in x.paths for u in path)]
    assert crossing, "应当有能量通路跨越图纸边界"

    # 配不上的那两个仍旧未配对——不许为了好看去猜
    assert len(both.off_page_unmatched) == 2


def test_cross_page_results_are_reported_in_the_plan(rules, neighbour):
    """配上了哪些、没配上哪些，都要写进方案文件，供人和模型复核。"""
    both = Topology(load_drawing(C01, "C01V04"), rules,
                    extra_drawings=[load_drawing(neighbour, "C01B")])
    d = Plan(both, rules, both.find_by_tag("P4712")[:1]).to_dict()

    assert [x["drawing_no"] for x in d["source_drawings"]] == ["C01V04", "C01B"]
    assert [x["role"] for x in d["source_drawings"]] == ["primary", "linked"]

    cross = d["cross_page"]
    assert len(cross["matched"]) == 1
    assert cross["matched"][0]["between"] == ["C01V04", "C01B"]
    assert len(cross["unmatched"]) == 2
    assert "不做任何猜测" in cross["note"]
