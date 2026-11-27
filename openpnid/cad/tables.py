"""The plant's own tables: the pipe table checked against a rebuilt sheet, and
the equipment table read for what each tagged piece of equipment is.

A design institute's pipe table says, line by line, where each line starts
and ends: at a piece of equipment, at another line, or outside the unit. It is
written by different people from the drawing, so it is a second record of the
same plant, and the one thing a rebuilt sheet cannot check by itself is a
connection that was lost: two lines whose numbers were read, which the table
joins and the sheet does not.

So the table only asks. Where it and the sheet agree, nothing is said; where
the table joins two things that are both on this sheet and the rebuilt sheet
has no path between them, the place is put on the list. Nothing is joined on
the table's word: a table can be out of date, and a line that really stops is
a fact about the plant (`backfill` takes the same view of valve lists).

A path counts if it goes through anything but equipment or an off-page
connector, so a closed valve or an unread symbol does not raise a question;
only a sheet that is really broken between the two does. Ends outside this
sheet, or on the plant boundary, are not checked here.

The equipment table names each tag ("P6001A,B 加氢进料泵"). A legend only
says what a tag's letters stand for, and one letter can stand for several
kinds of thing; the table says what this one is. That is all it is used for:
which class a candidate box is offered as, which still waits for a yes.
"""
from __future__ import annotations

import csv
import math
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from ..model import Drawing

LINE_COLUMNS = ("管线号", "管道号", "line", "Line", "LineNumber")
END_COLUMNS = {"起点": ("起点", "from", "From"), "终点": ("终点", "to", "To")}
# A code in the table's own words: "管P6053", "泵P6005A", "E8002A/B", "P8003A.B",
# "E6003AB壳程", "T8201A～H", "P6001/1"; a fluid code may hold a digit ("N2-3001").
CODE = re.compile(r"[A-Za-z][A-Za-z0-9]{0,4}-?\d{1,5}(?:/\d+)?(?:[A-Za-z](?:[.,/～~-]?[A-Za-z])*)?")


def key(text: str | None) -> str:
    """A line number or tag as the table and the sheet can both be compared by."""
    return re.sub(r"[-\s]", "", text or "").upper()


def codes(raw: str) -> list[str]:
    """Every tag a table cell names, "P8003A.B" as P8003A and P8003B."""
    out = []
    for found in CODE.findall(raw or ""):
        found = key(found)
        head = re.match(r"[A-Z]+\d+(?:/\d+)?", found)[0]
        tail = found[len(head):]
        if not tail:
            out.append(head)
            continue
        letters = re.findall(r"[A-Z]", tail)
        span = re.fullmatch(r"([A-Z])[～~]([A-Z])", tail)
        if span:
            letters = [chr(c) for c in range(ord(span[1]), ord(span[2]) + 1)]
        out += [head + x for x in letters]
    return out


def _rows(path: str | Path) -> list[list[str]]:
    path = Path(path)
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook
        sheet = load_workbook(path, read_only=True, data_only=True).worksheets[0]
        return [["" if v is None else str(v) for v in row] for row in sheet.iter_rows(values_only=True)]
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return list(csv.reader(fh))


def read_pipe_table(path: str | Path) -> list[dict]:
    """[{"line", "起点", "终点"}] from a CSV or an Excel sheet; the header is the
    first row that names a line-number column."""
    rows = _rows(path)
    head = next((n for n, row in enumerate(rows) if any(c.strip() in LINE_COLUMNS for c in row)), None)
    if head is None:
        return []
    names = [c.strip() for c in rows[head]]

    def column(options):
        return next((names.index(o) for o in options if o in names), None)

    line_at = column(LINE_COLUMNS)
    ends_at = {side: column(options) for side, options in END_COLUMNS.items()}
    out = []
    for row in rows[head + 1:]:
        if line_at >= len(row) or not row[line_at].strip():
            continue
        out.append({"line": row[line_at].strip(),
                    **{side: (row[at].strip() if at is not None and at < len(row) else "")
                       for side, at in ends_at.items()}})
    return out


@dataclass
class Disagreement:
    kind: str           # table_join | table_end
    line: str           # the table's line number
    side: str           # 起点 | 终点
    other: str          # the line or equipment the table names
    spot: tuple[float, float]
    gap: float


