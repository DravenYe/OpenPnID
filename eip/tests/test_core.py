"""核心逻辑回归测试。

覆盖三处最绕、也最不该出错的地方：覆盖重算、必需/冗余判定、引用持久化。
"""
from pathlib import Path

import pytest

from eip.dexpi_io import load_drawing
from eip.plan import Plan, Point
from eip.rules import load_rules
from eip.topology import Topology
from eip import SAMPLE_C01

XML = str(SAMPLE_C01)


@pytest.fixture(scope="module")
def ctx():
    """默认 fixture 钉在 GB 规则集上——这批用例针对它的措施集合（blind、作业票）编写。
    HSG 253 相关用例各自显式加载自己的规则集。"""
    rules = load_rules("eip/rules/hsg253.json")
    topo = Topology(load_drawing(XML, "C01V04"), rules)
    return topo, rules




@pytest.fixture
def plan(ctx):
    topo, rules = ctx
    return Plan(topo, rules, topo.find_by_tag("P4712"),
                title="测试方案", plan_id="ISO-TEST")


# -- 解析与坐标 ----------------------------------------------------------

def test_every_node_has_coordinates(ctx):
    """坐标链路：标注图要叠在原图上，坐标取自原始 XML 的 Proteus 坐标系。

    节点数 34 = 原始 33 个对象 - 2 台被按腔室拆开的换热器 + 3 个进了图的腔室节点
    （H1007 的 N3+N4 侧管线端点悬空，没进图，但仍留在 nodes 里作为盲区报出）。
    """
    topo, _ = ctx
    assert topo.graph.number_of_nodes() == 34
    assert len(topo.nodes) == 35
    assert all(n.xy_svg is not None for n in topo.nodes.values())


def test_y_axis_is_flipped(ctx):
    """Proteus 下为零，SVG 上为零。"""
    topo, _ = ctx
    drawing = topo.drawing
    pid = "BallValve-3"
    assert drawing.coords[pid][1] + drawing.xy_svg(pid)[1] == drawing.extent[1]


# -- 规则层 --------------------------------------------------------------

def test_control_valves_excluded(ctx):
    """带执行机构的阀是控制阀，按默认策略不得作为候选隔离点。"""
    topo, _ = ctx
    cv = {topo.nodes[u].proteus_id for u in topo.control_valve_nodes()}
    assert cv == {"GlobeValve-1", "GlobeValve-2", "GlobeValve-3"}
    assert not (topo.control_valve_nodes() & topo.isolatable_nodes())


def test_unclassified_is_reported_not_ignored(ctx):
    """规则集没表过态的类必须报出来，不能静默当作无害。"""
    topo, rules = ctx
    assert topo.unclassified_nodes() == {}
    stripped = load_rules()
    stripped.raw["neutral_classes"] = [
        c for c in stripped.raw["neutral_classes"] if c != "PipeTee"]
    noisy = Topology(topo.drawing, stripped)
    assert "PipeTee" in noisy.unclassified_nodes()
    assert Plan(noisy, stripped, noisy.find_by_tag("P4712")).confidence()[0] == "low"


# -- 覆盖计算 ------------------------------------------------------------

def test_uncovered_boundary_blocks(plan):
    """未切断的边界一律进 unresolved_issues，禁止静默降级。"""
    plan.seed_from_algorithm()
    uncovered = {b.boundary_id for b in plan.boundaries if not b.covered}
    issues = {i["boundary_ref"] for i in plan.unresolved_issues()}
    assert uncovered and uncovered == issues


def test_only_control_valves_is_distinguished(plan):
    """"根本没有阀"和"有阀但按规程不能用"是两种无解，建议不同。

    按能量源标识查，不按 B 编号——编号跟边界顺序走，拓扑一变就错位。
    """
    plan.seed_from_algorithm()
    by_source = {}
    for issue in plan.unresolved_issues():
        b = next(x for x in plan.boundaries
                 if x.boundary_id == issue["boundary_ref"])
        by_source[b.source_label] = issue["kind"]
    assert by_source["T4750"] == "no_isolation_available"
    assert by_source["P4711"] == "only_control_valves_available"


def test_blinding_both_nozzles_covers_everything(plan, ctx):
    topo, _ = ctx
    pump = plan.scope[0]
    for i, nb in enumerate(topo.graph.neighbors(pump), 1):
        plan.add_point(Point(point_id=f"IP-B{i}", method="physical_disconnection", origin="manual",
                             edge=(pump, nb), method_detail={}))
    assert all(b.covered for b in plan.boundaries)
    assert plan.unresolved_issues() == []
    assert all(p.necessity == "required" for p in plan.points)


def test_coverage_cannot_be_faked(plan, ctx):
    """工程师声明切断了不算数——covers / necessity 只由 recompute 写。"""
    topo, _ = ctx
    pt = plan.add_point(Point(point_id="IP-X", method="physical_disconnection", origin="manual",
                              edge=None, method_detail={}))
    plan.update_point("IP-X", covers=["B1"], coverage_verified_by_tool=True)
    assert plan.point("IP-X").covers == []
    assert plan.point("IP-X").coverage_verified_by_tool is False


def test_required_vs_redundant(plan, ctx):
    """两个点切断同一处时应标为重复（留一即可），而不是"位置选错"。"""
    topo, _ = ctx
    pump = plan.scope[0]
    neighbours = list(topo.graph.neighbors(pump))
    for i, nb in enumerate(neighbours, 1):
        plan.add_point(Point(point_id=f"IP-B{i}", method="physical_disconnection", origin="manual",
                             edge=(pump, nb), method_detail={}))
    # 再加一个与 IP-B1 作用完全重复的点
    plan.add_point(Point(point_id="IP-DUP", method="physical_disconnection", origin="manual",
                         edge=(pump, neighbours[0]), method_detail={}))
    assert plan.point("IP-B1").necessity == "duplicate"
    assert plan.point("IP-DUP").necessity == "duplicate"
    assert plan.point("IP-B1").duplicate_of == ["IP-DUP"]
    assert plan.point("IP-B2").necessity == "required"
    assert all(b.covered for b in plan.boundaries)


