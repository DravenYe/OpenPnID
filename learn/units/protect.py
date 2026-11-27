"""单元：保护（阶段二 读懂图）。

图上哪些东西是为了安全放的：安全阀保护谁、泄到哪，止回阀防什么，界区的盲板做什么用。
安全阀保护谁、泄到哪，由程序沿模型的管线往上游、下游走出来；止回阀和盲板的作用取 DEXPI 的类定义。
阀的故障位、联锁这类内容，现有资料（HSG 253、DEXPI）里没有可引的原文，这个单元不出。
"""
from __future__ import annotations

from .common import REVIEW, UNSURE_OPTION, _crop, _sample
from .overlay import crop_at

PROTECT_CONCEPTS = [
    {"title": "图上有一类东西是为出事准备的",
     "body": "顺着物料走了一遍，主线上的设备和调节阀是让装置正常运行的。还有一类东西平时不起作用，出了异常才动作："
             "安全阀在超压时打开泄放，止回阀在物料要倒流时关上。读图时把它们找出来，说得出它保护谁、出事时物料去哪。"},
    {"title": "安全阀：保护谁，泄到哪",
     "body": "安全阀装在被保护的设备或管线上，往上游找，第一台设备就是它保护的对象；往下游找，就是泄放的去处。"
             "这张样本图的工艺描述写着：塔顶设弹簧式安全阀 PSV-201，泄放至火炬总管。"},
    {"title": "检修用的东西也画在图上",
     "body": "界区处的八字盲板、插板平时不动，检修时装上，把这条线彻底切断。它们是为检修时的隔离准备的，"
             "到阶段三会细讲。"},
]


def _walk(d, start_id: str, upstream: bool) -> tuple[str, list]:
    """First equipment or off-page connector reached from `start_id`, and the pipes on the way."""
    kind = {i.id: i.kind for i in d.items}
    cur, walked = start_id, []
    while True:
        p = next(q for q in d.pipes if (q.to_item if upstream else q.from_item) == cur)
        walked.append(p)
        cur = p.from_item if upstream else p.to_item
        if kind[cur] in ("equipment", "off_page"):
            return cur, walked


def _box(d, pts, at):
    x0, x1 = min(x for x, _ in pts), max(x for x, _ in pts)
    y0, y1 = min(y for _, y in pts), max(y for _, y in pts)
    w, h = max(x1 - x0 + 50, 80.0), max(y1 - y0 + 24, 56.0)
    return ((x0 + x1) / 2, (y0 + y1) / 2), (max(w, h * 2.3), h)