def disagreements(d: Drawing, table: list[dict]) -> list[Disagreement]:
    """Where the table joins two things this sheet has and the sheet does not."""
    items = {i.id: i for i in d.items}
    passes = {i.id for i in d.items
              if i.kind != "equipment" and not i.dexpi_class.endswith("OffPageConnector")}
    owner = {p.id: p.id for p in d.pipes}

    def find(x):
        while owner[x] != x:
            owner[x] = owner[owner[x]]
            x = owner[x]
        return x

    by_item = defaultdict(list)
    for p in d.pipes:
        for end in (p.from_item, p.to_item):
            by_item[end].append(p.id)
    for item_id, pipes in by_item.items():
        if item_id in passes:
            for other in pipes[1:]:
                owner[find(other)] = find(pipes[0])
    touches = defaultdict(set)          # component -> equipment it reaches
    for p in d.pipes:
        for end in (p.from_item, p.to_item):
            if items[end].kind == "equipment":
                touches[find(p.id)].add(end)

    lines = defaultdict(list)
    for p in d.pipes:
        if p.line_number:
            lines[key(p.line_number)].append(p)
    equipment = defaultdict(list)
    for i in d.items:
        if i.kind == "equipment" and i.tag:
            for tag in codes(i.tag) or [key(i.tag)]:
                equipment[tag].append(i)

    def ends(pipe):
        route = pipe.route_points or list(d.endpoints(pipe))
        return [route[0], route[-1]]

    def nearest(pipes, spots):
        best = None
        for p in pipes:
            for e in ends(p):
                for s in spots:
                    gap = math.dist(e, s)
                    if best is None or gap < best[0]:
                        best = (gap, e)
        return best

    out, said = [], set()
    for row in table:
        a = key(row["line"])
        if a not in lines:
            continue                    # not read on this sheet
        name = lines[a][0].line_number  # as the sheet writes it
        mine = {find(p.id) for p in lines[a]}
        for side in END_COLUMNS:
            raw = row.get(side, "")
            as_line = raw.strip().startswith("管")
            for other in codes(raw):
                if not as_line and other in equipment:
                    reached = any(e.id in touches[c] for c in mine for e in equipment[other])
                    if reached or (a, other) in said:
                        continue
                    said.add((a, other))
                    spots = [e.xy(port) for e in equipment[other] for port in e.ports] or \
                            [(e.x, e.y) for e in equipment[other]]
                    gap, spot = nearest(lines[a], spots)
                    out.append(Disagreement("table_end", name, side, equipment[other][0].tag, spot, gap))
                elif other in lines and other != a:
                    pair = tuple(sorted((a, other)))
                    if pair in said or mine & {find(p.id) for p in lines[other]}:
                        continue
                    said.add(pair)
                    gap, spot = nearest(lines[a], [e for p in lines[other] for e in ends(p)])
                    out.append(Disagreement("table_join", name, side, lines[other][0].line_number,
                                            spot, gap))
    return out


TAG_COLUMNS = ("位号", "设备位号", "Tag", "tag")
NAME_COLUMNS = ("名称", "设备名称", "Name", "name")
# A Chinese equipment name ends in the kind of thing it is: 塔顶回流罐 is a
# drum and 塔顶后冷器 a cooler, whatever comes before. The longest ending wins,
# so 空冷器 is an air cooler and not a 冷器. A name ending in none of these (a
# 消音器, an 抽空器, a name cut short in the table) says nothing. Nor does a
# 采样器: it is a small box in the line, and offered as a vessel it was boxed
# onto the drum above it (3 of 4 on the sample plant).
NAME_ENDS = {
    "空冷器": "AirCoolingSystem", "压缩机": "CentrifugalCompressor", "泵": "CentrifugalPump",
    "炉": "Furnace", "混合器": "StaticMixer", "过滤器": "LiquidFilter",
    "换热器": "TubularHeatExchanger", "冷却器": "TubularHeatExchanger",
    "冷器": "TubularHeatExchanger", "冷凝器": "TubularHeatExchanger",
    "加热器": "TubularHeatExchanger", "预热器": "TubularHeatExchanger",
    "重沸器": "TubularHeatExchanger", "蒸发器": "TubularHeatExchanger",
    "发生器": "TubularHeatExchanger",
    "塔": "ProcessColumn", "反应器": "PressureVessel", "罐": "PressureVessel",
    "分离器": "PressureVessel", "容器": "PressureVessel", "扩容器": "PressureVessel",
    "除氧器": "PressureVessel", "分水器": "PressureVessel", "溶解器": "PressureVessel",
    "汽包": "PressureVessel",
}


