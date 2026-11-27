#!/usr/bin/env python
"""端到端演示：生成方案 -> 人工补措施 -> 重算 -> 导出图/清单/JSON。

演示的是 §2.6 的核心回路：算法给候选，人设措施，工具重算完整性。
"""
from pathlib import Path

from eip.dexpi_io import load_drawing
from eip.exporter import write_xlsx
from eip.plan import Plan, Point
from eip.render import write_pdf, write_svg
from eip.rules import load_rules
from eip.topology import Topology
from eip import SAMPLE_C01

XML = str(SAMPLE_C01)


def main() -> None:
    Path("out").mkdir(exist_ok=True)
    drawing = load_drawing(XML, "C01V04")
    rules = load_rules()
    topo = Topology(drawing, rules)
    plan = Plan(topo, rules, topo.find_by_tag("P4712"),
                title="P4712 泵检修隔离方案", plan_id="ISO-2026-0001")

    print(f"图纸 {drawing.drawing_no}  拓扑 {topo.graph.number_of_nodes()} 节点 / "
          f"{topo.graph.number_of_edges()} 边  坐标覆盖 "
          f"{sum(1 for n in topo.nodes.values() if n.xy_svg)}/{len(topo.nodes)}")

    def strongest(placement: str) -> str:
        """按规则集挑最强的一种措施——等级 rank 越小越强；无分级则取第一个。"""
        cands = [m for m in rules.methods
                 if m.get("placement") == placement and m.get("domain") == "process"]
        cats = rules.categories
        return min(cands,
                   key=lambda m: cats.get(m.get("category"), {}).get("rank", 99))["id"]

    def fill(method: str, **overrides) -> dict:
        """按该措施的必填项生成占位值——演示判别式联合：措施定了，字段跟着定。"""
        detail = {}
        for f in (rules.method(method) or {}).get("fields", []):
            if not f.get("required"):
                continue
            detail[f["key"]] = overrides.get(f["key"]) or f.get("default") or (
                f["options"][0] if f["type"] == "select" else
                8 if f["type"] == "number" else "（待填）")
        return detail

    unresolvable = plan.seed_from_algorithm()
    print(f"\n[1] 算法给出 {len(plan.points)} 个候选隔离点")
    for issue in plan.unresolved_issues():
        print(f"    [{issue['kind']}] {issue['issue_id']} {issue['detail'][:60]}…")
    cv = topo.control_valve_nodes()
    if cv:
        print(f"    （图中 {len(cv)} 个控制阀已按规则集策略排除："
              f"{'、'.join(sorted(topo.nodes[u].label() for u in cv))}）")

    node_method = strongest("node")
    for pt in plan.points:
        plan.update_point(pt.point_id, method=node_method,
                          method_detail=fill(node_method,
                                             valve_tag=pt.tag or pt.proteus_id,
                                             valve1_tag=pt.tag or pt.proteus_id))

    edge_method = strongest("edge")
    cat = rules.category_of(edge_method)
    print(f"\n[2] 工艺侧无可用阻断阀，在泵进出口法兰施加"
          f"{rules.method(edge_method)['label']}"
          + (f"（{cat['roman']} 级 {cat['label'].split()[0]}）" if cat else ""))
    pump = plan.scope[0]
    for k, nb in enumerate(topo.graph.neighbors(pump), 1):
        side = "进口" if k == 1 else "出口"
        plan.add_point(Point(
            point_id=f"IP-B{k}", method=edge_method, origin="manual", domain="process",
            component_type="Flange", edge=(pump, nb), drawing_no=drawing.drawing_no,
            tag=f"P4712 {side}法兰",
            method_detail=fill(edge_method,
                               location=f"P4712 {side}短节法兰",
                               spade_location=f"P4712 {side}短节法兰",
                               medium="烃类", dn="DN50", pn="PN40", material="1.4404"),
            reason=f"工艺侧可用阻断阀均为控制阀，不可作主隔离；在泵{side}法兰施加物理隔离",
            confidence="high"))
        covered = sum(1 for b in plan.boundaries if b.covered)
        print(f"    第 {k} 处施加后：{covered}/{len(plan.boundaries)} 条边界已切断")

    plan.add_point(Point(
        point_id="IP-E1", method="electrical", origin="manual", domain="electrical",
        component_type="CircuitBreaker", tag="MCC-12 / QF-4712",
        method_detail=fill("electrical", switchgear_no="MCC-12", breaker_no="QF-4712"),
        reason="P4712 电机电源隔离（人工录入，本工具不计算电气拓扑）"))

    print("\n[3] 最终状态")
    for b in plan.boundaries:
        c = plan.boundary_category(b)
        print(f"    {b.boundary_id} {b.source_label:30s} "
              f"{'已切断' if b.covered else '未切断'}  "
              f"{(c['roman'] + ' 级') if c else '—':6s} 必需点 {b.handled_by or '—'}")
    for pt in plan.points:
        print(f"    {pt.point_id} {(pt.tag or pt.proteus_id or ''):26s} "
              f"{(rules.method(pt.method) or {}).get('label',''):22s} {pt.necessity}")

    w = plan.weakest_category()
    if w:
        print(f"\n    全方案隔离等级（取最弱边界）：{w['roman']} {w['label']}")
    level, reasons = plan.confidence()
    print(f"    阻断项：{[i['issue_id'] for i in plan.unresolved_issues()] or '无'}")
    print(f"    方案置信度：{level}" + (f"（{'；'.join(reasons)}）" if reasons else ""))
    for x in plan.required_permits():
        print(f"    还需办理：{x['permit']}（{'、'.join(x['point_ids'])}）")
    for v in plan.validation_errors():
        print(f"    [{v['severity']}] {v.get('point_id','')} {v['detail'][:66]}")

    print("\n[4] 导出")
    for path in (plan.save("out/plan.json"), write_svg(plan, "out/plan.svg"),
                 write_pdf(plan, "out/plan.pdf"), write_xlsx(plan, "out/隔离清单.xlsx")):
        print(f"    {path}  {Path(path).stat().st_size:,} B")


if __name__ == "__main__":
    main()
