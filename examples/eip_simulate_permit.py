#!/usr/bin/env python
"""模拟一份填好的隔离清单：C01 的 T4750 储罐清罐检修。

选 T4750 是因为它是 C01 里连接最多的设备（5 个接管），且工艺侧
一条能量源都无法靠阀门隔断——通往各源的阻断阀全是控制阀，
按规则集不可作主隔离。进罐属受限空间作业，实践上本就要求可靠隔断，
所以全部改用插盲板，这与现场做法一致。

管径、介质代号、管道等级全部取自图纸本身，不是编的。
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

# 介质代号 -> 名称（取自图纸 fluidCode）
FLUID = {"MNc": "烃类气相", "MNb": "烃类液相", "QSa": "蒸汽", "QSb": "蒸汽冷凝液",
         "WKa": "冷却水上水", "WKb": "冷却水回水"}
TEAM = {"impl": "王建国", "veri": "李志强", "guard": "赵海波"}


def main() -> None:
    Path("out").mkdir(exist_ok=True)
    rules = load_rules()
    drawing = load_drawing(XML, "C01V04")
    topo = Topology(drawing, rules)

    tank = topo.find_by_tag("T4750")[0]
    plan = Plan(topo, rules, [tank], plan_id="ISO-2026-0042",
                title="T4750 储罐清罐检修 能量隔离方案")
    plan.status = "in_review"

    unresolvable = plan.seed_from_algorithm()
    print(f"检修范围：T4750（{topo.graph.degree(tank)} 个工艺接管）")
    print(f"[1] 算法候选：{len(plan.points)} 个阀门隔离点"
          + (f"，另有 {len(unresolvable)} 个能量源无法用阀门隔断" if unresolvable else ""))
    if plan.points:
        w = plan.weakest_category()
        print(f"    若采纳，全方案隔离等级为 {w['roman']} {w['label']}")
    print("[2] 工程师判断：进罐属受限空间作业，须升级为 I 级正压隔离——"
          "撤下算法的阀门点，四个工艺接管全部插盲板\n")

    # 撤下算法候选：受限空间作业不接受阀门隔离
    for computed in [p.point_id for p in plan.points if p.origin == "computed"]:
        plan.remove_point(computed)

    # 逐个接管插盲板。管径、介质、管道等级取自图纸
    seq = 0
    for nb in topo.graph.neighbors(tank):
        edge_data = topo.graph.get_edge_data(tank, nb) or {}
        dn = (edge_data.get("nominalDiameterRepresentation") or "").replace(" ", "")
        fluid = edge_data.get("fluidCode")
        if not dn:
            continue                      # 仪表接点，无管道数据，不插盲板
        seq += 1
        nozzle = f"N{seq}"
        plan.add_point(Point(
            point_id="", method="dbb_and_spade", origin="manual", domain="process",
            component_type="Flange", edge=(tank, nb), drawing_no=drawing.drawing_no,
            tag=f"T4750 {nozzle} 接管法兰",
            method_detail={
                "spade_location": f"T4750 {nozzle} 出口第一道法兰 / 管线 "
                                  f"{fluid} 47{120 + seq} {edge_data.get('pipingClassCode')} "
                                  f"{dn.replace('DN', '')}",
                "valve1_tag": f"{topo.nodes[nb].proteus_id}（第一道）",
                "valve2_tag": "现场第二道手阀（详见管线图）",
                "bleed_tag": f"BD-47{120 + seq}",
                "bleed_dest": "就地接软管排至废液桶，回收至污油罐",
                "medium": FLUID.get(fluid, fluid or "—"),
                "temperature": "常温（停车后自然冷却至 40 ℃ 以下）",
                "pressure": "0（泄压至常压并经排放阀确认）",
                "dn": dn,
                "pn": "PN40",
                "material": "S31603（与管道等级 75HB13 相容）",
                "thickness_mm": 8 if dn == "DN80" else 6,
                "gasket": f"缠绕垫 {dn} PN40 石墨 + 316L 内外环",
                # —— 执行阶段 ——
                "permit_no_install": f"MB-2026-{40 + seq:04d}",
                "blind_no": f"BL-T4750-{seq:02d}",
                "lock_no": f"LK-2026-{60 + seq:03d}",
                "tag_no": f"TAG-2026-{60 + seq:03d}",
                "guardian": TEAM["guard"],
                "implemented_by": TEAM["impl"],
                "implemented_at": "2026-09-18 08:40",
                "verified_by": TEAM["veri"],
                "verified_at": "2026-09-18 09:15",
                "verify_result": "盲板已到位，垫片规格相符，螺栓紧固合格；开排放阀确认无压无流",
            },
            reason=f"T4750 {nozzle} 通往{FLUID.get(fluid, fluid)}系统；"
                   "该通路上的阻断阀为控制阀，不可作主隔离，改用插板实现正压隔离",
            confidence="high", field_verified=True))

    # 电气：搅拌器
    plan.add_point(Point(
        point_id="", method="electrical", origin="manual", domain="electrical",
        component_type="CircuitBreaker", tag="T4750 搅拌器 M-4750",
        method_detail={
            "equipment": "T4750 搅拌器 M-4750（22 kW）",
            "switchgear_no": "MCC-12",
            "breaker_no": "QF-4750",
            "action": "抽出小车",
            "lock_no": "LK-2026-070",
            "implemented_by": "电气 陈立新",
            "implemented_at": "2026-09-18 08:10",
            "verified_by": "电气 周明",
            "verified_at": "2026-09-18 08:25",
            "verify_result": "小车已抽出并上锁挂签，验电笔确认三相无电",
        },
        reason="进罐作业前须切断搅拌器电源（人工录入，本工具不计算电气拓扑）",
        confidence="high", field_verified=True))

    print("隔离点：")
    for p in plan.points:
        cat = rules.category_of(p.method)
        print(f"  {p.point_id:8s} {(p.tag or ''):22s} "
              f"{(rules.method(p.method) or {}).get('label', ''):18s} "
              f"{cat['roman'] if cat else '—':>3s} 级  {p.necessity}")

    print("\n能量源边界：")
    for b in plan.boundaries:
        c = plan.boundary_category(b)
        print(f"  {b.boundary_id} {b.source_label:30s} "
              f"{'已切断' if b.covered else '未切断'}  "
              f"{(c['roman'] + ' 级') if c else '—':6s} {b.handled_by or ''}")

    w = plan.weakest_category()
    c = plan.completeness()
    print(f"\n全方案隔离等级：{w['roman']} {w['label']}" if w else "")
    print(f"阻断项：{[i['issue_id'] for i in plan.unresolved_issues()] or '无'}")
    print(f"设计完备：{c['design_complete']}  执行阶段待填：{c['execution_pending_count']}")
    print("\n作业票：")
    for x in plan.required_permits():
        nums = "、".join(f"{k}={v or '待办'}" for k, v in x["numbers"].items())
        print(f"  {x['permit']}：{nums}")

    for path in (plan.save("out/隔离方案-T4750.json"),
                 write_svg(plan, "out/隔离方案-T4750.svg"),
                 write_pdf(plan, "out/隔离方案-T4750.pdf"),
                 write_xlsx(plan, "out/隔离清单-T4750.xlsx")):
        print(f"\n  {path}  {Path(path).stat().st_size:,} B")


if __name__ == "__main__":
    main()
