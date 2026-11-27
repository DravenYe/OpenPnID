"""单元：选隔离方法的起点：基线标准（阶段三 能量隔离，依据 HSG 253 附录 6）。

每题红圈套在一条管线的管线号上，公称直径从标注上读；物质类别、压力、位置因子写在条件框里（图纸给不出这些）。
答案由程序按规则集里的表 D、表 F、表 G 一步步查出来；测试从 HSG 253 第 63、64 页的原文表格再查一遍。
"""
from __future__ import annotations

from .categories import rules
from .common import REVIEW, UNSURE_OPTION, _crop, _sample
from .linenumbers import _labels
from .overlay import note

NAMES = {"R": "R：要进一步考虑（风险是否可接受、要不要扩大范围或停车）", "I": "基线是 I 档：积极隔离",
         "II": "基线是 II 档：已证实隔离", "III": "基线是 III 档：未证实隔离"}

BASELINE_CONCEPTS = [
    {"title": "至少要做到哪一档",
     "body": "上一个单元学了三档。一次隔离至少要做到哪一档，HSG 253 附录 6 给了一个选择工具（第 59 页起）："
             "管线尺寸加压力，查表 D 得释放因子；释放因子加位置因子，查表 F 得结果因子；结果因子加物质类别，"
             "查表 G 得基线标准。三步都是查表，这个单元就练查表。"},
    {"title": "基线只是起点",
     "body": "HSG 253 第 115 段说，选择工具可以辅助、但不能替代有能力的人的技术判断；第 117 段说，基线未必就是最终的隔离方法。"
             "附录 6 第 17、18 段说，选定最终方法前要考虑全部相关风险；做不到基线，可能要改变作业方法、推迟作业或加措施。"},
    {"title": "选择工具不管的情况",
     "body": "HSG 253 第 116 段：选择工具不适用于进入受限空间、管道（pipeline）隔离、长期隔离，"
             "以及隔离失败后果灾难性或难以恢复的情况。这些情况要单独评估。"
             "另外，物质类别、压力、位置因子图纸上给不出，要由工程师填；这个单元把它们写在条件框里。"},
]

# (管线号, 物质类别, 压力 barg, 位置因子)
CASES = [("BZ-2002", "2", 3, "M"), ("BZ-2002", "2", 15, "H"), ("CW-3001", "5", 4, "L"),
         ("TL-2008", "2", 60, "H"), ("BZ-2007", "3", 12, "M")]
LOCATION = {"H": "H（处于风险的人多于 10 人，设备拥挤，可能升级）", "M": "M（3–10 人，设备不拥挤，或开阔区少量设备）",
            "L": "L（1–2 人，偏远的单台设备）"}


def size_bucket(dn: str) -> str:
    cm = int(dn) / 10                          # 本工具的换算：DN/10 约等于厘米（规则集 verification_needed）
    return "≥20 cm" if cm >= 20 else "≤5 cm" if cm <= 5 else "5–20 cm"


def pressure_bucket(barg: float) -> str:
    return ">50 barg" if barg > 50 else "10–50 barg" if barg > 10 else "≤10 barg"


def lookup(dn: str, category: str, barg: float, location: str) -> tuple[str, str, str, str, str]:
    q = rules()["qra_matrix"]
    size, press = size_bucket(dn), pressure_bucket(barg)
    release = q["release_factor_table"]["table"][size][press]
    outcome = q["outcome_factor_table"]["table"][location][release]
    return size, press, release, outcome, q["baseline_matrix"]["table"][category][outcome]


def build() -> dict:
    d, svg, full, _ = _sample()
    spots = _labels(svg, full[1])
    pipe_of = {p.line_number: p for p in d.pipes}
    subst = rules()["qra_matrix"]["substance_categories"]
    items = []
    for n, (line, cat, barg, loc) in enumerate(CASES):
        p = pipe_of[line]
        x, y, ring = spots[f"{line}-DN{p.dn}"]
        size, press, release, outcome, base = lookup(p.dn, cat, barg, loc)
        keys = ["R", "I", "II", "III"]
        keys = keys[n % 4:] + keys[:n % 4]
        given = [f"题目给定：物质类别 {cat}（{subst[cat]['label']}）", f"压力 {barg} barg，位置因子 {LOCATION[loc]}",
                 "管线尺寸：从红圈里的管线号读。"]
        # 一步一段：页面一段一个节点、整段查词典
        steps = [f"红圈里的管线号是 {line}-DN{p.dn}，公称直径 DN{p.dn}，按本工具的换算（DN/10 约等于厘米）约 "
                 f"{int(p.dn) / 10:g} cm，属于「{size}」。压力 {barg} barg 属于「{press}」。",
                 f"查表 D（第 63 页）：释放因子 {release}。位置因子 {loc}，查表 F（第 63 页）：结果因子 {outcome}。",
                 (f"物质类别 {cat}，查表 G（第 64 页）：R。R 的意思是要考虑风险是否可接受，或者通过降低风险的措施、"
                  "扩大隔离范围、停车来降低风险（附录 6 第 16 段）。") if base == "R" else
                 f"物质类别 {cat}，查表 G（第 64 页）：基线 {base} 档。",
                 "这是基线，不是最终答案：最终方法要由有能力的人综合全部风险来定（第 115、117 段）。"]
        if press == "≤10 barg" and barg == 10:
            steps.append("注意表 D 原文第三档写的是「<10 barg」，没有说正好 10 barg 怎么算。")
        why = "\n".join(steps)
        items.append({"id": f"q{n + 1}", "kind": "baseline", "answer": base, "at": (x, y),
                      "case": {"line": line, "dn": p.dn, "category": cat, "barg": barg, "location": loc},
                      "concepts": ["isolation.baseline"],
                      "options": [{"key": k, "label": NAMES[k]} for k in keys] + [UNSURE_OPTION], "why": why,
                      "svg": note(_crop(svg, full, x, y, (80.0, 60.0), ring), given, 30)})
    return {"id": "baseline", "title": "基线标准：至少做到哪一档", "review": REVIEW, "concepts": BASELINE_CONCEPTS,
            "question": "按 HSG 253 附录 6 的选择工具，这条管线隔离的基线标准是什么？", "options": None, "labels": NAMES,
            "kinds": {"baseline": "查表定基线"},
            "takeaway": "管线尺寸加压力查表 D，加位置因子查表 F，加物质类别查表 G。查出来的是基线，是起点，"
                        "最终方法由有能力的人定；受限空间、长期隔离等情况不能用这个工具。",
            "allright": "全部答对。下一个单元看隔离从准备到复位的几个要点。",
            "items": items}
