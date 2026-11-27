"""DEXPI 单元一：符号在 DEXPI 里叫什么。

取「认符号」单元的那 6 个对象，换一个问法：不是问它画的是什么，而是问它在 DEXPI 文件里是哪个类。
答案是样本图模型里这个对象自己的 `dexpi_class`；答完给的 XML 片段，是从我们真实导出的
DEXPI 文件里一字不改取下来的；类名、页码、RDL、上级类、定义来自规范原文，
由 tools/make_learn_dexpi_facts.py 取出存在 dexpi_facts.json（测试会重新对一遍 PDF）。

讲的是 DEXPI 2 原生 XML（openpnid/dexpi_xml_write.py 写的），不是 Proteus XML。
"""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path

from openpnid.dexpi_xml_write import dumps as dexpi_dumps

from . import symbols
from .common import REVIEW, UNSURE_OPTION, _sample

FACTS = json.loads((Path(__file__).with_name("dexpi_facts.json")).read_text(encoding="utf-8"))

# 位号 -> 这一题挂的知识点（和「认符号」单元一一对应）
TAGS = [("V-201A", "valve.gate"), ("V-205", "valve.ball"), ("FV-201", "valve.control"),
        ("CV-201A", "valve.check"), ("PSV-201", "valve.relief"), ("SB-201", "blind.positive")]

# 选项显示成「类名 · 中文」，中文只是帮不认识英文类名的人；答案按类名判
LABELS = {
    "GateValve": "GateValve · 闸阀", "BallValve": "BallValve · 球阀", "GlobeValve": "GlobeValve · 截止阀",
    "SwingCheckValve": "SwingCheckValve · 旋启式止回阀",
    "SpringLoadedGlobeSafetyValve": "SpringLoadedGlobeSafetyValve · 弹簧安全阀",
    "LineBlind": "LineBlind · 盲板",
}

DEXPI_CONCEPTS = [
    {"title": "DEXPI 文件里每个东西都有一个「类」",
     "body": "P&ID 图上，闸阀是一个符号；DEXPI 文件里，它是一个对象，对象带一个类名（type），例如 Plant/Piping.GateValve。"
             "符号只是画出来给人看的，类名才是软件读文件时认的。这个单元每题给你图上的一个符号，请你选出它在 DEXPI 里的类。"
             "选项后面的中文只是帮你对应，答案按英文类名算。"},
    {"title": "类名是规范定的，RDL 地址让各家软件认同一个意思",
     "body": "类的名字、定义、上级类都写在 DEXPI 2.0.1 规范里，每个类还有一个 RDL 地址（一个网址形式的编号）。"
             "两个软件看到同一个 RDL 地址，就知道说的是同一种东西，不会靠名字猜。答完每题会列出规范页码、RDL 地址和上级类，"
             "并给出我们工具真实导出的那个对象的 XML。本单元讲的是 DEXPI 2 原生 XML，不是多数软件读的 Proteus XML。"},
    {"title": "类名只说它是什么，不说它能不能隔离",
     "body": "「能不能用来隔离、可靠到什么程度」是 HSG 253 的判断，DEXPI 的类里没有这个信息。"
             "我们自己加的字段（比如隔离角色）只能放进 GenericAttributes，别的软件读到的是普通的通用属性，不是标准属性。"
             "所以学会类名，是为了让导出的文件被别的软件读对；隔离的判断仍然要靠 P&ID 单元里学的那些。"},
]

