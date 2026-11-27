#!/usr/bin/env python
"""隔离演示：从一张图到一份能交人审核的方案，再到图纸改版。

用的是甲醇储运单元（合成图，不是真实工况），检修离心泵 P-101A，要打开工艺系统。
方法按 HSG 253，见 docs/HSG253-方法论.html。

    PYTHONPATH=. python examples/isolation_demo.py

产物写入 out/isolation-demo/。
"""
from pathlib import Path

from eip.dexpi_io import load_drawing
from eip.exporter import write_xlsx
from eip.plan import Plan, Point
from eip.render import write_pdf, write_svg
from eip.rules import load_rules
from eip.topology import Topology
from openpnid import proteus, svg
from openpnid.demo import methanol_transfer
from openpnid.importer import load
from openpnid.quality import assess

OUT = Path("out/isolation-demo")
SCOPE = "P-101A"


def title(text: str) -> None:
    print(f"\n── {text}")


def fill(rules, method: str, **values) -> dict:
    """工程师在界面上填的值。规则集给了默认值的字段照默认值。"""
    detail = {}
    for f in (rules.method(method) or {}).get("fields", []):
        if f.get("required") and f.get("stage", "design") == "design":
            detail[f["key"]] = values.get(f["key"]) or f.get("default") or (
                f["options"][0] if f["type"] == "select" else "")
    return detail


# 这份演示的工况判断。真实方案里这些由工艺工程师负责。
# 甲醇有毒又易燃，表 C 第 1、2 类都算，取严的（附录 6 第 7 段）。
ASSESSMENT = {"substance_category": "1", "substance_category_2": "2",
              "pressure_bucket": "≤10 barg", "location_factor": "M"}
VALVE = dict(medium="甲醇", risk_note="这些阀只作拆管时的初始隔离（第 146 段）")
DISCONNECT = dict(medium="甲醇", length_mm="300", cap_method="盲法兰",
                  cap_spec="按管线等级", temp_isolation="已用阀门初始隔离")
RELEASE = {
    "depressurise": {"drain_point": "V-DA", "drain_dest": "密闭排放系统",
                     "criteria": "排放阀全开后无压无流，压力表回零并保持"},
    "stored_energy": {"sources": "泵腔及进出口管段存料",
                      "measures": "排净后确认无残液，联轴器盘车确认无转动"},
    "cool_down": {"required": "不需要（已评估）"},
    "purge": {"medium": "氮气", "method": "氮气吹扫，出口可燃气体低于规定值"},
    "verify_dead": {"point": "P-101A 电机接线端子",
                    "instrument": "合格验电器，使用前后在带电体上自检"},
    "try_start": {"method": "就地按启动按钮确认不能启动，随即将开关复位至停止"},
}