# -- 措施与必填项 --------------------------------------------------------

def test_method_detail_required_fields(plan, ctx):
    topo, rules = ctx
    plan.add_point(Point(point_id="IP-1", method="physical_disconnection", origin="manual",
                         edge=None, method_detail={}))
    missing = [e for e in plan.validation_errors()
               if e["point_id"] == "IP-1" and ("必填项" in e["detail"]
                                               or "待" in e["detail"])]
    # 完整字段 = 措施自有字段 + 共用的实施人/验证人等
    assert len(missing) == len([f for f in rules.fields_for("physical_disconnection")
                                if f["required"]])


def test_electrical_point_does_not_affect_process_coverage(plan):
    plan.add_point(Point(point_id="IP-E", method="electrical", origin="manual",
                         domain="electrical", method_detail={}))
    assert plan.point("IP-E").necessity == "not_applicable"
    assert plan.point("IP-E").covers == []


# -- 持久化与改版告警 ----------------------------------------------------

def test_roundtrip_resolves_by_proteus_id(plan, ctx, tmp_path):
    """运行时 UUID 不可持久化，重新载入必须按 proteus_id 解析（§2.4）。"""
    topo, rules = ctx
    pump = plan.scope[0]
    for i, nb in enumerate(topo.graph.neighbors(pump), 1):
        plan.add_point(Point(point_id=f"IP-B{i}", method="physical_disconnection", origin="manual",
                             edge=(pump, nb), method_detail={}))
    path = plan.save(tmp_path / "plan.json")

    fresh = Topology(load_drawing(XML, "C01V04"), rules)   # 重新解析 -> UUID 全变
    assert set(fresh.nodes) != set(topo.nodes)

    reloaded = Plan.load(path, fresh, rules)
    assert reloaded.load_warnings == []
    assert [p.point_id for p in reloaded.points] == [p.point_id for p in plan.points]
    assert all(b.covered for b in reloaded.boundaries)


def test_changed_drawing_raises_blocking_alert(plan, ctx, tmp_path):
    """图纸改版后载入旧方案，必须告警——§2.4 认定的最值钱功能。"""
    import xml.etree.ElementTree as ET
    topo, rules = ctx
    pump = plan.scope[0]
    for i, nb in enumerate(topo.graph.neighbors(pump), 1):
        plan.add_point(Point(point_id=f"IP-B{i}", method="physical_disconnection", origin="manual",
                             edge=(pump, nb), method_detail={}))
    path = plan.save(tmp_path / "plan.json")

    tree = ET.parse(XML)
    for el in tree.getroot().iter():
        if el.get("ID") == "BallValve-1":
            el.set("ID", "GateValve-9")
            el.set("ComponentClass", "GateValve")
    rev = tmp_path / "C01V05.xml"
    tree.write(rev, encoding="utf-8", xml_declaration=True)

    reloaded = Plan.load(path, Topology(load_drawing(rev, "C01V05"), rules), rules)
    kinds = {w["kind"] for w in reloaded.load_warnings}
    assert kinds == {"drawing_changed", "reference_unresolved"}
    assert any(p.ref_unresolved for p in reloaded.points)
    assert any(e["severity"] == "blocking" and "引用失效" in e["detail"]
               for e in reloaded.validation_errors())


# -- JSON Schema ---------------------------------------------------------

def test_plan_validates_against_schema(plan, ctx):
    import json

    import jsonschema

    topo, _ = ctx
    pump = plan.scope[0]
    plan.seed_from_algorithm()
    for i, nb in enumerate(topo.graph.neighbors(pump), 1):
        plan.add_point(Point(point_id=f"IP-B{i}", method="physical_disconnection", origin="manual",
                             edge=(pump, nb), method_detail={}))
    schema = json.loads(Path("eip/schema/plan.schema.json").read_text(encoding="utf-8"))
    jsonschema.validate(plan.to_dict(), schema)


def test_schema_rejects_silently_degraded_boundary():
    """未切断的边界没挂 issue_ref 时，Schema 必须拒绝（§7.4）。"""
    import json

    import jsonschema

    schema = json.loads(Path("eip/schema/plan.schema.json").read_text(encoding="utf-8"))
    bad = {
        "schema_version": "0.1", "plan_id": "X", "status": "draft", "rule_set": "R",
        "source_drawings": [{"file": "a.xml", "drawing_no": "A",
                             "file_sha256": "0" * 64, "provenance": "native_cae"}],
        "scope": {"target_objects": [{"tag": "P1"}]},
        "boundary_analysis": [{"boundary_id": "B1",
                               "energy_source": {"source_type": "utility"},
                               "isolatable_by_valves": True,
                               "covered": False, "issue_ref": None}],
        "topology": {"nodes": [], "edges": []},
        "isolation_points": [], "unresolved_issues": [], "known_gaps": [],
        "plan_confidence": {"level": "low", "reasons": []},
    }
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(bad, schema)


# -- 备选方案枚举 --------------------------------------------------------
# C01 结构过于简单，任何检修对象都只有一个候选割集，跑不到多候选分支。
# 这里用构造图覆盖：源 --A--+--C-- 范围，且 源 --B--+ 并联。

class _StubTopo:
    """candidate_plans 只用到 graph / nodes / isolatable_nodes / control_valve_nodes。"""

    def __init__(self, graph, isolatable):
        import types
        self.graph = graph
        self._iso = set(isolatable)
        self.nodes = {n: types.SimpleNamespace(
            proteus_id=n, tag=n, dexpi_class="BallValve" if n in self._iso else "PipeTee",
            label=lambda n=n: n) for n in graph.nodes()}

    def isolatable_nodes(self):
        return set(self._iso)

    def control_valve_nodes(self):
        return set()