# 每个类答完后的讲解。凡说「规范」的地方，页码和原文都用 tools/dexpi_spec.py 对过，见 dexpi_facts.json。
WHY = {
    "GateValve": ("闸阀在 DEXPI 里是 GateValve。它的上级类是 OperatedValve：规范（第 336 页）说 OperatedValve 是"
                  "「带外部操作机构的阀」，手轮、手柄、执行机构都算。所以从类名看不出这个阀有没有执行机构。"),
    "BallValve": ("球阀在 DEXPI 里是 BallValve，上级类同样是 OperatedValve。球阀和闸阀在 DEXPI 里是并列的两个类，"
                  "区别只在类名：HSG 253 里哪种更适合隔离，DEXPI 不记。"),
    "GlobeValve": ("这是容易糊涂的一题。DEXPI 里没有「调节阀」这个类（规范里没有叫 ControlValve 的类，全文也找不到 control valve 这个词）。"
                   "带执行机构的调节阀，是一个普通的阀类（我们的符号库用 GlobeValve），再加一个单独的对象 ActuatingSystem（规范第 247 页）："
                   "它里面有 ControlledActuator，并用 OperatedValveReference 指回这个阀。下面给出的两段 XML 就是这两个对象。"
                   "也就是说，图上画在一起的阀加执行机构，在 DEXPI 里是分开的两个对象，靠引用连起来。"),
    "SwingCheckValve": ("我们的符号库把这个止回阀符号对应到 SwingCheckValve（旋启式，阀瓣绕铰链摆动）。规范里它的上级类是 CheckValve"
                        "（第 311 页，「只允许流体单向流动的阀」）。图上分不出旋启还是升降时，可以用上级类 CheckValve（它本身也是一个具体的类）；"
                        "这里用具体的子类，是符号库的选择。"),
    "SpringLoadedGlobeSafetyValve": ("安全阀符号（阀上方一根弹簧）在我们的符号库里对应 SpringLoadedGlobeSafetyValve，上级类 SafetyValveOrFitting。"
                                     "注意它的 RDL 地址以 sandbox.dexpi.org 开头，其余几个阀的以 data.posccaesar.org 开头：地址的来源不是同一个。"),
    "LineBlind": ("8 字盲板在 DEXPI 里是 LineBlind，规范（第 334 页）的定义只有一句：「用来堵死一股工艺物料的功能单元」。"
                  "它的上级类是 PipeFitting。重要的限制：LineBlind 自己没有属性，上级类 PipeFitting（第 343 页）只有 "
                  "InsulationThickness、InsulationType、PipingClassCode、PipingComponentName、PipingComponentNumber 五个，"
                  "没有「现在是插入还是抽出」这一项。所以 8 字盲板「实心端对着管道还是空心端对着管道」这个状态，DEXPI 文件本身记不下来。"
                  "能量隔离最关心的恰恰是这个状态，只能靠作业票等别的记录来管（见 learn/FINDINGS-DEXPI.md D-06）。"),
}

XML_NOTE = ("读这段 XML：type 是类名；PersistentIdentifier 是软件给对象的永久编号（规范第 137 页），Context 说是谁给的，"
            "Value 是编号本身；两个 PipingNode 是接管线的两个口，管线怎么接在它们上面，在段的 Connections 里，下一单元讲。")
# 位号写在哪个属性里，随对象不同；写法对不对要分开说
TAG_NOTE = {
    "PipingComponentNumber": ("这个阀的位号写在 PipingComponentNumber 里：规范第 340 页说它是元件的「标识」（例 C2），"
                              "同页的 PipingComponentName 是「用来分类的字符串」，不是位号。DEXPI 2.0.1 自带的参考图和 pyDEXPI "
                              "写的文件也都把阀门位号放在 PipingComponentNumber。本工具原先写错了地方，已改（FINDINGS-DEXPI.md D-05）。"),
    "PositionNumber": ("这个阀的位号写在 PositionNumber 里：规范第 398 页说它是 SafetyValveOrFitting 的「位置号」（例 SV 104.01），"
                       "安全阀这样写和规范一致。同样是位号，阀和安全阀用的属性不一样。"),
}
TAG_PROPERTIES = ("PipingComponentNumber", "PositionNumber")


@lru_cache(maxsize=1)
def exported() -> str:
    """The sample, written as DEXPI 2 XML, once. Each write gives new PersistentIdentifier
    values, so the snippets the page shows must all come from this one text."""
    return dexpi_dumps(_sample()[0])


def _tree() -> ET.Element:
    return ET.fromstring(exported())


def object_for(tag: str) -> tuple[ET.Element, str]:
    """The exported object that carries this tag, and the property that carries it."""
    for obj in _tree().iter("Object"):
        for data in obj.findall("Data"):
            if data.get("property") in TAG_PROPERTIES and data.findtext("String") == tag:
                return obj, data.get("property")
    raise LookupError(tag)


