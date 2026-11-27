"""单元：管线号和介质代号（阶段一 打基础）。

答案取管线在模型里的属性（`line_number`、`fluid_code`、`dn`），红圈的位置取图上管线号标注的坐标。
管线号的格式是本工具的写法，讲解里这样说明；DEXPI 只规定有这几个属性，不规定格式。
"""
from __future__ import annotations

import re

from .common import REVIEW, UNSURE_OPTION, _crop, _sample
from .overlay import crop_at

LINE_CONCEPTS = [
    {"title": "管线号是管线的名字",
     "body": "设备有位号，管线有管线号。本工具把管线号写成「介质代号-序号-DN公称直径」，比如 BZ-2002-DN150："
             "BZ 是介质代号，2002 是序号，DN150 是公称直径。"
             "DEXPI 2.0.1 里这三样是 PipingNetworkSystem（管线系统）的三个属性：LineNumber（第 380 页）、"
             "FluidCode（第 377 页）、NominalDiameterRepresentation（第 381 页）。"},
    {"title": "一条管线只标一次",
     "body": "一条管线从头到尾可能经过好几个阀和管件，图上通常只在一处写管线号。"
             "红圈落在没写字的那一段时，顺着线往上游或下游找到标注；中间隔着的阀门和管件不改变管线号。"},
    {"title": "格式各家不同",
     "body": "DEXPI 只规定有管线号、介质代号、公称直径这些属性，不规定怎么拼成一个号；"
             "规范还特意说介质代号的取值没有限制（第 377 页）。所以各单位的管线号格式不一样，"
             "介质代号是什么意思，要看图例里的介质代号表。这张样本图没有图例，所以这个单元只问读法，不问代号的意思。"},
]

FORMAT = ("本工具的管线号是「介质代号-序号-DN公称直径」。"
          "DEXPI 2.0.1 里介质代号是 FluidCode（第 377 页），公称直径是 NominalDiameterRepresentation（第 381 页），"
          "规范只说它们是管线系统的属性，不规定怎么写进管线号。")


def _labels(svg: str, height: float) -> dict[str, tuple[float, float]]:
    """Where each pipe's label is printed, in model coordinates (Y up)."""
    out = {}
    for m in re.finditer(r'<text x="([\d.]+)" y="([\d.]+)"([^>]*)>([A-Z]{2}-\d{4}-DN\d+)</text>', svg):
        x, size = float(m.group(1)), float(re.search(r'font-size="([\d.]+)"', m.group(3)).group(1))
        wide = 0.58 * size * len(m.group(4))              # 字宽的估计，只用来定红圈
        if 'text-anchor="start"' in m.group(3):
            x += wide / 2
        out[m.group(4)] = (x, height - float(m.group(2)) + 0.35 * size, wide / 2 + 1.5)
    return out


def _with_unsure(keys, names):
    return [{"key": k, "label": names[k]} for k in keys] + [UNSURE_OPTION]


