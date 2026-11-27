"""单元：管件和管线上的顺序（阶段一 打基础）。

前几题认管件的形状（过滤器、疏水阀、孔板），后几题顺着流向箭头找下一个元件。
形状题的答案取对象的 DEXPI 类；顺序题的答案取管线在模型里的去向端（`to_item`），不手写。
"""
from __future__ import annotations

from openpnid.layout import pipe_marks

from .common import REVIEW, UNSURE_OPTION, _crop, _sample

STRAINER, TRAP, ORIFICE, CHECK = "strainer", "trap", "orifice", "check"
SHAPE = {"Strainer": STRAINER, "SteamTrap": TRAP, "FlowMeasuringElement": ORIFICE, "SwingCheckValve": CHECK}
SHAPE_NAME = {STRAINER: "这是过滤器", TRAP: "这是疏水阀", ORIFICE: "这是孔板（流量测量元件）",
              CHECK: "这是止回阀"}

FITTING_CONCEPTS = [
    {"title": "管线上不只有阀",
     "body": "认了阀门和设备，管线上还夹着一些管件：过滤器拦住固体颗粒，疏水阀只放冷凝水不放蒸汽，孔板用来测流量。"
             "DEXPI 2.0.1 把过滤器、疏水阀、三通、盲板都归在 PipeFitting（管件）下面，孔板归在 InlineMeasuringElement"
             "（管线上的测量元件）下面。它们和阀一样串在线上，物料要从中间穿过去。"},
    {"title": "顺着箭头读顺序",
     "body": "管线上的箭头指流向。顺着箭头，一个元件接一个元件往下走，就是物料经过它们的顺序。"
             "本工具把箭头画成开口的「>」；ISO 10628-2 表 2 第 25.3 项（登记号 241）画的是实心箭头，意思一样。"
             "先看图例，知道这张图的箭头长什么样。"},
    {"title": "为什么顺序要紧",
     "body": "读图要说得出「物料先过哪个、再过哪个」：泵前为什么要有过滤器，孔板为什么在调节阀上游，都靠顺序看出来。"
             "以后找隔离点，也是在这条顺序上找。"},
]

EXPLAIN = {
    "ST-202": ("一个方框（或斜放的框），中间一道斜的虚线，那是滤网。所以这是过滤器。"
                "ISO 10628-2 表 2 第 24.6 项，登记号 X8090，Strainer。DEXPI 里是 Strainer（第 408 页），"
                "规范的定义是让流体穿过金属网、筛板或带孔的板，把固体颗粒分离出来的机械分离器。"
                "这里它在塔釜泵 P-202 的入口前面：先把颗粒拦下，免得打坏泵。"),
    "STR-201": ("一个圆，一半涂黑，斜着分开。所以这是疏水阀。"
                "ISO 10628-2 表 2 第 24.15 项，登记号 2181，Self-operating release valve (steam trap)。"
                "DEXPI 里是 SteamTrap（第 406 页），规范的定义是一个腔体，蒸汽管里的冷凝水流进去，"
                "它自动把水排掉，却不让蒸汽跑出来。这里它在再沸器蒸汽侧的出口。"),
    "FE-201": ("管线上两道短竖线夹着一条长竖线，像是在管子里插了一块板：这是孔板，一种流量测量元件。"
               "DEXPI 里是 FlowMeasuringElement（第 323 页），规范的定义是用来测流量的测量元件。"
               "这个画法是本工具自己的，ISO 10628-2 表 2 的孔板（第 24.8 项）画成带柄的样子，"
               "所以别的图上可能长得不一样，先看图例。"),
}


def _labelled(keys, names):
    return [{"key": k, "label": names[k]} for k in keys] + [UNSURE_OPTION]


def build() -> dict:
    d, svg, full, by_tag = _sample()
    tag_of = {i.id: i.tag or i.id for i in d.items}
    items = []

    # 形状题：答案位置 2、0、1，不总在同一处
    shapes = [("ST-202", [TRAP, ORIFICE, STRAINER, CHECK]), ("STR-201", [TRAP, STRAINER, CHECK, ORIFICE]),
              ("FE-201", [CHECK, ORIFICE, TRAP, STRAINER])]
    for tag, order in shapes:
        it = by_tag[tag]
        key = SHAPE[it.dexpi_class]
        items.append({"id": f"f{len(items) + 1}", "kind": key, "answer": key, "at": (it.x, it.y), "tag": tag,
                      "concepts": ["pipe.fitting"], "options": _labelled(order, SHAPE_NAME),
                      "why": EXPLAIN[tag], "svg": _crop(svg, full, it.x, it.y, (40.0, 30.0), 5.5, text=False)})

    # 顺序题：红圈在一段管线的中间，问顺着箭头先到哪个元件
    def order_item(line, window, others):
        pipe = next(p for p in d.pipes if p.line_number == line)
        mark = next(m for m in pipe_marks(d)[pipe.id] if m.kind == "flow")
        at = (mark.x, mark.y)                       # 红圈套在箭头上，讲解说的箭头就在圈里
        down, up = tag_of[pipe.to_item], tag_of[pipe.from_item]
        keys = [up, down] + others if len(items) % 2 else [down] + others[:1] + [up] + others[1:]
        names = {k: f"往下游先到 {k}" for k in keys}
        items.append({"id": f"f{len(items) + 1}", "kind": "order", "answer": down, "at": at, "tag": pipe.line_number,
                      "concepts": ["pipe.segment"], "options": _labelled(keys, names),
                      "why": (f"红圈圈住的是管线 {pipe.line_number} 上的流向箭头，它指向 {down}，所以物料从 {up} 流出，"
                              f"顺着箭头先到 {down}。{up} 在红圈的上游。"
                              f"在模型里，这一段管线的起点是 {up}，终点是 {down}。"
                              + (f"{down} 是跨页符，就是图下方那个空心的大箭头：物料在这里离开这张图。" if down.startswith("to-") else "")),
                      "svg": _crop(svg, full, at[0], at[1], window, 4.0)})

    order_item("BZ-2005", (96.0, 44.0), ["V-208", "LV-201"])       # 回流泵出口，往右
    order_item("LS-4003", (56.0, 96.0), ["E-202", "TV-201"])       # 疏水阀出口，往下

    labels = dict(SHAPE_NAME)
    for it in items:
        for o in it["options"]:
            labels.setdefault(o["key"], o["label"])
    return {"id": "fittings", "title": "管件和管线上的顺序", "review": REVIEW, "concepts": FITTING_CONCEPTS,
            "question": "看红圈处，下面哪一句说得对？", "options": None, "labels": labels,
            "kinds": {STRAINER: "过滤器", TRAP: "疏水阀", ORIFICE: "孔板", "order": "顺着箭头找下游"},
            "takeaway": "管线上串着阀和管件；顺着箭头一个接一个往下走，就是物料经过它们的顺序。",
            "allright": "全部答对。下一步可以去看真实的图，挑一条管线，从头到尾说出它经过的每个元件。",
            "items": items}