def report(plan: Plan) -> None:
    real = [b for b in plan.boundaries if b.originally_connected]
    print(f"   边界 {sum(1 for b in real if b.covered)}/{len(real)} 已切断")
    for issue in plan.unresolved_issues():
        print(f"   未决 [{issue['kind']}] {issue['detail'][:70]}")
    for error in plan.validation_errors():
        if error["severity"] == "blocking":
            print(f"   阻断 {error.get('point_id', '')} {error['detail'][:70]}")
    print(f"   设计完备：{plan.completeness()['design_complete']}")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)

    title("1 图纸：OpenPnID 画图并体检")
    drawing = methanol_transfer()
    xml = proteus.write(drawing, OUT / "rev0.xml")
    svg.write(drawing, OUT / "rev0.svg")
    print("  ", assess(drawing, profile="isolation").verdict)

    title("2 算法：找能量源，给候选隔离点")
    rules = load_rules()
    topo = Topology(load_drawing(xml, drawing.drawing_no), rules)
    plan = Plan(topo, rules, topo.find_by_tag(SCOPE), work_type="intrusive",
                title=f"{SCOPE} 泵检修隔离方案", plan_id="ISO-DEMO-0001")
    plan.seed_from_algorithm()
    apart = [b.source_label for b in plan.boundaries if not b.originally_connected]
    print("   连得到检修对象的能量源：", "、".join(
        b.source_label for b in plan.boundaries if b.originally_connected))
    print("   本来就连不到的（换热器另一腔）：", "、".join(apart))
    print("   候选点：", "、".join(p.tag for p in plan.points))
    report(plan)

    title("3 基线：附录 6 选择工具")
    for boundary in plan.boundaries:
        if boundary.originally_connected:
            plan.boundary_qra[boundary.boundary_id] = dict(ASSESSMENT)
    first = next(b for b in plan.boundaries if b.originally_connected)
    result = plan.boundary_requirement(first)
    print(f"   {first.source_label}：释放因子 {result['release_factor']}，"
          f"后果因子 {result['outcome_factor']}，基线 {result['code']}（{result['label']}）")
    print("   单阀是 III 级，低于基线，方案被拦下：")
    report(plan)

    title("4 工程师：在泵的法兰处拆管，补上电气隔离和能量释放")
    for point in plan.points:
        plan.update_point(point.point_id, method_detail=fill(
            rules, point.method, valve_tag=point.tag, **VALVE))
    pump = plan.scope[0]
    for k, neighbour in enumerate(topo.graph.neighbors(pump), 1):
        plan.add_point(Point(
            point_id="", method="physical_disconnection", origin="manual",
            component_type="Pipe", edge=(pump, neighbour), drawing_no=drawing.drawing_no,
            tag=f"{SCOPE} 第 {k} 处法兰",
            method_detail=fill(rules, "physical_disconnection",
                               location=f"{SCOPE} 第 {k} 处法兰", **DISCONNECT),
            reason="基线要求可靠隔离，优先物理断开（第 114 段）"))
    plan.add_point(Point(
        point_id="", method="electrical", origin="manual", domain="electrical",
        component_type="CircuitBreaker", tag="MCC-1 / QF-101A",
        method_detail=fill(rules, "electrical", equipment=f"{SCOPE} 电机",
                           switchgear_no="MCC-1", breaker_no="QF-101A", lock_device="挂锁"),
        reason=f"{SCOPE} 电机断电（人工录入，工具不算电气拓扑）"))
    plan.release_detail.update(RELEASE)
    report(plan)
    category = plan.weakest_category()
    if category:
        print(f"   全方案隔离等级（取最弱边界）：{category['roman']} {category['label']}")
    for permit in plan.required_permits():
        print(f"   还需办理：{permit['permit']}（{'、'.join(permit['point_ids'])}）")
    print(f"   留给现场填的字段：{plan.completeness()['execution_pending_count']} 项")
    print(f"   工具没验证的：{sorted({g['reason'] for g in plan.known_gaps()})}")
    print("   注意：V-DA 排净时打开，之后关闭并锁定（第 179 段）。"
          "工具还不懂这个先后，由工程师定")

    title("5 导出：交人审核的方案")
    for path in (plan.save(OUT / "方案.json"), write_svg(plan, OUT / "方案.svg"),
                 write_pdf(plan, OUT / "方案.pdf"), write_xlsx(plan, OUT / "隔离清单.xlsx")):
        print(f"   {path}")

    title("6 改版：V-REC 换成一台新阀，新阀沿用同一个 ID")
    revised, _ = load(xml)
    old = revised.get("V-REC")
    ends = [(p.from_item, p.from_port, p.to_item, p.to_port)
            for p in revised.pipes if old.id in (p.from_item, p.to_item)]
    revised.remove(old.id)
    new = revised.place("BallValve", old.x, old.y, tag="V-REC", item_id=old.id)
    for port, (a, a_port, b, b_port) in zip(new.ports, ends):
        revised.connect(a, port.name if a == old.id else a_port,
                        b, port.name if b == old.id else b_port)
    rev1 = proteus.write(revised, OUT / "rev1.xml")

    fresh = Topology(load_drawing(rev1, drawing.drawing_no), rules)
    again = Plan.load(OUT / "方案.json", fresh, rules)
    for warning in again.load_warnings:
        print(f"   [{warning['severity']}] {warning['kind']}：{warning['detail'][:64]}")
    print(f"   设计完备：{again.completeness()['design_complete']}")


if __name__ == "__main__":
    main()
