"""单元：读一张没见过的图（阶段二的检验）。

前面的单元几乎都用精馏样本图；这里换成甲醇输送样本图，整张来读：几台泵、两台泵什么关系、主物料去哪、
泵出口那一路回流去哪、换热器另一侧走什么、有几个控制回路。答案都由程序从模型算出，
测试拿样本图自己的说明（`examples/PROCESS.md`）再对一遍。
"""
from __future__ import annotations

from openpnid import demo
from openpnid.svg import dumps

from .common import REVIEW, UNSURE_OPTION
from .flow import _downstream
from .overlay import crop_at, note

WHOLE_CONCEPTS = [
    {"title": "这一单元是检验",
     "body": "前面每个单元只练一样本事，而且用的几乎都是同一张精馏图。这一单元换一张你没读过的图（甲醇输送），"
             "每题看它的一块，"
             "把前面学的串起来用：先看有哪些设备，再顺着物料走，找出控制回路和旁路。能答出来，才算会读图了。"},
    {"title": "读一张新图的顺序",
     "body": "认设备（几台、什么类）→ 顺着物料走主线（从哪来、到哪去）→ 找分叉和汇合（并联的泵、回流）→ "
             "看换热器两侧各走什么 → 找控制回路（虚线信号线接到哪个阀）。"},
    {"title": "答完再进阶段三",
     "body": "阶段三学能量隔离，第一件事就是在图上找出检修对象和所有能量源之间的通路。"
             "这一单元答不出来的地方，回到对应的单元再练。"},
]


