"""One CAD sheet under review: the mapping, the answers, and the list that is left.

`cad_import` rebuilds a drawing and says what it had to guess. This keeps what a
person has said about those guesses, so the work survives closing the browser,
and so opening the same file again carries on from the same place.

A review lives in a folder of its own, named after the file's content:

    source.dxf          the file as it arrived
    mapping.json        what the blocks and layers mean, the sheet last used
    answers-<x>_<y>.json  one per sheet, in the shape `cad_import.load` takes
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import shutil
import subprocess
import tempfile
from dataclasses import asdict
from pathlib import Path

from ezdxf import path as dxf_path

from . import cad_import, cad_scope, cad_truth
from .cad_import import Mapping

ROOT = Path(__file__).resolve().parent.parent / "data" / "cad-review"

# What each kind of question is, in the order worth answering. `link` questions
# change what connects to what, and that is what an isolation is computed from.
# `name` questions only leave something unnamed.
KINDS = {
    # First, because an outline left unboxed reads as pipes and raises the rest.
    "orphan_tag": ("link", "先框设备：位号找不到符号"),
    "mixed_fluid": ("link", "一段管线里有几种介质"),
    "crossing": ("link", "交叉没断开：相连吗"),
    "open_end": ("link", "管线去向不明"),
    "unconnected": ("link", "符号没接上管线"),
    "extra_branch": ("link", "接的管线比接口多"),
    "half_open": ("link", "阀门只接了一侧"),
    "chambers": ("link", "换热器要分壳程管程"),
    "unmapped": ("link", "图块没有映射"),
    "loose_symbol": ("link", "散线符号认不出"),
    "stray": ("link", "两头都没接的线"),
    "connector": ("link", "跨图框没写流向"),
    "signal_connector": ("link", "跨图框写着信号"),
    # Last of the connections: a valve misread or a crossing joined above
    # changes what these see, so they are answered after those.
    "no_block": ("link", "泵或压缩机出线没读到阀门"),
    "no_check": ("link", "泵或压缩机附近没读到止回阀"),
    # Last: the plant's pipe table joins two things the sheet does not. Often
    # an open end or crossing above is the cause, and answering it clears this.
    "table_join": ("link", "管道表说两条管线相接，图上不通"),
    "table_end": ("link", "管道表说管线接到设备，图上没接上"),
    "unknown_fluid": ("name", "介质代号图例里没有"),
    "ambiguous_tag": ("name", "位号有两个可能"),
    "orphan_line": ("name", "管线号找不到管线"),
    "no_tag": ("name", "没有位号"),
    "no_line": ("name", "没有管线号"),
}
LISTS = ("join", "drop", "keep")
# What can be answered many at a time: nothing that decides what connects to
# what. A line taken off in bulk is an energy path lost without anyone looking.
BULK_KINDS = ("no_line", "no_tag", "orphan_line", "stray", "ambiguous_tag")
LINK_KINDS = frozenset(k for k, (group, _) in KINDS.items() if group == "link")
# How many rings of hand-shut valves round the equipment a job looks at: the
# first ring, or two for a double block.
DEPTHS = (0, 1)
STRAY_BULK_LENGTH = 20.0    # longer than this may be a real pipe: one at a time
TABLES = {"tag": "tags", "class": "classes", "end": "ends", "line": "lines",
          "chambers": "chambers", "crossing": "crossings"}


class AnswerError(ValueError):
    """An answer that cannot be taken. The message is for the person."""


def to_dxf(upload: Path, folder: Path) -> Path:
    """Keep the file as DXF. DWG is a closed format, so that takes a converter."""
    target = folder / "source.dxf"
    if upload.suffix.lower() == ".dxf":
        shutil.copyfile(upload, target)
        return target
    converter = shutil.which("dwg2dxf")
    if converter is None:
        raise AnswerError("这台机器上没有 DWG 转换工具 dwg2dxf，请先另存为 DXF 再导入")
    subprocess.run([converter, "-y", "-o", str(target), str(upload)],
                   capture_output=True, timeout=300, check=False)
    if not target.exists():
        raise AnswerError("这个 DWG 转不成 DXF，请在 CAD 里另存为 DXF 再导入")
    return target


class Review:
    def __init__(self, folder: Path, name: str):
        self.folder, self.name = folder, name
        self.source = folder / "source.dxf"
        self.mapping: Mapping | None = None
        self.answers: dict = {}
        self.report = None
        self.drawing = None
        # The equipment a job is for, and how far out to look. For this
        # session only: it orders the list, it is not an answer.
        self.focus: str | None = None
        self.depth = 0
        saved = folder / "mapping.json"
        self.saved_mapping = json.loads(saved.read_text(encoding="utf-8")) \
            if saved.exists() else None
        # A file nobody has opened before starts from how the last one was read:
        # one plant's drawings share block names, layers and tag formats.
        self.reused_from: str | None = None
        self.fit: float | None = None
        if self.saved_mapping is None:
            last = self.last_mapping_file(folder)
            if last.exists():
                try:
                    kept = json.loads(last.read_text(encoding="utf-8"))
                    self.saved_mapping, self.reused_from = kept["mapping"], kept["from"]
                except (json.JSONDecodeError, KeyError, OSError):
                    pass            # a damaged note is no reason to refuse the file

    @staticmethod
    def last_mapping_file(folder: Path) -> Path:
        return folder.parent / "last-mapping.json"

    # Where things sit on one particular sheet; they mean nothing on another file.
    FILE_SPECIFIC = ("window", "legend")

    @classmethod
    def open(cls, upload: Path, name: str, root: Path | None = None) -> "Review":
        digest = hashlib.sha256(upload.read_bytes()).hexdigest()[:16]
        folder = (root or ROOT) / digest
        folder.mkdir(parents=True, exist_ok=True)
        if not (folder / "source.dxf").exists():
            to_dxf(upload, folder)
        return cls(folder, name)

    # How much of this file the carried-over reading must already know before it
    # is offered. Below it, the file is probably another plant's, and filling its
    # dialog with the wrong plant's answers is worse than leaving it blank.
    SAME_PLANT = 0.5

    def _fits(self, found: dict) -> float:
        """Share of this file's block names the carried mapping already has a
        meaning for; 0 when none of its pipe layers exist here either."""
        m = self.saved_mapping or {}
        known = set(m.get("blocks", {})) | set(m.get("ignore_blocks") or []) \
            | set(m.get("instrument_blocks") or [])
        blocks = set(found["blocks"])
        if not (set(m.get("pipe_layers") or []) & set(found["layers"])):
            return 0.0
        return len(blocks & known) / len(blocks) if blocks else 1.0

    def scan(self) -> dict:
        found = cad_import.scan(self.source)
        self.fit = None
        if self.reused_from:
            self.fit = self._fits(found)
            if self.fit < self.SAME_PLANT:       # not the same plant: start blank
                self.saved_mapping = self.reused_from = None
        sheets = len(found["sheets"])
        # On every sheet exactly once: frame and title block furniture.
        furniture = [b for b, n in found["blocks"].items() if sheets > 1 and n == sheets]
        return found | {"suggested_ignore": furniture}

    def _answers_file(self) -> Path:
        window = self.mapping.window
        name = f"{round(window[0])}_{round(window[1])}" if window else "all"
        return self.folder / f"answers-{name}.json"

    def start(self, mapping: dict) -> None:
        known = {k: v for k, v in mapping.items() if k in Mapping.__dataclass_fields__}
        self.mapping = Mapping(**known)
        for pattern in (self.mapping.tag_pattern, self.mapping.line_pattern):
            try:
                re.compile(pattern)
            except re.error as exc:
                raise AnswerError(f"正则写得不对：{pattern}（{exc}）") from exc
        (self.folder / "mapping.json").write_text(
            json.dumps(asdict(self.mapping), ensure_ascii=False, indent=2), encoding="utf-8")
        carried = {k: v for k, v in asdict(self.mapping).items() if k not in self.FILE_SPECIFIC}
        self.last_mapping_file(self.folder).write_text(
            json.dumps({"from": self.name, "mapping": carried}, ensure_ascii=False, indent=2),
            encoding="utf-8")
        answers = self._answers_file()
        self.answers = json.loads(answers.read_text(encoding="utf-8")) \
            if answers.exists() else {}
        self.run()

    def run(self):
        self.drawing, self.report = cad_import.load(self.source, self.mapping, self.answers)
        self.drawing.drawing_no = Path(self.name).stem
        self.drawing.title_block.title = f"由 {self.name} 重建（待校核）"
        return self.drawing

    def _truth_file(self) -> Path:
        return self._answers_file().with_name(
            self._answers_file().name.replace("answers-", "truth-"))

    def truth(self) -> dict:
        path = self._truth_file()
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def truth_state(self) -> dict:
        truth = self.truth()
        groups = cad_truth.pipe_groups(self.drawing)
        said = truth.get("groups", {})
        return cad_truth.score(cad_truth.detections(self.drawing), truth) | {
            "types_label": cad_truth.TYPES, "finished": bool(truth.get("done")),
            "groups": [g | {"said": said.get(g["key"])} for g in groups
                       if len(g["members"]) >= 2],
            "links": cad_truth.score_links(groups, truth), "missing_links": truth.get("missing", [])}

    def write_truth(self, truth: dict) -> None:
        self._truth_file().write_text(json.dumps(truth, ensure_ascii=False, indent=2),
                                      encoding="utf-8")

    def truth_mark(self, op: str, at=None, kind: str | None = None) -> None:
        truth = self.truth()
        if op == "done":
            truth["done"] = True
        elif op == "group":
            said = truth.setdefault("groups", {})
            if kind in ("right", "wrong"):
                said[at] = kind
            else:
                said.pop(at, None)
        elif op == "missing":
            truth.setdefault("missing", []).append(at)
        elif op == "unmissing":
            truth["missing"] = [m for m in truth.get("missing", []) if m != at]
        else:
            try:
                cad_truth.mark(truth, op, at, kind)
            except ValueError as exc:
                raise AnswerError(str(exc)) from exc
        self.write_truth(truth)

    def _save(self) -> None:
        # Written whole and then moved, so a crash cannot leave half an answer file.
        target = self._answers_file()
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self.folder,
                                         delete=False, suffix=".tmp") as out:
            json.dump(self.answers, out, ensure_ascii=False, indent=2)
        Path(out.name).replace(target)

    def answer(self, op: str, ref: str | None = None, value=None) -> None:
        self._take(op, ref, value)
        self._save()
        self.run()

    def answer_many(self, answers: list[dict]) -> None:
        """Several answers, one rebuild, and all or none: a bad one in the middle
        must not leave half of them taken."""
        before = json.dumps(self.answers)
        try:
            for a in answers:
                self._take(a["op"], a.get("ref"), a.get("value"))
        except AnswerError:
            self.answers = json.loads(before)
            raise
        self._save()
        self.run()

    def _take(self, op: str, ref: str | None, value) -> None:
        if op == "line" and not re.match(self.mapping.line_pattern, value or ""):
            raise AnswerError(f"{value} 不符合管线号格式 {self.mapping.line_pattern}")
        if op in ("tag", "line", "class") and not (value or "").strip():
            raise AnswerError("没有填内容")
        if op == "end" and not (value or {}).get("tag", "").strip():
            raise AnswerError("没有写去向")
        if op == "link":
            if not value or value == ref:
                raise AnswerError("要选另一个线头")
            self.answers.setdefault("links", []).append([ref, value])
        elif op in LISTS:
            entries = self.answers.setdefault(op, [])
            if ref not in entries:
                entries.append(ref)
        elif op in TABLES:
            self.answers.setdefault(TABLES[op], {})[ref] = value
        elif op == "equipment":
            box = value.get("box") or []
            if len(box) != 4 or box[0] >= box[2] or box[1] >= box[3]:
                raise AnswerError("框选的范围不对")
            if not value.get("class"):
                raise AnswerError("没有选设备类型")
            self.answers.setdefault("equipment", []).append(
                {"box": [round(v, 1) for v in box], "class": value["class"],
                 "tag": (value.get("tag") or "").strip() or None})
        else:
            raise AnswerError(f"不认识的操作 {op}")

    def withdraw(self, key: str, ref) -> None:
        """Take an answer back. `key` is the section of the answers file."""
        self._drop(key, ref)
        self._save()
        self.run()

    def withdraw_many(self, pairs: list[dict]) -> None:
        for pair in pairs:
            self._drop(pair["key"], pair["ref"])
        self._save()
        self.run()

    def _drop(self, key: str, ref) -> None:
        section = self.answers.get(key)
        if isinstance(section, dict):
            section.pop(ref, None)
        elif key == "equipment":
            self.answers[key] = [e for e in section or [] if e["box"] != ref]
        elif section is not None and ref in section:
            section.remove(ref)

    def given(self) -> list[dict]:
        """Every answer so far, flat, for showing and taking back."""
        out = []
        for key in LISTS:
            out += [{"key": key, "ref": r, "value": None} for r in self.answers.get(key, [])]
        for key in TABLES.values():
            out += [{"key": key, "ref": r, "value": v}
                    for r, v in self.answers.get(key, {}).items()]
        out += [{"key": "equipment", "ref": e["box"], "value": e}
                for e in self.answers.get("equipment", [])]
        out += [{"key": "links", "ref": pair, "value": None}
                for pair in self.answers.get("links", [])]
        return out

    def set_focus(self, tag: str | None, depth: int = 0) -> None:
        """Put the list in order for one job: the questions round `tag` first."""
        if depth not in DEPTHS:
            raise AnswerError(f"范围只能看 {len(DEPTHS)} 圈阀门")
        tag = (tag or "").strip() or None
        if tag and tag not in self.equipment_tags():
            raise AnswerError(f"这张图上没有设备 {tag}")
        self.focus, self.depth = tag, depth

    def equipment_tags(self) -> list[str]:
        """What a job can be for: the equipment on the sheet, boxed or not yet."""
        boxed = [i.tag for i in self.drawing.items if i.kind == "equipment" and i.tag]
        codes = self.equipment_codes()
        waiting = [r["tag"] for r in self.report.review if r["kind"] == "orphan_tag"
                   and cad_import.equipment_code(r["tag"]) in codes]
        return sorted(set(boxed) | set(waiting))

    def _scope(self) -> tuple[dict | None, dict, set]:
        if not self.focus:
            return None, {}, set()
        sc = cad_scope.scope(self.drawing, self.report.review, self.focus, LINK_KINDS)
        job = set(sc.for_job(self.depth))
        return {"tag": self.focus, "depth": self.depth, "found": sc.target is not None,
                "reason": sc.reason, "job": len(job), "in_scope": sc.count(self.depth),
                # Connection questions within the rings looked at: until they are
                # answered the scope may grow.
                "open": sum(1 for ref in sc.frontier if sc.layers[ref] <= self.depth),
                "leaves_sheet": sc.leaves_sheet}, sc.layers, job

    def state(self) -> dict:
        rep = self.report
        rank = {k: i for i, k in enumerate(KINDS)}
        stretches = self._stretches()
        scope, layers, job = self._scope()

        def order(r):
            here = rank.get(r["kind"], len(rank))
            if scope is None:
                return (here,)
            layer = layers.get(r["ref"])
            return ((r["ref"], r["kind"]) not in job, layer is None, layer or 0, here)

        items = sorted(rep.review, key=order)
        return {
            "name": self.name,
            "kinds": {k: {"group": g, "label": label} for k, (g, label) in KINDS.items()},
            "items": [r | {"at": _spot(r["ref"]), "stretch": stretches.get(r["ref"]),
                           "bulk": self._bulk(r),
                           **({"layer": layers.get(r["ref"]),
                               "job": (r["ref"], r["kind"]) in job} if scope else {})}
                      for r in items],
            "scope": scope,
            "equipment": self.equipment_tags(),
            "kept": len(rep.kept),
            "given": self.given(),
            "stale": rep.stale,
            "stats": {"symbols": rep.symbols, "pipes": rep.pipes, "tees": rep.tees,
                      "bowties": rep.bowties, "connectors": rep.connectors,
                      "from_legend": sum(rep.from_legend.values()),
                      "leaders": rep.leaders},
            "line_pattern": self.mapping.line_pattern,
            # A body left unboxed reads as pipes, so nothing downstream of that
            # can be trusted until these are done.
            "unboxed": sum(1 for r in rep.review if r["kind"] == "orphan_tag"
                           and cad_import.equipment_code(r["tag"]) in self.equipment_codes()),
        }

    @staticmethod
    def _bulk(r: dict) -> bool:
        if r["kind"] == "stray":
            return r.get("length", math.inf) <= STRAY_BULK_LENGTH
        return r["kind"] in BULK_KINDS

    def _stretches(self) -> dict[str, str]:
        """Which stretch of pipe each unnamed run lies in: one continuous pipe
        has one line number, so it is filled in once."""
        routes = {p.id: p.route_points for p in self.drawing.pipes if p.route_points}
        out = {}
        for g in cad_truth.pipe_groups(self.drawing):
            for pipe in g["pipes"]:
                route = routes.get(pipe)
                if route:
                    out[cad_import._ref("pipe", route[len(route) // 2])] = g["no"]
        return out

    def equipment_codes(self) -> set[str]:
        if not self.mapping.legend:
            return set(cad_import.EQUIPMENT_TAG_CODES)
        codes = cad_import.read_legend(cad_import.legend_doc(self.source, self.mapping),
                                        self.mapping.legend)[1]
        return {c for c, name in codes.items() if name in cad_import.EQUIPMENT_NAMES}

    def underlay(self) -> str:
        """The sheet as drawn, to lay under what was rebuilt from it."""
        return sheet_svg(self.source, self.mapping, self.drawing.height)


def _spot(ref: str) -> list[float] | None:
    found = re.search(r"@(-?\d+),(-?\d+)$", ref)
    return [float(found[1]), float(found[2])] if found else None


def sheet_svg(source: Path, mapping: Mapping, height: float) -> str:
    """Lines and writing of one sheet as an SVG group, in the drawing's own
    coordinates, so a place in the rebuilt drawing is the same place here."""
    doc = cad_import._read(source)
    x0, y0, x1, y1 = mapping.window or (-1e12, -1e12, 1e12, 1e12)

    def inside(p) -> bool:
        return x0 <= p[0] <= x1 and y0 <= p[1] <= y1

    def flip(p) -> str:
        return f"{p[0] - x0:.2f},{height - (p[1] - y0):.2f}"

    lines, words = [], []

    def text(value: str, at, size: float, angle: float) -> None:
        value = value.replace("&", "&amp;").replace("<", "&lt;")
        x, y = flip(at).split(",")
        turn = f' transform="rotate({-angle:.1f} {x} {y})"' if angle else ""
        words.append(f'<text x="{x}" y="{y}" font-size="{size:.2f}"{turn}>{value}</text>')

    def add(e) -> None:
        kind = e.dxftype()
        if kind == "INSERT":
            for part in e.virtual_entities():
                add(part)
            for attribute in e.attribs:
                add(attribute)
        elif kind in ("TEXT", "ATTRIB"):
            text(e.dxf.text, e.dxf.insert, e.dxf.height, e.dxf.get("rotation", 0.0))
        elif kind == "MTEXT":
            for n, row in enumerate(e.plain_text().split("\n")):
                at = (e.dxf.insert[0], e.dxf.insert[1] - e.dxf.char_height * (1 + n * 1.4))
                text(row, at, e.dxf.char_height, e.dxf.get("rotation", 0.0))
        elif kind in ("LINE", "LWPOLYLINE", "POLYLINE", "ARC", "CIRCLE", "ELLIPSE", "SPLINE"):
            try:
                points = list(dxf_path.make_path(e).flattening(0.2))
            except (TypeError, ValueError):
                return
            if len(points) >= 2:
                lines.append('<polyline points="' + " ".join(flip(p) for p in points) + '"/>')

    for e in doc.modelspace():
        kind = e.dxftype()
        if kind in ("INSERT", "TEXT", "MTEXT"):
            at = e.dxf.insert
        elif kind == "LINE":
            at = e.dxf.start
        elif kind in ("ARC", "CIRCLE", "ELLIPSE"):
            at = e.dxf.center
        elif kind == "LWPOLYLINE":
            at = e.get_points()[0][:2]
        else:
            continue
        if inside(at):
            add(e)
    return ('<g id="cadUnderlay" fill="none" pointer-events="none">'
            f'<g class="cad-lines">{"".join(lines)}</g>'
            f'<g class="cad-words">{"".join(words)}</g></g>')
