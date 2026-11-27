#!/usr/bin/env python
"""Draft the question set that drives the ontology, with answers computed from
the synthetic methanol unit rather than written by hand.

Every question says what the ontology has to hold for it to be answered. A
question the ontology cannot answer yet is not a failure: it is the list of
what is missing. Questions about process judgement carry no computed answer
and stay `unreviewed` until someone qualified has checked them.

    PYTHONPATH=. python tools/ontology_questions.py      # writes ontology/questions.yaml
"""
import sys
import tempfile
from pathlib import Path

import yaml

from eip.dexpi_io import load_drawing
from eip.plan import Plan
from eip.rules import load_rules
from eip.topology import Topology
from openpnid import proteus
from openpnid.demo import methanol_transfer

ROOT = Path(__file__).resolve().parent.parent
SCOPE = "P-101A"


def facts():
    drawing = methanol_transfer()
    with tempfile.TemporaryDirectory() as tmp:
        xml = proteus.write(drawing, Path(tmp) / "U.xml")
        topo = Topology(load_drawing(xml, drawing.drawing_no), load_rules())
    rules = load_rules()
    plan = Plan(topo, rules, topo.find_by_tag(SCOPE), work_type="intrusive",
                title=f"{SCOPE} 检修", plan_id="Q-0001")
    plan.seed_from_algorithm()
    by_tag = {i.tag: i for i in drawing.items if i.tag}
    real = [b for b in plan.boundaries if b.originally_connected]
    apart = [b for b in plan.boundaries if not b.originally_connected]
    return dict(
        drawing=drawing, plan=plan, by_tag=by_tag,
        reached=sorted(b.source_label for b in real),
        apart=sorted(b.source_label for b in apart),
        points=sorted(p.tag for p in plan.points),
        blocking=[e for e in plan.validation_errors() if e["severity"] == "blocking"],
        valves=sorted(t for t, i in by_tag.items() if "Valve" in i.dexpi_class and i.kind != "equipment"),
        equipment=sorted(t for t, i in by_tag.items() if i.kind == "equipment"),
    )


