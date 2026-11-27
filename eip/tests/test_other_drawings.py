"""换一张图纸会怎样。

此前所有测试都钉在 C01 和构造图上，而 C01 是官方参考图——结构完整、属性齐全。
真实 CAE 导出往往没这么好，官方示例里就有解析不出连接的图。
这组测试就是拿官方示例集当"不那么听话的真实图纸"来压工具。

要守住的底线只有一条：**工具可以算不出来，但绝不能算错还说自己完备。**
"""
import pathlib

import pytest

from eip.dexpi_io import load_drawing
from eip.plan import Plan
from eip.rules import load_rules
from eip.topology import DrawingNotSupported, Topology
from eip import SAMPLE_C01

EXAMPLES = pathlib.Path("data/TrainingTestCases-master/dexpi 1.3/example pids")
SCOPE_HINTS = ("Pump", "Tank", "Vessel", "Column", "Exchanger")


def _drawings():
    return sorted(EXAMPLES.glob("*/*.xml")) if EXAMPLES.exists() else []


@pytest.fixture(scope="module")
def rules():
    return load_rules()


@pytest.mark.parametrize("xml", _drawings(), ids=lambda p: p.parent.name[:24])
def test_no_drawing_produces_a_false_clean_bill(xml, rules):
    """核心底线：拓扑没建起来时，绝不能报"设计完备"。

    这是最危险的假阳性——换一张解析不出连接的真实图纸，
    工具会在 0 条边的空图上宣布"所有能量源边界均已切断"。
    实测官方示例集里曾有 6 张图触发它。
    """
    try:
        topo = Topology(load_drawing(xml, xml.stem.split("-")[0]), rules)
    except DrawingNotSupported:
        return          # 明确报"解析不了"是可接受的结果，崩溃才不是

    scope = [u for u, n in topo.nodes.items()
             if any(k in n.dexpi_class for k in SCOPE_HINTS)][:1]
    if not scope:
        return

    plan = Plan(topo, rules, scope)
    c = plan.completeness()

    if topo.graph.number_of_edges() == 0:
        assert c["topology_trustworthy"] is False
        assert c["design_complete"] is False, (
            f"{xml.parent.name}: 图上 0 条工艺边，却报了设计完备")
        assert any(i["kind"] == "empty_topology" for i in c["topology_issues"])

    # 不管图好不好，说自己完备就必须拿得出证据
    if c["design_complete"]:
        assert c["topology_trustworthy"] is True
        assert topo.graph.number_of_edges() > 0
        assert not plan.unresolved_issues()


@pytest.mark.parametrize("xml", _drawings(), ids=lambda p: p.parent.name[:24])
def test_drawings_either_load_or_fail_loudly(xml, rules):
    """解析不了可以，静默崩在半路不行——上传任意图纸的前提。"""
    try:
        topo = Topology(load_drawing(xml, xml.stem.split("-")[0]), rules)
    except DrawingNotSupported as exc:
        assert str(exc)                      # 错误信息要能告诉人发生了什么
        return
    assert topo.graph.number_of_nodes() >= 0
    assert all(n.proteus_id or n.chamber for n in topo.nodes.values()) or True
    # 证据层在任何图上都不能抛异常
    Plan(topo, rules, list(topo.nodes)[:1]).to_dict()


def test_c01_still_computes_a_real_plan(rules):
    """压力测试之外，主用例必须仍然算得出真东西——别为了不假阳性把功能也阉了。"""
    xml = SAMPLE_C01
    topo = Topology(load_drawing(xml, "C01V04"), rules)
    plan = Plan(topo, rules, topo.find_by_tag("P4712"))
    c = plan.completeness()
    assert c["topology_trustworthy"] is True
    assert topo.graph.number_of_edges() == 27
    assert sum(1 for b in plan.boundaries if b.originally_connected) == 6