def build() -> dict:
    d = demo.methanol_transfer()
    svg, full = dumps(d), (float(d.width), float(d.height))
    by_tag = {i.tag: i for i in d.items if i.tag}
    tag_of = {i.id: i.tag or i.id for i in d.items}
    items = []

    def add(kind, answer, spot, keys, names, why, given, concepts, centre, window):
        # 每题只裁相关的一块：整张图塞进 760×330 的框，字小得读不出来
        pic = note(crop_at(svg, full, centre, spot, window, 7.0), given, 60)
        items.append({"id": f"r{len(items) + 1}", "kind": kind, "answer": answer, "at": spot, "concepts": concepts,
                      "options": [{"key": k, "label": names[k]} for k in keys] + [UNSURE_OPTION], "why": why,
                      "svg": pic})

    def outs(tag, port):
        return [p.id for p in d.pipes if p.from_item == by_tag[tag].id and p.from_port == port]

    # 1 几台泵
    pumps = [i.tag for i in d.items if i.dexpi_class.endswith("Pump")]
    n = str(len(pumps))
    counts = {"1": "1 台", "2": "2 台", "3": "3 台"}
    add("count", n, (by_tag["T-101"].x, by_tag["T-101"].y), ["1", "3", "2"], counts,      # 红圈不圈泵，免得暗示「一台」
        f"图上有 {n} 台泵：{'、'.join(pumps)}。都是一个圆、两侧接进出口（「认设备」单元）。",
        ["甲醇输送单元（一张新图），红圈是储罐 T-101。问：这一块里一共有几台泵？"], ["equipment.pump"], (235.0, 226.0), (420.0, 232.0))

    # 2 两台泵什么关系：都从同一台设备吸入、都送往同一台设备
    up = {t: {tag_of[p.from_item] for p in d.pipes if p.to_item == by_tag[t].id} for t in pumps}
    src = _downstream(d, outs("T-101", "out"))[0]
    downs = {t: set(tag_of[x] for x in _downstream(d, outs(t, "discharge"))[0]) for t in pumps}
    common = set.intersection(*downs.values())
    parallel = {tag_of[x] for x in src} == set(pumps) and bool(common)
    rel = {"parallel": "并联：从同一处吸入，汇到同一处送出", "series": "串联：一台出来进另一台",
           "apart": "互不相连，各管各的"}
    add("pumps", "parallel" if parallel else "series", (by_tag[pumps[1]].x, by_tag[pumps[1]].y),
        ["series", "parallel", "apart"], rel,
        f"从储罐 T-101 出口顺着走，分成两路，分别到 {' 和 '.join(pumps)}；两台泵出口顺着走，都到 "
        f"{'、'.join(sorted(common))}。所以它们是并联的。样本图的说明（examples/PROCESS.md）写着 P-101A 是运行泵、"
        "P-101B 是备用泵，一开一备。", ["问：图上这两台泵是什么关系？"], ["flow.path"], (235.0, 226.0), (420.0, 232.0))

    # 4 泵出口那一路回到哪
    back = [tag_of[x] for x in _downstream(d, outs("P-101A", "discharge"))[0] if tag_of[x] != "E-101"]
    rec = by_tag["V-REC"]
    goes = {k: f"回到 {k}" for k in back + ["P-101B", "to-C-201"]}
    keys = ["P-101B", back[0], "to-C-201"]
    add("recycle", back[0], (rec.x, rec.y), keys, goes,
        f"从 P-101A 出口顺着走，除了去 E-101，还有一路经过 V-REC 回到 {back[0]}。"
        "样本图的说明写着：这是最小回流，物料返回 T-101，防止小流量下泵过热。读图时这种回头的线要留意，"
        "它也是一条通路。", ["问：红圈这一路（经过 V-REC）的物料回到哪里？"], ["flow.path"], (190.0, 262.0), (300.0, 120.0))

    # 5 换热器另一侧走什么
    shell = [p for p in d.pipes if by_tag["E-101"].id in (p.from_item, p.to_item) and "shell" in
             (p.from_port if p.from_item == by_tag["E-101"].id else p.to_port)]
    fluid = shell[0].fluid_code
    ends = sorted(i.tag for i in d.items if i.kind == "off_page" and i.tag.endswith("-" + fluid))
    side = {"cw": "另一股物料（走壳程），和管程的甲醇不相通", "same": "也是甲醇，和管程相通", "n2": "氮气"}
    e = by_tag["E-101"]
    add("exchanger", "cw", (e.x, e.y), ["same", "cw", "n2"], side,
        f"E-101 管程走甲醇（MeOH）；壳程那两条线的介质代号是 {fluid}，从跨页符 {ends[0]} 进来、经壳程从 {ends[1]} 回去。"
        "换热器两侧各走各的通道，互不相通（「认设备」单元）。样本图的说明写着：E-101 壳程为循环冷却水，"
        "管程与壳程物理上不连通。", ["问：红圈里换热器的另一侧（壳程）走的是什么？"], ["equipment.exchanger"],
        (530.0, 222.0), (150.0, 170.0))

    # 6 几个控制回路：有信号线去驱动阀的气泡
    loops = [b for b in d.bubbles if b.signal_to]
    k = str(len(loops))
    others = [b.tag for b in d.bubbles if not b.signal_to]
    nums = {"0": "0 个", "1": "1 个", "2": "2 个"}
    add("loops", k, (loops[0].x, loops[0].y), ["2", k, "0"] if k == "1" else ["0", "1", "2"], nums,
        f"有信号线（虚线）接到阀的执行机构上的，只有 {loops[0].tag}，它驱动 "
        f"{tag_of.get(loops[0].signal_to, loops[0].signal_to)}。"
        + (f"{'、'.join(others)} 只有测量线，没有信号线，不驱动任何阀，不算控制回路。" if others else "")
        + "（「仪表线和控制回路」单元）", ["问：这一块里有几个控制回路（有虚线信号线驱动调节阀的）？"],
        ["loop.control"], (285.0, 238.0), (500.0, 150.0))

    names = {}
    for it in items:
        for o in it["options"]:
            names.setdefault(o["key"], o["label"])
    return {"id": "wholesheet", "title": "读一张没见过的图", "review": REVIEW, "concepts": WHOLE_CONCEPTS,
            "question": "按图上条件框里的问题，选出说得对的一项。", "options": None, "labels": names,
            "kinds": {"count": "数设备", "pumps": "并联的泵", "recycle": "回流",
                      "exchanger": "换热器两侧", "loops": "控制回路"},
            "takeaway": "读一张新图：先认设备，再顺着主线走，找出并联和回流，看换热器两侧，最后找控制回路。",
            "allright": "全部答对，阶段二完成。可以进入阶段三：能量隔离。",
            "items": items}
