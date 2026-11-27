"""DEXPI 单元二：图上的东西，在 DEXPI 里是什么。

单元一问「符号叫什么」，这个单元问「图上的画法，在文件里落成了什么」：交叉的小半圆、三通、仪表线、
元件前后怎么接、没有位号会怎样、本工具自己的字段放不放得下。重点是几处最容易想当然的地方，
每一处都由程序对导出文件做一次实验得出，不手写：

- 有的题是数导出文件里的东西（小半圆处有没有对象、仪表线的类有几个）；
- 有的题先改一份样本图的副本（清空一个位号、给塔填上自己的字段），再导出，看文件变成什么样。

讲的是 DEXPI 2 原生 XML（openpnid/dexpi_xml_write.py），涉及 Proteus 的地方会说明。
规范事实来自 dexpi_facts.json；本工具和规范对不上的地方记在 learn/FINDINGS-DEXPI.md，题里按实际说。
"""
from __future__ import annotations

import copy
import re
import xml.etree.ElementTree as ET
from functools import lru_cache

from openpnid import proteus
from openpnid.dexpi_xml_write import build as dexpi_build
from openpnid.dexpi_xml_write import dumps as dexpi_dumps
from openpnid.layout import jump_points, signal_lines

from . import connect
from .common import REVIEW, UNSURE_OPTION, _crop, _sample
from .dexpi_symbols import FACTS, _facts_rows, _snippet_of

READING_CONCEPTS = [
    {"title": "图上画出来的，文件里不一定有",
     "body": "P&ID 是给人看的图，DEXPI 文件记的是「有什么东西、它们怎么连」。所以有些画法在文件里没有对应的对象，"
             "有些东西图上看不出、文件里却有。这个单元每题给你图上的一处，问它在导出的 DEXPI 里是什么，"
             "答完给出本工具真实导出的内容来对照。"},
    {"title": "连接靠节点和管子，不靠位置",
     "body": "DEXPI 里元件有「接口」（PipingNode），管子（Pipe）记着它从哪个元件的哪个接口出来、到哪个元件的哪个接口去。"
             "谁和谁相邻，是这样记的；坐标只用来画图。规范里段里的元件列表和连接列表都是无序的，先后顺序没有意义。"},
    {"title": "有的信息 DEXPI 记不下，有的信息我们没写",
     "body": "两种情况要分开。一种是 DEXPI 本身表达不了（比如本工具自己加的字段）；另一种是规范有，但我们的导出还没写"
             "（比如仪表线）。学的时候要分清：前者是标准的限制，后者是本工具要改进的地方，都记在 learn/FINDINGS-DEXPI.md。"
             "本单元讲的是 DEXPI 2 原生 XML，不是多数软件读的 Proteus XML，两者写的东西不完全一样。"},
]

# ---- 选项 ----------------------------------------------------------------------------------
NONE, JOINED, HOP = "none", "joined", "hop"
TEE, SHARED, TWO_PIPES = "tee", "shared", "two_pipes"
ORDER, PIPES, POSITION = "order", "pipes", "position"
GONE, KEPT, MADE_UP = "gone", "kept", "made_up"
STANDARD, GENERIC, DROPPED = "standard", "generic", "dropped"

LINE_LABELS = {"Pipe": "Pipe · 管子（里面流物料）",
               "MeasuringLineFunction": "MeasuringLineFunction · 测量线",
               "SignalLineFunction": "SignalLineFunction · 信号线",
               "PipingNetworkSegment": "PipingNetworkSegment · 管线段"}
KIND_CLASS = {"measuring": "MeasuringLineFunction", "signal": "SignalLineFunction"}


def _opts(pairs: list[tuple[str, str]]) -> list[dict]:
    return [{"key": k, "label": v} for k, v in pairs] + [UNSURE_OPTION]


# ---- 导出和实验 ----------------------------------------------------------------------------
@lru_cache(maxsize=1)
def exported() -> str:
    """The sample as DEXPI 2 XML, once (each write gives new PersistentIdentifier values)."""
    return dexpi_dumps(_sample()[0])


def _tree() -> ET.Element:
    return ET.fromstring(exported())


@lru_cache(maxsize=1)
def proteus_text() -> str:
    return proteus.dumps(_sample()[0])


