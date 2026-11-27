"""单元三：看仪表线和控制回路。

素材是样本图上的 5 个仪表气泡。线是测量线还是信号线、控制器驱动哪个阀、拆哪个元件会碰到哪个回路，
都从模型（`signal_lines()`、气泡的 `attached_to` / `signal_to`、`actuations`）算出来，不手写。
"""
from __future__ import annotations

import math

from openpnid.layout import signal_lines

from .common import REVIEW, UNSURE_OPTION, _crop, _sample

LOOP_CONCEPTS = [
    {"title": "一个控制回路有三环",
     "body": "测量：传感元件把读数（流量、液位、温度……）取出来；控制器（图上的圆圈）拿读数和设定值比较；"
             "执行：控制器的输出推动调节阀上的执行机构，调节阀改变管线里的流量。"
             "连接这三环的是两种线，不是管线，里面流的不是物料。"},
    {"title": "两种线：测量线和信号线",
     "body": "测量线从被测的地方引到控制器，传测量值；信号线从控制器引到执行机构，传控制信号。"
             "DEXPI 2.0.1 里这是两个不同的类：MeasuringLineFunction（测量值的信息流）和 SignalLineFunction（信号的信息流），"
             "都属于 SignalConveyingFunction（规范第 260、294 页）。"
             "本工具的画法是：测量线画实线，信号线画虚线，管线画粗实线。别的图纸的线型会有差别，先看它的图例。"},
    {"title": "读懂回路，就是读懂图在「自动做什么」",
     "body": "P&ID 上的圆圈、虚线、带执行机构的阀合在一起，说的是这套装置里哪些量由仪表自动调节。"
             "这是读 P&ID 的基本功，不只为隔离。用到隔离时要多想两件事：一，调节阀是带执行机构的阀，"
             "HSG 253 附录 4 第 2 段说控制阀和节流阀一般不适合用于隔离；二，拆下回路里的测量仪表，控制器读不到数，"
             "可能让阀产生没人想要的动作（HSG 253 附录 9 第 2 段）。"},
]

# 说法 key -> 显示
PIPE, MEASURING, SIGNAL = "pipe", "measuring", "signal"
LINE_LABEL = {MEASURING: "测量线：从被测处引到控制器，传测量值",
              SIGNAL: "信号线：从控制器引到阀，传控制信号",
              PIPE: "管线：里面流的是物料"}
USABLE, NOT_GENERALLY = "usable", "not_generally"
ISO_LABEL = {USABLE: "可以考虑当隔离点（要看 HSG 253 表 A 的条件）",
             NOT_GENERALLY: "一般不适合当隔离点"}
NONE_AFFECTED = "none"

LINE_EXPLAIN = {
    MEASURING: ("这是一条实线，细，从被测的地方（图下方，管线上的流量元件）引到控制器的圆圈：测量线，传的是测量值。"
                "线的方向是「读数 → 控制器」。DEXPI 2.0.1 里对应 MeasuringLineFunction（第 260 页）。"
                "线型是本工具的画法，规范没有规定怎么画。"),
    SIGNAL: ("这是一条虚线，从控制器的圆圈引到阀上的执行机构：信号线，传的是控制信号。"
             "线的方向是「控制器 → 执行机构」。DEXPI 2.0.1 里对应 SignalLineFunction（第 294 页）。"
             "线型是本工具的画法，规范没有规定怎么画。"),
    PIPE: ("这是粗实线，两头接着设备和阀门：管线，里面流的是物料，要隔离的就是这样的线。"
           "和它比，测量线和信号线都细得多，也不是物料的通路。"),
}


def _mid(points: list, i: int) -> tuple[float, float]:
    (x1, y1), (x2, y2) = points[i], points[i + 1]
    return ((x1 + x2) / 2, (y1 + y2) / 2)


# 三道线型题，正确答案的位置分别是第 1、3、2 个，不要总在同一处
LINE_ORDER = {MEASURING: [MEASURING, SIGNAL, PIPE], SIGNAL: [PIPE, MEASURING, SIGNAL],
              PIPE: [MEASURING, PIPE, SIGNAL]}


