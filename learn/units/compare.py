"""单元：先自己选，再和算法对比（阶段三 能量隔离，整条路的落点）。

甲醇输送样本图，检修泵 P-101A。每题红圈里一个阀，问要不要关；答完看算法（`eip` 的最小割）怎么选，
讲解按算法给出的边界逐条说明：它切断的是哪个能量源的通路，或者为什么没选它。
算法方案是参考，不是标准答案：页面和讲解都这样说。

这是学习模块里唯一用到隔离模块的单元。用的是样本图，算出的方案只留在这一题里，不进工作数据。
"""
from __future__ import annotations

import tempfile
import re
from functools import lru_cache
from pathlib import Path

from openpnid import demo, proteus
from openpnid.svg import dumps

from .common import REVIEW, UNSURE_OPTION
from .overlay import crop_at, note

SCOPE = "P-101A"
VALVES = ["V-102", "V-101", "CV-101", "V-REC", "V-103", "V-DA"]
CLOSE, LEAVE = "close", "leave"
NAMES = {CLOSE: "要关", LEAVE: "不用关"}

COMPARE_CONCEPTS = [
    {"title": "自己先选",
     "body": "要检修泵 P-101A，得把它和所有能量源断开：储罐的液位压头、另一台泵的出口压力、下游可能倒灌的物料、"
             "氮气、排放管……每一题红圈里一个阀，先自己判断要不要关，再看算法的方案。"
             "判断时用前面学的：顺着管线找出 P-101A 和每个能量源之间的通路，在每条通路上找一个能隔离的阀。"},
    {"title": "算法怎么选",
     "body": "本工具的算法在图上找「最少要关几个阀，才能切断所有通路」（最小割），止回阀、安全阀这些按规则集不算隔离阀，"
             "调节阀按规则集排除。它给的是最少的阀，默认按最弱的单阀（III 档）标，能不能做到更高的档要工程师确认："
             "本工具不替工程师把方案说得比验证过的更好。"},
    {"title": "算法方案是参考，不是标准答案",
     "body": "算法只看图上的连接。图和现场是否一致、阀能不能锁、要不要加盲板、受限空间、物料危险性，它都不知道；"
             "HSG 253 第 115 段说选择工具不能替代有能力的人的技术判断，算法也一样。"
             "和算法不一样，不一定是你错了：多关一个阀做成双阀，往往更稳妥（HSG 253 Figure 4，第 26 页）。"
             "真实的隔离方案必须由有资质的人审批。"},
]


@lru_cache(maxsize=1)
def _solve():
    from eip.dexpi_io import load_drawing
    from eip.plan import Plan
    from eip.rules import load_rules
    from eip.topology import Topology

    d = demo.methanol_transfer()
    rules = load_rules()
    with tempfile.TemporaryDirectory() as tmp:
        xml = Path(tmp) / "methanol.xml"
        proteus.write(d, xml)
        topo = Topology(load_drawing(xml, d.drawing_no), rules)
    plan = Plan(topo, rules, topo.find_by_tag(SCOPE))
    plan.seed_from_algorithm()
    return d, topo, plan, rules


def verdicts() -> dict[str, dict]:
    """For each valve: whether the algorithm closes it, and why, in terms of the plan's boundaries."""
    d, topo, plan, rules = _solve()
    point_of = {p.tag: p.point_id for p in plan.points}
    tag_of = {p.point_id: p.tag for p in plan.points}
    label = {u: n.label() for u, n in topo.nodes.items()}

    def plain(names):                  # E-101[N1+N2] 是算法给换热器一侧起的名字，讲解里只写设备
        return sorted({re.sub(r"\[.*?\]", "", n) for n in names})
    out = {}
    for tag in VALVES:
        uuid = topo.find_by_tag(tag)[0]
        cls = topo.nodes[uuid].dexpi_class
        on = [b for b in plan.boundaries if b.originally_connected and any(uuid in path for path in b.paths)]
        if tag in point_of:
            pid = point_of[tag]
            # 本来就连通、且撤掉这个点就重新连通的边界（handled_by），不算本来就不通的
            needs = [b for b in plan.boundaries if b.originally_connected and pid in b.handled_by]
            partners = sorted({tag_of[q] for b in needs for q in b.handled_by if q != pid})
            out[tag] = {"answer": CLOSE, "sources": plain(b.source_label for b in needs), "partners": partners}
        else:
            reason = ("not_isolatable" if cls in rules.raw.get("not_isolatable_classes", [])
                      else "covered" if on else "off_path")
            cutters = sorted({label[topo.find_by_tag(t)[0]] for t in point_of
                              if any(topo.find_by_tag(t)[0] in path for b in on for path in b.paths)})
            out[tag] = {"answer": LEAVE, "reason": reason, "sources": plain(b.source_label for b in on),
                        "cutters": cutters, "class": cls}
    return out


