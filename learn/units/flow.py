"""单元：顺着物料走（阶段二 读懂图）。

从红圈处沿管线往下游走，跳过阀门、管件和测量元件，答出下一台设备，或者物料离开这张图的地方。
答案由程序沿模型里的管线（from_item → to_item）算出来；测试拿样本图自己的工艺描述再对一遍。
"""
from __future__ import annotations

from .common import REVIEW, UNSURE_OPTION, _sample
from .overlay import crop_at

FLOW_CONCEPTS = [
    {"title": "读图先找主线",
     "body": "拿到一张图，先别盯着某个阀。找到物料从哪进来（进料的跨页符），顺着箭头一路走：进哪台设备、"
             "从设备哪里出来、再去哪，直到离开这张图。这条路走通了，这张图在干什么就明白了一大半。"
             "路上的阀门、过滤器、孔板先跳过，只记设备。"},
    {"title": "分叉和汇合",
     "body": "走到一处分成两路，比如一个罐下面接两台泵，两路都要记下；这张样本图的工艺描述写着这两台泵是"
             "「一开一备」，平时只开一台。走到一处几路汇合，物料来自几个方向。"},
    {"title": "跨页符是这张图的边界",
     "body": "空心的大箭头是跨页符：物料从这里进来，或者从这里离开这张图，去别的图或者界区外。"
             "本工具给跨页符起的名字说明了去向，比如 to-PROD-TL 是塔釜产品出界区。"
             "分叉和并联的泵，在阶段二最后的「读一张没见过的图」里还会练。"},
]


def _downstream(d, start_pipe_ids: list[str]) -> tuple[list[str], list]:
    """Equipment or off-page connectors first reached going downstream, and the pipes walked."""
    kind = {i.id: i.kind for i in d.items}
    out_of: dict[str, list] = {}
    for p in d.pipes:
        out_of.setdefault(p.from_item, []).append(p)
    found, walked, seen = [], [], set()
    todo = [p for p in d.pipes if p.id in start_pipe_ids]
    while todo:
        p = todo.pop(0)
        if p.id in seen:
            continue
        seen.add(p.id)
        walked.append(p)
        nxt = p.to_item
        if kind.get(nxt) in ("equipment", "off_page"):
            if nxt not in found:
                found.append(nxt)
            continue
        todo += out_of.get(nxt, [])
    return found, walked


def build() -> dict:
    d, svg, full, by_tag = _sample()
    tag_of = {i.id: i.tag or i.id for i in d.items}
    items = []

    def add(start_tag, start_line, others, note=""):
        """Start from the pipe of `start_line` leaving `start_tag`."""
        s = by_tag[start_tag]
        starts = [p.id for p in d.pipes if p.from_item == s.id and p.line_number == start_line]
        found, walked = _downstream(d, starts)
        # 红圈套在这条管线刚离开设备的地方：设备可能有好几个出口，圈在设备上就不知道走哪条
        (ax, ay), (bx, by) = d.route(walked[0])[:2]
        step = min(6.0, abs(bx - ax) + abs(by - ay)) / max(abs(bx - ax) + abs(by - ay), 1e-6)
        spot = (ax + (bx - ax) * step, ay + (by - ay) * step)
        answer = " + ".join(tag_of[f] for f in found)
        pts = [pt for p in walked for pt in d.route(p)]
        pts += [(by_tag[tag_of[f]].x, by_tag[tag_of[f]].y) for f in found]
        x0, x1 = min(x for x, _ in pts), max(x for x, _ in pts)
        y0, y1 = min(y for _, y in pts), max(y for _, y in pts)
        # 页面的图框约 760×330 像素：窗口要宽而矮，横向按框的比例放宽，不把纵向撑高
        w, h = max(x1 - x0 + 50, 80.0), max(y1 - y0 + 44, 56.0)
        w = max(w, h * 2.3)
        keys = others[:len(items) % 3] + [answer] + others[len(items) % 3:]
        names = {k: (f"下游先到 {k.replace(' + ', ' 和 ')}（分成两路）" if " + " in k else f"下游先到 {k}") for k in keys}
        passed = [tag_of[p.to_item] for p in walked if tag_of[p.to_item] not in [tag_of[f] for f in found]]
        dest = " 和 ".join(tag_of[f] for f in found)
        # 讲解一段一个节点、页面整段查词典：拼接的地方换行，不在句子中间拼
        way = "、".join(passed)
        if len(found) > 1:
            step = f"顺着箭头走，经过 {way}（阀门和管件，先跳过），分成两路，分别到 {dest}。"
        elif passed:
            step = f"顺着箭头走，经过 {way}（阀门和管件，先跳过），到 {dest}。"
        else:
            step = f"顺着箭头走，到 {dest}。"
        why = "\n".join([f"红圈在管线 {start_line} 刚离开 {start_tag} 的地方。", step, note])
        items.append({"id": f"w{len(items) + 1}", "kind": "path", "answer": answer, "at": spot,
                      "start": start_tag, "found": [tag_of[f] for f in found], "concepts": ["flow.path"],
                      "options": [{"key": k, "label": names[k]} for k in keys] + [UNSURE_OPTION],
                      "why": why,
                      "svg": crop_at(svg, full, ((x0 + x1) / 2, (y0 + y1) / 2), spot, (w, h), 4.5)})

    add("from-FEED", "BZ-2001", ["E-201", "V-201", "P-201A"],
        "进料从界区进来，经过流量测量和调节，从塔的中部进塔。")
    add("E-201", "BZ-2003", ["P-201A", "T-201", "to-CW"],
        "全凝器管程出来的冷凝液进回流罐。换热器另一侧的冷却水（CW）走的是另一条管线，去 to-CW。")
    add("T-201", "TL-2008", ["V-201", "P-202", "E-201"],
        "这是塔釜出来的液体，进再沸器 E-202。样本图的工艺描述说：塔釜液进再沸器，用低压蒸汽加热部分汽化后返回塔釜。")
    add("from-LS", "LS-4001", ["T-201", "P-202", "E-201"],
        "低压蒸汽（介质代号 LS）从界区进来，经过调节阀 TV-201，进再沸器 E-202 的壳程，给塔釜液加热。"
        "样本图的工艺描述说：塔釜液进再沸器 E-202，用低压蒸汽加热。蒸汽这一路也是一股物料，也要会顺着走。")
    add("P-202", "TL-2011", ["T-201", "E-202", "to-PROD-BZ"],
        "塔釜泵把釜液送出去，经过止回阀、调节阀和插板，从跨页符 to-PROD-TL 离开这张图，"
        "样本图的工艺描述说它是塔釜产品（甲苯）出界区。")

    names = {}
    for it in items:
        for o in it["options"]:
            names.setdefault(o["key"], o["label"])
    return {"id": "flow", "title": "顺着物料走", "review": REVIEW, "concepts": FLOW_CONCEPTS,
            "question": "从红圈处顺着物料往下游走，跳过阀门和管件，先到哪里？", "options": None, "labels": names,
            "kinds": {"path": "顺着物料走"},
            "takeaway": "读图先找主线：从进料的跨页符出发，顺着箭头只记设备，一路走到物料离开这张图。分叉的地方两路都要记。",
            "allright": "全部答对。下一步可以去看真实的图，从进料开始把整张图走一遍，说出物料经过的每台设备。",
            "items": items}