def object_id(tag: str) -> str:
    """The exported object whose tag is `tag` (a piping component's name, or an equipment tag)."""
    for obj in _tree().iter("Object"):
        for data in obj.findall("Data"):
            if data.findtext("String") == tag and data.get("property") in (
                    "PipingComponentNumber", "PositionNumber", "TagName"):
                return obj.get("id")
    raise LookupError(tag)


def positions() -> list[tuple[float, float]]:
    """Where the file puts its nodes (drawing millimetres, the model's own frame)."""
    out = []
    for obj in _tree().iter("Object"):
        if obj.get("type") == "Plant/Diagram.PipingNodePosition":
            xy = {d.get("property"): float(d.findtext("Double")) for d in obj.iter("Data")
                  if d.get("property") in ("X", "Y")}
            out.append((xy["X"], xy["Y"]))
    return out


def hops() -> list[tuple[float, float]]:
    return sorted({(round(x, 1), round(y, 1)) for pts in jump_points(_sample()[0]).values() for x, y in pts})


def near(spot: tuple[float, float], points, mm: float = 1.0) -> int:
    return sum(1 for x, y in points if abs(x - spot[0]) <= mm and abs(y - spot[1]) <= mm)


def _experiment(change) -> tuple[str, list[str]]:
    """Export a copy of the sample after `change(drawing)`; the sample itself is not touched."""
    d = copy.deepcopy(_sample()[0])
    change(d)
    root, report = dexpi_build(d)
    return dexpi_dumps(d), list(report.dropped)


def _clear_tag(d) -> None:
    next(i for i in d.items if i.tag == "V-205").tag = None


OWN_FIELDS = {"Service": "Distillation", "DesignP": "0.5 MegaPascal"}


def _fill_own_fields(d) -> None:
    next(i for i in d.items if i.tag == "T-201").attrs.update(OWN_FIELDS)


@lru_cache(maxsize=1)
def tag_experiment() -> tuple[str, list[str]]:
    return _experiment(_clear_tag)


@lru_cache(maxsize=1)
def fields_experiment() -> tuple[str, list[str]]:
    return _experiment(_fill_own_fields)


def count_class(text: str, cls: str) -> int:
    return len(re.findall(rf'type="Plant/Instrumentation\.{cls}"', text))


def proteus_count(cls: str) -> int:
    return len(re.findall(rf'ComponentClass="{cls}"', proteus_text()))


def pipes_at(object_ref: str) -> dict[str, list[ET.Element]]:
    """The Pipe objects that start at, or end at, an item: {"in": [...], "out": [...]}."""
    found = {"in": [], "out": []}
    for obj in _tree().iter("Object"):
        if obj.get("type") != "Plant/Piping.Pipe":
            continue
        refs = {r.get("property"): r.get("objects") for r in obj.findall("References")}
        if refs.get("TargetItem") == "#" + object_ref:
            found["in"].append(obj)
        if refs.get("SourceItem") == "#" + object_ref:
            found["out"].append(obj)
    return found


def pif_for(bubble_tag: str) -> str:
    for obj in _tree().iter("Object"):
        if obj.get("type") == "Plant/Instrumentation.ProcessInstrumentationFunction":
            if any(d.findtext("String") == bubble_tag for d in obj.findall("Data")
                   if d.get("property") == "ProcessInstrumentationFunctionNumber"):
                return obj.get("id")
    raise LookupError(bubble_tag)


def _spec_rows(cls: str) -> list[list[str]]:
    return _facts_rows(cls)


def _line_pick(bubble: str, other: str):
    return next(s for s in signal_lines(_sample()[0]) if s.bubble == bubble and s.other == other)


def _mid_of_longest(points) -> tuple[float, float]:
    segs = list(zip(points, points[1:]))
    (x1, y1), (x2, y2) = max(segs, key=lambda s: abs(s[0][0] - s[1][0]) + abs(s[0][1] - s[1][1]))
    return ((x1 + x2) / 2, (y1 + y2) / 2)


# ---- 讲解 ----------------------------------------------------------------------------------
WHY_CROSSING = ("没有任何记录。这个小半圆只是图上的画法，表示一条线从另一条线上面跨过去。"
                "DEXPI 里相通是靠节点和管子记的；没有相通，就什么都不用记，所以交叉处没有节点、没有元件，"
                "两条线各走各的。规范里也没有专门记「跨过」的类（在规范里搜 crossing、line jump、bridge，找不到和管线交叉有关的内容）。"
                "这有个后果：从 DEXPI 文件反过来画图时，软件得按两条线的位置自己补小半圆，不补就画成直接穿过去，看上去像相通。"
                "本工具读 DEXPI 文件出图时会补；两条线在交叉处都贴着拐弯、补不上的，体检会报出来。")