def build() -> dict:
    d, svg, full, by_tag = _sample()
    tag_of = {i.id: i.tag or i.id for i in d.items}
    spots = _labels(svg, full[1])
    pipe_of = {p.line_number: p for p in d.pipes}            # 同号的几段取最后一段，只用来读属性
    items = []

    def add(kind, answer, at, keys, names, why, window, ring=6.0, centre=None):
        if len(at) == 3:                                  # 标注：红圈按字宽放大
            at, ring = at[:2], at[2]
        pic = (crop_at(svg, full, centre, at, window, ring) if centre
               else _crop(svg, full, at[0], at[1], window, ring))
        items.append({"id": f"n{len(items) + 1}", "kind": kind, "answer": answer, "at": at,
                      "concepts": ["line.number"], "options": _with_unsure(keys, names), "why": why,
                      "svg": pic})

    def label(line):
        p = pipe_of[line]
        return f"{p.line_number}-DN{p.dn}"

    # 1 介质代号
    p = pipe_of["BZ-2002"]
    codes = ["CW", "BZ", "TL", "LS"]
    add("fluid", p.fluid_code, spots[label("BZ-2002")], codes, {c: f"介质代号是 {c}" for c in codes},
        f"红圈里的标注是 {label('BZ-2002')}，第一段 {p.fluid_code} 就是介质代号。{FORMAT}", (70.0, 40.0))
    # 2 公称直径
    p = pipe_of["CW-3001"]
    dns = ["50", "80", "100", "150"]
    add("dn", p.dn, spots[label("CW-3001")], dns, {n: f"公称直径 DN{n}" for n in dns},
        f"红圈里的标注是 {label('CW-3001')}，最后一段 DN{p.dn} 就是公称直径。\n" + FORMAT, (70.0, 40.0))
    # 3 没写字的一段：往上游找标注
    seg = next(q for q in d.pipes if tag_of[q.from_item] == "FV-201")
    chain, cur = [], seg
    while True:
        prev = next((q for q in d.pipes if q.to_item == cur.from_item and q.line_number == seg.line_number), None)
        if prev is None:
            break
        chain.append(tag_of[prev.to_item])
        cur = prev
    (x1, y1), (x2, y2) = d.route(seg)[:2]
    at = ((x1 + x2) / 2, (y1 + y2) / 2)
    lines = [seg.line_number, "BZ-2002", "BZ-2012", "CW-3001"]
    lines = lines[2:3] + lines[:1] + lines[3:] + lines[1:2]
    add("same_line", seg.line_number, at, lines, {n: f"管线号是 {n}" for n in lines},
        f"红圈这一段（{tag_of[seg.from_item]} 到 {tag_of[seg.to_item]}）上没有写管线号。往上游找：经过 "
        f"{'、'.join(chain)}，到进料口那一段写着 {label(seg.line_number)}。"
        f"中间隔着阀门和孔板，管线号不变：这一整条进料线都是 {seg.line_number}。",
        (160.0, 56.0), 5.0, centre=(135.0, 305.0))
    # 4 介质代号
    p = pipe_of["TL-2008"]
    add("fluid", p.fluid_code, spots[label("TL-2008")], codes[::-1], {c: f"介质代号是 {c}" for c in codes},
        f"红圈里的标注是 {label('TL-2008')}，第一段 {p.fluid_code} 是介质代号。和第 1 题的 BZ 不同，"
        "说明这两条线里走的不是同一种物料；具体是什么，要查图例里的介质代号表。", (70.0, 40.0))
    # 5 标注的结构
    p = pipe_of["BZ-2007"]
    parts = {"dn": f"DN 后面的 {p.dn} 是公称直径", "seq": f"DN 后面的 {p.dn} 是管线序号",
             "pressure": f"DN 后面的 {p.dn} 是设计压力"}
    add("part", "dn", spots[label("BZ-2007")], ["seq", "dn", "pressure"], parts,
        f"红圈里的标注是 {label('BZ-2007')}。按本工具的格式，三段依次是介质代号 {p.fluid_code}、序号 "
        f"{p.line_number.split('-')[1]}、公称直径 DN{p.dn}。压力不写在管线号里，它是管线的另一个属性。\n" + FORMAT,
        (70.0, 40.0), 9.0)

    names = {}
    for it in items:
        for o in it["options"]:
            names.setdefault(o["key"], o["label"])
    return {"id": "linenumbers", "title": "管线号和介质代号", "review": REVIEW, "concepts": LINE_CONCEPTS,
            "question": "看红圈处，下面哪一句说得对？", "options": None, "labels": names,
            "kinds": {"fluid": "介质代号", "dn": "公称直径", "same_line": "没写字的一段", "part": "管线号的结构"},
            "takeaway": "管线号是管线的名字：本工具写成介质代号-序号-DN公称直径。一条线只标一次，中间的阀不改变它。",
            "allright": "全部答对。下一步可以去看真实的图，先找到它的图例里管线号的格式说明。",
            "items": items}