def _stub(edges, isolatable):
    import networkx as nx
    g = nx.Graph()
    g.add_edges_from(edges)
    return _StubTopo(g, isolatable)


def test_alternatives_found_when_parallel_routes_exist():
    """两条并联通路各有两个串联阀时，应给出多个结构不同的候选。"""
    from eip.isolation import candidate_plans
    topo = _stub(
        [("SRC", "A1"), ("A1", "A2"), ("A2", "TGT"),
         ("SRC", "B1"), ("B1", "B2"), ("B2", "TGT")],
        isolatable={"A1", "A2", "B1", "B2"})
    plans = candidate_plans(topo, ["TGT"], ["SRC"], k=3)
    cuts = [frozenset(c) for c, _ in plans]
    assert len(cuts) >= 2, cuts
    assert len(set(cuts)) == len(cuts)              # 互不重复
    assert all(len(c) == 2 for c in cuts)           # 每条通路各切一个
    assert all(({"A1", "A2"} & c) and ({"B1", "B2"} & c) for c in cuts)


def test_degraded_plans_are_not_offered_as_alternatives():
    """禁掉唯一的阀后更多能量源变成无解，那是降级方案，不得列为备选。"""
    from eip.isolation import candidate_plans
    topo = _stub(
        [("SRC1", "V1"), ("V1", "TGT"),          # 只有 V1 能隔离 SRC1
         ("SRC2", "V2"), ("V2", "TGT"), ("SRC2", "V3"), ("V3", "TGT")],
        isolatable={"V1", "V2", "V3"})
    plans = candidate_plans(topo, ["TGT"], ["SRC1", "SRC2"], k=3)
    assert plans
    for cut, unresolvable in plans:
        assert "V1" in cut, "缺了 V1 就隔离不了 SRC1，不能算备选"
        assert unresolvable == plans[0][1], "备选必须覆盖同一组能量源"


# -- 规则集可切换 --------------------------------------------------------



def test_draft_rule_set_is_reported_on_its_own_axis(ctx):
    """草案规则集要喊出来是草案，但不能把方案置信度一并压成 low。

    两者混在一个字段里时，草案规则集会让**所有**方案都是 low，
    这个字段就再也区分不出"算清楚了"和"没算清楚"——等于白给。
    """
    topo, rules = ctx
    assert rules.verification_needed
    plan = Plan(topo, rules, topo.find_by_tag("P4712"))

    status = plan.rule_set_status()
    assert status["maturity"] == "draft"
    assert status["pending_verification"]
    assert any(g["reason"] == "draft_pending_verification" for g in plan.known_gaps())

    # 规则集是草案这件事，不再出现在"计算完备度"的理由里
    level, reasons = plan.confidence()
    assert not any("草案" in r for r in reasons)
    assert level != "low"


def test_unclassified_objects_still_lower_confidence(ctx):
    """但算不清楚仍然要压低置信度：未分类对象可能藏着没被识别的能量通路。"""
    topo, _ = ctx
    stripped = load_rules()
    stripped.raw["neutral_classes"] = [
        c for c in stripped.raw["neutral_classes"] if c != "PipeTee"]
    noisy = Topology(topo.drawing, stripped)
    plan = Plan(noisy, stripped, noisy.find_by_tag("P4712"))
    level, reasons = plan.confidence()
    assert level == "low"
    assert any("未被规则集覆盖" in r for r in reasons)




# -- HSG 253 隔离等级 ----------------------------------------------------

def test_weakest_link_governs_isolation_category():
    """一条边界的等级取决于必需点里最弱的那个；全方案取最弱的边界。

    HSG 253 的分级是按等级选方法，而通路的隔离强度受制于最薄弱环节：
    I 级插板 + III 级单阀共同切断的边界，整体只能算 III 级。
    """
    rules = load_rules("eip/rules/hsg253.json")
    topo = Topology(load_drawing(XML, "C01V04"), rules)
    plan = Plan(topo, rules, topo.find_by_tag("P4712"))
    pump = plan.scope[0]
    nbrs = list(topo.graph.neighbors(pump))

    plan.add_point(Point(point_id="IP-1", method="dbb_and_spade", origin="manual",
                         edge=(pump, nbrs[0]), method_detail={}))
    plan.add_point(Point(point_id="IP-2", method="single_valve", origin="manual",
                         node_uuid=nbrs[1], method_detail={}))

    assert rules.category_of("dbb_and_spade")["roman"] == "I"
    assert rules.category_of("single_valve")["roman"] == "III"
    assert all(b.covered for b in plan.boundaries)
    assert plan.weakest_category()["roman"] == "III"

    # 光把措施改成 DBB 不能升级——DBB 是两台阀加中间排放，
    # 图上只绑一台阀时，工具能证实的仍然只是"一台阀断了"，即 III 级
    plan.update_point("IP-2", method="dbb")
    assert plan.weakest_category()["roman"] == "III"

    # 补绑第二台阀，DBB 才真正成立，整体升到 II 级
    other = next(n for n in topo.isolatable_nodes() if n not in (nbrs[1], pump))
    plan.update_point("IP-2", extra_nodes=[other])
    assert plan.weakest_category()["roman"] == "II"


def test_positive_isolation_warns_about_install_time_isolation():
    """HSG 253：安装正压隔离的过程本身需要适当标准的阀门隔离作为前置条件。"""
    rules = load_rules("eip/rules/hsg253.json")
    topo = Topology(load_drawing(XML, "C01V04"), rules)
    plan = Plan(topo, rules, topo.find_by_tag("P4712"))
    pump = plan.scope[0]
    nb = next(iter(topo.graph.neighbors(pump)))
    plan.add_point(Point(point_id="IP-1", method="physical_disconnection",
                         origin="manual", edge=(pump, nb), method_detail={}))
    assert any("安装过程中" in e["detail"] for e in plan.validation_errors())


