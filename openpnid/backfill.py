"""Fill a drawing from an equipment or valve list, and say where they disagree.

A list and a drawing are two records of one plant, kept by different people, so
a disagreement is a finding, not a typo to overwrite. What the list adds, it
adds. Where the two conflict nothing changes and the conflict is reported: which
one is right is known only on site.

The one thing taken on the list's word is the type of a symbol nobody could
read off the drawing. There is nothing to contradict, and it is what turns an
unknown box on a line back into a valve.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .catalog import role_of, spec as class_spec
from .model import Drawing

COLUMNS = {
    "tag": ("位号", "阀门位号", "tag", "Tag"),
    "type": ("阀门类型", "类型", "type", "Type"),
    "dn": ("公称直径", "管径", "DN", "dn"),
    "fluid": ("介质", "fluid", "Fluid"),
    "note": ("备注", "note", "Note"),
}
TYPES = {
    "闸阀": "GateValve", "球阀": "BallValve", "截止阀": "GlobeValve",
    "调节阀": "GlobeValve", "蝶阀": "ButterflyValve", "止回阀": "SwingCheckValve",
    "安全阀": "SpringLoadedGlobeSafetyValve",
}
UNKNOWN = "CustomPipingComponent"
LISTED_ROLES = ("isolatable", "control", "check", "relief")


@dataclass
class BackfillReport:
    filled: list[str] = field(default_factory=list)
    identified: dict[str, str] = field(default_factory=dict)
    actuated: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    not_on_drawing: list[str] = field(default_factory=list)
    not_in_list: list[str] = field(default_factory=list)

    def text(self) -> str:
        out = [f"回填       {len(self.filled)} 个位号"]
        if self.identified:
            out.append("认出符号   " + "、".join(
                f"{k} 是 {v}" for k, v in sorted(self.identified.items())))
        if self.actuated:
            out.append("补执行机构 " + "、".join(self.actuated))
        out += [f"类型冲突   {line}" for line in self.conflicts]
        if self.not_on_drawing:
            out.append("表里有图上没有   " + "、".join(self.not_on_drawing))
        if self.not_in_list:
            out.append("图上有表里没有   " + "、".join(self.not_in_list))
        return "\n".join(out)


def _plain(value: str) -> str:
    """"DN80" and "80" are one size."""
    return value.upper().removeprefix("DN").strip()


def read_rows(path: str | Path) -> list[dict]:
    from openpyxl import load_workbook

    sheet = load_workbook(path, read_only=True, data_only=True).worksheets[0]
    rows = sheet.iter_rows(values_only=True)
    header = [str(c).strip() if c is not None else "" for c in next(rows)]
    where = {key: next((header.index(n) for n in names if n in header), None)
             for key, names in COLUMNS.items()}
    if where["tag"] is None:
        raise ValueError(f"找不到位号列，表头是 {header}")
    out = []
    for row in rows:
        entry = {key: (str(row[i]).strip() if i is not None and row[i] is not None
                       else "") for key, i in where.items()}
        if entry["tag"]:
            out.append(entry)
    return out


def apply(drawing: Drawing, rows: list[dict]) -> BackfillReport:
    report = BackfillReport()
    items = {i.tag: i for i in drawing.items if i.tag}
    listed = {row["tag"] for row in rows}
    for row in rows:
        item = items.get(row["tag"])
        if item is None:
            report.not_on_drawing.append(row["tag"])
            continue
        wanted = TYPES.get(row["type"])
        # The list knows it is a control valve even where the drawing cannot
        # show it, and isolation has to treat it as one.
        if row["type"] == "调节阀" and item.id not in {v for _, v in drawing.actuations}:
            drawing.actuate(item.id)
            report.actuated.append(row["tag"])
        if item.dexpi_class == UNKNOWN and wanted:
            item.dexpi_class = class_spec(wanted).dexpi_class
            report.identified[row["tag"]] = wanted
        elif wanted and wanted != item.dexpi_class:
            report.conflicts.append(
                f"{row['tag']}：图上是 {item.dexpi_class}，表上是 {row['type']}"
                + (f"（{row['note']}）" if row["note"] else ""))
        for key, name in (("dn", "Size"), ("fluid", "Fluid"), ("note", "Note")):
            have, listed_value = (item.attrs.get(name) or "").strip(), row[key]
            if not listed_value:
                continue
            if have and _plain(have) != _plain(listed_value):
                # Two records of one plant disagree: which is right is known on site.
                report.conflicts.append(
                    f"{row['tag']}：{name} 图上是 {have}，表上是 {listed_value}")
            elif not have:
                item.attrs[name] = listed_value
        report.filled.append(row["tag"])
    report.not_in_list = sorted(
        tag for tag, item in items.items()
        if tag not in listed and role_of(item.dexpi_class) in LISTED_ROLES)
    return report
