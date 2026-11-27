"""学习单元共用的东西：裁图、样本图、常量。

每个单元是样本图上的一组小块，加一个问题和讲解。

标准答案由程序从图的模型里算出来，不是手写的。讲解是写好的文字，所以单元整体
标为「未经专家确认」，界面要说明这一点；讲解里涉及 HSG 253 的地方都注明了段落，
并且用 tools/hsg253.py 对过原文。
"""
from __future__ import annotations

import re
from functools import lru_cache

from openpnid.demo import distillation
from openpnid.svg import dumps

REVIEW = "unreviewed"
CONNECTED, NOT_CONNECTED, UNSURE = "connected", "not_connected", "unsure"
WINDOW = (84.0, 52.0)          # mm of sheet shown around the spot
RING = 4.5
# 知识点：P&ID 单元和 DEXPI 单元共用的编号。同一个知识点在两边各有题，答完后互相指过去。
# 加知识点就加一行（编号用 `大类.小类`），不要改已有的编号：别的单元和笔记在引用它。
CONCEPTS = {
    "valve.gate": "闸阀", "valve.ball": "球阀", "valve.control": "调节阀（带执行机构的阀）",
    "valve.check": "止回阀", "valve.relief": "安全阀", "valve.inline": "阀门串在线上，线是通的",
    "blind.positive": "盲板和插板（积极隔离）",
    "connection.crossing": "有小半圆的交叉：不相通", "connection.junction": "没有小半圆的相交：相通",
    "line.signal": "仪表信号线，不是管线",
    "line.measuring": "测量线：从被测处引到控制器",
    "loop.control": "控制回路：测量、控制器、阀",
    "isolation.instrument": "拆回路里的仪表会牵动它的阀",
    "equipment.vessel": "容器（罐）", "equipment.column": "塔",
    "equipment.exchanger": "换热器", "equipment.pump": "泵",
    "pipe.fitting": "管件：过滤器、疏水阀、孔板",
    "line.number": "管线号：介质代号、序号、公称直径",
    "flow.path": "顺着物料走：从进料到产品",
    "protect.relief": "安全阀保护谁、泄到哪",
    "offpage.connector": "跨页符：进来、出去、在哪接着画",
    "drawing.titleblock": "图头：图名、图号、版次、张次",
    "isolation.category": "隔离的三档：积极、已证实、未证实",
    "isolation.baseline": "基线标准：附录 6 的选择工具",
    "isolation.practice": "隔离的要点：会失败、对照图、证实、复位",
    "isolation.compare": "自己选隔离点，再和算法对比",
    "tag.identity": "位号和标识",
    "export.own-fields": "本工具自己的字段，DEXPI 里放不放得下", "pipe.segment": "管线段和段内元件的顺序",
}
UNSURE_OPTION = {"key": UNSURE, "label": "我不确定"}
UNSURE_TIP = "说不确定没有错，比猜一个好。下面是这一处该看的地方，下次先找它。"


def _crop(svg: str, full: tuple[float, float], x: float, y: float,
          window: tuple[float, float] = WINDOW, ring: float = RING, up: float = 0.0,
          text: bool = True) -> str:
    """The sample's own SVG, cut down to a window around (x, y) with a ring on the spot.
    `up` moves the window up the sheet, for a symbol with something above it.
    `text=False` hides every label: a question about shape must not print the tag,
    since `FV-201` and `FCV` already say what the valve is."""
    width, height = full
    cx, cy = x, height - y
    w, h = window
    box = f"{max(0, cx - w / 2):.1f} {max(0, cy - up - h / 2):.1f} {w:.1f} {h:.1f}"
    mark = (f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{ring}" fill="none" stroke="#d81e2c" '
            f'stroke-width="0.7"/>')
    out = re.sub(r'viewBox="[^"]*"', f'viewBox="{box}"', svg, count=1)
    out = out.replace('width="100%"', 'width="100%" height="100%"', 1)
    hide = "" if text else "<style>text{display:none}</style>"
    return out.replace("</svg>", hide + mark + "</svg>")


@lru_cache(maxsize=1)
def _sample() -> tuple:
    d = distillation()
    return d, dumps(d), (float(d.width), float(d.height)), {i.tag: i for i in d.items if i.tag}