def test_sbb_warns_on_hazardous_substances():
    """HSG 253 第 120 段：SBB 一般不应用于危险物料。工具无属性层，一律告警。"""
    rules = load_rules("eip/rules/hsg253.json")
    assert "第 120 段" in rules.method("sbb")["adequacy_warning"]
    assert rules.method("dbb")["category"] == rules.method("sbb")["category"] == "proved"


# -- 编制阶段 vs 执行阶段 ------------------------------------------------
# 工具的使用者是工艺工程师。作业票号、锁具编号、监护人属于作业执行阶段，
# 由属地或作业单位填写；编方案时留空不能阻断工艺工程师的方案。

@pytest.fixture
def merged_ctx():
    rules = load_rules("eip/rules/hsg253.json")
    return Topology(load_drawing(XML, "C01V04"), rules), rules


def test_execution_stage_fields_do_not_block(merged_ctx):
    topo, rules = merged_ctx
    plan = Plan(topo, rules, topo.find_by_tag("P4712"))
    pump = plan.scope[0]
    for i, nb in enumerate(topo.graph.neighbors(pump), 1):
        plan.add_point(Point(point_id=f"IP-B{i}", method="dbb_and_spade",
                             origin="manual", edge=(pump, nb), method_detail={}))

    errs = plan.validation_errors()
    blocking = [e for e in errs if e["severity"] == "blocking"]
    pending = [e for e in errs if e.get("stage") == "execution"]

    assert blocking and all(e["stage"] == "design" for e in blocking)
    assert pending and all(e["severity"] == "info" for e in pending)
    # 作业票号、监护人这类不得出现在阻断项里
    assert not any("作业票号" in e["detail"] or "监护人" in e["detail"]
                   for e in blocking)


def test_design_complete_ignores_execution_fields(merged_ctx):
    """把编制阶段字段填全后，方案应判为设计完备，哪怕执行阶段字段还空着。"""
    topo, rules = merged_ctx
    plan = Plan(topo, rules, topo.find_by_tag("P4712"), work_type="no_break")
    pump = plan.scope[0]
    spec = rules.method("dbb_and_spade")
    design_detail = {f["key"]: (8 if f["type"] == "number" else
                                f["options"][0] if f["type"] == "select" else "X")
                     for f in spec["fields"]
                     if f.get("required") and f["stage"] == "design"}
    for i, nb in enumerate(topo.graph.neighbors(pump), 1):
        plan.add_point(Point(point_id=f"IP-B{i}", method="dbb_and_spade",
                             origin="manual", edge=(pump, nb),
                             method_detail=dict(design_detail)))

    # 隔离到位＝切断＋证实无能量。泄压、置换这些确认步骤的编制阶段判据
    # 也属于工艺工程师的交付物，不填同样不算设计完备。
    for step in plan.energy_release()["steps"]:
        plan.release_detail[step["id"]] = {
            fld["key"]: (fld["options"][0] if fld.get("type") == "select" else "X")
            for fld in step["fields"]
            if fld.get("required") and fld.get("stage", "design") == "design"
        }

    c = plan.completeness()
    assert c["design_complete"] is True
    assert c["design_blocking_count"] == 0
    assert c["execution_pending_count"] > 0     # 执行阶段仍待填，但不阻断




# -- 实施人 / 验证人 -----------------------------------------------------

def test_every_method_carries_implementer_and_verifier(merged_ctx):
    """隔离清单要能追到人，所以每种措施都得有实施人和验证人——不能各叫各的名字。"""
    _, rules = merged_ctx
    for m in rules.methods:
        keys = {f["key"] for f in rules.fields_for(m["id"])}
        assert {"implemented_by", "verified_by"} <= keys, m["id"]
        # 各措施原本各自命名的作业人字段应已统一
        assert not ({"operator", "locked_by", "install_by"} & keys), m["id"]


def test_implementer_and_verifier_must_differ(merged_ctx):
    """双人原则：自己做自己查等于没查。"""
    topo, rules = merged_ctx
    plan = Plan(topo, rules, topo.find_by_tag("P4712"))
    pump = plan.scope[0]
    nb = next(iter(topo.graph.neighbors(pump)))
    plan.add_point(Point(point_id="IP-1", method="dbb", origin="manual",
                         node_uuid=nb,
                         method_detail={"implemented_by": "张三",
                                        "verified_by": "张三"}))
    errs = [e for e in plan.validation_errors()
            if e["point_id"] == "IP-1" and "验证人" in e["detail"]]
    assert errs and errs[0]["severity"] == "blocking"

    plan.update_point("IP-1", method_detail={"implemented_by": "张三",
                                             "verified_by": "李四"})
    assert not [e for e in plan.validation_errors()
                if e["point_id"] == "IP-1" and "必须由不同人" in e["detail"]]


# -- 措施代号与作业票编号 ------------------------------------------------

def test_point_ids_use_measure_codes(merged_ctx):
    """隔离点按措施代号分段编号，便于与作业票、锁具挂签关联。"""
    topo, rules = merged_ctx
    plan = Plan(topo, rules, topo.find_by_tag("T4750"))
    tank = plan.scope[0]
    nbrs = list(topo.graph.neighbors(tank))
    for nb in nbrs[:2]:
        plan.add_point(Point(point_id="", method="dbb_and_spade", origin="manual",
                             edge=(tank, nb), method_detail={}))
    plan.add_point(Point(point_id="", method="electrical", origin="manual",
                         domain="electrical", method_detail={}))
    assert [p.point_id for p in plan.points] == ["DBS-01", "DBS-02", "EL-01"]




