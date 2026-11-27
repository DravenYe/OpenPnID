"""单元：读图头（阶段二 读懂图）。

拿到一张图，第一眼看图头：图名、图号、版次、张次。答案取样本图的图头数据（`title_block`），
红圈的位置取图上那一格文字的坐标。图例的读法现有资料里没有可引的原文，这个单元不出。
"""
from __future__ import annotations

import re

from openpnid import demo

from .common import REVIEW, UNSURE_OPTION, _sample
from .overlay import crop_at

TITLE_CONCEPTS = [
    {"title": "第一眼看图头",
     "body": "图头（标题栏）一般在图的右下角，写着这张图是什么：图名、图号、版次、张次、装置名、设计和审核的人。"
             "读图前先看它，确认手里这张就是你要的那张、是最新的那一版。"},
    {"title": "图号和版次为什么要紧",
     "body": "同一个装置的图会改很多次，每改一次升一个版次。HSG 253 第 74 段说，隔离要对照装置当前的 P&ID 检查，"
             "并标在一份合适的 P&ID 复印件上；图和现场不符，要重新评估隔离要求，并在更正后的图上确认。"
             "拿错一版图，后面读得再对也白读。"},
    {"title": "DEXPI 里也有这几样",
     "body": "DEXPI 2.0.1 把图号、图名、版次放在图的元数据里：DrawingNumber、DrawingName（第 79 页）、"
             "RevisionNumber（第 83 页）。各家图头的版式不同，但这几样几乎都有。"},
]


def _cells(svg: str, height: float) -> dict[str, tuple[float, float, float]]:
    """Text in the title block → (x, y in model coordinates, ring radius)."""
    out = {}
    for m in re.finditer(r'<text x="([\d.]+)" y="([\d.]+)"([^>]*)>([^<]+)</text>', svg):
        x, y = float(m.group(1)), float(m.group(2))
        if x < 640 or y < 505:
            continue
        size = float(re.search(r'font-size="([\d.]+)"', m.group(3)).group(1))
        wide = sum(size * (1.0 if ord(c) > 0x2E80 else 0.58) for c in m.group(4))
        if 'text-anchor="start"' in m.group(3):
            x += wide / 2
        out.setdefault(m.group(4), (x, height - y + 0.35 * size, (max(wide / 2 + 1.5, 3.5), size * 0.9)))
    return out


def build() -> dict:
    d, svg, full, _ = _sample()
    tb = d.title_block
    cells = _cells(svg, full[1])
    centre, window = (742.0, 49.0), (210.0, 84.0)
    others = [demo.methanol_transfer(), *demo.two_sheet_unit().sheets]
    items = []

    def add(kind, answer, text, keys, names, why):
        x, y, ring = cells[text]
        items.append({"id": f"t{len(items) + 1}", "kind": kind, "answer": answer, "at": (x, y),
                      "concepts": ["drawing.titleblock"],
                      "options": [{"key": k, "label": names[k]} for k in keys] + [UNSURE_OPTION], "why": why,
                      "svg": crop_at(svg, full, centre, (x, y), window, ring)})

    nos = [tb.drawing_no] + [o.drawing_no for o in others][:2]
    nos = nos[1:2] + nos[:1] + nos[2:]
    add("drawing_no", tb.drawing_no, tb.drawing_no, nos, {n: f"图号是 {n}" for n in nos},
        f"红圈在「图号 Drawing no.」那一格，写的是 {tb.drawing_no}。图号是这张图在整套图纸里的编号，"
        "找图、引用图、在隔离方案里写「依据哪张图」，都用它。不要和设备位号（T-201）、管线号（BZ-2001）混。")
    revs = ["0", "1", "2"]
    add("revision", tb.revision, tb.revision, revs, {r: f"现在是第 {r} 版" for r in revs},
        f"红圈在「版次 Rev」那一格，写的是 {tb.revision}。图头上方的修改记录表里也只有一行版次 "
        f"{tb.revisions[-1]['rev']}，说明是「{tb.revisions[-1]['note']}」。图每改一次升一个版次，"
        "HSG 253 第 74 段要求隔离对照装置当前的 P&ID：用之前先确认手里的是最新版。")
    total = tb.sheet.split("/")[1]
    sheets = {"one": f"这一套共 {total} 张，这是第 {tb.sheet.split('/')[0]} 张",
              "two": "这一套共 2 张，这是第 1 张", "first": "看不出一套有几张"}
    add("sheet", "one", tb.sheet, ["two", "first", "one"], sheets,
        f"红圈在「张次 Sheet」那一格，写的是 {tb.sheet}：斜线前面是第几张，后面是一共几张。"
        "一套图有好几张时，管线会画到图边、用跨页符接到别的张上（见「跨页连接」单元）。")
    titles = [tb.title] + [o.title_block.title for o in others[:1]]
    titles = titles + ["苯—甲苯精馏 工艺流程图（PFD）"] if len(titles) < 3 else titles
    keys = [titles[1], titles[2], titles[0]]
    add("title", tb.title, tb.title, keys, {t: f"图名是「{t}」" for t in keys},
        f"红圈在「图名 Title」那一格，写的是「{tb.title}」：管道及仪表流程图，也就是 P&ID。"
        "图名说明这张图画的是哪个装置的哪一部分，是什么类型的图。工艺流程图（PFD）和 P&ID 不是一种图："
        "DEXPI 2.0.1 第 8 页把 PFD 归在 process model（工艺模型），把 P&ID 归在 plant model（装置模型）。")

    names = {}
    for it in items:
        for o in it["options"]:
            names.setdefault(o["key"], o["label"])
    return {"id": "titleblock", "title": "读图头", "review": REVIEW, "concepts": TITLE_CONCEPTS,
            "question": "看红圈处，下面哪一句说得对？", "options": None, "labels": names,
            "kinds": {"drawing_no": "图号", "revision": "版次", "sheet": "张次", "title": "图名"},
            "takeaway": "读图先看图头：图名说明是什么图，图号用来找它、引用它，版次确认是不是最新的，张次告诉你一套有几张。",
            "allright": "全部答对。下一步拿到真实的图，先把图头读一遍再往下看。",
            "items": items}