WHY_TEE = ("是一个管件对象 PipeTee（规范第 356 页，上级类 PipeFitting）。几条线相通，要有一个东西把它们接在一起，"
           "在 DEXPI 里这个东西是一个带接口（PipingNode）的管件，每根管子各接在它的一个接口上。"
           "管子（Pipe）只有两头，不能自己分叉。图上没有给它单独画符号，所以读图时只能靠「没有小半圆」判断，"
           "而文件里它是一个明明白白的对象。")
WHY_TEE_NOTE = ("有两处要如实说。一，样本图里这里是四根线汇合；而规范（第 356 页）把 PipeTee 定义为「三个管端的 T 形」，"
                "规范里也没有四通的类。所以本工具导出时把它写成两个 PipeTee，每个三个接口，中间用一根不占长度的 Pipe 接起来，"
                "就像现场用两个三通拼出一个四通；读回本工具时，两个又合成一个汇合点（FINDINGS-DEXPI.md D-15，已改）。"
                "二，这个管件在样本里取名 TEE-201，是样本自己的取名，不是 ISA 位号：原来叫 TE-201，可 ISA 里 TE 是温度元件，容易看错，已经改了（D-13）。")
WHY_LINE = {
    "MeasuringLineFunction": (
        "仪表线不是管线，不是 Pipe。读数从被测的地方引到控制器的那一根，规范里是 MeasuringLineFunction"
        "（第 260 页，「测量值的信息流功能」），它传的是信息，不是物料。"
        "它属于 SignalConveyingFunction；规范第 293 页说，这类线的起点（Source）可以是 ProcessSignalGeneratingFunction（取读数的功能），"
        "终点（Target）可以是 ProcessInstrumentationFunction（控制器）。"),
    "SignalLineFunction": (
        "仪表线不是管线，不是 Pipe。控制器推动阀的那一根，规范里是 SignalLineFunction"
        "（第 294 页，「信号的信息流功能」），传的是控制信号，不是物料。"
        "它也属于 SignalConveyingFunction；规范第 293 页说，终点（Target）可以是 ActuatingFunction（推动执行机构的功能）。"),
}
WHY_LINE_NATIVE = ("本工具的 DEXPI 2 原生 XML 导出把这两种线写在控制器的 ProcessInstrumentationFunction 里（下面的数量是实际数出来的），"
                   "Source、Target 按规范第 293 页：测量线从取读数的 ProcessSignalGeneratingFunction 到控制器，信号线从控制器到 ActuatingFunction。"
                   "Proteus 导出也写了这些线。DEXPI 2.0.1 自带的参考图把信号线写成上级类 SignalConveyingFunction，"
                   "读文件时两种写法都要认（FINDINGS-DEXPI.md D-11，已改）。")
WHY_ORDER = ("靠 Pipe 对象。每个 Pipe 记着它的 SourceItem、SourceNode（从哪个元件的哪个接口出来）和 TargetItem、TargetNode"
             "（到哪个元件的哪个接口去）。V-201A 的上游是进它的那个 Pipe 的 SourceItem，下游是出它的那个 Pipe 的 TargetItem，下面两段 XML 就是这两个 Pipe。"
             "不能靠段里元件列表的先后：规范（第 365–368 页）说 PipingNetworkSegment 的 Items 和 Connections 都是 Ordered: no，顺序没有意义。"
             "也不能靠坐标：坐标只在图形部分，用来画图。")
WHY_ORDER_NOTE = ("还有一个要注意的写法：V-201A 在它自己的段里，但「V-201A 到 FE-201」这根管子写在 FE-201 所在的段的 Connections 里，"
                  "不在 V-201A 的段里。规范只说 Connections 是这个段的连接，没有说管子要写在起点还是终点所在的段，"
                  "所以读文件时要看 Pipe 里的引用，不要看它放在哪个段里。")
WHY_TAG = ("阀还在，也有软件给它的 PersistentIdentifier，只是没有位号：PipingComponentNumber 不见了，图形部分的标签文字也没有了，"
           "文件里再也找不到「V-205」这几个字。导出器不会替你编一个位号。"
           "文件本身没有错，但人没法再用位号指到这个阀了。作业票、检查、隔离方案都靠位号：本工具的隔离方案里，"
           "每个措施的阀位号是必填项（eip/rules/hsg253.json）。所以导出的是「对象」，用的是「位号」，没有位号的对象在隔离里没法用。")