# -- 工艺边 vs 仪表边 ----------------------------------------------------
# 仪表信号关联若混进拓扑，"液位计 → 执行机构 → 调节阀" 会被当成流体通路，
# 产生幻影能量路径。这是实测踩到的真 bug。

def test_instrumentation_edges_excluded_from_isolation_graph(merged_ctx):
    topo, _ = merged_ctx
    assert topo.full_graph.number_of_edges() == 36
    assert topo.graph.number_of_edges() == 27          # 只剩工艺管道边
    assert len(topo.excluded_edges) == 9
    assert {c for _, _, c in topo.excluded_edges} == {
        "MeasuringLineFunction", "SignalConveyingFunction", "OperatedValveReference"}
    assert topo.unclassified_edges == []


def test_tank_has_four_process_nozzles_not_five(merged_ctx):
    """T4750 图上连 5 个对象，但其中一个是液位测量关联，不是工艺接管。"""
    topo, _ = merged_ctx
    tank = topo.find_by_tag("T4750")[0]
    assert topo.full_graph.degree(tank) == 5
    assert topo.graph.degree(tank) == 4


def test_excluded_edges_are_reported_not_dropped(merged_ctx):
    """导压管/取样管在 DEXPI 里也可能标成 MeasuringLineFunction，是真实流体通路。
    排除可以，静默丢弃不行。"""
    topo, rules = merged_ctx
    plan = Plan(topo, rules, topo.find_by_tag("T4750"))
    gaps = [g for g in plan.known_gaps() if g["reason"] == "non_process_edge_excluded"]
    assert gaps
    assert any("导压管" in g["detail"] for g in gaps)


def test_control_valve_detection_still_works_after_edge_filtering(merged_ctx):
    """控制阀是靠执行机构那条仪表边识别的，过滤工艺边不能把它一起过滤掉。"""
    topo, _ = merged_ctx
    cv = {topo.nodes[u].proteus_id for u in topo.control_valve_nodes()}
    assert cv == {"GlobeValve-1", "GlobeValve-2", "GlobeValve-3"}


# -- 回归：方案不能把自己说得比验证过的更完整 -----------------------------

@pytest.mark.parametrize("rules_file, expected", [
    ("eip/rules/hsg253.json", "single_valve"),
    ("eip/rules/hsg253.json", "single_valve"),
    ("eip/rules/hsg253.json", "single_valve"),
    ("eip/rules/hsg253.json", "single_valve"),
])
def test_algorithm_default_does_not_overclaim_dbb(rules_file, expected):
    """最小割每个源只给一个阀节点，默认措施不能是要求两个独立阀体的 DBB/双阀——
    那是算法没验证过的声明。应落到只要求一个阀位号的最弱措施。"""
    rules = load_rules(rules_file)
    stub = Plan.__new__(Plan)
    stub.rules = rules
    method = Plan._default_node_method(stub)
    assert method == expected
    assert Plan._valve_tag_field_count(rules.method(method)) == 1
    assert method not in ("double_block_and_bleed", "double_block", "dbb", "double_valve")


def test_default_method_is_weakest_when_graded(merged_ctx):
    """有等级骨架的规则集下，默认措施必须是 III 级（未证实隔离），不能是 DBB。"""
    _, rules = merged_ctx
    stub = Plan.__new__(Plan)
    stub.rules = rules
    method = Plan._default_node_method(stub)
    assert rules.category_of(method)["roman"] == "III"


def test_design_complete_counts_missing_position_and_broken_reference(merged_ctx):
    """位置未指定、引用失效这类阻断项不带 stage 标签，但仍是编制阶段的问题——
    design_complete 不能因为它们没打 stage 标签就漏掉（曾把它们漏判为"设计完备"）。"""
    topo, rules = merged_ctx
    plan = Plan(topo, rules, topo.find_by_tag("P4712"))
    plan.add_point(Point(point_id="IP-1", method="single_valve", origin="manual",
                         node_uuid=None, method_detail={}))
    c = plan.completeness()
    assert c["design_complete"] is False
    assert c["design_blocking_count"] > 0

    plan2 = Plan(topo, rules, topo.find_by_tag("P4712"))
    pt = plan2.add_point(Point(point_id="IP-2", method="single_valve", origin="manual",
                               node_uuid=list(topo.nodes)[0], method_detail={}))
    plan2.update_point("IP-2", ref_unresolved=True)
    c2 = plan2.completeness()
    assert c2["design_complete"] is False
    assert c2["design_blocking_count"] > 0


# -- LOTO 语义：等级不能虚高，作业风险决定要求 ---------------------------

def test_dbb_needs_two_valves_bound_on_the_drawing(merged_ctx):
    """DBB 是两台阻断阀加中间排放。只绑一个图元却按 II 级记账，
    等于把一张球阀说成 DBB——措施声明和图上实际切断的东西成了两张皮。"""
    topo, rules = merged_ctx
    plan = Plan(topo, rules, topo.find_by_tag("P4712"))
    valves = [v for v in topo.isolatable_nodes() if v not in plan.scope]

    p = plan.add_point(Point(point_id="DBB-1", method="dbb", origin="manual",
                             node_uuid=valves[0],
                             component_type=topo.nodes[valves[0]].dexpi_class,
                             method_detail={}))
    assert rules.required_nodes("dbb") == 2
    assert rules.category_of("dbb")["roman"] == "II"        # 声明的等级

    effective = plan.effective_category(p)
    assert effective["roman"] == "III", "只绑一台阀，只能按单阀计级"
    assert effective["degraded_from"] == "proved"
    assert len(plan._cut_of(p).nodes) == 1

    blocking = [e for e in plan.validation_errors()
                if e.get("point_id") == "DBB-1" and e["severity"] == "blocking"
                and "独立阀体" in e["detail"]]
    assert blocking, "绑不够阀必须是 blocking，不是提醒"

    plan.update_point("DBB-1", extra_nodes=[valves[1]])
    assert plan.effective_category(p)["roman"] == "II"
    assert "degraded_from" not in plan.effective_category(p)
    assert len(plan._cut_of(p).nodes) == 2                  # 两台阀都真的切断
    assert not [e for e in plan.validation_errors()
                if e.get("point_id") == "DBB-1" and "独立阀体" in e["detail"]]




