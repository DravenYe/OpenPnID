"""DEXPI 单元三：反过来读——给一段 XML，问它在图上是什么。

前两个单元是从图到文件；这个单元反过来，从文件到图：题里先给一段本工具真实导出的 XML（题干之前页面就能看到，
所以 XML 里不含答案以外的东西——类名和引用本来就是读它的线索），问红圈处是不是它。读 XML 要看的三样东西：
`type`（是什么类）、`References`（指向谁）、有哪些子对象。

和别的单元一样：答案由程序从模型和导出文件里算，测试另走一条路重新推导；规范事实来自 dexpi_facts.json。
"""
from __future__ import annotations

import xml.etree.ElementTree as ET

from openpnid.dexpi_xml_write import dumps  # noqa: F401  (tests re-export the sample)

from .common import REVIEW, UNSURE_OPTION, _crop, _sample
from .dexpi_reading import exported, object_id, pif_for, pipes_at
from .dexpi_symbols import _facts_rows, _snippet_of

REVERSE_CONCEPTS = [
    {"title": "反过来读：从文件找到图上的位置",
     "body": "拿到别的软件导出的 DEXPI 文件，你要能判断里面一段 XML 对应图上的什么。有三样东西可以读：type 是类名，"
             "告诉你它是什么；References 指向别的对象，告诉你它连着谁；里面有哪些子对象，告诉你它有什么。"
             "每题先给一段 XML，再问红圈处是不是它，或者它在图上做什么。"},
    {"title": "顺着引用走",
     "body": "有的 XML 本身不说它在图上是什么，要顺着引用走一步或两步：一根 Pipe 的 SourceItem、TargetItem 指向它两头的元件；"
             "一个仪表功能里的 SensingLocation 指向它读数的地方，ActuatingFunction 的 Systems 指向驱动的执行机构，"
             "执行机构再用 OperatedValveReference 指回阀。顺着走完，才知道这个控制器读谁、管谁。"},
    {"title": "读到的是本工具的写法，不一定是别人的",
     "body": "这些 XML 是本工具的导出写的，别的软件写同一件事可能不一样（比如管子写在哪个段里、位号写在哪个属性里，规范没有规定得那么死）。"
             "学会的是读的办法，不是某一个文件的样子。本单元讲的是 DEXPI 2 原生 XML。"},
]

BLIND, GATE, RELIEF, CHECK = "blind", "gate", "relief", "check"
ACTUATOR, CONTROLLER, SENSOR, WELL = "actuator", "controller", "sensor", "well"


def _opts(pairs: list[tuple[str, str]]) -> list[dict]:
    return [{"key": k, "label": v} for k, v in pairs] + [UNSURE_OPTION]


WHY_BLIND = ("type 是 Plant/Piping.LineBlind：盲板（规范第 334 页，「用来堵死一股工艺物料的功能单元」）。"
             "图上的 8 字盲板就是它。注意文件里它只说「这里有一块盲板」，不说现在是插入还是抽出（FINDINGS-DEXPI.md D-06）。")
WHY_ACTUATOR = ("type 是 Plant/Instrumentation.ActuatingSystem，里面有 ControlledActuator，还有一个 OperatedValveReference 指回阀 FV_201："
                "它是调节阀上的执行机构，图上是阀上方的小圆圈。它在文件里是一个单独的对象，不是阀的一部分（规范第 247 页）。")
WHY_PIPE = ("看两头：SourceItem 是 V_201A，TargetItem 是 FE_201，所以这根管子从 V-201A 流向 FE-201（Source 是起点，Target 是终点）。"
            "它不是 V-201A 前面的那一根（那一根的 TargetItem 才是 V_201A），也不是别的元件之间的管子。"
            "Pipe 自己没有位号，要靠引用找到它在图上的位置。")
WHY_PIF_SENSE = ("读 XML：只有一个 ProcessSignalGeneratingFunction，它的 SensingLocation 指向 {}，这是塔 T-201 上的仪表管嘴 PT"
                 "（InstrumentNozzle），压力就在这里取。测点不能直接指设备，只能指管嘴、Mount、管道元件或管段（规范第 286 页）；"
                 "没有选管嘴时，本工具会在设备上写一个 Mount（安装点，规范第 645 页）让测点指过去。"
                 "没有 ActuatingFunction，所以它不驱动任何阀。图上这个圆圈只有测量线，没有信号线。"
                 "没有 ActuatingFunction，在这个文件里就等于这个控制器不管任何阀。")
WHY_PIF_LOOP = ("顺着引用走两步：ProcessSignalGeneratingFunction 的 SensingLocation 指向 FE_201（读它的数）；"
                "ActuatingFunction 的 Systems 指向 ControlledActuator_1，这个 ActuatingSystem 里的 OperatedValveReference 又指向 FV_201（驱动它）。"
                "所以它读 FE-201、管 FV-201。")


def _sensing_location(text: str, pid: str) -> str:
    """What the SensingLocation of instrument function `pid` names in the export."""
    import xml.etree.ElementTree as ET
    pif = next(o for o in ET.fromstring(text).iter("Object") if o.get("id") == pid)
    return next(r.get("objects").lstrip("#") for r in pif.iter("References")
                if r.get("property") == "SensingLocation")


