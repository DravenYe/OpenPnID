"""What every step of reading a CAD sheet shares: the mapping a person fills in,
the report of what had to be inferred, the names and limits the rules use, and
small geometry.

Part of `cad_import`, which is where the rest of the code reads it from.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import ezdxf

from ..catalog import spec as class_spec
from ..model import Drawing, Item, OffPageRef, Port, _minted


UNKNOWN = "CustomPipingComponent"
OFF_PAGE = "OffPage"          # a mapping value: which way is read off the arrow
TAG = r"^[A-Z]{1,3}-[A-Z0-9]+$"
LINE = r"^(?P<fluid>[A-Za-z0-9]+)-(?P<no>\d+)-DN(?P<dn>\d+)$"
# Equipment the file cannot split into its sides. Without the split a shell and
# a tube bundle are one node, and the path through it is not there in the plant.
CHAMBERED = ("TubularHeatExchanger", "PlateHeatExchanger", "SpiralHeatExchanger")
EQUIPMENT_TAG = ("P-", "T-", "E-", "C-", "D-", "R-", "K-")
EQUIPMENT_TAG_CODES = tuple(t[:-1] for t in EQUIPMENT_TAG)
OUTLINE_NEAR = 40.0     # a shape this close to an equipment tag may be its body
OUTLINE_COLUMN = 20.0   # a name in the row along the sheet's edge sits over its body,
                        # this far to either side at most, however far up the sheet
OUTLINE_BODY = 20.0     # far off, a vessel or exchanger is at least this long one way
OUTLINE_BODY_THIN = 12.0   # and this wide the other: thinner is an internal or a fitting
SHEET_REF_BESIDE = 12.0   # a sheet number this close to a tag makes it a reference
OUTLINE_SMALL = ("CentrifugalPump", "CentrifugalCompressor")   # these can be small
# What each kind of equipment can be drawn as, for a match that far away.
OUTLINE_LOOKS = {
    "CentrifugalPump": ("wheel", "box"), "CentrifugalCompressor": ("wheel", "box"),
    "PressureVessel": ("curve", "box"), "ProcessColumn": ("curve", "box"),
    "TubularHeatExchanger": ("curve", "box", "coil"), "Furnace": ("box", "coil"),
    "AirCoolingSystem": ("box", "coil"), "GasFilter": ("curve", "box"),
    "LiquidFilter": ("curve", "box"),
    "StaticMixer": ("box",),
}
# What a legend's captions mean. A symbol is only read from the legend when its
# caption is here: an unknown caption says nothing about how to treat the thing.
LEGEND_CLASSES = {
    "闸阀.截止阀": "StraightwayValve", "电动阀": "StraightwayValve", "风动阀": "StraightwayValve",
    "止回阀": "SwingCheckValve", "旋塞阀": "PlugValve",
    "密闭式弹簧安全阀": "SpringLoadedAngleGlobeSafetyValve",
    "Y形过滤器": "Strainer", "T形过滤器": "Strainer", "疏水器": "SteamTrap",
    "含油污水地漏": "Funnel", "阻火器": "FlameArrestor", "消声器": "Silencer",
}
LEGEND_ACTUATED = ("电动阀", "风动阀")
# Suggestions only, for a person to confirm: a legend's equipment names.
EQUIPMENT_NAMES = {
    "反应器": "PressureVessel", "容器": "PressureVessel", "塔类": "ProcessColumn",
    "冷换设备": "TubularHeatExchanger", "取样冷却器": "TubularHeatExchanger",
    "取样器": "PressureVessel", "加热炉": "Furnace", "空冷器": "AirCoolingSystem",
    "压缩机": "CentrifugalCompressor", "泵": "CentrifugalPump",
    "过滤类设备": "GasFilter", "静态混合器": "StaticMixer",
}


@dataclass
class Mapping:
    blocks: dict[str, str] = field(default_factory=dict)
    # Blocks with the actuator drawn into them. On a CAD drawing that is just
    # more lines, and a control valve without one reads as a hand valve.
    actuated: list[str] = field(default_factory=list)
    pipe_layers: list[str] = field(default_factory=list)
    # Layers whose loose lines are symbols that lost their block.
    symbol_layers: list[str] = field(default_factory=list)
    # Sheet frame, title block: never process content.
    frame_layers: list[str] = field(default_factory=list)
    # Blocks that are annotation, not equipment: flow arrows, instrument balloons.
    ignore_blocks: list[str] = field(default_factory=list)
    # Instrument balloons. The line from one to the pipe is a stem, not a branch.
    instrument_blocks: list[str] = field(default_factory=list)
    leader_length: float = 40.0
    # Off-page boxes are often a little table: what, to or from where, which
    # sheet. This pattern is what the sheet number looks like.
    sheet_ref: str | None = None
    # What a pipe's change of size reads as: a trapezoid with a pipe at each end.
    reducer: str | None = None
    # Whether the set breaks one line where two cross without joining. If it
    # does, two unbroken lines crossing may be joined or may be a slip: a signal
    # line drawn solid does this too. So that is asked, never decided here.
    broken_crossings: bool = False
    # What a pipe class looks like where it is written at a class break. The
    # short lines of that mark sit in the writing and are not pipe.
    spec_pattern: str | None = None
    # Signal lines and the like are drawn dashed; pipes are not.
    ignore_linetypes: list[str] = field(default_factory=list)
    # One file often holds many sheets side by side: [x0, y0, x1, y1].
    window: list[float] | None = None
    # The title block in the window's bottom right corner: [width, height]. It is
    # a table of lines and writing inside the frame, and nothing in it is process.
    title_block: list[float] | None = None
    # On many drawings valves are not blocks at all, only lines. What a bowtie
    # means depends on the drawing's own legend, so it is for a person to say.
    bowtie: str | None = None
    bowtie_size: float = 15.0  # longest diagonal that can still be a valve
    # The sheet that draws the set's own symbols: [x0, y0, x1, y1]. On many sets
    # they are real blocks there and exploded lines everywhere else.
    legend: list[float] | None = None
    # Where that sheet is, when it is a file of its own: many sets put the
    # legend on its own drawing. Relative to the sheet being read.
    legend_file: str | None = None
    # The plant's pipe table (CSV or Excel with 管线号, 起点, 终点), relative to the
    # sheet. Only checked against: see `cad.tables`.
    pipe_table: str | None = None
    # The plant's equipment table (位号, 名称), or several (pumps are often a list
    # of their own). A listed tag's name says what class its candidate box is.
    equipment_table: str | list[str] | None = None
    # Flow diagram sheets of the same set: conditions are read from these.
    flow_sheets: list[list[float]] = field(default_factory=list)
    # Two touching discs on a stem between two flanges. The class to read it as.
    spectacle: str | None = None
    tick_length: float = 8.0   # a flange is a short bar across the end of a pipe
    flange_gap: float = 6.0    # two bars this close, facing, are one flange pair
    tolerance: float = 1.5     # ends this close are the same point
    near_miss: float = 8.0     # ends this close are worth a question
    tag_radius: float = 14.0
    line_radius: float = 8.0
    tag_pattern: str = TAG
    line_pattern: str = LINE

    @classmethod
    def load(cls, path: str | Path) -> "Mapping":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(**{k: v for k, v in data.items() if not k.startswith("_")})


@dataclass
class CadReport:
    source: str
    symbols: int = 0
    pipes: int = 0
    tees: int = 0
    bowties: int = 0
    clouds: int = 0
    leaders: int = 0
    connectors: int = 0
    signal_boxes: int = 0       # off-page boxes of a signal, joined to no pipe: left off
    flanges: int = 0
    underlines: int = 0
    reducers: int = 0
    crossings_by_fluid: int = 0
    from_legend: dict[str, int] = field(default_factory=dict)
    unmapped: dict[str, int] = field(default_factory=dict)
    review: list[dict] = field(default_factory=list)
    kept: list[dict] = field(default_factory=list)      # seen, left as they are
    stale: list[dict] = field(default_factory=list)     # answers that hit nothing

    def ask(self, kind: str, ref: str, detail: str, **extra) -> None:
        self.review.append({"kind": kind, "ref": ref, "detail": detail, **extra})

    def text(self) -> str:
        out = [f"文件       {self.source}",
               f"重建       符号 {self.symbols}，管段 {self.pipes}，T 接 {self.tees}"]
        if self.unmapped:
            out.append("未映射图块 " + "、".join(
                f"{k}×{v}" for k, v in sorted(self.unmapped.items())))
        out.append(f"待确认     {len(self.review)} 项")
        if self.stale:
            out.append(f"失效回答   {len(self.stale)} 条，图上已经没有它们指的地方")
        out += [f"  [{r['kind']}] {r['ref']}  {r['detail']}" for r in self.review]
        return "\n".join(out)


_cache: dict = {}


def _read(path) -> object:
    """A file is read many times while somebody works down the list, and only
    ever read from. Parsing a large sheet set takes seconds."""
    path = Path(path)
    key = (str(path), path.stat().st_mtime_ns)
    if key not in _cache:
        # A sheet and the legend drawing it uses are read turn and turn about.
        while len(_cache) >= 4:
            _cache.pop(next(iter(_cache)))
        _cache[key] = ezdxf.readfile(path)
    return _cache[key]


def _in_window(p, window) -> bool:
    return window[0] <= p[0] <= window[2] and window[1] <= p[1] <= window[3]


# --- geometry ---------------------------------------------------------------

@dataclass
class _Symbol:
    box: tuple[float, float, float, float]
    cls: str | None            # None: nobody has said what this is
    block: str | None
    ref: str
    rotation: float = 0.0
    origin: tuple[float, float] = (0.0, 0.0)
    tag: str | None = None
    caption: str | None = None  # the legend's word for it
    powered: bool = False       # read from a legend entry with an actuator
    leaves: bool | None = None  # off-page: the box says which way it runs
    sheet: tuple = (None, None) # off-page: the other sheet, and the spot on it
    signal: bool = False        # off-page: the box says a signal comes or goes
    item: Item | None = None
    spots: list = field(default_factory=list)   # where lines reach it

    @property
    def centre(self) -> tuple[float, float]:
        return (self.box[0] + self.box[2]) / 2, (self.box[1] + self.box[3]) / 2

    @property
    def inline(self) -> bool:
        return self.cls is None or class_spec_kind(self.cls) != "equipment"

    def gap(self, p: tuple[float, float]) -> float:
        dx = max(self.box[0] - p[0], 0.0, p[0] - self.box[2])
        dy = max(self.box[1] - p[1], 0.0, p[1] - self.box[3])
        return math.hypot(dx, dy)


def class_spec_kind(cls: str) -> str:
    return "off_page" if cls == OFF_PAGE else class_spec(cls).kind


def _names_a_group(tag: str, tags: list[str]) -> bool:
    """P-101, or P-101A,B, when P-101A is named on its own too: the name of
    several, written once for all of them."""
    found = re.match(r"([A-Z]+-?\d+)(.*)$", tag)
    if not found or (found[2] and not re.search(r"[,/]", found[2])):
        return False
    return any(t != tag and re.fullmatch(re.escape(found[1]) + r"[A-Z]", t) for t in tags)


def _joined(segments, axis: int) -> list:
    """Horizontal (axis 1) or vertical (axis 0) lines, pieces end to end on the
    same line made one."""
    run = 1 - axis
    level = [s for s in segments if abs(s[0][axis] - s[1][axis]) < 0.3]
    rows: dict[float, list] = {}
    for s in level:
        rows.setdefault(round(s[0][axis] * 2) / 2, []).append(
            sorted((s[0][run], s[1][run])) + [s[0][axis]])
    out = []
    for row in rows.values():
        at = sum(r[2] for r in row) / len(row)
        spans = sorted(r[:2] for r in row)
        lo, hi = spans[0]
        for a, b in spans[1:] + [[math.inf, math.inf]]:
            if a <= hi + 0.3:
                hi = max(hi, b)
                continue
            out.append(((lo, at), (hi, at)) if axis == 1 else ((at, lo), (at, hi)))
            lo, hi = a, b
    return out


def _boxes_touch(a, b) -> bool:
    return a[0] <= b[2] + 1 and b[0] <= a[2] + 1 and a[1] <= b[3] + 1 and b[1] <= a[3] + 1


def _dist(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _project(p, a, b) -> tuple[float, tuple[float, float]]:
    """Where p falls along a–b, as a fraction, and that point."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = dx * dx + dy * dy
    t = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length if length else 0.0
    return t, (a[0] + t * dx, a[1] + t * dy)


def _clip(a, b, box) -> tuple[float, float] | None:
    """The stretch of a–b inside a box, as fractions (Liang–Barsky)."""
    t0, t1 = 0.0, 1.0
    dx, dy = b[0] - a[0], b[1] - a[1]
    for p, q in ((-dx, a[0] - box[0]), (dx, box[2] - a[0]),
                 (-dy, a[1] - box[1]), (dy, box[3] - a[1])):
        if p == 0:
            if q < 0:
                return None
            continue
        r = q / p
        if p < 0:
            t0 = max(t0, r)
        else:
            t1 = min(t1, r)
        if t0 > t1:
            return None
    return t0, t1


def _at(a, b, t) -> tuple[float, float]:
    return a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t


def _ref(kind: str, p) -> str:
    return f"{kind}@{round(p[0])},{round(p[1])}"