def test_energy_release_steps_depend_on_work_type_and_domains(merged_ctx):
    """隔离到位 = 切断 + 证实无能量。

    动火/进受限空间要置换和气体分析；有电气隔离点才要验电和试启动。
    没有这一层，清单可以在工艺边全绿的情况下，设备里还有压、还有料。
    """
    topo, rules = merged_ctx
    pump = topo.find_by_tag("P4712")

    ordinary = {s["label"] for s in
                Plan(topo, rules, pump).energy_release()["steps"]}
    assert "泄压排净" in ordinary and "储能释放与固定" in ordinary
    assert "气体分析" not in ordinary          # 一般检修不强制

    hot = Plan(topo, rules, pump, work_type="hot_work")
    labels = {s["label"] for s in hot.energy_release()["steps"]}
    assert {"置换吹扫", "气体分析"} <= labels
    assert "验电" not in labels                # 还没有电气隔离点

    hot.add_point(Point(point_id="EL-1", method="electrical", origin="manual",
                        domain="electrical", method_detail={}))
    with_elec = {s["label"] for s in hot.energy_release()["steps"]}
    assert {"验电", "试启动确认"} <= with_elec
    assert "泄压排净" in with_elec, "有电气点不代表工艺侧不用泄压"


def test_unfilled_release_criteria_block_the_plan(merged_ctx):
    """编制阶段的判据（排放点、去向、合格标准）没定，方案不算完备。"""
    topo, rules = merged_ctx
    plan = Plan(topo, rules, topo.find_by_tag("P4712"))

    blocking = [e for e in plan.validation_errors()
                if e["severity"] == "blocking" and e.get("step_id")]
    assert blocking, "泄压排净的判据未填，应当阻断"
    assert any("切断了不等于没有能量" in e["detail"] for e in blocking)
    assert plan.completeness()["design_complete"] is False

    for step in plan.energy_release()["steps"]:
        plan.release_detail[step["id"]] = {
            f["key"]: (f["options"][0] if f.get("type") == "select" else "X")
            for f in step["fields"]
            if f.get("required") and f.get("stage", "design") == "design"}

    assert not [e for e in plan.validation_errors()
                if e["severity"] == "blocking" and e.get("step_id")]
    # 执行阶段的实测值仍然待填，但那是作业时的事，不阻断编制
    pending = [e for e in plan.validation_errors()
               if e.get("step_id") and e["stage"] == "execution"]
    assert pending and all(e["severity"] == "info" for e in pending)


def test_release_detail_survives_save_and_load(merged_ctx, tmp_path):
    """判据存不住，等于每次重开都要重填。"""
    topo, rules = merged_ctx
    plan = Plan(topo, rules, topo.find_by_tag("P4712"), work_type="hot_work")
    plan.release_detail["depressurise"] = {"drain_point": "V-101", "drain_dest": "火炬"}
    again = Plan.load(plan.save(tmp_path / "p.json"), topo, rules)
    assert again.release_detail["depressurise"]["drain_point"] == "V-101"
    assert again.work_type == "hot_work"


def test_work_type_survives_save_and_load(merged_ctx, tmp_path):
    """作业类型决定合格线，不能存不住。"""
    topo, rules = merged_ctx
    plan = Plan(topo, rules, topo.find_by_tag("P4712"), work_type="confined_space")
    path = plan.save(tmp_path / "p.json")
    again = Plan.load(path, topo, rules)
    assert again.work_type == "confined_space"
    assert again.category_requirement()["required_category"]["roman"] == "I"


def test_electrical_is_not_dressed_as_process_positive_isolation(merged_ctx):
    """HSG 的 I/II/III 是工艺隔断分级。电气断电是另一类危险能量，
    戴 I 级徽章会让人以为工艺侧也是正压隔离。"""
    _, rules = merged_ctx
    spec = rules.method("electrical")
    assert spec["category"] is None
    assert rules.category_of("electrical") is None
    assert "不套用该分级" in spec["domain_note"]


def test_butterfly_valve_is_allowed_but_warned(merged_ctx):
    """蝶阀的密封面暴露在流体中，密封不如球阀可靠（HSG 253 附录 4 表 A）。

    不能直接从可隔离表删掉（那会让算法报"没阀"），但选中时必须告警。
    """
    topo, rules = merged_ctx
    assert "ButterflyValve" in rules.isolatable
    assert "ButterflyValve" in rules.caution_classes

    plan = Plan(topo, rules, topo.find_by_tag("P4712"))
    bfv = next(u for u, n in topo.nodes.items() if n.dexpi_class == "ButterflyValve")
    plan.add_point(Point(point_id="SV-B", method="single_valve", origin="manual",
                         node_uuid=bfv, component_type="ButterflyValve",
                         method_detail={}))
    warnings = [e for e in plan.validation_errors()
                if e.get("point_id") == "SV-B" and e["severity"] == "warning"
                and "密封" in e["detail"]]
    assert warnings




# -- 模型层：图必须反映物理现实 ------------------------------------------