def actuating_system_of(valve: ET.Element) -> ET.Element | None:
    for obj in _tree().iter("Object"):
        if obj.get("type", "").endswith("ActuatingSystem") and any(
                r.get("objects") == "#" + valve.get("id") for r in obj.iter("References")):
            return obj
    return None


def _snippet_of(text: str, object_id: str, lines: int | None = None) -> str:
    """The lines of an exported file that make up one object, as they are there.
    `lines` cuts it to the first n lines (for an object too long to show whole)."""
    rows = text.splitlines()
    start = next(n for n, l in enumerate(rows) if re.search(rf'<Object [^>]*\bid="{re.escape(object_id)}"', l))
    indent = len(rows[start]) - len(rows[start].lstrip())
    if rows[start].rstrip().endswith("/>"):
        return rows[start].strip()
    end = next(n for n in range(start + 1, len(rows))
               if rows[n].strip() == "</Object>" and len(rows[n]) - len(rows[n].lstrip()) == indent)
    got = [l[indent:] for l in rows[start:end + 1]]
    return "\n".join(got[:lines] if lines else got)


def snippet(object_id: str) -> str:
    return _snippet_of(exported(), object_id)


def _facts_rows(cls: str, extra: str | None = None) -> list[list[str]]:
    f = FACTS[cls]
    rows = [["DEXPI 类", f["full"]], ["规范页码", f"第 {f['page']} 页"], ["RDL 地址", f["rdl"] or "无"],
            ["上级类", ", ".join(f["supertypes"]) or "无"]]
    if f["definition"]:
        rows.append(["规范的定义", f["definition"]])
    if extra:
        g = FACTS[extra]
        rows += [["配套的类", g["full"]], ["配套类的页码", f"第 {g['page']} 页"], ["配套类的 RDL 地址", g["rdl"]]]
    return rows


def _options(correct: str, n: int, pool: list[str]) -> list[dict]:
    others = [k for k in pool if k != correct]
    others = others[n % len(others):] + others[:n % len(others)]
    keys = [correct] + others[:3]
    shift = n % 4
    keys = keys[shift:] + keys[:shift]
    return [{"key": k, "label": LABELS[k]} for k in keys] + [UNSURE_OPTION]


def build() -> dict:
    d, _svg, _full, by_tag = _sample()
    base = {i["tag"]: i for i in symbols.build()["items"]}
    classes = [by_tag[tag].dexpi_class for tag, _ in TAGS]
    items = []
    for n, (tag, concept) in enumerate(TAGS):
        cls = classes[n]
        valve, prop = object_for(tag)
        blocks = [{"title": f"{tag} 在导出的 DEXPI 文件里（{cls}）", "code": snippet(valve.get("id"))}]
        why = WHY[cls]
        act = actuating_system_of(valve)
        if act is not None:
            blocks.append({"title": "和它配套的 ActuatingSystem（图上画在一起，文件里是另一个对象）",
                           "code": snippet(act.get("id"))})
        items.append({
            "id": f"d{n + 1}", "kind": cls, "answer": cls, "at": base[tag]["at"], "tag": tag,
            "concepts": [concept], "options": _options(cls, n, classes),
            "why": "\n".join([why, XML_NOTE, TAG_NOTE[prop]]),   # 一段一个文本节点，页面分段显示，翻译才对得上
            "facts": _facts_rows(cls, "ActuatingSystem" if act is not None else None),
            "xml": blocks, "svg": base[tag]["svg"]})
    return {"id": "dexpi-symbols", "track": "dexpi", "title": "DEXPI：符号叫什么", "review": REVIEW, "concepts": DEXPI_CONCEPTS,
            "question": "红圈里的符号，在 DEXPI 里是哪个类？", "options": None,
            "labels": LABELS, "kinds": LABELS,
            "allright": "全部答对。下一步看 DEXPI 单元二：图上的线、位号、交叉，在 DEXPI 里是什么。",
            "takeaway": "符号在 DEXPI 里是一个带类名的对象；类名由规范定，RDL 地址让各家软件认同一个意思。"
                        "调节阀没有专门的类，是阀加一个 ActuatingSystem；8 字盲板的类 LineBlind 记不下插入还是抽出。"
                        "类名不说能不能隔离，那是 HSG 253 的判断。",
            "items": items}