WHY_TAG_NOTE = ("PersistentIdentifier（规范第 137 页）是软件给对象的永久编号，Context 说是谁给的，Value 是编号本身。"
                "它是给软件对账用的，不是给人读的位号。")
WHY_FIELDS = ("写成标准属性。Service 是设备的用途，对应 DEXPI 的 EquipmentDescription（多语言字符串）；"
              "DesignP 是设计压力，对应设备腔室 Chamber（第 491 页）上的 UpperLimitDesignPressure（第 497 页，「Chamber 设计的压力上限」），"
              "设备本来没有分腔室时，导出一个腔室来放它。别的软件按标准属性就能读到，读回本工具时也回到这两个字段。"
              "Proteus 导出还是把它们写成通用属性（GenericAttribute），别的软件读到的是普通字符串。")
WHY_FIELDS_NOTE = ("不是所有字段都放得进去。设计压力要写成「数 + 单位」才能进标准属性，写成「常压」这样的文字进不去；"
                   "这个属性只收表压单位，标着绝对压力的也进不去；换热器这类有两个腔室的设备，一个设计压力不知道属于哪一侧，也不放。"
                   "放不进去的都列在导出报告里。IsolationRole 这类本工具自己的字段，DEXPI 没有对应的属性，照旧放不进去"
                   "（FINDINGS-DEXPI.md D-03、D-14）。")


def _facts_for(cls: str, extra: list[list[str]] | None = None) -> list[list[str]]:
    return _spec_rows(cls) + (extra or [])


