"""A set of sheets that are one plant.

A unit is never one drawing. DEXPI already knows this: its conceptual model
has no `Drawing` class at all — sheets are presentation, the plant is one
model. So a package is a list of sheets plus the thing that makes them one
plant: the off-page connectors that pair up across them.

An unpaired off-page connector is a defect, not a detail. A line that leaves
the sheet and arrives nowhere means the graph has a hole, and every analysis
downstream — isolation, HAZOP, anything that walks the topology — will be
wrong in a way that looks fine on each sheet taken alone.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .model import Drawing, Item, OffPageRef

# "to-C-201" / "from-CW" / "至 C-201" / "自 CW" -> direction, name
_PREFIX = re.compile(r"^(to|from|至|去|自|来自)[\s\-_]*(.+)$", re.I)
_OUTWARD = {"to", "至", "去"}


def _key(item: Item) -> tuple[str, str] | None:
    """(direction, name) a connector advertises, from its number or its tag."""
    ref = item.off_page
    text = (ref.number if ref and ref.number else item.tag) or ""
    m = _PREFIX.match(text.strip())
    if m:
        word, name = m.group(1).lower(), m.group(2).strip()
        return ("out" if word in _OUTWARD else "in"), name.upper()
    if not text:
        return None
    # no prefix: fall back to the class, which says which way it flows
    out = item.dexpi_class == "FlowOutPipeOffPageConnector"
    return ("out" if out else "in"), text.strip().upper()


@dataclass
class Crossing:
    """One line continuing from one sheet to another."""
    name: str
    out_sheet: str
    out_item: str
    in_sheet: str
    in_item: str


@dataclass
class MatchReport:
    """Three states, and only one of them is a problem.

    A connector with no partner inside the package usually just means the
    line goes to the battery limit — a utility header, another unit. Calling
    that an error would train people to ignore the report. What is wrong is a
    name used twice on the same side, because then nothing can be joined
    without guessing.
    """
    crossings: list[Crossing] = field(default_factory=list)
    battery_limit: list[tuple[str, str, str]] = field(default_factory=list)
    unnamed: list[tuple[str, str]] = field(default_factory=list)
    ambiguous: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.ambiguous and not self.unnamed

    def text(self) -> str:
        out = [f"跨页配对   成对 {len(self.crossings)} 组，"
               f"接界区 {len(self.battery_limit)} 个"]
        for c in self.crossings[:10]:
            out.append(f"    {c.name:14} {c.out_sheet} → {c.in_sheet}")
        if len(self.crossings) > 10:
            out.append(f"    …… 另有 {len(self.crossings) - 10} 组")
        if self.battery_limit:
            names = "、".join(sorted({n for _s, _i, n in self.battery_limit}))
            out.append(f"    出装置：{names}")
        if self.unnamed:
            out.append(f"⚠ {len(self.unnamed)} 个跨页符没有编号或位号，配不了对")
            for sheet, item in self.unnamed[:6]:
                out.append(f"    {sheet} «{item}»")
        if self.ambiguous:
            out.append(f"⚠ 重名 {len(self.ambiguous)} 组，无法确定配对："
                       + "、".join(self.ambiguous))
        return "\n".join(out)


@dataclass
class Package:
    """Several sheets of one plant."""
    name: str = "装置"
    sheets: list[Drawing] = field(default_factory=list)

    def add(self, drawing: Drawing) -> Drawing:
        self.sheets.append(drawing)
        self.number_sheets()
        return drawing

    def number_sheets(self) -> None:
        """Fill in 张次 — "1/1" on every sheet of a set is just wrong."""
        total = len(self.sheets)
        for i, d in enumerate(self.sheets, 1):
            d.title_block.sheet = f"{i}/{total}"

    def sheet(self, drawing_no: str) -> Drawing:
        for d in self.sheets:
            if d.drawing_no == drawing_no:
                return d
        raise KeyError(drawing_no)

    def connectors(self):
        for d in self.sheets:
            for it in d.items:
                if it.kind == "off_page":
                    yield d, it

    def __post_init__(self) -> None:
        if self.sheets:
            self.number_sheets()

    def match(self) -> MatchReport:
        """Pair every outgoing connector with the incoming one it continues into.

        Matching is by connector number where one is given, otherwise by the
        `to-X` / `from-X` convention the tags already use. Nothing is paired
        on a guess: a name that appears twice on the same side is reported as
        ambiguous rather than joined to whichever came first.
        """
        rep = MatchReport()
        buckets: dict[tuple[str, str], list[tuple[Drawing, Item]]] = {}
        for d, it in self.connectors():
            k = _key(it)
            if k is None:
                rep.unnamed.append((d.drawing_no, it.id))
                continue
            buckets.setdefault(k, []).append((d, it))

        names = {name for _dir, name in buckets}
        for name in sorted(names):
            outs = buckets.get(("out", name), [])
            ins = buckets.get(("in", name), [])
            if len(outs) > 1 or len(ins) > 1:
                rep.ambiguous.append(name)
                continue
            if outs and ins:
                (od, oi), (idr, ii) = outs[0], ins[0]
                if od is idr:
                    # Both ends on one sheet: not a crossing. Cooling water
                    # coming from and going back to the header shares a name
                    # without being one line, so do not join them.
                    for d, it in (outs[0], ins[0]):
                        rep.battery_limit.append((d.drawing_no, it.id, name))
                    continue
                rep.crossings.append(Crossing(name, od.drawing_no, oi.id,
                                              idr.drawing_no, ii.id))
                _link(oi, ii, idr.drawing_no)
                _link(ii, oi, od.drawing_no)
            else:
                for d, it in outs + ins:
                    rep.battery_limit.append((d.drawing_no, it.id, name))
        return rep

    # -- whole-package outputs ------------------------------------------
    def reports(self, kinds=None, lang: str = "zh"):
        """The lists, over the whole package — that is the point of a package."""
        from .reports import BUILDERS, Table, default_kinds
        from .wording import say
        out = []
        for key in (kinds or default_kinds(self.sheets)):
            merged: Table | None = None
            for d in self.sheets:
                t = BUILDERS[key](d, lang)
                if merged is None:
                    merged = Table(t.key, t.title, [say("图号", lang)] + t.columns)
                merged.rows += [[d.drawing_no] + r for r in t.rows]
            if merged is not None:
                out.append(merged)
        return out


def write_pdf(package: Package, path, lang: str = "zh") -> object:
    """One PDF, one page per sheet — a unit is handed over as one document."""
    from pathlib import Path

    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas as rl_canvas

    from . import pdf as pdf_mod

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    font = pdf_mod._font()
    first = package.sheets[0]
    c = rl_canvas.Canvas(str(path),
                         pagesize=(first.width * mm, first.height * mm))
    c.setTitle(package.name)
    for d in package.sheets:
        c.setPageSize((d.width * mm, d.height * mm))
        pdf_mod.draw_sheet(c, d, lang=lang)
        c.showPage()
    c.save()
    return path


def write_dexpi(package: Package, out_dir, stem: str | None = None):
    """One file per sheet. The cross-sheet links travel as connector numbers,
    so each file stands on its own and still says where its lines go."""
    from pathlib import Path

    from .proteus import write as write_xml

    out_dir = Path(out_dir)
    package.match()          # make sure the references are filled in
    return [write_xml(d, out_dir / f"{stem or d.drawing_no}-{i}.xml"
                      if stem else out_dir / f"{d.drawing_no}.xml")
            for i, d in enumerate(package.sheets, 1)]


def _link(here: Item, there: Item,其他图号: str) -> None:
    ref = here.off_page or OffPageRef()
    ref.number = ref.number or here.tag
    ref.ref_drawing = 其他图号
    ref.ref_connector = (there.off_page.number if there.off_page
                         and there.off_page.number else there.tag)
    ref.ref_item = there.id
    here.off_page = ref