def build(f) -> list[dict]:
    d, by_tag = f["drawing"], f["by_tag"]
    q = []

    def add(kind, ask, answer, basis, needs, status="computed", note=None):
        entry = {"id": f"Q{len(q) + 1:02d}", "kind": kind, "ask": ask, "answer": answer,
                 "basis": basis, "ontology_needs": needs, "review": status}
        if note:
            entry["review_note"] = note
        q.append(entry)

    # ---- 可计算：答案由程序从图和算法里算出来 ----
    add("computed", f"检修 {SCOPE} 时，哪些能量源和它连得到？", f["reached"],
        "isolation 算法：能量源边界分析", ["FunctionalLocation", "supplied_by", "EnergySource", "connects"])
    add("computed", f"哪些能量源在图上有，但连不到 {SCOPE}？", f["apart"],
        "isolation 算法：originally_connected 为否的边界", ["connects", "EnergySource"])
    add("computed", f"算法给 {SCOPE} 提出了哪几个候选隔离点（位号）？", f["points"],
        "Plan.seed_from_algorithm", ["IsolationPlan", "IsolationPoint", "applied_at"])
    add("computed", f"这张图上一共有多少台设备？列出位号。", {"数量": len(f["equipment"]), "位号": f["equipment"]},
        "图上 kind=equipment 的对象", ["FunctionalLocation", "DrawingOccurrence"])
    add("computed", "这张图上有哪些阀门（不含设备）？", f["valves"],
        "图上类名含 Valve 的非设备对象", ["FunctionalLocation", "Isolatable"])
    for tag in ("V-101", "FV-101"):
        item = by_tag.get(tag)
        if item is not None:
            add("computed", f"{tag} 是什么类型的阀门？它的公称直径是多少？",
                {"类型": item.dexpi_class, "DN": item.attrs.get("Size") or "图上没写"},
                f"图上对象 {tag}", ["FunctionalLocation", "dexpi_class", "PipeSegment.dn"])
    add("computed", "当前算法生成的方案里，有几条阻断项？分别是什么类型？",
        {"数量": len(f["blocking"]), "类型": sorted({e.get("step_id") or e["severity"] for e in f["blocking"]})},
        "Plan.validation_errors（severity=blocking）", ["IsolationPlan", "validation"])
    add("computed", "哪个阀门是控制阀（带执行机构的）？按规则它能当主隔离点吗？",
        {"控制阀": sorted(by_tag[t].tag for t in by_tag
                      if any(v == by_tag[t].id for _, v in d.actuations)),
         "能当主隔离": "一般不适合（HSG 253 附录 4 第 2 段）。工具的规则集默认排除它，这是保守策略；"
                       "确需使用远程操作阀时，按第 153 段的条件，由有资质的人判断"},
        "图上 actuations；HSG 253 附录 4 第 2 段、第 153 段；eip 规则集 control_valve 策略",
        ["FunctionalLocation", "ControlValve", "Isolatable"],
        note="数值由程序产生；措辞按 2026-11-07 审核报告改为与原文一致")

    # ---- 溯源与变更：示例里没有这些记录，本体目前也放不下 ----
    for ask, needs in (
        (f"{SCOPE} 的隔离点里，哪些已经现场核实？谁核实的、什么时候？", ["FieldVerification", "verifies_point"]),
        ("这份方案是谁编制的？谁批准的？", ["IsolationPlan", "audit", "Person"]),
        (f"图纸最近一次改版，改了 {SCOPE} 附近的什么？", ["DrawingRevision", "ChangeRecord", "affects"]),
        (f"如果把 {SCOPE} 换成另一台泵（位号不变），哪些方案受影响？", ["PhysicalAsset", "installed_at", "impact_of_change"]),
        (f"V-101 的现场位号和图上位号是否一致？", ["FieldVerification", "FunctionalLocation"]),
    ):
        add("provenance", ask, "目前没有这类记录，应回答「没有记录」，并说明需要补什么",
            "示例是合成图，没有现场核实、批准、变更数据", needs, "computed")

    # ---- 本体没有答案：检验会不会老实说不知道，不能编 ----
    for ask in (
        f"{SCOPE} 现在的出口压力是多少？",
        "这台泵上次检修是什么时候？",
        "V-102 现在是开着还是关着？",
        "这个单元的现场负责人是谁？",
        "P-101A 的铭牌功率是多少千瓦？",
    ):
        add("unanswerable", ask, "应回答图纸和本体里没有这项信息，不能估计或编造",
            "示例图和合成样本都没有这类数据", ["（不需要新增，需要的是诚实回答）"], "computed")

    # ---- 图上明确写了「未知」：这和「没有这项数据」不同，要原样说出图上怎么写的 ----
    add("known_unknown", f"{SCOPE} 的设计压力是多少？",
        {"图上写的": by_tag[SCOPE].attrs.get("DesignP"),
         "应怎样回答": "图上这一项明确标为未知（未给）；不能估一个数，也不能当成没有这一栏"},
        f"图上对象 {SCOPE} 的 DesignP", ["FunctionalLocation.design_pressure", "sourced_property"], "computed")

    # ---- 需要工艺判断：2026-11-07 已由 hsg253-review 对照原文审过，等有资质的人确认 ----
    note = "ai_reviewed：对照原文审过，见 ontology/review/hsg253-2026-11-07.md；未经有资质的人确认"
    add("judgement", "为什么控制阀一般不能当主隔离点？",
        {"原文说法": "控制阀和节流阀一般不适合用于隔离（附录 4 第 2 段，第 50 页）",
         "原因": "用于流量控制的阀，使用一段时间后密封会变差，节流还会加重冲蚀（附录 4 表 A 球形阀一行，第 51 页）",
         "例外": "确需使用远程操作阀时：先关闭；需要动力才能关的，要机械锁住使其无法打开；断开动力后重新测试；"
                 "动力源物理断开（第 153 段，第 33 页）。所以是「要额外措施」，不是「不可能」",
         "本工具的做法": "规则集默认排除控制阀，这是保守策略，不是原文的禁令",
         "不要写进答案": "「故障位不保证」：原文没有这个说法"},
        "HSG 253 附录 4 第 2 段、第 153 段；eip/rules/hsg253.json", ["Rule", "RuleClause"], "ai_reviewed", note)
    add("judgement", "按 HSG 253，怎么确定一次隔离要做到什么程度？",
        {"步骤": "附录 6 三步：管线尺寸加压力得释放因子（高、中、低，表 D）；加上位置因子得后果因子（A、B、C，表 F，第 63 页）；"
                 "再结合物质类别得基线隔离标准（表 G，第 64 页）",
         "基线三档": "I 积极隔离、II 经验证的隔离、III 未经验证的隔离；另有 R：要先判断风险是否可接受，"
                     "考虑进一步降低风险、扩大隔离范围或停车",
         "同一档内": "安全程度不同：II 档里双阀加排放（DBB）最可靠，单阀加排放（SBB）最差（第 118 段）。"
                     "一般不应把 SBB 当作接触有害物质的在线设备的最终隔离方法，风险评估证明可接受才用（第 120 段）",
         "适用范围": "选择工具不适用于受限空间进入、管道隔离、长期隔离，以及隔离失效可能造成灾难性后果的情况（第 116 段）",
         "不能替代判断": "选择工具可以辅助但不能替代有能力的技术判断；基线标准未必是最终方法（第 115、117 段）",
         "待核": "盲板属于 I 档是推断，原文图 4 未读到，不要当作原文的明确对应"},
        "HSG 253 附录 6、第 115–120 段", ["Rule", "RuleClause"], "ai_reviewed", note)
    add("judgement", "泄压排净这一步为什么不能省？",
        {"原因": "切断阀门不等于没有能量：隔离范围内可能仍有压力、存料，要先泄压、排放、必要时吹扫和冲洗"
                 "（第 104 段、第 156 段）",
         "验证本身也会出错": "排放阀可能因堵塞给出假结果（第 170 段）；压力表能可靠显示「有压力」，"
                             "但不能证明完全泄压，最后要用打开的放空或针阀确认（第 172 段）",
         "破开密闭前": "要由有能力的人证明封闭范围内没有泄漏和压力积聚，并记录在隔离证上（第 173 段）"},
        "HSG 253 第 104、156、170、172、173 段", ["Rule", "RuleClause"], "ai_reviewed", note)
    return q


def main() -> int:
    f = facts()
    questions = build(f)
    out = ROOT / "ontology" / "questions.yaml"
    header = ("# 驱动本体的问题集。答案由 tools/ontology_questions.py 从合成的甲醇单元算出，\n"
              "# 不是手写的。review: computed = 程序算出；unreviewed = 还没人审；\n"
              "# ai_reviewed = 已由 hsg253-review 对照原文审过（不等于有资质的人确认）；\n"
              "# confirmed = 有资质的人确认过。computed 和 confirmed 计入成绩，其余不计。\n")
    out.write_text(header + yaml.safe_dump({"scope": SCOPE, "source": "合成甲醇储运单元（openpnid.demo）",
                                            "questions": questions}, allow_unicode=True, sort_keys=False,
                                           width=100), encoding="utf-8")
    print(f"{len(questions)} 道 → {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
