"""单元二：认符号。"""
from __future__ import annotations

from .common import REVIEW, UNSURE_OPTION, _crop, _sample

SYMBOL_CONCEPTS = [
    {"title": "认符号，是为了知道哪些能用来隔离",
     "body": "能量隔离要在图上找「能把通路切断的东西」。不同的符号，隔离的可靠程度差很多："
             "有的可以用，有的要加条件才能用，有的一般不用来隔离。先认出它是什么，才谈得上选。"},
    {"title": "看形状，不看位号",
     "body": "位号里的字母不一定可靠，图上的符号形状才是依据。这个单元每题给一个红圈，"
             "请你只看形状，选出它是什么。"},
    {"title": "各家的符号不完全一样",
     "body": "这个单元用的是本工具符号库里的画法。别的图纸的画法会有差别，拿到新图先看它的图例，"
             "图例里没有的符号，不要硬猜，列进待确认清单。"},
]

# key -> (名称, 看什么, 能不能隔离)；隔离那一句的依据已用 tools/hsg253.py 对过原文
SYMBOLS = {
    "gate": ("闸阀", "两个尖对尖的三角形，像一个蝴蝶结，中间有一条竖线（阀杆）。",
             "HSG 253 附录 4 表 A（第 51 页）把闸阀列为「可用」，但密封面会因腐蚀和冲蚀变差，"
             "安全性靠挂牌和管理措施来保证。"),
    "ball": ("球阀", "蝴蝶结的中间多了一个空心圆。",
             "HSG 253 附录 4 表 A（第 51 页）说，球阀在密封性上是最好的选择，前提是阀体和内件材料"
             "与介质相容；通常固定在全开或全关，密封面不会被物料冲刷。"),
    "control": ("调节阀", "蝴蝶结的中间是一个实心圆点，上面连着一个小圆圈：那是执行机构，推动阀门开合的就是它。",
                "HSG 253 附录 4 第 2 段（第 50 页）说，控制阀和节流阀一般不适合用于隔离；"
                "确需使用远程操作的阀时，要按第 153 段锁定、断开动力并测试。"),
    "check": ("止回阀", "一个方框，里面一条斜线，一角有个实心圆点。",
              "止回阀只允许一个方向的流动。HSG 253 表 A（第 51 页）只把螺杆式止回阀列为可用，"
              "普通止回阀没有列入，所以本工具不把它当作隔离手段。"),
    "relief": ("安全阀", "阀门符号上方有一根弹簧（锯齿线）。",
               "HSG 253 附录 4 第 2 段（第 50 页）说，安全阀不应用于隔离，除非有专门的方法把它"
               "关闭并锁住，并且能试压。"),
    "blind": ("8 字盲板", "一个空心圆和一个实心圆连在一起，像个 8 字：实心的一端表示堵死，空心的一端表示通。",
              "8 字盲板、插板这类实心的板夹在法兰中间，属于「积极隔离」，装没装上看得见"
              "（HSG 253 附录 5 表 B，第 53 页）。它是最可靠的一类。"),
}
POOL = list(SYMBOLS)


def _options(correct: str, n: int) -> list[dict]:
    """The right answer and three others, in an order that moves from question to question,
    so the right one is not always in the same place."""
    others = [k for k in POOL if k != correct]
    others = others[n % len(others):] + others[:n % len(others)]
    keys = [correct] + others[:3]
    shift = n % 4
    keys = keys[shift:] + keys[:shift]
    return [{"key": k, "label": SYMBOLS[k][0]} for k in keys] + [UNSURE_OPTION]


def build() -> dict:
    d, svg, full, by_tag = _sample()
    # (答案, 位号, 窗口, 视图上移)
    picks = [("gate", "V-201A", (44.0, 28.0), 0.0), ("ball", "V-205", (44.0, 28.0), 0.0),
             ("control", "FV-201", (50.0, 36.0), 6.0), ("check", "CV-201A", (44.0, 28.0), 0.0),
             ("relief", "PSV-201", (44.0, 32.0), 3.0), ("blind", "SB-201", (44.0, 28.0), 0.0)]
    items = []
    for n, (key, tag, window, up) in enumerate(picks):
        it = by_tag[tag]
        items.append({"id": f"s{n + 1}", "kind": key, "answer": key, "at": (it.x, it.y), "tag": tag,
                      "concepts": [{"gate": "valve.gate", "ball": "valve.ball", "control": "valve.control",
                                    "check": "valve.check", "relief": "valve.relief",
                                    "blind": "blind.positive"}[key]],
                      "options": _options(key, n),
                      "why": f"{SYMBOLS[key][1]}\n{SYMBOLS[key][2]}",
                      "svg": _crop(svg, full, it.x, it.y, window, 5.5, up, text=False)})
    return {"id": "symbols", "title": "认符号", "review": REVIEW, "concepts": SYMBOL_CONCEPTS,
            "question": "红圈里的符号是什么？", "options": None,
            "labels": {k: v[0] for k, v in SYMBOLS.items()},
            "kinds": {k: v[0] for k, v in SYMBOLS.items()},
            "allright": "全部答对。下一步可以去看真实的图，用这些办法认符号。",
            "takeaway": "认符号看形状：蝴蝶结里有没有圆、有没有点、有没有执行机构，方框里有没有斜线。"
                        "按 HSG 253 表 A、表 B，能隔离的程度由高到低大致是：盲板，球阀，闸阀；调节阀、止回阀、安全阀一般不用。",
            "items": items}


