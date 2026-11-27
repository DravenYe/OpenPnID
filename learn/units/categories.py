"""单元：隔离方法的三档（阶段三 能量隔离，依据 HSG 253）。

每题在样本图上给一种做法（写在图上的条件框里），问它属于 HSG 253 Figure 4 的哪一档。
答案取规则集 `eip/rules/hsg253.json` 里这种方法的档次；测试再从 Figure 4（第 26 页）的原文排列推一遍。
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from .common import REVIEW, UNSURE_OPTION, _crop, _sample
from .overlay import note

RULES = Path(__file__).resolve().parents[2] / "eip" / "rules" / "hsg253.json"
ROMAN = {"positive": "I", "proved": "II", "non_proved": "III"}
NAMES = {"I": "I 档：积极隔离（positive isolation）", "II": "II 档：已证实隔离（proved isolation）",
         "III": "III 档：未证实隔离（non-proved isolation）"}

CATEGORY_CONCEPTS = [
    {"title": "前两个阶段是为这一步准备的",
     "body": "检修一台设备，要先把它和所有能量源（压力、物料、蒸汽……）断开，这就是隔离。要隔离，先得读懂图："
             "认出阀和盲板、看出哪些线相通、顺着物料找到能量从哪来。从这个单元开始，用的就是前两个阶段学的东西。"
             "依据是英国 HSE 的 HSG 253《The safe isolation of plant and equipment》。"},
    {"title": "三档：I、II、III",
     "body": "HSG 253 Figure 4（第 26 页）把最终隔离的做法分三档。I 档积极隔离：被检修的部分和系统其余部分完全分开，"
             "比如拆掉一段短管，或者阀后加插板。II 档已证实隔离：只用阀，但打开系统前能通过放空或排放点确认阀关严了。"
             "III 档未证实隔离：只用阀，而且没办法在打开前确认阀关严了。"},
    {"title": "同一档里也有高低",
     "body": "HSG 253 第 118 段说，同一档里的方法安全程度并不相同：II 档里双阀加排放（DBB）最可靠，"
             "单阀加排放（SBB）最弱。第 120 段说，一般不应把 SBB 作为处理危险物质的在线设备的最终隔离方法。"
             "第 114 段说，能物理断开就物理断开：确认短管拆掉了，比确认插板装对了容易。"},
]

# (方法 id, 图上的位置, 条件框里的做法描述)
SCENES = [
    ("physical_disconnection", "FV-201>V-201B", "做法：关上游阀后，拆下红圈处这一段短管，两头装盲法兰。"),
    ("dbb", "V-201A", "做法：关两个阀，两阀之间的排放阀打开，确认没有物料漏过来。"),
    ("single_valve", "V-205", "做法：只关红圈里这一个阀，阀后没有放空或排放点。"),
    ("sbb_and_spade", "SB-201", "做法：关一个阀，打开阀后的排放确认关严，再在法兰间装上插板（八字盲板转到实心端）。"),
    ("sbb", "V-208", "做法：关红圈里这一个阀，打开阀后的排放阀，确认没有物料漏过来。"),
    ("double_valve", "V-206A", "做法：关两个串联的阀，两阀之间没有排放点。"),
]


@lru_cache(maxsize=1)
def rules() -> dict:
    return json.loads(RULES.read_text(encoding="utf-8"))


def build() -> dict:
    d, svg, full, by_tag = _sample()
    methods = {m["id"]: m for m in rules()["methods"]}
    cats = rules()["isolation_categories"]
    items = []
    for n, (mid, tag, how) in enumerate(SCENES):
        m = methods[mid]
        roman = ROMAN[m["category"]]
        if ">" in tag:                             # 一段管线：红圈放在两个元件之间
            a, b = (by_tag[t] for t in tag.split(">"))
            x, y = (a.x + b.x) / 2, (a.y + b.y) / 2
        else:
            x, y = by_tag[tag].x, by_tag[tag].y
        keys = ["I", "II", "III"]
        keys = keys[n % 3:] + keys[:n % 3]
        why = (f"这种做法是「{m['label']}」（{m['label_en'] if 'label_en' in m else m['code']}），"
               f"HSG 253 Figure 4（第 26 页）把它列在 {roman} 档。{roman} 档的特征：{cats[m['category']]['features']}")
        if mid == "sbb":
            why += "第 120 段：一般不应把 SBB 作为处理危险物质的在线设备的最终隔离方法，只有风险评估证明可以接受才用。"
        if mid == "single_valve":
            why += "Figure 4 还说，条件允许时应用双阀而不是单阀。"
        if mid == "physical_disconnection":
            why += "第 114 段：能物理断开就物理断开，确认短管拆掉了比确认插板装对了容易。"
        pic = note(_crop(svg, full, x, y, (90.0, 56.0), 6.0), ["设想在红圈处这样做（图上不一定画了这些）：", how.replace("做法：", "")], 30)
        items.append({"id": f"g{n + 1}", "kind": mid, "answer": roman, "at": (x, y), "method": mid,
                      "concepts": ["isolation.category"],
                      "options": [{"key": k, "label": NAMES[k]} for k in keys] + [UNSURE_OPTION],
                      "why": why, "svg": pic})
    return {"id": "categories", "title": "隔离方法的三档", "review": REVIEW, "concepts": CATEGORY_CONCEPTS,
            "question": "按图上条件框里写的做法，这属于 HSG 253 的哪一档隔离？", "options": None, "labels": NAMES,
            "kinds": {s[0]: methods[s[0]]["label"] for s in SCENES},
            "takeaway": "I 档完全分开（拆短管、加插板），II 档只用阀但能在打开前确认关严，III 档只用阀且无法确认。"
                        "同一档里也有高低：DBB 比 SBB 可靠，双阀比单阀好。",
            "allright": "全部答对。下一个单元学怎么决定一次隔离至少要做到哪一档。",
            "items": items}