def build() -> dict:
    d, topo, plan, _ = _solve()
    svg, full = dumps(d), (float(d.width), float(d.height))
    by_tag = {i.tag: i for i in d.items if i.tag}
    pump = by_tag[SCOPE]
    chosen = "、".join(p.tag for p in plan.points)
    v = verdicts()
    items = []
    for n, tag in enumerate(VALVES):
        it = by_tag[tag]
        got = v[tag]
        if got["answer"] == CLOSE:
            why = (f"算法的方案里有 {tag}。"
                   + (f"它和 {'、'.join(got['partners'])} 一起，" if got["partners"] else "关上它，")
                   + f"切断 P-101A 和 {'、'.join(got['sources'])} 之间的通路，少了它这些通路就又通了。"
                   f"算法给出的整套方案是关 {chosen}，每个都按单阀（III 档）标，要不要升级由工程师定。")
        elif got["reason"] == "not_isolatable":
            why = (f"{tag} 是止回阀（{got['class']}）。规则集把止回阀列为不能隔离的阀：HSG 253 表 A（第 51 页）"
                   "没有把普通止回阀列为可用的隔离阀，它只防倒流，关不严也锁不住。所以算法不选它，"
                   f"这条通路靠它下游的阀来切断。算法的方案是关 {chosen}。")
        elif got["reason"] == "covered":
            why = (f"{tag} 在 P-101A 和 {'、'.join(got['sources'])} 之间的通路上，但算法没选它："
                   f"这条通路已经被 {'、'.join(got['cutters'])} 切断了，算法只给最少的阀。"
                   "不过，你选了它也不算错：再关上它，这条路上就是两个阀，HSG 253 Figure 4（第 26 页）说，"
                   "条件允许时应用双阀而不是单阀。")
        else:
            why = f"{tag} 不在 P-101A 和任何能量源之间的通路上，关不关都不影响这次隔离。算法的方案是关 {chosen}。"
        keys = [CLOSE, LEAVE] if n % 2 == 0 else [LEAVE, CLOSE]
        # 窗口从罐出口阀到泵出口阀，所有题用同一块，只换红圈；宽而矮，字才看得清
        pic = crop_at(svg, full, (230.0, pump.y - 21), (it.x, it.y), (290.0, 138.0), 6.0)   # 包住 V-101（y=222）到泵，顶上留条件框
        pic = note(pic, [f"要检修泵 {SCOPE}。红圈里的阀要不要关？先自己判断，再看算法的方案。"], 60)
        items.append({"id": f"x{n + 1}", "kind": got["answer"] if got["answer"] == CLOSE else got["reason"],
                      "answer": got["answer"], "at": (it.x, it.y), "tag": tag, "concepts": ["isolation.compare"],
                      "options": [{"key": k, "label": NAMES[k]} for k in keys] + [UNSURE_OPTION], "why": why,
                      "svg": pic})
    return {"id": "compare", "title": "先自己选，再和算法对比", "review": REVIEW, "concepts": COMPARE_CONCEPTS,
            "question": f"要检修泵 {SCOPE}，红圈里的阀要不要关？（和本工具算法的方案对比；算法方案是参考，不是标准答案）",
            "options": None, "labels": NAMES,
            "kinds": {CLOSE: "算法要关的阀", "covered": "通路已被别的阀切断", "not_isolatable": "止回阀",
                      "off_path": "不在通路上"},
            "takeaway": "隔离点要切断检修对象和每个能量源之间的每一条通路；止回阀不算。算法给的是最少的阀，"
                        "多关一个做成双阀往往更稳妥。算法方案是参考，真实方案由有资质的人审批。",
            "allright": "全部和算法一致。记住：一致不等于对，算法只看图，现场和风险要由有资质的人判断。",
            "items": items}