def _line_options(answer: str) -> list[dict]:
    keys = LINE_ORDER[answer]
    return [{"key": k, "label": LINE_LABEL[k]} for k in keys] + [UNSURE_OPTION]


def _valve_tag(d, valve_id: str) -> str:
    return next(i.tag for i in d.items if i.id == valve_id)


def build() -> dict:
    d, svg, full, by_tag = _sample()
    lines = signal_lines(d)
    acts = dict((v, a) for a, v in d.actuations)                  # valve id -> actuator id
    driven = {b.tag: _valve_tag(d, b.signal_to) for b in d.bubbles if b.signal_to}
    bubble = {b.tag: b for b in d.bubbles}
    items: list[dict] = []

    def add(kind, answer, at, why, concepts, options, window, ring=5.5, up=0.0, text=True):
        items.append({"id": f"l{len(items) + 1}", "kind": kind, "answer": answer, "at": at,
                      "concepts": concepts, "options": options, "why": why,
                      "svg": _crop(svg, full, at[0], at[1], window, ring, up, text=text)})

    # 1 测量线：FC-201 的测量线，取横的那一段中点
    meas = next(s for s in lines if s.kind == "measuring" and s.bubble == "FC-201")
    add("measuring", MEASURING, _mid(meas.points, 1), LINE_EXPLAIN[MEASURING],
        ["line.measuring"], _line_options(MEASURING), (70.0, 100.0), 4.5, -25.0, text=False)
    # 2 信号线：LC-201 的信号线
    sig = next(s for s in lines if s.kind == "signal" and s.bubble == "LC-201")
    add("signal", SIGNAL, _mid(sig.points, 0), LINE_EXPLAIN[SIGNAL],
        ["line.signal", "loop.control"], _line_options(SIGNAL), (50.0, 84.0), 4.5, text=False)
    # 3 管线：FV-201 下游、V-201B 到塔之间的一段
    pipe = next(p for p in d.pipes if p.from_item == by_tag["V-201B"].id)
    pr = d.route(pipe)
    add("pipe", PIPE, _mid(pr, 0), LINE_EXPLAIN[PIPE],
        ["line.signal"], _line_options(PIPE), (60.0, 40.0), 4.5, text=False)

    # 4 顺着线找：TC-201 控制器的输出送到哪个阀
    tc = bubble["LC-201"]                    # 回路紧凑：气泡和阀上下只差 60，窗口才放得下、字才看得清
    right = driven[tc.tag]
    near = sorted((i for i in d.items if "Valve" in i.dexpi_class and i.tag and i.tag != right),
                  key=lambda i: math.hypot(i.x - tc.x, i.y - tc.y))
    tags = [right] + [i.tag for i in near[:3]]
    tags = tags[1:2] + tags[:1] + tags[2:]                     # 正确答案不放第一个
    add("trace", right, (tc.x, tc.y),
        f"红圈是控制器 {tc.tag}。从它引出的虚线是信号线，一路走到 {right} 上的执行机构，所以它驱动的是 {right}。"
        f"顺着线找，不要靠位号猜：位号只是名字，连着哪个阀要看线走到哪里。",
        ["loop.control", "line.signal"],
        [{"key": t, "label": f"它的输出送到 {t}"} for t in tags] + [UNSURE_OPTION],
        (130.0, 100.0), 6.0, -30.0)

    # 5 拆元件：FE-201 属于哪个回路，会牵动哪个阀
    fe = by_tag["FE-201"]
    loop = next(b for b in d.bubbles if b.attached_to == fe.id or b.attached_to == fe.tag)
    hit = driven[loop.tag]
    others = [v for t, v in driven.items() if v != hit]
    labels = {hit: f"会牵动 {hit}（{loop.tag} 回路读不到数）", NONE_AFFECTED: "不会牵动任何阀"}
    keys = [others[0], hit, others[1], NONE_AFFECTED]
    add("remove", hit, (fe.x, fe.y),
        f"红圈是流量元件 {fe.tag}，它属于 {loop.tag} 这个回路：读数经测量线送到 {loop.tag}，再由信号线驱动 {hit}。"
        f"把它拆下检修，控制器读不到数，可能让 {hit} 产生没人想要的动作。"
        f"HSG 253 附录 9 第 2 段（第 75 页）提醒：隔离一个仪表，可能带来「读数没了引起的控制系统动作」"
        f"和「安全功能的丧失」。所以拆之前要先想清楚它属于哪个回路，必要时先把控制器切到手动。"
        f"注意：第 2 段原文是提醒，具体怎么处理（是否切手动）原文没有给，要由有资质的人定。",
        ["loop.control", "isolation.instrument"],
        [{"key": k, "label": labels.get(k, f"会牵动 {k}")} for k in keys] + [UNSURE_OPTION],
        (96.0, 84.0), 5.0, 22.0)

    # 6、7 阀能不能当隔离点：同一条线上，调节阀和它上游的手动闸阀
    fv = by_tag["FV-201"]
    assert fv.id in acts
    add("control", NOT_GENERALLY, (fv.x, fv.y),
        "红圈里是调节阀 FV-201：蝴蝶结中间是实心圆点，上面连着执行机构（圆圈），虚线接在执行机构上，所以它属于控制回路。"
        "HSG 253 附录 4 第 2 段（第 50 页）说，控制阀和节流阀一般不适合用于隔离。"
        "原文用的是「一般」：确需用远程操作的阀时，第 153 段（第 33 页）要求先关闭、用机械方式锁住使其不能开、"
        "断开动力后重新测试。所以这里的结论是「一般不适合，要用得加措施」，不是「绝对不能」。"
        "注意图上它两侧各有一个手动闸阀 V-201A、V-201B（没有执行机构）：要隔离这段线，更自然的选择是那两个。",
        ["valve.control", "loop.control"],
        [{"key": USABLE, "label": ISO_LABEL[USABLE]},
         {"key": NOT_GENERALLY, "label": ISO_LABEL[NOT_GENERALLY]}, UNSURE_OPTION],
        (150.0, 56.0), 5.5, 8.0, False)
    ga = by_tag["V-201A"]
    assert ga.id not in acts and ga.dexpi_class == "GateValve"
    add("manual", USABLE, (ga.x, ga.y),
        "红圈里是闸阀 V-201A：没有执行机构，不属于任何控制回路，在 FV-201 的上游。"
        "HSG 253 附录 4 表 A（第 51 页）把闸阀列为「可用」，但密封面会因腐蚀和冲蚀变差，"
        "安全性靠挂牌和管理措施来保证。所以是「可以考虑」，仍然要看表 A 的条件，不是「放心用」。",
        ["valve.gate", "loop.control"],
        [{"key": USABLE, "label": ISO_LABEL[USABLE]},
         {"key": NOT_GENERALLY, "label": ISO_LABEL[NOT_GENERALLY]}, UNSURE_OPTION],
        (150.0, 56.0), 5.5, 8.0, False)

    labels_out = {k: v for k, v in LINE_LABEL.items()} | ISO_LABEL | {NONE_AFFECTED: "不会牵动任何阀"}
    for t in driven.values():
        labels_out[t] = f"它的输出送到 {t}"
    return {"id": "loops", "title": "仪表线和控制回路", "review": REVIEW, "concepts": LOOP_CONCEPTS,
            "question": "看红圈处，下面哪一句说得对？", "options": None, "labels": labels_out,
            "kinds": {"measuring": "测量线", "signal": "信号线", "pipe": "管线", "trace": "顺着线找",
                      "remove": "拆元件", "control": "调节阀", "manual": "手动阀"},
            "takeaway": "记住回路的走向：读数 → 测量线 → 控制器 → 信号线 → 执行机构 → 阀。这是读图的基本功；"
                        "用到隔离时再多想两头：调节阀一般不当隔离点，拆回路里的仪表会牵动它的阀。",
            "allright": "全部答对。下一步可以去看真实的图，找出每个控制回路，想想它们牵动谁。",
            "items": items}
