"""单元：跨页连接和图纸关系（阶段二 读懂图）。

前两题认跨页符的进和出（取对象的 DEXPI 类），后三题用两张图的样本包 `two_sheet_unit`：
一条线在这张图上断开，到另一张图的哪里接着画。答案取样本包的配对结果（`Package.match()`）。
"""
from __future__ import annotations

from functools import lru_cache

from openpnid import demo
from openpnid.svg import dumps

from .common import REVIEW, UNSURE_OPTION, _crop, _sample
from .overlay import note

OFFPAGE_CONCEPTS = [
    {"title": "一张图画不下整个装置",
     "body": "装置大了，要分成几张图画。一条管线画到图边就断开，用一个跨页符表示「接着画在别处」。"
             "读图时走到跨页符，要知道去哪张图、哪个跨页符接着读。"},
    {"title": "进来的和出去的",
     "body": "DEXPI 2.0.1 分两种：FlowInPipeOffPageConnector（第 322 页）表示这条线前面的部分画在别处，"
             "物料从这里进入这张图；FlowOutPipeOffPageConnector（第 324 页）表示后面的部分画在别处，物料从这里离开。"
             "本工具都画成空心的大箭头，看管线接在箭头的哪一头：线从箭头尖出来，是进来；线接在箭头尾巴上，是出去。"},
    {"title": "怎么找到对面那一个",
     "body": "本工具按跨页符的名字配对：一张图上的 to-P101 和另一张图上的 from-P101 是一对。"
             "名字找不到对面的，是界区接口：物料来自或去往装置外面，没有别的图接着画。"
             "DEXPI 2.0.1 还可以在跨页符上直接写对面图纸的图号和连接符编号（PipeOffPageConnectorReferenceByNumber，第 353 页起）；"
             "真实图纸上常见的是在跨页符旁边写对面的图号。"},
]


@lru_cache(maxsize=1)
def _package():
    pk = demo.two_sheet_unit()
    return pk, {s.drawing_no: (s, dumps(s), (float(s.width), float(s.height))) for s in pk.sheets}, pk.match()


def build() -> dict:
    d, svg, full, by_tag = _sample()
    items = []

    def add(kind, answer, at, keys, names, why, pic, concepts):
        items.append({"id": f"o{len(items) + 1}", "kind": kind, "answer": answer, "at": at, "concepts": concepts,
                      "options": [{"key": k, "label": names[k]} for k in keys] + [UNSURE_OPTION], "why": why,
                      "svg": pic})

    # 1、2 进来还是出去：取 DEXPI 类
    way = {"in": "物料从别处进入这张图的跨页符", "out": "物料离开这张图的跨页符", "pump": "这是一台泵"}
    for tag, keys in (("from-FEED", ["out", "in", "pump"]), ("to-PROD-TL", ["out", "pump", "in"])):
        it = by_tag[tag]
        answer = "in" if it.dexpi_class == "FlowInPipeOffPageConnector" else "out"
        why = ("空心的大箭头，管线从箭头尖那头出来、往图里走：这是进来的跨页符。DEXPI 里是 "
               "FlowInPipeOffPageConnector（第 322 页），规范的定义是这条线前面的部分画在别处。"
               "这张样本图上它叫 from-FEED，是进料从界区进来的地方。"
               if answer == "in" else
               "空心的大箭头，管线接在箭头尾巴上、物料往箭头尖走：这是出去的跨页符。DEXPI 里是 "
               "FlowOutPipeOffPageConnector（第 324 页），规范的定义是这条线后面的部分画在别处。"
               "这张样本图上它叫 to-PROD-TL，是塔釜产品出界区的地方。")
        add("direction", answer, (it.x, it.y), keys, way, why,
            _crop(svg, full, it.x, it.y, (60.0, 36.0), 7.0, text=False), ["offpage.connector"])

    # 3–5 两张图：在另一张图的哪里接着画
    pk, sheets, rep = _package()
    pairs = {c.out_item: c.in_item for c in rep.crossings}
    pairs.update({c.in_item: c.out_item for c in rep.crossings})
    limits = {item: name for _sheet, item, name in rep.battery_limit}

    def sheet_tag(full_id):
        no = full_id.split(":")[0]                     # 样本包里对象的 id 已经带着图号
        return no, next(i.tag for i in sheets[no][0].items if i.id == full_id)

    every = [i.id for no, (s, _, _) in sheets.items() for i in s.items if i.kind == "off_page"]
    for start in ("PID-U100-01:to-P101", "PID-U100-01:from-N2", "PID-U100-02:to-RECYCLE"):
        no, tag = sheet_tag(start)
        s, ssvg, sfull = sheets[no]
        it = next(i for i in s.items if i.id == start)
        if start in pairs:
            ono, otag = sheet_tag(pairs[start])
            answer = f"{ono}:{otag}"
            why = (f"红圈里是图 {no} 上的跨页符 {tag}。另一张图 {ono} 上有一个 {otag}，名字对得上，"
                   f"所以这条线在 {ono} 的 {otag} 接着画。本工具就是这样按名字配对的。")
        else:
            answer = "limit"
            why = (f"红圈里是图 {no} 上的跨页符 {tag}。两张图上都找不到名字对得上的跨页符，"
                   f"它是界区接口：{limits.get(start, tag)} 来自装置外面，没有别的图接着画。")
        others = [sheet_tag(x) for x in every if x != start and x != pairs.get(start)]
        others = [f"{a}:{b}" for a, b in others if a != no][:2]
        keys = others[:1] + [answer] + others[1:] if answer != "limit" else others + ["limit"]
        if answer != "limit":
            keys.append("limit")
        names = {k: ("没有别的图接着画（界区接口）" if k == "limit" else f"在图 {k.split(':')[0]} 的 {k.split(':')[1]} 接着画")
                 for k in keys}
        other = next(n for n in sheets if n != no)
        listed = "、".join(i.tag for i in sheets[other][0].items if i.kind == "off_page")
        pic = note(_crop(ssvg, sfull, it.x, it.y, (90.0, 56.0), 7.0),
                   [f"这一套图有两张：{no}（这张）和 {other}。", f"图 {other} 上的跨页符：{listed}"], 30)
        add("pairing", answer, (it.x, it.y), keys, names, why, pic, ["offpage.connector"])

    names = {}
    for it in items:
        for o in it["options"]:
            names.setdefault(o["key"], o["label"])
    return {"id": "offpage", "title": "跨页连接", "review": REVIEW, "concepts": OFFPAGE_CONCEPTS,
            "question": "看红圈处的跨页符，下面哪一句说得对？", "options": None, "labels": names,
            "kinds": {"direction": "进还是出", "pairing": "在哪接着画"},
            "takeaway": "走到跨页符，先看是进还是出，再按名字（或旁边写的图号）找到另一张图上接着画的那一个；"
                        "找不到的是界区接口。",
            "allright": "全部答对。下一步可以拿一套多张的图，把一条主线跨着几张图走通。",
            "items": items}