def build() -> dict:
    d, svg, full, by_tag = _sample()
    tag_of = {i.id: i.tag or i.id for i in d.items}
    psv = by_tag["PSV-201"]
    items = []

    def add(kind, answer, at, keys, names, why, pic, concepts):
        items.append({"id": f"p{len(items) + 1}", "kind": kind, "answer": answer, "at": at, "concepts": concepts,
                      "options": [{"key": k, "label": names[k]} for k in keys] + [UNSURE_OPTION],
                      "why": why, "svg": pic})

    # 1 安全阀保护谁：往上游走
    up, walked = _walk(d, psv.id, upstream=True)
    pts = [pt for p in walked for pt in d.route(p)] + [(psv.x, psv.y)]
    centre, window = _box(d, pts, (psv.x, psv.y))
    keys = ["E-201", tag_of[up], "V-201", "P-201A"]
    what = {"E-201": "换热器", "V-201": "回流罐", "P-201A": "泵", tag_of[up]: "塔"}
    add("relief_up", tag_of[up], (psv.x, psv.y), keys, {k: f"它保护{what[k]} {k}" for k in keys},
        f"从安全阀 PSV-201 往上游走，沿管线 {walked[0].line_number}，第一台设备是 {tag_of[up]}，"
        f"接在它的塔顶。所以它保护的是 {tag_of[up]}：塔顶压力超过设定值时，安全阀打开泄放。"
        "样本图的工艺描述也这样写：塔顶设弹簧式安全阀 PSV-201。",
        crop_at(svg, full, centre, (psv.x, psv.y), window, 6.0), ["valve.relief", "protect.relief"])

    # 2 泄到哪：往下游走
    down, walked = _walk(d, psv.id, upstream=False)
    pts = [pt for p in walked for pt in d.route(p)] + [(psv.x, psv.y)]
    centre, window = _box(d, pts, (psv.x, psv.y))
    keys = ["to-CW", "to-PROD-BZ", tag_of[down]]
    add("relief_down", tag_of[down], (psv.x, psv.y), keys, {k: f"泄到 {k}" for k in keys},
        f"从安全阀往下游走，沿管线 {walked[0].line_number} 到跨页符 {tag_of[down]}，物料从这里离开这张图。"
        "样本图的工艺描述说，PSV-201 泄放至火炬总管：to-FLARE 去的就是火炬。"
        "安全阀泄出来的物料不能随便排，要有去处，读图时要找到它。",
        crop_at(svg, full, centre, (psv.x, psv.y), window, 6.0), ["valve.relief", "protect.relief"])

    # 3 止回阀防什么：按 DEXPI 的类
    cv = by_tag["CV-201A"]
    pump = tag_of[next(p.from_item for p in d.pipes if p.to_item == cv.id)]
    roles = {"backflow": f"泵 {pump} 停下时，防止物料倒流回泵", "relief": "泵出口超压时，打开泄压",
             "control": "调节泵出口的流量"}
    add("check", "backflow", (cv.x, cv.y), ["relief", "backflow", "control"], roles,
        f"红圈里是止回阀 CV-201A，装在泵 {pump} 的出口。DEXPI 里它是 SwingCheckValve（第 409 页），"
        "规范的定义是：阀瓣挂在铰链上，流动时自动打开，流动停止或反向时自动关上。"
        f"所以它防的是倒流：{pump} 停下时，下游的物料不会倒灌回泵。"
        "它不能当隔离用：HSG 253 表 A 没有把普通止回阀列为可用的隔离阀（见「认符号」单元）。",
        crop_at(svg, full, ((cv.x + by_tag[pump].x) / 2, cv.y), (cv.x, cv.y), (110.0, 50.0), 5.5),
        ["valve.check"])

    # 4 界区的八字盲板做什么用
    sb = by_tag["SB-201"]
    out = tag_of[next(p.to_item for p in d.pipes if p.from_item == sb.id)]
    uses = {"isolate": "检修时转到实心的一端，把这条线彻底堵死", "measure": "测量出界区的流量",
            "check": "防止物料从界区外倒流进来"}
    add("blind", "isolate", (sb.x, sb.y), ["measure", "check", "isolate"], uses,
        f"红圈里是八字盲板 SB-201，在塔顶产品去界区（{out}）的管线上。DEXPI 里它是 LineBlind（第 334 页），"
        "规范的定义是用来把一股工艺物流堵死的元件。样本图的工艺描述说，塔顶、塔釜产品出界区处设八字盲板和插板，"
        "供检修时做正隔离。HSG 253 附录 5 表 B（第 53 页）把盲板、插板这类实心板归为积极隔离。",
        _crop(svg, full, sb.x, sb.y, (64.0, 40.0), 5.5), ["blind.positive"])

    names = {}
    for it in items:
        for o in it["options"]:
            names.setdefault(o["key"], o["label"])
    return {"id": "protect", "title": "安全和保护", "review": REVIEW, "concepts": PROTECT_CONCEPTS,
            "question": "看红圈处，下面哪一句说得对？", "options": None, "labels": names,
            "kinds": {"relief_up": "安全阀保护谁", "relief_down": "安全阀泄到哪", "check": "止回阀", "blind": "盲板"},
            "takeaway": "读图时把保护用的东西找出来：安全阀往上游找保护对象、往下游找泄放去处；止回阀防倒流；"
                        "界区的盲板是给检修隔离用的。",
            "allright": "全部答对。下一步可以去看真实的图，把每一个安全阀保护谁、泄到哪找出来。",
            "items": items}