def test_heat_exchanger_sides_are_not_connected(merged_ctx):
    """换热器壳程与管程物理上不连通，图上不能让通路从一侧穿到另一侧。

    MLGraphLoader 把整台设备并成一个节点，两侧接管都挂在它上面，
    于是"壳程→设备→管程"成了一条幻影通路，会凭空多出不存在的能量通路，
    也可能让最小割选错阀。DEXPI 的 Nozzle 带 chamber 引用，可以精确拆分。
    """
    topo, _ = merged_ctx
    assert topo.split_nodes, "C01 上的两台换热器应当被按腔室拆开"

    for base_uuid, parts in topo.split_nodes.items():
        assert len(parts) >= 2
        in_graph = [p for p in parts if p in topo.graph]
        # 同一台设备的不同腔室之间不得直接相连
        for i, a in enumerate(in_graph):
            for b in in_graph[i + 1:]:
                assert not topo.graph.has_edge(a, b)
        for part in parts:
            info = topo.nodes[part]
            assert info.chamber and info.base_proteus_id
            assert info.xy_svg is not None          # 拆分节点仍要能标到图上

    # 拆分后，两侧成为各自独立的能量源，介质也各自独立
    h1008 = [p for p in topo.nodes.values() if p.tag == "H1008"]
    assert len({p.chamber for p in h1008}) == 2


def test_dangling_connections_are_reported_not_dropped(merged_ctx):
    """端点悬空的管线会被 MLGraphLoader 静默丢弃——图上没有这条边，
    隔离计算也算不到。但它在图纸上真实存在，必须报成盲区。"""
    topo, rules = merged_ctx
    assert topo.dangling, "C01 上换热器另一侧的四条管线端点是悬空的"
    assert {d["line_number"] for d in topo.dangling} == {"47130", "47131", "47140", "47141"}
    for item in topo.dangling:
        assert item["fluid_code"] and item["dn"]      # 介质与管径仍取得到

    gaps = Plan(topo, rules, topo.find_by_tag("P4712")).known_gaps()
    reported = [g for g in gaps if g["reason"] == "dangling_connection"]
    assert len(reported) == len(topo.dangling)
    assert any("47130" in g["detail"] for g in reported)


def test_never_connected_boundaries_are_not_counted_as_isolated(merged_ctx):
    """本就不通的边界也标 covered，但那不是隔离的功劳。

    混在一起，"8/8 已切断"会让人以为做了 8 处隔离；更糟的是，本图上
    根本没有连接信息的那一侧会被当成"无需隔离"，而它其实是盲区。
    """
    topo, rules = merged_ctx
    d = Plan(topo, rules, topo.find_by_tag("P4712")).to_dict()
    boundaries = d["boundary_analysis"]

    blind = [b for b in boundaries if not b["in_graph"]]
    assert blind, "H1007 的 N3+N4 侧在本图上没有任何连接信息"
    for b in blind:
        assert b["covered"] is True              # 算法上确实"不连通"
        assert b["originally_connected"] is False
        assert "盲区" in b["covered_because"]    # 但必须说清这不等于无需隔离

    disconnected = [b for b in boundaries
                    if b["in_graph"] and not b["originally_connected"]]
    for b in disconnected:
        assert "本就不通" in b["covered_because"]

    real = [b for b in boundaries if b["originally_connected"]]
    assert 0 < len(real) < len(boundaries)


# -- 证据层：模型要能不信本文件的结论，自己重算一遍 --------------------

def test_edges_carry_line_number_medium_and_dn(merged_ctx):
    """边只有一对匿名 UUID 时，模型无法自己重算旁路，也无法判断措施配不配得上介质。

    管线号在 PipingNetworkSystem 层级，MLGraphLoader 只把 segment 级属性放到边上，
    取不到——必须自己重走模型补回来。
    """
    topo, rules = merged_ctx
    d = Plan(topo, rules, topo.find_by_tag("P4712")).to_dict()["topology"]

    assert d["edges"], "工艺边不该为空"
    for e in d["edges"]:
        assert e["line_number"], f"边 {e['from']}—{e['to']} 没有管线号"
        assert e["fluid_code"] and e["dn"]
        # 两端用跨加载稳定的 proteus_id，不是每次都变的运行时 uuid
        assert e["from"] and e["to"]
        assert e["from"] != e["from_uuid"]

    # 节点自带分类标记，模型不必猜规则集怎么分类
    node = next(n for n in d["nodes"] if n["type"] == "BallValve")
    assert {"isolatable", "control_valve", "energy_source", "unclassified"} <= set(node)
    assert node["isolatable"] is True


def test_all_paths_expose_bypasses_not_just_the_shortest(merged_ctx):
    """只给一条最短路，模型就看不见并联旁路——那正是最容易漏的隔离点。"""
    topo, rules = merged_ctx
    d = Plan(topo, rules, topo.find_by_tag("P4712")).to_dict()
    b = next(x for x in d["boundary_analysis"] if x["boundary_id"] == "B1")

    assert b["path_count"] > 1 and b["bypass_exists"] is True
    assert len(b["all_paths_to_scope"]) == b["path_count"]
    shortest = [n["proteus_id"] for n in b["path_to_scope"]]
    assert shortest in b["all_paths_to_scope"]
    # 旁路上的对象不在最短路里——这就是只看最短路会漏掉的东西
    others = {n for path in b["all_paths_to_scope"] for n in path} - set(shortest)
    assert others
    assert b["paths_truncated"] is False


def test_medium_comes_from_the_drawing_not_from_typing(merged_ctx):
    """介质取自图纸的 fluidCode。靠人在 method_detail 里手抄，抄错了没人发现。"""
    topo, rules = merged_ctx
    d = Plan(topo, rules, topo.find_by_tag("P4712")).to_dict()
    for b in d["boundary_analysis"]:
        if b["all_paths_to_scope"]:
            assert b["energy_source"]["medium"], f'{b["boundary_id"]} 介质为空'
            assert b["energy_source"]["line_numbers"]


