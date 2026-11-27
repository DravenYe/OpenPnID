"""单元：认设备（阶段一 打基础）。

四个大类（容器、塔、换热器、泵）正是 DEXPI 2.0.1 自己的分组：Vessel、ProcessColumn、HeatExchanger、Pump。
答案从对象的 DEXPI 类算出来，不手写。素材取自三张样本图，免得一张图出太多题。
符号是本工具按 ISO 10628-2:2012 表 2 重绘的（`openpnid/symbols/README.md`），讲解里的项号和登记号对过表 2 的截图。
"""
from __future__ import annotations

import math
from functools import lru_cache

from openpnid import demo
from openpnid.svg import dumps

from .common import REVIEW, UNSURE_OPTION, _crop

VESSEL, COLUMN, EXCHANGER, PUMP = "vessel", "column", "exchanger", "pump"
NAMES = {VESSEL: "容器（罐）", COLUMN: "塔", EXCHANGER: "换热器", PUMP: "泵"}
# DEXPI 类 -> 大类。依据：各类在规范里的上级类（tools/dexpi_spec.py class <类名>）
CATEGORY = {"PressureVessel": VESSEL, "Tank": VESSEL, "ProcessColumn": COLUMN,
            "TubularHeatExchanger": EXCHANGER, "CentrifugalPump": PUMP, "ReciprocatingPump": PUMP}

EQUIPMENT_CONCEPTS = [
    {"title": "先认大类：容器、塔、换热器、泵",
     "body": "前两个单元认了阀门、看了线通不通。线连着的两头，多半是设备。一张工艺图上最常见的是四类："
             "容器（装东西的）、塔、换热器、泵。DEXPI 2.0.1 也是这样分的：Vessel、ProcessColumn、"
             "HeatExchanger、Pump，具体的设备都挂在这几类下面。先认出大类，就知道这台设备大致在干什么。"},
    {"title": "形状认大类，细类看位号和数据表",
     "body": "同一个符号可以代表几种设备：ISO 10628-2 表 2 的容器符号（登记号 2062），储罐和卧式压力容器都用它，只是一个竖放、一个横放。"
             "所以只看形状，答到大类就够了；它到底是储罐还是压力容器，要看位号、设备表和数据表。"
             "这个单元的图隐藏了位号，请只看形状。"},
    {"title": "符号从哪来",
     "body": "本工具的设备符号是按 ISO 10628-2:2012 表 2 重绘的，每题讲解写了表 2 的项号和登记号。"
             "别的图纸可能用别的标准，或者单位自己的图例，拿到一张新图先看它的图例。"},
]

EXPLAIN = {
    "T-201": ("竖直的长圆筒，上下是弧形封头，筒里有一道道横着的虚线，那是塔盘。所以这是塔。"
              "ISO 10628-2 表 2 第 2.2 项，登记号 X8101，Tray column (general)（板式塔）。"
              "DEXPI 里是 ProcessColumn（第 661 页）。在这张样本图里它是精馏塔。"
              "注意和容器区分：容器符号的筒里是空的，塔的筒里有塔盘线。"),
    "E-101": ("一个横放的长方形外壳，里面有几道平行的横线，那是管束；左端隔出一格，右端有一个小方框。所以这是管壳式换热器。"
              "ISO 10628-2 表 2 第 3.4 项，登记号 2512，Heat exchanger of floating head type（浮头式），右端的小方框就是浮头。"
              "DEXPI 里是 TubularHeatExchanger（第 746 页），上级类是 HeatExchanger（第 599 页）。"
              "换热器有两股物料各走各的通道（管内和管外），所以图上它接的线比一般设备多：这台接了 {} 条。"),
    "V-201": ("横放的圆筒，两头是弧形封头，筒里是空的。所以这也是容器。"
              "它和第 3 题的储罐用的是同一个符号：ISO 10628-2 表 2 第 1.5 项，登记号 2062，表 2 里画的是竖着的，"
              "这里转了 90°，本工具写作 2062-B。DEXPI 里它是 PressureVessel（第 659 页），储罐是 Tank，"
              "两个类的上级都是 Vessel（第 751 页）。在这张样本图里它是回流罐。"
              "竖放还是横放、叫罐还是压力容器，都不改变大类：筒里空的就是容器。"),
    "P-201A": ("一个圆，两侧各接一条线（进口和出口）；圆里两条斜线从上下汇到右边一个尖角，还有一条横线连到这个尖角。"
               "ISO 10628-2 表 2 第 15 组的液体泵都画成圆，圆里的记号区分泵的种类。这一个是第 15.2 项，登记号 2322，Pump, centrifugal type（离心泵）。"
               "DEXPI 里是 CentrifugalPump（第 485 页），规范的定义是用带叶片的叶轮产生离心力、获得压头的泵。"),
    "T-101": ("竖放的圆筒，两头是弧形封头，筒里是空的。所以这是容器。"
              "ISO 10628-2 表 2 第 1.5 项，登记号 2062，Tank, vessel with dished ends（带碟形封头的罐、容器）。"
              "DEXPI 里它是 Tank（第 732 页），上级类是 Vessel（第 751 页）。"
              "精馏样本图上的回流罐 V-201 用的也是这个符号，只是横着放（本工具写作 2062-B），DEXPI 里它是 PressureVessel，"
              "上级同样是 Vessel。所以光看形状分不出储罐和压力容器，要看位号和数据表。"),
    "P-101": ("又是一个圆，两侧接进出口，所以还是泵；但圆里的记号和离心泵不一样：中间是一短横加一短竖，像活塞。"
              "这是 ISO 10628-2 表 2 第 15.6 项，登记号 X8094，Pump, reciprocating piston type（往复泵，活塞式）。"
              "DEXPI 里是 ReciprocatingPump（第 679 页），规范的定义是容积式泵，靠一个往复运动的元件给流体加压。"
              "它和离心泵的上级类都是 Pump（第 667 页）：大类一样，种类看圆里的记号。"),
}


