"""单元一：确认连接。"""
from __future__ import annotations

from openpnid.layout import jump_points, signal_lines
from openpnid.svg import dumps  # noqa: F401  (tests re-derive the picture size from it)

from .common import (CONNECTED, NOT_CONNECTED, REVIEW, UNSURE_OPTION, _crop, _sample)

CONNECT_CONCEPTS = [
    {"title": "先分清两件事：画在一起，和真的相通",
     "body": "P&ID 上两条线碰到一起或者交叉，不一定是相通的。这个单元的画法里看三样东西："
             "相交处有没有小半圆：有，表示一条线从另一条上面跨了过去，没有相通；没有，就是相通。"
             "线是实线还是虚线：虚线多半是仪表信号线，传的是信号，不是物料。"
             "线上有没有阀门这类管件：阀门串在线上，线是通的，要关阀才断开。"},
    {"title": "为什么要在意",
     "body": "能量隔离要找出「检修的设备和哪些能量源相通」。把没有相通的当成相通，只是多关几个阀；"
             "把相通的当成不通，就会漏掉一条通路，检修时物料或压力会从那里过来。"
             "所以拿不准的时候，选「我不确定」，比猜一个更好。"},
    {"title": "各家的画法不完全一样",
     "body": "这个单元用的是本工具自己的画法（用小半圆表示跨过）。有的图纸用断口表示，有的什么都不画，"
             "还有的用圆点表示相通。拿到一张新图，先看它的图例。"},
]

CONNECT_EXPLAIN = {
    "crossing": ("交叉处有一个小半圆：这条线从另一条线上面跨了过去，两条线并没有相通。"
                 "在这套画法里，相交而没有小半圆，才是相通的。"),
    "tee": ("红圈处几条线直接相交，没有小半圆，所以它们是相通的：来自几个方向的物料在这里汇合。"
            "这里在模型里是一个汇合点（管件 PipeTee），图上没有给它单独画符号，所以要靠「没有小半圆」来判断。"),
    "valve": ("阀门画在线的中间，线从两边进出：从图上看这是一条连续的线，物料可以经过它。"
              "注意「相连」不等于「一定有流」：阀门关上就断开了。这正是隔离要利用的地方。"),
    "check": ("止回阀同样画在线的中间，线从两边进出，所以这条线是通的。它只允许一个方向的流动，"
              "但不能当作可靠的隔离手段。"),
    "signal": ("这是一条虚线，是仪表的信号线，传的是信号，不是物料。它从管线上穿过去，和管线没有相通。"
               "管线是实线，要看线型来分。"),
}
CONNECT_OPTIONS = [{"key": CONNECTED, "label": "相连"}, {"key": NOT_CONNECTED, "label": "不相连"},
                   UNSURE_OPTION]
CONNECT_LABEL = {CONNECTED: "相连", NOT_CONNECTED: "不相连"}


def build() -> dict:
    d, svg, full, by_tag = _sample()
    items: list[dict] = []

    notion = {"crossing": "connection.crossing", "tee": "connection.junction", "valve": "valve.inline",
              "check": "valve.check", "signal": "line.signal"}

    def add(kind, at, answer):
        items.append({"id": f"c{len(items) + 1}", "kind": kind, "answer": answer, "at": at,
                      "concepts": [notion[kind]],
                      "why": CONNECT_EXPLAIN[kind], "svg": _crop(svg, full, *at)})

    crossings = sorted(p for pts in jump_points(d).values() for p in pts)
    tee = next(i for i in d.items if i.dexpi_class == "PipeTee")
    add("crossing", crossings[0], NOT_CONNECTED)
    add("tee", (tee.x, tee.y), CONNECTED)
    add("crossing", crossings[len(crossings) // 2], NOT_CONNECTED)
    add("valve", (by_tag["V-206A"].x, by_tag["V-206A"].y), CONNECTED)
    add("signal", _signal_over_pipe(d), NOT_CONNECTED)
    add("check", (by_tag["CV-201A"].x, by_tag["CV-201A"].y), CONNECTED)
    return {"id": "connect", "title": "确认连接", "review": REVIEW, "concepts": CONNECT_CONCEPTS,
            "question": "红圈处，这两段线在图上是相通的吗？", "options": CONNECT_OPTIONS,
            "labels": CONNECT_LABEL, "kinds": {"crossing": "交叉", "tee": "三通", "valve": "阀门",
                                               "check": "止回阀", "signal": "仪表线"},
            "takeaway": "记住最容易混的一点：画在一起，不等于相通。看小半圆、看线型、看线上的阀门。",
            "allright": "全部答对。下一步可以去看真实的图，用这些办法判断连接。",
            "items": items}


def _signal_over_pipe(d) -> tuple[float, float]:
    """Where an instrument signal line runs over a process pipe."""
    for sig in signal_lines(d):
        if sig.kind != "signal":
            continue
        for a1, a2 in zip(sig.points, sig.points[1:]):
            for pipe in d.pipes:
                route = d.route(pipe)
                for b1, b2 in zip(route, route[1:]):
                    hit = _cross(a1, a2, b1, b2)
                    if hit:
                        return hit
    raise LookupError("示例图上没有仪表信号线穿过管线的地方")


def _cross(a1, a2, b1, b2):
    (x1, y1), (x2, y2), (x3, y3), (x4, y4) = a1, a2, b1, b2
    if abs(y1 - y2) < 1e-6 and abs(x3 - x4) < 1e-6 and min(x1, x2) < x3 < max(x1, x2) \
            and min(y3, y4) < y1 < max(y3, y4):
        return (x3, y1)
    if abs(x1 - x2) < 1e-6 and abs(y3 - y4) < 1e-6 and min(y1, y2) < y3 < max(y1, y2) \
            and min(x3, x4) < x1 < max(x3, x4):
        return (x1, y3)
    return None