def test_residual_energy_is_not_an_empty_array(merged_ctx):
    """空数组会被读成"已评估、无残余能量"。工具算不了就必须明说算不了。"""
    topo, rules = merged_ctx
    d = Plan(topo, rules, topo.find_by_tag("P4712")).to_dict()
    assert d["residual_energy"]["assessed"] is False
    assert d["residual_energy"]["why"]
    assert d["restoration_sequence"]["generated"] is False
    assert d["restoration_sequence"]["why"]


def test_how_to_read_forbids_declaring_completeness(merged_ctx):
    """给模型的硬约束：不得因为文件没提某项风险，就宣布方案完整。"""
    topo, rules = merged_ctx
    h = Plan(topo, rules, topo.find_by_tag("P4712")).to_dict()["how_to_read"]
    rules_text = " ".join(h["rules_for_reviewers"])
    assert "不得" in rules_text and "完整" in rules_text
    assert any("topology" in r for r in h["rules_for_reviewers"]), "要求模型自行重算"
    # 没算的事必须逐条列出，不能只说"仅供参考"
    not_verified = " ".join(h["not_verified_by_tool"])
    for must in ("跨页", "电气", "残余能量"):
        assert must in not_verified


def test_json_alone_is_enough_to_recompute_coverage(merged_ctx):
    """证据层的验收条件：只拿 JSON，不碰任何 Python 对象，能独立重算出同样的覆盖结论。

    这正是"把作业票上 AI 读不了的手绘附图，换成模型能读的隔离记录"的意义——
    模型必须能**不信本文件的结论**，自己在 topology 上重算一遍。做不到这一点，
    boundary_analysis 里的 covered 就只是一句无法复核的断言。
    """
    import json as _json

    import networkx as _nx

    topo, rules = merged_ctx
    plan = Plan(topo, rules, topo.find_by_tag("P4712"))
    pump = plan.scope[0]
    for i, nb in enumerate(topo.graph.neighbors(pump), 1):     # 堵死泵的接管
        plan.add_point(Point(point_id=f"IP-B{i}", method="spectacle_blind",
                             origin="manual", edge=(pump, nb), method_detail={}))
    plan.add_point(Point(point_id="IP-V", method="single_valve", origin="manual",
                         node_uuid=next(iter(topo.isolatable_nodes())), method_detail={}))

    d = _json.loads(_json.dumps(plan.to_dict(), ensure_ascii=False))   # 只剩 JSON

    g = _nx.Graph()
    for n in d["topology"]["nodes"]:
        g.add_node(n["proteus_id"])
    for e in d["topology"]["edges"]:
        g.add_edge(e["from"], e["to"])

    for p in d["isolation_points"]:                 # 按各点声明的 cuts 施加切断
        if p["cuts"] == "node" and p["ref"]["proteus_id"] in g:
            g.remove_node(p["ref"]["proteus_id"])
        elif p["cuts"] == "edge" and p["ref"]["edge"]:
            a, b = p["ref"]["edge"]
            if g.has_edge(a, b):
                g.remove_edge(a, b)

    scope = [o["proteus_id"] for o in d["scope"]["target_objects"] if o["proteus_id"] in g]
    for b in d["boundary_analysis"]:
        src = b["energy_source"]["proteus_id"]
        reachable = (src in g and scope
                     and any(_nx.has_path(g, src, s) for s in scope))
        assert bool(reachable) is not b["covered"], (
            f'{b["boundary_id"]} 自行重算的结果与文件里的 covered={b["covered"]} 不一致')

    assert any(b["covered"] for b in d["boundary_analysis"]), "这个用例本该切断些什么"


def test_unclassified_valve_on_path_is_not_reported_as_no_valve(plan, ctx):
    """规则集没表过态的对象挡在路上时，问题是"该补规则集"，不是"路上没阀，只能插盲板"——
    这两者建议的动作完全不同，报错了会把工程师引去做错误的事（此前两种情况都报成
    no_isolation_available，未分类对象被悄悄当成"路上什么都没有"）。"""
    from eip.isolation import Boundary
    topo, _ = ctx
    uuid = next(iter(topo.nodes))
    plan.boundaries = [Boundary(
        boundary_id="BX", source_uuid=uuid, source_class="Tank", source_label="X",
        source_type="test", note="", path=[uuid], isolatable_by_valves=False)]
    orig = topo.unclassified_node_uuids
    topo.unclassified_node_uuids = lambda: {uuid}
    try:
        issues = plan.unresolved_issues()
    finally:
        topo.unclassified_node_uuids = orig
    assert issues and issues[0]["kind"] == "unclassified_component_on_path"


def test_every_label_in_the_pdf_uses_a_font_with_chinese_in_it():
    """底图的文字写着 Arial，svglib 不做回退，标题栏的中文全成方块。"""
    from eip import render

    if not render._ensure_cjk_font():
        pytest.skip("这台机器没有中日韩字体（Linux 上装 fonts-wqy-zenhei 或 Noto CJK）")
    out = render._for_svglib('<svg><text x="1" font-family="Arial" '
                             'font-weight="bold">甲醇</text><text y="2">罐</text></svg>')
    assert "Arial" not in out and "font-weight" not in out
    assert out.count(f'font-family="{render.CJK_FONT}"') == 2


def test_the_overlay_writes_its_own_words_in_english_for_an_english_page(plan):
    """The legend and the "not isolated" marks are the tool's words; on an
    English page or export they are English. The drawing underneath is not touched."""
    from eip.render import build_svg
    zh, en = build_svg(plan), build_svg(plan, lang="en")
    assert "工艺隔离点" in zh and "未隔离" in zh
    assert "Process isolation point" in en and "Not isolated" in en
    assert "工艺隔离点" not in en and "未隔离" not in en
