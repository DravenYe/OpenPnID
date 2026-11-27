"""Taking the file in: the sheet's lines, blocks and text in sheet coordinates.

Part of `cad_import`, which is where the rest of the code reads it from.
"""
from __future__ import annotations

import math
from pathlib import Path

from ezdxf import bbox as dxf_bbox

from .base import CadReport, Mapping, _Symbol, _at, _clip, _dist, _read, _ref


class _Reading:
    def __init__(self, path: Path, mapping: Mapping, corrections: dict):
        self.path, self.m, self.fix = path, mapping, corrections
        self.doc = _read(path)
        self.msp = self.doc.modelspace()
        self.report = CadReport(source=path.name)
        self.offset = self._origin()
        self.symbols: list[_Symbol] = []
        self.segments: list[list] = []      # [a, b]
        self.texts: list[tuple[str, tuple]] = []
        self.balloons: list[tuple] = []
        self.circles: list[tuple] = []      # (centre, radius)
        self.over: list[tuple] = []         # (spot, reach): one pipe crosses another
        self.open_crossings: list[tuple] = []   # (ref, spot) nobody has answered
        self.text_boxes: list[tuple] = []   # (value, box)
        self.text_widths: list[float] = []  # width factor of each text, in step with texts
        self.arcs: list[tuple] = []         # (start, end, box)
        self.other_lines: list[list] = []   # straight lines on layers that are not pipe
        self.outlines: list[tuple] = []     # equipment-looking shapes: box
        self.codes: dict[str, str] = {}
        self.fluids: dict[str, str] = {}
        self.seen: set[str] = set()         # every ref an answer could have hit

    def _origin(self) -> tuple[float, float]:
        if self.m.window:
            x0, y0, x1, y1 = self.m.window
            self.size = (x1 - x0, y1 - y0)
            return x0, y0
        frame = [e for e in self.msp if e.dxf.layer in self.m.frame_layers]
        box = dxf_bbox.extents(frame or self.msp)
        self.size = (box.size.x, box.size.y)
        return box.extmin.x, box.extmin.y

    def local(self, v) -> tuple[float, float]:
        return v[0] - self.offset[0], v[1] - self.offset[1]

    # -- what is on the sheet ------------------------------------------------
    def read(self) -> None:
        loose = []
        for e in self.msp:
            layer, kind = e.dxf.layer, e.dxftype()
            if layer in self.m.frame_layers or not self._on_sheet(e):
                continue
            if kind in ("LINE", "LWPOLYLINE") \
                    and e.dxf.get("linetype", "BYLAYER") in self.m.ignore_linetypes:
                continue
            if kind == "INSERT" and e.dxf.name in self.m.ignore_blocks:
                continue
            if kind == "INSERT":
                self._insert(e)
            elif kind in ("TEXT", "MTEXT"):
                self._text(e)
            elif kind == "CIRCLE":
                self.circles.append((self.local(e.dxf.center), e.dxf.radius))
            elif kind == "ARC":
                self._arc(e)
            elif kind == "ELLIPSE":
                self._ellipse(e)
            elif layer in self.m.pipe_layers and kind in ("LINE", "LWPOLYLINE"):
                self._pipe(e)
            elif layer in self.m.symbol_layers and kind == "LINE":
                loose.append((self.local(e.dxf.start), self.local(e.dxf.end)))
            elif kind in ("LINE", "LWPOLYLINE"):
                self._other_line(e)
        self._loose_symbols(loose)
        # Copy and paste leaves the same line many times over, and every copy
        # would read as one more pipe into the same valve.
        once = {tuple(sorted((round(p[0], 1), round(p[1], 1)) for p in seg)): seg
                for seg in self.segments}
        self.segments = list(once.values())
        self.drawn = list(self.segments)    # as drawn, before symbols take lines
        self._hatching()
        self._spectacles()
        self._legend_symbols()
        self._bowties()
        self._reducers()
        self._connectors()      # before stems: a table can stand next to a balloon
        self._leaders()
        self._drawn_round()
        self._shape_list = self._shapes()   # while outlines are still whole lines
        self._class_breaks()
        self._flanges()
        self._crossings()
        self._linked()

    def _arc(self, e) -> None:
        a, b = self.local(e.start_point), self.local(e.end_point)
        c, r = self.local(e.dxf.center), e.dxf.radius
        points = [a, b]
        for angle, p in ((0, (c[0] + r, c[1])), (90, (c[0], c[1] + r)),
                         (180, (c[0] - r, c[1])), (270, (c[0], c[1] - r))):
            if (angle - e.dxf.start_angle) % 360 <= (e.dxf.end_angle - e.dxf.start_angle) % 360:
                points.append(p)
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        self.arcs.append((a, b, (min(xs), min(ys), max(xs), max(ys))))

    def _ellipse(self, e) -> None:
        """A vessel's head is as often half an ellipse as an arc: the same to
        the outline finder, two ends and the box it fills."""
        a, b = self.local(e.start_point), self.local(e.end_point)
        points = [self.local(p) for p in e.flattening(0.05)] or [a, b]
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        self.arcs.append((a, b, (min(xs), min(ys), max(xs), max(ys))))

    def _drawn_round(self) -> None:
        """Equipment somebody drew a box round. The outline is loose lines like
        everything else, so what is inside the box stops being pipe and a pipe
        crossing it ends at the edge."""
        for given in self.fix.get("equipment", []):
            box = tuple(given["box"])
            kept = []
            for a, b in self.segments:
                span = _clip(a, b, box)
                if span is None or span[1] - span[0] < 1e-9:
                    kept.append([a, b])
                    continue
                if span[0] > 0:
                    kept.append([a, _at(a, b, span[0])])
                if span[1] < 1:
                    kept.append([_at(a, b, span[1]), b])
            self.segments = kept
            ref = _ref("sym", ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2))
            self.symbols.append(_Symbol(box, given["class"], None, ref, tag=given.get("tag")))

    def _on_sheet(self, e) -> bool:
        if not self.m.window:
            return True
        kind = e.dxftype()
        if kind in ("INSERT", "TEXT", "MTEXT"):
            spot = e.dxf.insert
        elif kind == "LINE":
            spot = e.dxf.start
        elif kind in ("CIRCLE", "ARC", "ELLIPSE"):
            spot = e.dxf.center
        elif kind == "LWPOLYLINE":
            spot = e.get_points()[0][:2]
        else:
            return False
        x0, y0, x1, y1 = self.m.window
        if self.m.title_block:
            width, height = self.m.title_block
            if spot[0] >= x1 - width and spot[1] <= y0 + height:
                return False
        return x0 <= spot[0] <= x1 and y0 <= spot[1] <= y1

    def _insert(self, e) -> None:
        name = e.dxf.name
        box = dxf_bbox.extents(e.virtual_entities())
        if not box.has_data:
            # A block with nothing in it draws nothing: no extent, no position, and
            # nothing to put on a line. Seen in sets where a stripped library block
            # or a render leftover is still inserted.
            return
        lo, hi = self.local(box.extmin), self.local(box.extmax)
        area = (lo[0], lo[1], hi[0], hi[1])
        if name in self.m.instrument_blocks:
            self.balloons.append(area)
            return
        cls = self.m.blocks.get(name)
        ref = _ref("sym", ((area[0] + area[2]) / 2, (area[1] + area[3]) / 2))
        if cls is None:
            self.report.unmapped[name] = self.report.unmapped.get(name, 0) + 1
            self.report.ask("unmapped", ref, f"图块 {name} 没有映射，按未知元件留在线上")
        self.symbols.append(_Symbol(area, cls, name, ref, e.dxf.rotation,
                                    self.local(e.dxf.insert)))
        # Some drawings do keep the tag in a block attribute. It is still only
        # text at a position, and it goes through the same matching.
        for attribute in e.attribs:
            self._text(attribute)

    def _text(self, e) -> None:
        if e.dxftype() == "MTEXT":
            value, at = e.plain_text(), e.dxf.insert
            height = e.dxf.char_height
        else:
            value, at, height = e.dxf.text, e.dxf.insert, e.dxf.height
        value = value.strip()
        angle = math.radians(e.dxf.get("rotation", 0.0))
        length = len(value) * height * 0.6
        x, y = self.local(at)
        end = (x + length * math.cos(angle), y + length * math.sin(angle))
        # Three points along it: a long label is near whatever any part of it
        # is near, and its middle alone can sit closer to the next line over.
        self.texts.append((value, ((x, y), _at((x, y), end, 0.5), end)))
        self.text_widths.append((e.dxf.get("width", 1.0) or 1.0) if e.dxftype() == "TEXT" else 1.0)
        up = (-math.sin(angle) * height, math.cos(angle) * height)
        corners = [(x, y), end, (x + up[0], y + up[1]), (end[0] + up[0], end[1] + up[1])]
        self.text_boxes.append((value, (min(p[0] for p in corners), min(p[1] for p in corners),
                                        max(p[0] for p in corners), max(p[1] for p in corners))))

    def _other_line(self, e) -> None:
        """Lines on other layers are never pipe, but a table drawn on one is
        still a table: an off-page box is as often on an annotation layer."""
        points = [e.dxf.start, e.dxf.end] if e.dxftype() == "LINE" else [p[:2] for p in e.get_points()]
        points = [self.local(p) for p in points]
        self.other_lines += [[a, b] for a, b in zip(points, points[1:]) if _dist(a, b) > 1e-6]

    def _pipe(self, e) -> None:
        if e.dxftype() == "LINE":
            points = [e.dxf.start, e.dxf.end]
        else:
            points = [p[:2] for p in e.get_points()]
        points = [self.local(p) for p in points]
        # A revision cloud is one polyline of very many very short pieces.
        if len(points) > 20 and sum(_dist(a, b) for a, b in zip(points, points[1:])) \
                / (len(points) - 1) < 3.0:
            self.report.clouds += 1
            return
        self.segments += [[a, b] for a, b in zip(points, points[1:])
                          if _dist(a, b) > 1e-6]