@lru_cache(maxsize=None)
def _drawing(name: str) -> tuple:
    d = getattr(demo, name)()
    boxes = {o.owner: (o.x0, o.y0, o.x1, o.y1) for o in d._obstacles()}
    return d, dumps(d), (float(d.width), float(d.height)), {i.tag: i for i in d.items if i.tag}, boxes


def _picture(name: str, tag: str) -> tuple[tuple[float, float], str]:
    """A cut around the whole piece of equipment, with the ring around all of it:
    a small ring on the centre would cover the mark inside a pump's circle."""
    d, svg, full, by_tag, boxes = _drawing(name)
    it = by_tag[tag]
    x0, y0, x1, y1 = boxes[it.id]
    ring = math.hypot(x1 - x0, y1 - y0) / 2 + 3
    w = max(2.7 * ring, 60.0)
    h = max(2 * ring + 12, w * 0.65)
    return (it.x, it.y), _crop(svg, full, it.x, it.y, (w, h), ring, text=False)


def build() -> dict:
    # (样本图, 位号)：四个大类各至少一题；容器取竖放的储罐和横放的压力容器（同一个符号），泵取两种
    picks = [("distillation", "T-201"), ("methanol_transfer", "E-101"), ("pump_loop", "T-101"),
             ("distillation", "P-201A"), ("distillation", "V-201"), ("pump_loop", "P-101")]
    items = []
    for n, (name, tag) in enumerate(picks):
        d, _, _, by_tag, _ = _drawing(name)
        it = by_tag[tag]
        key = CATEGORY[it.dexpi_class]
        pipes = sum(1 for p in d.pipes if it.id in (p.from_item, p.to_item))
        at, svg = _picture(name, tag)
        items.append({"id": f"e{n + 1}", "kind": key, "answer": key, "at": at, "tag": tag, "sample": name,
                      "concepts": ["equipment." + key], "why": EXPLAIN[tag].format(pipes), "svg": svg})
    options = [{"key": k, "label": NAMES[k]} for k in (VESSEL, COLUMN, EXCHANGER, PUMP)] + [UNSURE_OPTION]
    return {"id": "equipment", "title": "认设备", "review": REVIEW, "concepts": EQUIPMENT_CONCEPTS,
            "question": "红圈里的设备属于哪一类？", "options": options, "labels": NAMES,
            "kinds": NAMES,
            "takeaway": "认设备先认大类：筒里空的是容器，筒里有塔盘线的是塔，外壳里有管束的是换热器，圆的是泵。"
                        "同一个符号可能是几种设备，细类看位号和数据表。",
            "allright": "全部答对。下一步可以去看真实的图，先把每台设备的大类认出来。",
            "items": items}
