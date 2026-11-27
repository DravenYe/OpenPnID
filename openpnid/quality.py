"""Is this drawing fit to do isolation analysis on — and can a permit be written?

Three questions, one answer. They are not equally serious, and conflating them
is how a drawing gets used that should not have been:

* **符号** — can we draw it? Missing symbols spoil the sheet. They do **not**
  spoil the analysis: an object we cannot draw still has its class and its
  connections. A caveat, never a blocker.
* **拓扑** — is the graph whole? A missing edge means a missed energy source.
  Blocking.
* **位号** — can the objects be named? A plan nobody can write down is not a
  plan. Blocking.

`assess()` puts the three together and says one thing.

A P&ID can be topologically perfect and still be useless for a work permit,
because a permit is written in tags. Nobody can be instructed to

    关闭 SP2402B848C12C446A92B55B65BF48C2C2

and manual valves very often carry no tag at all — that is true of the vendor
reference drawing, and it is true before anyone imports anything. So the gap
has to be reported on the drawing, not discovered when the permit is written.

This is deliberately *not* isolation analysis — that lives in the `eip` module, which
owns the rules. This only asks whether the drawing names the things a plan
would have to name.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from .catalog import role_of
from .model import Drawing
from .sheet import zone_of

@dataclass(frozen=True)
class Profile:
    """What "good enough" means — that depends on what the file is for.

    The three measurements (symbols, topology, tags) are the same whatever
    you do with a P&ID. What *blocks* is not: a DEXPI file with an untagged
    manual valve is perfectly valid DEXPI, and useless for writing a permit.
    So the thresholds are a profile, and the tool does not decide for you
    which one you are working to.
    """
    name: str
    question: str
    must_tag: frozenset           # roles whose tags are mandatory
    should_tag: frozenset         # roles where a missing tag is a warning
    topology_blocks: bool = True
    # Names DEXPI itself does not require to be unique or present: a piping
    # component's number is given within its segment (the DEXPI 2.0.1
    # reference P&ID has five components numbered C1), and an off-page
    # connector may carry no number. As a DEXPI drawing that is valid; to
    # name an isolation point it is not.
    local_names_warn: bool = False


PROFILES = {
    # Is this a sound DEXPI drawing? Anything downstream needs this much.
    "dexpi": Profile(
        "dexpi", "作为 DEXPI 图纸是否成立",
        must_tag=frozenset({"energy"}),          # equipment is always tagged
        should_tag=frozenset({"isolatable", "control", "relief", "check"}),
        local_names_warn=True),
    # Can somebody write an isolation plan and a work permit from it?
    "isolation": Profile(
        "isolation", "能否支撑隔离方案与作业票",
        must_tag=frozenset({"isolatable", "relief", "control", "energy"}),
        should_tag=frozenset({"check"})),
}
DEFAULT_PROFILE = "dexpi"

# kept for callers that predate profiles
PERMIT_ROLES = PROFILES["isolation"].must_tag
SHOULD_TAG = PROFILES["isolation"].should_tag

BLOCKING, MAJOR, MINOR = "blocking", "major", "minor"
ORDER = {BLOCKING: 0, MAJOR: 1, MINOR: 2}
LABEL = {BLOCKING: "拦路", MAJOR: "重要", MINOR: "次要"}


@dataclass
class TagIssue:
    severity: str
    kind: str
    ref: str
    detail: str
    zone: str = ""

    def line(self) -> str:
        where = f"[{self.zone}] " if self.zone else ""
        return f"  {LABEL[self.severity]}  {where}{self.detail}"


@dataclass
class TagReport:
    items: int = 0
    permit_relevant: int = 0
    permit_tagged: int = 0
    pipes: int = 0
    pipes_numbered: int = 0
    issues: list[TagIssue] = field(default_factory=list)
    duplicates: dict[str, list[str]] = field(default_factory=dict)

    @property
    def coverage(self) -> float:
        return self.permit_tagged / (self.permit_relevant or 1)

    @property
    def line_coverage(self) -> float:
        return self.pipes_numbered / (self.pipes or 1)

    @property
    def blocking(self) -> list[TagIssue]:
        return [i for i in self.issues if i.severity == BLOCKING]

    @property
    def can_support_permit(self) -> bool:
        """Every object a plan would have to name, has a name — and uniquely."""
        return not self.blocking

    def text(self, limit: int = 12) -> str:
        verdict = ("可以支撑作业票" if self.can_support_permit
                   else f"⚠ 不能直接支撑作业票（{len(self.blocking)} 处拦路）")
        out = [
            f"位号质量   要上作业票的对象 {self.permit_relevant} 个，"
            f"有位号 {self.permit_tagged} 个（{self.coverage:.0%}）",
            f"           管段 {self.pipes} 条，有管线号 {self.pipes_numbered} 条"
            f"（{self.line_coverage:.0%}）",
            f"结论       {verdict}",
        ]
        shown = sorted(self.issues, key=lambda i: (ORDER[i.severity], i.ref))
        for issue in shown[:limit]:
            out.append(issue.line())
        if len(shown) > limit:
            out.append(f"  …… 另有 {len(shown) - limit} 处")
        return "\n".join(out)


@dataclass
class Action:
    """One thing to fix, addressed well enough to hand to someone.

    `ref` is the object id so a reader — a person or the editor — can jump
    straight to it instead of hunting the sheet.
    """
    severity: str
    detail: str
    ref: str = ""
    zone: str = ""

    def line(self) -> str:
        where = f"[{self.zone}] " if self.zone else ""
        return f"{LABEL[self.severity]}  {where}{self.detail}"

    def to_dict(self) -> dict:
        return {"severity": self.severity, "detail": self.detail,
                "ref": self.ref, "zone": self.zone, "line": self.line()}


@dataclass
class Dimension:
    name: str
    score: float
    ok: bool
    blocks: bool          # does failing this invalidate the analysis?
    summary: str

    @property
    def mark(self) -> str:
        return "✔" if self.ok else ("✘" if self.blocks else "⚠")

    def to_dict(self) -> dict:
        return {"name": self.name, "score": round(self.score, 4),
                "ok": self.ok, "blocks": self.blocks, "mark": self.mark,
                "summary": self.summary}


@dataclass
class Assessment:
    profile: str = DEFAULT_PROFILE
    question: str = ""
    dimensions: list[Dimension] = field(default_factory=list)
    actions: list[Action] = field(default_factory=list)
    extra_actions: int = 0

    @property
    def blocked(self) -> list[Dimension]:
        return [d for d in self.dimensions if not d.ok and d.blocks]

    @property
    def caveats(self) -> list[Dimension]:
        return [d for d in self.dimensions if not d.ok and not d.blocks]

    @property
    def verdict(self) -> str:
        if self.blocked:
            return "不可用"
        return "可用（有保留）" if self.caveats else "可用"

    def to_dict(self) -> dict:
        return {
            "profile": self.profile,
            "question": self.question,
            "verdict": self.verdict,
            "blocked": [d.name for d in self.blocked],
            "caveats": [d.name for d in self.caveats],
            "dimensions": [d.to_dict() for d in self.dimensions],
            "actions": [a.to_dict() for a in self.actions],
            "extra_actions": self.extra_actions,
        }

    def text(self) -> str:
        # Name the failing dimension, not its whole summary — the table
        # underneath already says the detail, twice is noise.
        why = ""
        if self.blocked:
            why = "：" + "、".join(d.name for d in self.blocked) + " 不过关"
        elif self.caveats:
            why = "：" + "、".join(d.name for d in self.caveats) + " 有欠缺"
        out = [f"用途   {self.question}（profile: {self.profile}）",
               f"结论   这张图{self.verdict}{why}", ""]
        for d in self.dimensions:
            out.append(f"  {d.mark} {d.name}  {d.score:4.0%}   {d.summary}")
        if self.actions:
            out += ["", "  要补的："]
            out += [f"    {i}. {a.line()}" for i, a in enumerate(self.actions, 1)]
            if self.extra_actions:
                out.append(f"       …… 另有 {self.extra_actions} 处")
        return "\n".join(out)


def assess(drawing: Drawing, imported=None, limit: int = 8,
           profile: str = DEFAULT_PROFILE) -> Assessment:
    """One verdict from the three measurements, judged against a profile.

    `imported` is the importer's Report when the drawing came from a file;
    for a drawing we authored, topology health comes from the drawing itself.
    """
    prof = PROFILES[profile]
    tags = tag_report(drawing, profile)
    a = Assessment(profile=prof.name, question=prof.question)

    if imported is not None:
        placeholders = len(imported.placeholders)
        a.dimensions.append(Dimension(
            "符号", imported.understood, not placeholders, False,
            f"{imported.items - imported.logical} 个要画的对象，"
            + (f"{placeholders} 类没有图形（只影响出图，不影响分析）"
               if placeholders else "全部认得")))
        broken = len(imported.skipped)
        a.dimensions.append(Dimension(
            "拓扑", imported.topology_fair, not broken, True,
            f"{imported.connections} 个连接成了 {imported.pipes} 段"
            + (f"，{broken} 处端点对不上" if broken else "")
            + (f"（原图另有 {imported.dangling} 处悬空）"
               if imported.dangling else "")))
    else:
        # An unconnected drain is an incomplete drawing, not a broken graph —
        # it is a caveat. What breaks the analysis is an object with no pipe
        # at all: an energy source nothing can reach will never be found.
        wired = {p.from_item for p in drawing.pipes} | {
            p.to_item for p in drawing.pipes}
        floating = [i for i in drawing.items
                    if i.ports and i.id not in wired]
        open_ports = [i for i in drawing.issues() if i["kind"] == "open_port"]
        connectable = [i for i in drawing.items if i.ports] or [None]
        a.dimensions.append(Dimension(
            "符号", 1.0, True, False, f"{len(drawing.items)} 个对象，本工具自绘"))
        a.dimensions.append(Dimension(
            "拓扑", 1 - len(floating) / len(connectable), not floating, True,
            f"{len(drawing.pipes)} 段管线"
            + (f"，{len(floating)} 个对象完全没接管" if floating
               else "，所有对象都在网络里")
            + (f"，另有 {len(drawing.open_ends)} 条管线一端悬空"
               if drawing.open_ends else "")))
        if open_ports:
            a.dimensions.append(Dimension(
                "完整性", 1 - len(open_ports) / (sum(
                    len(i.ports) for i in drawing.items) or 1),
                False, False,
                f"{len(open_ports)} 个管嘴未接管（排凝、放空之类，图没画完不等于算不了）"))

    a.dimensions.append(Dimension(
        "位号", tags.coverage, tags.can_support_permit, True,
        f"{tags.permit_relevant} 个必须有位号的对象，"
        + (f"{len(tags.blocking)} 处缺" if tags.blocking else "齐全")))

    for issue in (drawing.issues() if imported is None else []):
        if issue["kind"] == "open_port":
            continue
        a.actions.append(Action(MAJOR, issue["detail"], issue.get("item", "")))

    todo = sorted(tags.issues, key=lambda i: (ORDER[i.severity], i.ref))
    ordered = ([i for i in todo if i.severity == BLOCKING]
               + [i for i in todo if i.severity != BLOCKING])
    picked = ordered[:limit]
    a.actions += [Action(i.severity, i.detail, i.ref, i.zone) for i in picked]
    a.extra_actions = max(0, len(ordered) - len(picked))
    if imported is not None:
        for note in imported.skipped[:3]:
            a.actions.append(Action(BLOCKING, note))
    return a


def _name_of(item) -> str | None:
    """What this object is called on the sheet.

    Normally the TagName. An off-page connector is the exception: DEXPI does
    not tag it, it numbers it — `PipeOffPageConnectorNumber` — and that
    number is what the reader matches against the connector on the other
    sheet. Treating a numbered connector as nameless would report every
    imported drawing as missing tags it never had.
    """
    if item.tag:
        return item.tag
    ref = getattr(item, "off_page", None)
    return ref.number if ref and ref.number else None


def tag_report(drawing: Drawing, profile: str = DEFAULT_PROFILE) -> TagReport:
    prof = PROFILES[profile]
    must, should = prof.must_tag, prof.should_tag
    rep = TagReport(items=len(drawing.items), pipes=len(drawing.pipes))
    seen: dict[str, list[str]] = defaultdict(list)

    for item in drawing.items:
        role = role_of(item.dexpi_class)
        zone = zone_of(item.x, item.y, drawing.width, drawing.height)
        label = f"{item.dexpi_class}（{item.id}）"

        # Connector numbers live in their own namespace — a connector "100"
        # and a valve "100" are not the same name — so a name that came from
        # one counts as present but is kept out of the duplicate check.
        name = _name_of(item)
        if prof.local_names_warn and item.kind == "off_page" and not name:
            rep.issues.append(TagIssue(
                MAJOR, "unnumbered_connector", item.id, zone=zone,
                detail=f"{label} 没有编号：跨页配对只能按管线号"))
            continue
        if role in must:
            rep.permit_relevant += 1
            if name:
                rep.permit_tagged += 1
                if item.tag:
                    seen[item.tag].append(item.id)
            else:
                rep.issues.append(TagIssue(
                    BLOCKING, "untagged", item.id, zone=zone,
                    detail=f"{label} 没有位号"))
        elif role in should:
            if name:
                if item.tag:
                    seen[item.tag].append(item.id)
            else:
                rep.issues.append(TagIssue(
                    MAJOR, "untagged", item.id, zone=zone,
                    detail=f"{label} 没有位号"))
        elif item.tag:
            seen[item.tag].append(item.id)

    kinds = {i.id: i.kind for i in drawing.items}
    for tag, ids in seen.items():
        if len(ids) > 1:
            rep.duplicates[tag] = ids
            if prof.local_names_warn and all(kinds.get(i) == "piping_component" for i in ids):
                rep.issues.append(TagIssue(
                    MAJOR, "duplicate", tag,
                    detail=f"编号 {tag} 有 {len(ids)} 个管件共用（{'、'.join(ids)}）"
                           f"：DEXPI 里管件编号只在所在管段内编，可以重复，"
                           f"但要靠它指认阀门就得编成全图唯一"))
                continue
            rep.issues.append(TagIssue(
                BLOCKING, "duplicate", tag,
                detail=f"位号 {tag} 被 {len(ids)} 个对象共用（{'、'.join(ids)}）"
                       f"——指令有歧义"))

    for pipe in drawing.pipes:
        if pipe.line_number:
            rep.pipes_numbered += 1
        else:
            rep.issues.append(TagIssue(
                MAJOR, "no_line_number", pipe.id,
                detail=f"管段 {pipe.id} 没有管线号——盲板位置说不清"))
    return rep
