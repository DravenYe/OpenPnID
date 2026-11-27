"""The fixed wording of what is handed over — the lists and the PDF — in
Chinese or English.

Only the tool's own words change: column headers, sheet names, the title
block's captions, the meaning of an ISA letter, "open end". What somebody
typed — a tag, a service, a fluid's name, the drawing title, a note — is
the drawing's content and goes out as it was written. Translating it would
be inventing it.

Symbol names come from the dictionary the English page already uses
(`web/i18n-en.json`), so the palette and the valve list say the same thing.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

LANGS = ("zh", "en")

EN = {
    # the lists
    "设备表": "Equipment list", "管道表": "Line list", "阀门表": "Valve list",
    "仪表索引": "Instrument index",
    "位号": "Tag", "名称": "Name", "DEXPI 类": "DEXPI class", "图区": "Zone",
    "用途": "Service", "型式": "Type", "介质": "Fluid", "设计压力": "Design pressure",
    "设计温度": "Design temperature", "材质": "Material", "备注": "Remarks",
    "管道号": "Line no.", "公称直径": "Nominal size", "起点": "From", "终点": "To",
    "管道等级": "Piping class", "保温": "Insulation", "坡度": "Slope", "段数": "Segments",
    "作用": "Function", "所在管道": "Line", "执行机构": "Actuator",
    "回路": "Loop", "功能码": "Letters", "被测变量": "Measured variable",
    "功能": "Function", "测点": "Measured at", "作用于": "Acts on", "图号": "Drawing no.",
    "联锁一览": "Interlock list", "表决": "Voting", "输入": "Inputs", "输出": "Outputs",
    "悬空": "open end", "清单": "lists",
    # what a valve does
    "隔离": "Isolation", "调节": "Control", "止回": "Check", "泄放": "Relief",
    # a heat exchanger's two sides
    "管程": "tube side", "壳程": "shell side",
    # ISA 5.1 letters
    "流量": "Flow", "液位": "Level", "压力": "Pressure", "温度": "Temperature",
    "分析": "Analysis", "速度": "Speed", "重量": "Weight", "手动": "Hand",
    "累积": "Quantity", "位置": "Position",
    "指示": "Indicate", "控制": "Control", "记录": "Record", "变送": "Transmit",
    "报警": "Alarm", "联锁": "Switch", "阀": "Valve", "视镜": "Glass",
    "元件": "Element", "转换": "Relay",
    # the title block and the revision table
    "设计": "Design", "校核": "Check", "审核": "Review", "批准": "Approve",
    "版次": "Rev", "日期": "Date", "比例": "Scale", "张次": "Sheet",
    "装置/单元": "Plant", "图名": "Title", "项目": "Project", "项目号": "Project no.", "业主": "Owner",
    "说明": "Description", "签字": "By",
    "管道及仪表流程图": "Piping and instrumentation diagram",
}

# The roles a valve list shows, from the catalog's own keys.
VALVE_ROLE = {"isolatable": "隔离", "control": "调节", "check": "止回", "relief": "泄放"}
CHAMBER = {"tube": "管程", "shell": "壳程"}


def lang_of(value) -> str:
    """"en", "en-GB", "English" → en; anything else is the default, Chinese."""
    return "en" if str(value or "").strip().lower().startswith("en") else "zh"


@lru_cache(maxsize=1)
def _page_words() -> dict[str, str]:
    path = Path(__file__).with_name("web") / "i18n-en.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def say(text: str, lang: str = "zh") -> str:
    """One of the tool's own words in the language asked for."""
    if lang != "en" or not text:
        return text
    return EN.get(text) or _page_words().get(text) or text


def caption(zh: str, lang: str = "zh") -> str:
    """A title-block caption: both languages on a Chinese sheet, as before;
    the English alone on an English one."""
    en = EN.get(zh, zh)
    return en if lang == "en" else f"{zh} {en}"


def symbol_name(spec, lang: str = "zh") -> str:
    """What a symbol is called: its Chinese label, or in English the page's
    word for it, else its DEXPI class spelt out (GateValve → Gate valve)."""
    if lang != "en":
        return spec.label
    found = _page_words().get(spec.label)
    if found:
        return found
    words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", spec.dexpi_class or spec.label).split()
    return " ".join([words[0]] + [w.lower() for w in words[1:]]) if words else spec.label


def note_prefix(number: str, lang: str = "zh") -> str:
    return f"Note {number}: " if lang == "en" else f"注{number}："
