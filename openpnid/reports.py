"""The lists a P&ID is supposed to produce: equipment, lines, valves, instruments.

These are the deliverables people actually hand over — 设备表、管道表、阀门表、
仪表索引 (HG/T 20519). Every field already exists in the model; this only
arranges it. That is the point: a drawing that cannot produce its own lists is
a picture, not data.

Two rules, the same ones the rest of the tool keeps:

* **Nothing is left out.** A row appears for every object of the kind, tagged
  or not; a missing tag shows as an empty cell, never as a missing row. A list
  that silently skips the awkward objects is worse than no list.
* **Nothing is invented.** Empty stays empty. No placeholder values.
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from pathlib import Path

from .catalog import role_of, spec as class_spec
from .model import Drawing
from .sheet import zone_of
from .wording import CHAMBER, VALVE_ROLE, say, symbol_name

VALVE_ROLES = {"isolatable", "control", "check", "relief"}


@dataclass
class Table:
    """One list, ready to write out."""
    key: str
    title: str
    columns: list[str]
    rows: list[list[str]] = field(default_factory=list)

    def to_csv(self) -> str:
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(self.columns)
        w.writerows(self.rows)
        return buf.getvalue()

    def to_markdown(self) -> str:
        out = ["| " + " | ".join(self.columns) + " |",
               "|" + "|".join("---" for _ in self.columns) + "|"]
        out += ["| " + " | ".join(str(c) for c in r) + " |" for r in self.rows]
        return "\n".join(out)

    def to_dict(self) -> dict:
        return {"key": self.key, "title": self.title,
                "columns": self.columns,
                "rows": [dict(zip(self.columns, r)) for r in self.rows]}


def _zone(drawing: Drawing, x: float, y: float) -> str:
    return zone_of(x, y, drawing.width, drawing.height)


def _pipes_of(drawing: Drawing, item_id: str):
    return [p for p in drawing.pipes if item_id in (p.from_item, p.to_item)]


def _endpoint_label(drawing: Drawing, item_id: str) -> str:
    try:
        it = drawing.get(item_id)
    except KeyError:
        return item_id
    return it.tag or it.id


def _table(key: str, title: str, cols: list[str], lang: str) -> Table:
    return Table(key, say(title, lang), [say(c, lang) for c in cols])


def equipment_list(drawing: Drawing, lang: str = "zh") -> Table:
    cols = ["位号", "名称", "DEXPI 类", "图区", "用途", "型式", "介质",
            "设计压力", "设计温度", "材质", "备注"]
    t = _table("equipment", "设备表", cols, lang)
    for it in sorted(drawing.items, key=lambda i: (i.tag or "~", i.id)):
        sym = class_spec(it.dexpi_class)
        if sym.kind != "equipment":
            continue
        a = it.attrs
        t.rows.append([
            it.tag or "", symbol_name(sym, lang), it.dexpi_class,
            _zone(drawing, it.x, it.y),
            a.get("Service", ""), a.get("Type", ""), a.get("Fluid", ""),
            _design(it, "DesignP", lang), _design(it, "DesignT", lang),
            _design(it, "Material", lang),
            a.get("Spare", "") or a.get("Volume", ""),
        ])
    return t


def _design(item, name: str, lang: str = "zh") -> str:
    """The item's value, or each chamber's: "管程 1.6 MPa / 壳程 0.6 MPa"."""
    from .model import chamber_key, chamber_names
    sides = [f"{say(CHAMBER.get(side, side), lang)} {item.attrs[chamber_key(name, side)]}"
             for side in dict.fromkeys(chamber_names(item).values())
             if str(item.attrs.get(chamber_key(name, side), "")).strip()]
    return " / ".join(sides) or item.attrs.get(name, "")


def line_list(drawing: Drawing, lang: str = "zh") -> Table:
    """One row per line number, with every segment folded into it.

    Connecting two ports makes one PipingNetworkSystem, so a physical line is
    several of them; a line list that repeated each segment would not be a
    line list.
    """
    cols = ["管道号", "介质", "公称直径", "起点", "终点", "管道等级",
            "保温", "坡度", "段数", "图区"]
    t = _table("line", "管道表", cols, lang)
    from .layout import lettered_pipes
    # A line runs across the sheet, so the zone that helps is where its
    # number is printed — that is where a reader goes looking for it.
    lettered = lettered_pipes(drawing)
    groups: dict[str, list] = {}
    for p in drawing.pipes:
        groups.setdefault(p.line_number or p.id, []).append(p)
    for line, segs in sorted(groups.items()):
        first, last = segs[0], segs[-1]
        t.rows.append([
            line,
            drawing.fluid_label(first.fluid_code),
            f"DN{first.dn}" if first.dn else "",
            _endpoint_label(drawing, first.from_item),
            _endpoint_label(drawing, last.to_item),
            first.piping_class or "",
            next((s.insulation for s in segs if s.insulation), ""),
            next((s.slope for s in segs if s.slope), ""),
            str(len(segs)),
            next((_zone(drawing, lettered[s.id].x, lettered[s.id].y)
                  for s in segs if s.id in lettered), ""),
        ])
    # A line that only ever stops short is still a line on the drawing.
    for end in drawing.open_ends:
        if (end.line_number or end.id) in groups:
            continue
        loose = say("悬空", lang)
        near = _endpoint_label(drawing, end.item) if end.item else loose
        ends = [loose, near] if end.side == "source" else [near, loose]
        t.rows.append([end.line_number or end.id, end.fluid_code or "",
                       f"DN{end.dn}" if end.dn else "", *ends,
                       end.piping_class or "", end.insulation or "", "", "1", ""])
    return t


def valve_list(drawing: Drawing, lang: str = "zh") -> Table:
    cols = ["位号", "名称", "DEXPI 类", "图区", "作用", "所在管道",
            "公称直径", "管道等级", "材质", "执行机构"]
    t = _table("valve", "阀门表", cols, lang)
    driven = {v: a for a, v in drawing.actuations}
    for it in sorted(drawing.items, key=lambda i: (i.tag or "~", i.id)):
        sym = class_spec(it.dexpi_class)
        role = role_of(it.dexpi_class)
        if sym.kind != "piping_component" or role not in VALVE_ROLES:
            continue
        pipes = _pipes_of(drawing, it.id)
        line = next((p.line_number for p in pipes if p.line_number), "")
        dn = next((p.dn for p in pipes if p.dn), "")
        actuator = driven.get(it.id, "")
        if actuator:
            actuator = _endpoint_label(drawing, actuator)
        a = it.attrs
        t.rows.append([
            it.tag or "", symbol_name(sym, lang), it.dexpi_class,
            _zone(drawing, it.x, it.y), say(VALVE_ROLE.get(role, role), lang), line,
            f"DN{dn}" if dn else "", a.get("PipingClass", ""),
            a.get("Material", ""), actuator,
        ])
    return t


FIRST_LETTER = {
    "F": "流量", "L": "液位", "P": "压力", "T": "温度", "A": "分析",
    "S": "速度", "W": "重量", "H": "手动", "Q": "累积", "Z": "位置",
}
SUCCEEDING = {
    "I": "指示", "C": "控制", "R": "记录", "T": "变送", "A": "报警",
    "S": "联锁", "V": "阀", "G": "视镜", "E": "元件", "Y": "转换",
}


def instrument_index(drawing: Drawing, lang: str = "zh") -> Table:
    cols = ["位号", "回路", "功能码", "被测变量", "功能", "测点", "作用于",
            "表决", "SIL", "图区"]
    t = _table("instrument", "仪表索引", cols, lang)
    for b in sorted(drawing.bubbles, key=lambda x: (x.loop or "", x.tag)):
        t.rows.append([
            b.tag, b.loop or "", b.letters,
            say(FIRST_LETTER.get(b.first, ""), lang),
            ("" if lang == "zh" else ", ").join(
                say(SUCCEEDING[c], lang) for c in b.succ if c in SUCCEEDING),
            _endpoint_label(drawing, b.attached_to) if b.attached_to else "",
            _endpoint_label(drawing, b.signal_to) if b.signal_to else "",
            b.voting or "", b.sil or "",
            _zone(drawing, b.x, b.y),
        ])
    return t


def interlock_list(drawing: Drawing, lang: str = "zh") -> Table:
    """Each interlock with what trips it and what it does: the cause-and-effect
    a reviewer reads first, from the same signals the sheet draws."""
    cols = ["位号", "表决", "SIL", "输入", "输出", "图区"]
    t = _table("interlock", "联锁一览", cols, lang)
    sep = "、" if lang == "zh" else ", "
    for b in sorted((x for x in drawing.bubbles if x.interlock), key=lambda x: x.tag):
        ins = [drawing._end_label(s) for s, z, _ in drawing.signal_links() if z == b.id]
        outs = [drawing._end_label(z) for s, z, _ in drawing.signal_links() if s == b.id]
        t.rows.append([b.tag, b.voting or "", b.sil or "", sep.join(ins), sep.join(outs),
                       _zone(drawing, b.x, b.y)])
    return t


BUILDERS = {
    "equipment": equipment_list,
    "line": line_list,
    "valve": valve_list,
    "instrument": instrument_index,
    "interlock": interlock_list,
}


def default_kinds(drawings) -> list[str]:
    """Every list, and the interlock list only where there are interlocks."""
    has = any(b.interlock for d in drawings for b in d.bubbles)
    return [k for k in BUILDERS if k != "interlock" or has]


def build(drawing: Drawing, kinds=None, lang: str = "zh") -> list[Table]:
    return [BUILDERS[k](drawing, lang) for k in (kinds or default_kinds([drawing]))]


def write_csv(tables: list[Table], out_dir: str | Path,
              stem: str) -> list[Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for t in tables:
        p = out_dir / f"{stem}-{t.key}.csv"
        # BOM so Excel on Windows opens the Chinese headers correctly
        p.write_text(t.to_csv(), encoding="utf-8-sig")
        paths.append(p)
    return paths


def write_xlsx(tables: list[Table], path: str | Path,
               drawing: Drawing | None = None) -> Path:
    """One workbook, one sheet per list — how these are actually handed over."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    wb.remove(wb.active)
    head_fill = PatternFill("solid", fgColor="DFE4E8")
    head_font = Font(bold=True)
    for t in tables:
        ws = wb.create_sheet(t.title[:31])
        ws.append(t.columns)
        for cell in ws[1]:
            cell.fill, cell.font = head_fill, head_font
            cell.alignment = Alignment(horizontal="center")
        for row in t.rows:
            ws.append(row)
        ws.freeze_panes = "A2"
        for i, col in enumerate(t.columns, 1):
            width = max([len(str(col)) * 2] +
                        [len(str(r[i - 1])) for r in t.rows] or [8])
            ws.column_dimensions[get_column_letter(i)].width = min(
                max(width + 2, 10), 42)
        ws.auto_filter.ref = ws.dimensions
    if drawing is not None:
        wb.properties.title = drawing.drawing_no
        wb.properties.subject = drawing.title_block.title
    wb.save(path)
    return path