def equipment_class(name: str) -> str | None:
    """The class a table's equipment name says, or None."""
    words = re.sub(r"\s+", "", name or "")
    words = re.sub(r"[（(][^（(）)]*[）)]?$", "", words)     # "（壳程）"
    words = re.sub(r"[^一-鿿]+$", "", words)                 # "A/B"
    end = next((e for e in sorted(NAME_ENDS, key=len, reverse=True) if words.endswith(e)), None)
    if end is None:
        return None
    if NAME_ENDS[end] == "LiquidFilter" and "气" in words:
        return "GasFilter"
    return NAME_ENDS[end]


def read_equipment_table(path: str | Path) -> dict[str, str]:
    """{tag: name} from a CSV or an Excel sheet; "R8002A,B" is two tags."""
    rows = _rows(path)
    head = next((n for n, row in enumerate(rows) if any(c.strip() in TAG_COLUMNS for c in row)
                 and any(c.strip() in NAME_COLUMNS for c in row)), None)
    if head is None:
        return {}
    names = [c.strip() for c in rows[head]]
    tag_at = next(names.index(o) for o in TAG_COLUMNS if o in names)
    name_at = next(names.index(o) for o in NAME_COLUMNS if o in names)
    out = {}
    for row in rows[head + 1:]:
        if max(tag_at, name_at) < len(row) and row[name_at].strip():
            for tag in codes(re.sub(r"\s+", "", row[tag_at])):    # "T8021      A～H"
                out.setdefault(tag, re.sub(r"\s+", "", row[name_at]))
    return out


def listed_name(table: dict[str, str], tag: str) -> str | None:
    """What the table calls a tag on the sheet. "P6001A,B" is found under
    P6001A; P6001 alone under P6001A when the table lists only the pair."""
    for one in codes(tag) or [key(tag)]:
        if one in table:
            return table[one]
        pair = [t for t in table if t[:len(one)] == one and len(t) == len(one) + 1 and t[-1].isalpha()]
        if pair:
            return table[min(pair)]
    return None


# Whole sentences, so the interface can translate each one.
SAYS = {("table_join", "起点"): "管道表写 {} 从管线 {} 接出，图上两条都读到了，却没有连通（最近处相距 {}）",
        ("table_join", "终点"): "管道表写 {} 接入管线 {}，图上两条都读到了，却没有连通（最近处相距 {}）",
        ("table_end", "起点"): "管道表写 {} 从设备 {} 出来，图上没有接到它（最近处相距 {}）",
        ("table_end", "终点"): "管道表写 {} 接到设备 {}，图上没有接到它（最近处相距 {}）"}
HINT = "可能是线头、交叉或没认出的符号把它断开了，先答附近的问题；图上确实不通就点“看过，不改”"


class _Tables:
    def _against_pipe_table(self, d: Drawing) -> None:
        if not self.m.pipe_table:
            return
        from .base import _ref
        table = read_pipe_table(Path(self.path).parent / self.m.pipe_table)
        for f in disagreements(d, table):
            said = SAYS[(f.kind, f.side)].format(f.line, f.other, f"{f.gap:.0f}")
            self.report.ask(f.kind, _ref("pipe", f.spot), f"{said}。{HINT}",
                            lines=[f.line, f.other] if f.kind == "table_join" else [f.line],
                            tag=f.other)

    def _listed(self) -> dict[str, str]:
        """The equipment table's {tag: name}, read once; several files in turn
        (a set often keeps its pumps in a list of their own)."""
        if getattr(self, "_equipment_names", None) is None:
            files = self.m.equipment_table or []
            self._equipment_names = {}
            for f in [files] if isinstance(files, str) else files:
                for tag, name in read_equipment_table(Path(self.path).parent / f).items():
                    self._equipment_names.setdefault(tag, name)
        return self._equipment_names
