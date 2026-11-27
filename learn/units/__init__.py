"""学习单元的登记处。

加一个单元：在本目录新建 `<名字>.py`，写一个 `build()` 返回单元字典（格式见 learn/README.md），
再在下面的 `BUILDERS` 里登记一行。其余（接口、页面、判对错）不用动。
"""
from __future__ import annotations

from functools import lru_cache

from . import (baseline, categories, compare, connect, dexpi_reading, dexpi_reverse, dexpi_symbols, equipment, fittings, flow, keypoints,
               linenumbers, loops, offpage, protect, symbols, titleblock, wholesheet)
from .common import CONCEPTS, CONNECTED, NOT_CONNECTED, UNSURE, UNSURE_TIP, dumps  # noqa: F401
from .connect import _cross  # noqa: F401  (tests re-derive the signal-line crossings)

# P&ID 单元按三个阶段排（learn/CURRICULUM-PID.md），DEXPI 单元在后
BUILDERS = [connect.build, symbols.build, equipment.build, fittings.build, linenumbers.build,          # 打基础
            titleblock.build, flow.build, loops.build, protect.build, offpage.build, wholesheet.build,  # 读懂图
            categories.build, baseline.build, keypoints.build, compare.build,                           # 能量隔离
            dexpi_symbols.build, dexpi_reading.build, dexpi_reverse.build]


@lru_cache(maxsize=1)
def _units() -> dict:
    return {u["id"]: u for u in (build() for build in BUILDERS)}


# 单元的类别：每个单元字典可带 "track"，不写就是 P&ID；页面按它分组，同一知识点跨类别互相指
TRACKS = {"pid": "P&ID 知识", "dexpi": "DEXPI 知识"}


def unit(unit_id: str) -> dict | None:
    return _units().get(unit_id)


def catalog() -> list[dict]:
    return [{"id": u["id"], "title": u["title"], "count": len(u["items"]), "review": u["review"],
             "track": u.get("track", "pid"), "track_label": TRACKS[u.get("track", "pid")]}
            for u in _units().values()]


def public(unit_id: str) -> dict | None:
    """What the page may see before answering: no answers, no explanations."""
    u = unit(unit_id)
    if u is None:
        return None
    # question：这一题自己的题干（没有就用单元的）。题干不含答案，可以先给
    items = [{"id": i["id"]} | ({"options": i["options"]} if "options" in i else {})
             | ({"question": i["question"]} if "question" in i else {})
             | ({"given": i["given"]} if "given" in i else {}) for i in u["items"]]
    return {k: v for k, v in u.items() if k != "items"} | {"items": items}


def picture(unit_id: str, item_id: str) -> str | None:
    item = _item(unit_id, item_id)
    return item["svg"] if item else None


def _item(unit_id: str, item_id: str) -> dict | None:
    u = unit(unit_id)
    return next((i for i in u["items"] if i["id"] == item_id), None) if u else None


def _label(u: dict, item: dict) -> str:
    """A question's own option wording first (the same key can read differently from one question to the next)."""
    own = {o["key"]: o["label"] for o in item.get("options") or []}
    return own.get(item["answer"]) or u["labels"][item["answer"]]


def check(unit_id: str, item_id: str, choice: str) -> dict | None:
    item, u = _item(unit_id, item_id), unit(unit_id)
    if item is None:
        return None
    allowed = {o["key"] for o in (item.get("options") or u["options"])}
    if choice not in allowed:
        return None
    out = {"concepts": [{"id": c, "name": CONCEPTS[c]} for c in item.get("concepts", [])],
           "correct": choice == item["answer"], "answer": item["answer"],
           "answer_label": _label(u, item), "why": item["why"],
           "kind": item["kind"], "unsure": choice == UNSURE}
    # 答完才给：DEXPI 里的样子。xml 是 [{title, code}]，facts 是 [[名称, 内容]]，由单元从导出结果和规范里取
    for extra in ("xml", "facts"):
        if item.get(extra):
            out[extra] = item[extra]
    if choice == UNSURE:
        out["tip"] = UNSURE_TIP
    return out


def concept_items(concept_id: str) -> dict | None:
    """Which questions teach this knowledge point, across every unit. Only where to find them:
    no answers, so the page may show it after answering one of them."""
    if concept_id not in CONCEPTS:
        return None
    found = [{"unit": u["id"], "unit_title": u["title"], "track": u.get("track", "pid"), "track_label": TRACKS[u.get("track", "pid")], "item": i["id"], "n": n}
             for u in _units().values() for n, i in enumerate(u["items"], 1)
             if concept_id in i.get("concepts", [])]
    return {"id": concept_id, "name": CONCEPTS[concept_id], "items": found}