def build() -> dict:
    d, svg, full, by_tag = _sample()
    items: list[dict] = []
    text = exported()

    def add(kind, concepts, answer, options, question, given, why, at, spot_svg, facts, xml=None):
        core, tail = options[:-1], options[-1:]
        k = len(items) % len(core)
        options = core[k:] + core[:k] + tail                       # 答案的位置随题号轮转
        items.append({"id": f"v{len(items) + 1}", "kind": kind, "answer": answer, "at": at, "concepts": concepts,
                      "options": options, "question": question, "given": given, "why": why, "svg": spot_svg,
                      "facts": facts, **({"xml": xml} if xml else {})})

    # 1 盲板：类名 -> 符号
    sb = by_tag["SB-201"]
    add("blind", ["blind.positive"], BLIND,
        _opts([(GATE, "一个闸阀"), (RELIEF, "一个安全阀"), (CHECK, "一个止回阀"), (BLIND, "一块 8 字盲板")]),
        "下面这段 XML 是图上红圈处的东西导出的。它是什么？",
        [{"title": "导出的 DEXPI 文件里的一段", "code": _snippet_of(text, object_id("SB-201"))}],
        WHY_BLIND, (sb.x, sb.y), _crop(svg, full, sb.x, sb.y, (60.0, 36.0), 5.5, text=False), _facts_rows("LineBlind"))

    # 2 执行机构：看子对象和引用
    fv = by_tag["FV-201"]
    act_id = next(o.get("id") for o in ET.fromstring(text).iter("Object")
                  if o.get("type") == "Plant/Instrumentation.ActuatingSystem"
                  and any(r.get("objects") == "#" + object_id("FV-201") for r in o.iter("References")))
    add("actuator", ["valve.control"], ACTUATOR,
        _opts([(CONTROLLER, "一个控制器（图上的圆圈，读数、下指令）"), (SENSOR, "一个流量元件（装在管线上取读数）"),
               (WELL, "一个套管（测温度用）"), (ACTUATOR, "调节阀上的执行机构（阀上方的小圆圈）")]),
        "下面这段 XML 导出自图上红圈附近的东西（红圈圈住一个调节阀）。它是调节阀的哪一部分、或哪一样东西？",
        [{"title": "导出的 DEXPI 文件里的一段", "code": _snippet_of(text, act_id)}],
        WHY_ACTUATOR, (fv.x, fv.y), _crop(svg, full, fv.x, fv.y, (50.0, 36.0), 5.5, 6.0, text=False),
        _facts_rows("ActuatingSystem"))

    # 3 Pipe：看两头
    v, fe = by_tag["V-201A"], by_tag["FE-201"]
    pipe = pipes_at(object_id("V-201A"))["out"][0]
    mid = ((v.x + fe.x) / 2, (v.y + fe.y) / 2)
    add("pipe", ["pipe.segment"], "forward",
        _opts([("forward", "从 V-201A 流向 FE-201"), ("backward", "从 FE-201 流向 V-201A"),
               ("other", "从 V-201A 流向 FV-201"), ("feed", "从进料口流向 V-201A")]),
        "下面这段 XML 是红圈处那一小段管子。它在图上是怎么接的？",
        [{"title": "导出的 DEXPI 文件里的一段", "code": _snippet_of(text, pipe.get("id"))}],
        WHY_PIPE, mid, _crop(svg, full, mid[0], mid[1], (60.0, 36.0), 3.5),
        _facts_rows("Pipe"))

    # 4、5 仪表功能：顺着引用读它管什么
    for bubble, key, why, options, question in (
            ("PC-201", "reads_only", WHY_PIF_SENSE,
             [("reads_only", "读 T-201 的数，不驱动任何阀"), ("loop", "读 T-201 的数，并驱动一个阀"),
              ("drives_only", "只驱动阀，不读数"), ("line", "是一条管线")],
             "下面这段 XML 是红圈处圆圈（一个仪表功能）导出的。它在图上做什么？"),
            ("FC-201", "loop_fe_fv", WHY_PIF_LOOP,
             [("loop_fe_fv", "读 FE-201，驱动 FV-201"), ("loop_fv_fe", "读 FV-201，驱动 FE-201"),
              ("reads_only", "只读 FE-201，不驱动阀"), ("drives_only", "只驱动 FV-201，不读数")],
             "下面这段 XML 是红圈处圆圈导出的。它读谁、管谁？")):
        b = next(x for x in d.bubbles if x.tag == bubble)
        pid = pif_for(bubble)
        if "{}" in why:                # the nozzle's id, as the export gives it
            why = why.format(_sensing_location(text, pid))
        extra = []
        if bubble == "FC-201":
            extra = [{"title": "它指向的执行机构：ControlledActuator_1 所在的 ActuatingSystem",
                      "code": _snippet_of(text, "ControlledActuator_1")}]
        add("reads" if key == "reads_only" else "loop", ["loop.control"], key, _opts(options), question,
            [{"title": "导出的 DEXPI 文件里的一段", "code": _snippet_of(text, pid)}], why, (b.x, b.y),
            _crop(svg, full, b.x, b.y, (60.0, 40.0), 6.0, text=False), _facts_rows("ProcessInstrumentationFunction"),
            xml=extra or None)

    return {"id": "dexpi-reverse", "track": "dexpi", "title": "DEXPI：从文件找回图上", "review": REVIEW,
            "concepts": REVERSE_CONCEPTS, "question": "这段 XML，在图上是什么？", "options": None,
            "labels": {}, "kinds": {"blind": "盲板", "actuator": "执行机构", "pipe": "管子的两头", "reads": "只读数的圆圈",
                                    "loop": "读谁管谁"},
            "allright": "全部答对。反向读文件的三样东西：type、References、子对象。",
            "takeaway": "从 XML 找回图上：type 说它是什么，References 说它连着谁，子对象说它有什么；"
                        "有的要顺着引用走两步才知道（控制器读谁、管哪个阀）。管子自己没有位号，靠两头的引用定位。",
            "items": items}