def build() -> dict:
    d, svg, full, by_tag = _sample()
    base = {i["id"]: i for i in connect.build()["items"]}          # c1 交叉、c2 三通：同一批图
    items: list[dict] = []

    def add(kind, concepts, answer, options, question, why, at, svg_, facts=None, xml=None):
        core, tail = options[:-1], options[-1:]                       # 「我不确定」永远在最后，其余的位置随题号轮转
        k = len(items) % len(core)
        options = core[k:] + core[:k] + tail
        items.append({"id": f"e{len(items) + 1}", "kind": kind, "answer": answer, "at": at, "concepts": concepts,
                      "options": options, "question": question, "why": why, "svg": svg_,
                      **({"facts": facts} if facts else {}), **({"xml": xml} if xml else {})})

    # 1 交叉的小半圆
    spots = hops()
    here = near(base["c1"]["at"], positions())
    around = sum(1 for s in spots if near(s, positions()))
    add("crossing", ["connection.crossing"], NONE,
        _opts([(HOP, "有一个对象，专门记「这条线从那条线上面跨过去」"),
               (JOINED, "有一个连接对象，把两条线接在一起"),
               (NONE, "没有任何记录：两条线在这里没有共用的接口，也没有连接")]),
        "红圈处两条线交叉，有小半圆。导出的 DEXPI 文件里，这个交叉有什么记录？",
        WHY_CROSSING, base["c1"]["at"], base["c1"]["svg"],
        facts=[["红圈处导出文件里的节点数", str(here)],
               ["本图有小半圆的地方", f"{len(spots)} 处"],
               ["其中导出文件里该处有节点的", f"{around} 处"]])

    # 2 三通
    add("tee", ["connection.junction"], TEE,
        _opts([(SHARED, "没有对象：几条线在同一个点上直接相连"),
               (TWO_PIPES, "两个 Pipe 首尾相接，其余的接在其中一个 Pipe 的中间"),
               (TEE, "管件对象 PipeTee，每根管子接在它的一个接口上（一个 PipeTee 三个接口，四根线就用两个）")]),
        "红圈处四根线汇合，没有小半圆。在 DEXPI 里，这是什么？",
        WHY_TEE + "\n" + WHY_TEE_NOTE, base["c2"]["at"], base["c2"]["svg"],
        facts=_facts_for("PipeTee", [["本图这个汇合点导出成的 PipeTee", f"{len(_tees())} 个"],
                                     ["每个 PipeTee 的接口数", "、".join(str(len(_nodes_of(t))) for t in _tees())]]),
        xml=[{"title": f"红圈处汇合点，在导出的 DEXPI 文件里（第 {n} 个 PipeTee）",
              "code": _snippet_of(exported(), t.get("id"))} for n, t in enumerate(_tees(), 1)])

    # 3、4 两种仪表线
    for bubble, other, kind, words in (
            ("FC-201", "FE-201", "measuring", "控制器 FC-201 读取流量元件 FE-201 读数的那根线"),
            ("FC-201", "FV-201", "signal", "控制器 FC-201 推动调节阀 FV-201 的那根线")):
        line = _line_pick(bubble, other)
        cls = KIND_CLASS[kind]
        at = _mid_of_longest(line.points)
        native, in_proteus = count_class(exported(), cls), proteus_count(cls) + (
            proteus_count("SignalConveyingFunction") if kind == "signal" else 0)
        add(kind, ["line.measuring" if kind == "measuring" else "line.signal"], cls,
            _opts([(k, LINE_LABELS[k]) for k in LINE_LABELS]),
            f"红圈处是{words}。在 DEXPI 规范里，它是哪个类？",
            WHY_LINE[cls] + "\n" + WHY_LINE_NATIVE, at, _crop(svg, full, *at, (64.0, 40.0), 5.0, text=False),
            facts=_facts_for(cls, [["本工具原生 XML 导出里的数量", f"{native} 个"],
                                   ["本工具 Proteus 导出里的数量", f"{in_proteus} 个"]]),
            xml=[{"title": f"{bubble} 的 ProcessInstrumentationFunction：两种线和它们的两头都写在这里",
                  "code": _snippet_of(exported(), pif_for(bubble))}])

    # 5 阀前后怎么接
    valve = by_tag["V-201A"]
    vid = object_id("V-201A")
    around_v = pipes_at(vid)
    ports = [(w, p) for w in ("in", "out") for p in around_v[w]]
    add("adjacent", ["valve.inline", "pipe.segment"], PIPES,
        _opts([(ORDER, "靠段里元件列表的先后顺序：排在它前面的是上游"),
               (POSITION, "靠图上的坐标：离得近的就是相邻的"),
               (PIPES, "靠 Pipe 对象：每个 Pipe 记着从哪个元件的哪个接口出来、到哪个元件的哪个接口去")]),
        "阀门 V-201A 串在线上。它的上游、下游是谁，DEXPI 靠什么记？",
        WHY_ORDER + "\n" + WHY_ORDER_NOTE, (valve.x, valve.y),
        _crop(svg, full, valve.x, valve.y, (60.0, 36.0), 5.0, text=False),
        facts=_facts_for("Pipe", [["PipingNetworkSegment 的 Items", _ordered("Items")],
                                  ["PipingNetworkSegment 的 Connections", _ordered("Connections")],
                                  ["V-201A 的上游", _ref(around_v["in"][0], "SourceItem")],
                                  ["V-201A 的下游", _ref(around_v["out"][0], "TargetItem")]]),
        xml=[{"title": ("进 V-201A 的 Pipe（SourceItem 是上游）" if w == "in" else "出 V-201A 的 Pipe（TargetItem 是下游）"),
              "code": _snippet_of(exported(), p.get("id"))} for w, p in ports])

    # 6 没有位号
    text, _ = tag_experiment()
    v205 = next(i for i in d.items if i.tag == "V-205")
    ident = next(o.get("id") for o in ET.fromstring(text).iter("Object")
                 if o.get("id") == _ident(v205.id))
    add("no_tag", ["tag.identity"], KEPT,
        _opts([(GONE, "这个阀不会导出：没有位号的东西进不了文件"),
               (MADE_UP, "导出器自动编一个位号补上"),
               (KEPT, "阀还在，有软件给的永久编号，但没有位号")]),
        "假设红圈处的阀 V-205 在图上没有位号（我们把它的位号清空后重新导出）。导出的 DEXPI 里它怎么样？",
        WHY_TAG + "\n" + WHY_TAG_NOTE, (v205.x, v205.y),
        _crop(svg, full, v205.x, v205.y, (60.0, 36.0), 5.0, text=False),
        facts=[["清空位号前，文件里「V-205」出现的次数", str(exported().count(">V-205<"))],
               ["清空位号后", str(text.count(">V-205<"))],
               ["清空位号后这个阀的对象", "还在（id 来自模型自己的编号）"]],
        xml=[{"title": "清空位号后导出的 V-205：有 PersistentIdentifier，没有 PipingComponentNumber",
              "code": _snippet_of(text, ident)}])

    # 7 本工具自己的字段
    text7, dropped = fields_experiment()
    t201 = by_tag["T-201"]
    add("own_fields", ["export.own-fields"], STANDARD,
        _opts([(STANDARD, "写成 DEXPI 的标准属性，别的软件能直接读"),
               (GENERIC, "写进 GenericAttributes（通用属性），别的软件读到的是普通字符串"),
               (DROPPED, "放不进去：文件里没有，只在导出报告里列出")]),
        "给红圈处的塔填上本工具自己的字段（Service 填 Distillation，DesignP 填 0.5 MegaPascal）后，导出成 DEXPI 2 原生 XML。这两个字段去哪了？",
        WHY_FIELDS + "\n" + WHY_FIELDS_NOTE, (t201.x, t201.y),
        _crop(svg, full, t201.x, t201.y, (70.0, 60.0), 8.0, text=False),
        facts=[["导出报告里 T-201 的「放不进去的属性」",
                ", ".join(x for x in dropped if x.startswith("T-201.")) or "无"],
               ["原生 XML 里「Distillation」出现的次数", str(text7.count("Distillation"))],
               ["Proteus 导出里「Distillation」出现的次数", str(_proteus_after_fill().count("Distillation"))]],
        xml=[{"title": "填了字段之后导出的 T-201（只给到腔室为止）：EquipmentDescription 和腔室里的 UpperLimitDesignPressure",
              "code": _through_chamber(text7, _ident(t201.id)), "partial": True}])

    return {"id": "dexpi-reading", "track": "dexpi", "title": "DEXPI：图上的东西是什么", "review": REVIEW,
            "concepts": READING_CONCEPTS, "question": "这一处，在导出的 DEXPI 里是什么？", "options": None,
            "labels": {}, "kinds": {i["kind"]: _KIND_NAMES[i["kind"]] for i in items},
            "allright": "全部答对。回头看一下 FINDINGS-DEXPI.md：这个单元里有几处是本工具要改进的地方。",
            "takeaway": "交叉的小半圆在 DEXPI 里没有记录；汇合点是管件 PipeTee（一个三个接口，四通要用两个）；仪表线是 MeasuringLineFunction / SignalLineFunction，"
                        "不是管线；相邻关系靠 Pipe 的引用，不靠先后顺序；"
                        "没有位号的对象还在，但人找不到它；用途、设计压力这类字段有对应的标准属性，写成「数 + 单位」才放得进去。",
            "items": items}


_KIND_NAMES = {"crossing": "交叉的小半圆", "tee": "汇合点", "measuring": "测量线", "signal": "信号线",
               "adjacent": "阀前后怎么接", "no_tag": "没有位号", "own_fields": "自己的字段"}


def _tees() -> list[ET.Element]:
    """The PipeTee objects the sample's one junction is written as."""
    return [o for o in _tree().iter("Object") if o.get("type") == "Plant/Piping.PipeTee"]


def _nodes_of(obj: ET.Element) -> list[ET.Element]:
    return [n for n in obj.iter("Object") if n.get("type") == "Plant/Piping.PipingNode"]


def _through_chamber(text: str, object_id: str) -> str:
    """An object's lines down to the end of its Chambers: what a long equipment
    object says about the fields, without its nozzles."""
    whole = _snippet_of(text, object_id).splitlines()
    end = next(n for n, row in enumerate(whole) if "UpperLimitDesignPressure" in row)
    close = next(n for n in range(end, len(whole)) if whole[n].strip() == "</Components>")
    return "\n".join(whole[:close + 1])


def _rotate(seq: list, n: int) -> list:
    n %= len(seq)
    return seq[n:] + seq[:n]


def _ident(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "_", text)


def _ref(pipe: ET.Element, prop: str) -> str:
    return next(r.get("objects") for r in pipe.findall("References") if r.get("property") == prop).lstrip("#")


def _ordered(prop: str) -> str:
    got = FACTS["PipingNetworkSegment"]["ordered"][prop]
    return f"Ordered: {got['ordered']}（规范第 {got['page']} 页起）"


@lru_cache(maxsize=1)
def _proteus_after_fill() -> str:
    d = copy.deepcopy(_sample()[0])
    _fill_own_fields(d)
    return proteus.dumps(d)
