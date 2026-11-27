"""What changed between two revisions of a drawing.

Objects are matched by identity, never by position or by the file's local
`ID`: a local ID only has to be unique inside one file, so the next export may
hand it to a different valve. The identity is the `PersistentID` with its
context — the one thing the issuing system promises to keep across exports.

An object without one can still be matched by class and tag when that pair is
unique on both sides, and a pipe by the two ports it joins; the change then
says `matched_by: "tag"` or `"ends"`, so a reader knows it rests on a name and
not on an identity. Anything left over is listed as unidentified rather than
guessed at: an object we cannot follow from one revision to the next is
reported, not paired with whatever looks closest.

Moving a symbol or re-routing a line is reported apart from everything else
(`moved`), because it changes the sheet and nothing a downstream reader
computes from the topology.

    from openpnid.diff import diff
    result = diff(old_drawing, new_drawing)
    print(result.text())
    result.affected()       # identities whose meaning changed
"""
from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass, field

from .model import Drawing

PIPE_FIELDS = ("line_number", "fluid_code", "dn", "piping_class", "insulation",
               "slope", "material", "design_p", "design_t")
BUBBLE_FIELDS = ("tag", "first", "succ", "location", "loop",
                 "sensor_tag", "actuator_tag", "kind", "voting", "sil")
NOTE_FIELDS = ("number", "text", "size")
OPEN_END_FIELDS = ("side", "line_number", "fluid_code", "dn", "piping_class",
                   "insulation")

KIND_ORDER = ("removed", "added", "reconnected", "changed", "moved")
KIND_TEXT = {"removed": "删除", "added": "新增", "reconnected": "连接变了",
             "changed": "属性变了", "moved": "只挪了位置"}
WHAT_ORDER = ("item", "pipe", "bubble", "signal", "trip", "open_end", "relation", "line",
              "note", "drawing")
WHAT_TEXT = {"item": "对象", "pipe": "管段", "bubble": "仪表", "open_end": "断头线",
             "relation": "关系", "line": "管线", "note": "注释", "drawing": "图纸",
             "signal": "信号线", "trip": "电气动作"}
# Our own field names, as the sheet calls them. DEXPI attributes keep theirs.
FIELD_TEXT = {"class": "类", "tag": "位号", "ports": "管嘴", "position": "位置",
              "ends": "两端", "line_number": "管线号", "fluid_code": "介质",
              "dn": "DN", "piping_class": "管道等级", "insulation": "保温",
              "slope": "坡度", "material": "材质", "design_p": "设计压力",
              "design_t": "设计温度", "first": "首字母", "succ": "后继字母",
              "location": "安装位置", "loop": "回路", "sensor_tag": "检测位号",
              "actuator_tag": "执行位号", "attached_to": "测点",
              "signal_to": "信号送到", "at": "接在", "open": "开口端",
              "side": "开口端", "number": "编号", "text": "文字", "size": "字高",
              "about": "关于", "kind": "种类", "voting": "表决", "sil": "SIL"}
HOW_TEXT = {"tag": "（没有 PersistentID，按位号对上的）",
            "number": "（没有 PersistentID，按注释编号对上的）",
            "ends": "（没有 PersistentID，按两端管嘴对上的）"}


@dataclass
class Change:
    kind: str                  # removed | added | reconnected | changed | moved
    what: str                  # see WHAT_TEXT
    key: str                   # the identity both revisions know it by
    label: str                 # what a person calls it: tag, line number, class
    # changed / reconnected: name -> [old, new]. added / removed: name -> value.
    fields: dict = field(default_factory=dict)
    matched_by: str = "persistent"      # persistent | tag | ends | name
    # Identities of the objects this change is about, its own included: for a
    # pipe, the objects at both ends, before and after.
    touches: list[str] = field(default_factory=list)
    old_id: str | None = None           # the local ID in each file
    new_id: str | None = None

    def to_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items()
                if v not in (None, {}, [], "")}

    def text(self) -> str:
        head = f"[{KIND_TEXT[self.kind]}] {WHAT_TEXT[self.what]} {self.label}"
        head += HOW_TEXT.get(self.matched_by, "")
        if self.kind in ("added", "removed"):
            parts = [f"{FIELD_TEXT.get(n, n)} {_show(v)}"
                     for n, v in self.fields.items()]
        else:
            parts = [f"{FIELD_TEXT.get(n, n)} {_show(a)} → {_show(b)}"
                     for n, (a, b) in self.fields.items()]
        return head + ("：" + "；".join(parts) if parts else "")


@dataclass
class Diff:
    old_no: str
    new_no: str
    changes: list[Change] = field(default_factory=list)
    # Objects with neither an identity nor a unique tag, on each side.
    unidentified_old: list[str] = field(default_factory=list)
    unidentified_new: list[str] = field(default_factory=list)

    @property
    def same(self) -> bool:
        return not (self.changes or self.unidentified_old or self.unidentified_new)

    def counts(self) -> dict[str, int]:
        return dict(Counter(c.kind for c in self.changes))

    def affected(self) -> set[str]:
        """Identities of the objects whose meaning changed — not just moved.

        An object counts when it was added, removed or edited, and also when
        a pipe, relation or instrument at it was: a valve whose downstream
        pipe now goes somewhere else is no longer the same valve for anyone
        tracing a path through it.
        """
        return {k for c in self.changes if c.kind != "moved" for k in c.touches}

    def to_dict(self) -> dict:
        return {"old": self.old_no, "new": self.new_no, "same": self.same,
                "counts": self.counts(),
                "changes": [c.to_dict() for c in self.changes],
                "unidentified_old": self.unidentified_old,
                "unidentified_new": self.unidentified_new}

    def text(self, limit: int | None = None) -> str:
        if self.same:
            return f"{self.old_no} → {self.new_no}：没有变化"
        counts = self.counts()
        head = "，".join(f"{KIND_TEXT[k]} {counts[k]}" for k in KIND_ORDER
                        if k in counts)
        lines = [f"{self.old_no} → {self.new_no}：{head or '对得上的对象都没变'}"]
        shown = self.changes if limit is None else self.changes[:limit]
        lines += [f"  {c.text()}" for c in shown]
        if len(shown) < len(self.changes):
            lines.append(f"  ……还有 {len(self.changes) - len(shown)} 条")
        for side, names in (("旧版", self.unidentified_old),
                            ("新版", self.unidentified_new)):
            if names:
                lines.append(f"  {side}有 {len(names)} 个对象既没有 PersistentID、"
                             f"位号也不唯一，没法对：{'、'.join(names[:8])}"
                             + ("……" if len(names) > 8 else ""))
        return "\n".join(lines)


def _show(value) -> str:
    if value in (None, ""):
        return "（空）"
    if isinstance(value, (list, tuple)):
        return " — ".join(_show(v) for v in value)
    return str(value).replace("\n", " / ")       # a note's lines, kept on one line


def _blank(value):
    return None if value in ("", None) else value


def _field_changes(old, new, names) -> dict:
    return {n: [_blank(getattr(old, n)), _blank(getattr(new, n))]
            for n in names if _blank(getattr(old, n)) != _blank(getattr(new, n))}


def _attrs_changes(old: dict, new: dict, prefix: str = "") -> dict:
    return {prefix + n: [_blank(old.get(n)), _blank(new.get(n))]
            for n in sorted(set(old) | set(new))
            if _blank(old.get(n)) != _blank(new.get(n))}


class _Side:
    """One revision, with each object's identity as the comparison uses it."""

    def __init__(self, drawing: Drawing):
        self.d = drawing
        self.items = {i.id: i for i in drawing.items}
        self.key: dict[str, str] = {}          # local item id -> identity
        self.owner = {r.target: r for r in drawing.relations
                      if r.kind == "composite"}
        # An identity on two objects of one revision says neither is which.
        seen = Counter(self._identity(o) for o in (
            *drawing.items, *drawing.pipes, *drawing.bubbles, *drawing.open_ends,
            *drawing.notes))
        self.ambiguous = {k for k, n in seen.items() if k and n > 1}

    def _identity(self, obj) -> str | None:
        if not getattr(obj, "persistent_id", None):
            return None
        context = obj.persistent_context or self.d.persistent_context
        return f"{context}:{obj.persistent_id}" if context else obj.persistent_id

    def identity(self, obj) -> str | None:
        key = self._identity(obj)
        return None if key in self.ambiguous else key

    def label(self, local: str | None) -> str | None:
        item = self.items.get(local) if local else None
        if item is None:
            return local
        return (item.tag or (item.off_page.number if item.off_page else None)
                or item.dexpi_class)

    def ref(self, local: str | None) -> str | None:
        """An item as an identity, or `?label` when it has none."""
        if local is None:
            return None
        return self.key.get(local) or f"?{self.label(local)}"

    def port(self, local: str | None, port: str | None) -> str | None:
        return None if local is None else f"{self.label(local)}.{port}"

    def port_key(self, local: str, name: str) -> str:
        """A port as both revisions know it, not by its name in this file.

        An imported port is named after the file's local ID of its nozzle or
        node, which the next export may renumber. The nozzle's own
        PersistentID says which one it is; failing that its sub-tag (`N1`);
        failing that, where it comes in the item's list of nozzles or nodes,
        which a writer keeps in the component's own order.
        """
        item = self.items.get(local)
        if item is None:
            return name
        for i, port in enumerate(item.ports):
            if port.name != name:
                continue
            if port.persistent_id:
                return "pid:" + port.persistent_id
            if port.sub_tag:
                return "sub:" + port.sub_tag
            return f"#{i}"
        return name

    def pipe_ends(self, p) -> tuple[str, str]:
        return tuple(sorted(
            (f"{self.ref(p.from_item)}#{self.port_key(p.from_item, p.from_port)}",
             f"{self.ref(p.to_item)}#{self.port_key(p.to_item, p.to_port)}")))


def _known(*refs) -> list[str]:
    return sorted({r for r in refs if r and not r.startswith("?")})


def _pair(old_objs, new_objs, a: _Side, b: _Side, fallback):
    """Pair objects by identity, then by a fallback key unique on both sides.

    `fallback(side, obj)` gives the key, or None when the object has none.
    Returns [(old, new, key, matched_by)], unmatched old, unmatched new.
    """
    by_new = {k: o for o in new_objs if (k := b.identity(o))}
    pairs, rest_old = [], []
    for o in old_objs:
        k = a.identity(o)
        if k and k in by_new:
            pairs.append((o, by_new[k], k, "persistent"))
        else:
            rest_old.append(o)
    taken = {id(n) for _, n, _, _ in pairs}
    rest_new = [o for o in new_objs if id(o) not in taken]

    def unique(side, objs):
        groups: dict = {}
        for o in objs:
            if (k := fallback(side, o)):
                groups.setdefault(k, []).append(o)
        return {k: os[0] for k, os in groups.items() if len(os) == 1}

    u_new = unique(b, rest_new)
    for k, o in unique(a, rest_old).items():
        if k in u_new:
            pairs.append((o, u_new[k], k, "fallback"))
    taken = {id(x) for o, n, _, _ in pairs for x in (o, n)}
    return (pairs, [o for o in rest_old if id(o) not in taken],
            [o for o in rest_new if id(o) not in taken])


def _item_key(side: _Side, item, depth: int = 0) -> str | None:
    """A tag, or for an untagged part (a chamber) its owner and its role."""
    tag = item.tag or (item.off_page.number if item.off_page else None)
    if tag:
        return f"tag:{item.dexpi_class}:{tag}"
    rel = side.owner.get(item.id)
    owner = side.items.get(rel.owner) if rel else None
    if owner is None or depth > 3:
        return None
    owner_key = side.identity(owner) or _item_key(side, owner, depth + 1)
    if owner_key is None:
        return None
    sub = item.attrs.get("SubTagNameAssignmentClass") or ""
    return f"part:{owner_key}:{rel.role}:{item.dexpi_class}:{sub}"


def _bubble_key(side: _Side, bubble) -> str | None:
    return f"tag:Instrument:{bubble.tag}" if bubble.tag else None


def _pipe_key(side: _Side, pipe) -> str | None:
    ends = side.pipe_ends(pipe)
    return None if any(e.startswith("?") for e in ends) else "pipe:" + "|".join(ends)


def _note_key(side: _Side, note) -> str | None:
    """Without an identity a note is known by its number; an unnumbered one
    by its words, so new words on it read as one note gone and one come."""
    if note.number:
        return f"note:#{note.number}"
    return f"note:text:{note.text}" if note.text else None


def _open_key(side: _Side, end) -> str | None:
    ref = side.ref(end.item)
    if not ref or ref.startswith("?"):
        return None
    return f"open:{ref}#{side.port_key(end.item, end.port)}"


def diff(old: Drawing, new: Drawing) -> Diff:
    """Compare two revisions of one drawing. See the module docstring."""
    a, b = _Side(old), _Side(new)
    out = Diff(old.drawing_no, new.drawing_no)
    add = out.changes.append

    def unmatched(side, objs, kind, what, fallback, describe, unidentified):
        for obj in objs:
            key = side.identity(obj) or fallback(side, obj)
            if key is None:
                unidentified.append(describe(obj)[0])
                continue
            label, fields, touches = describe(obj)
            how = "persistent" if side.identity(obj) else FALLBACK[what]
            add(Change(kind, what, key, label, fields, how,
                       sorted(set(touches) | ({key} if what in ("item", "bubble")
                                               else set())),
                       old_id=obj.id if side is a else None,
                       new_id=obj.id if side is b else None))

    # -- items: identity first, everything else refers to them --------------
    pairs, gone, born = _pair(old.items, new.items, a, b, _item_key)
    for o, n, key, _ in pairs:
        a.key[o.id] = b.key[n.id] = key
    for side, objs in ((a, gone), (b, born)):
        for item in objs:
            if (key := side.identity(item) or _item_key(side, item)):
                side.key[item.id] = key

    def item_desc(side):
        return lambda i: (side.label(i.id), {"class": i.dexpi_class}, [])
    unmatched(a, gone, "removed", "item", _item_key, item_desc(a), out.unidentified_old)
    unmatched(b, born, "added", "item", _item_key, item_desc(b), out.unidentified_new)

    for o, n, key, how in pairs:
        how = FALLBACK["item"] if how == "fallback" else how
        fields = {}
        if o.dexpi_class != n.dexpi_class:
            fields["class"] = [o.dexpi_class, n.dexpi_class]
        if _blank(o.tag) != _blank(n.tag):
            fields["tag"] = [o.tag, n.tag]
        if ([a.port_key(o.id, p.name) for p in o.ports]
                != [b.port_key(n.id, p.name) for p in n.ports]):
            fields["ports"] = [[p.name for p in o.ports], [p.name for p in n.ports]]
        fields.update(_attrs_changes(o.attrs, n.attrs))
        if o.off_page or n.off_page:
            ref = [asdict(x.off_page) if x.off_page else {} for x in (o, n)]
            for r in ref:
                r.pop("ref_item", None)
            fields.update(_attrs_changes(*ref, prefix="off_page."))
        if fields:
            add(Change("changed", "item", key, b.label(n.id), fields, how, [key],
                       o.id, n.id))
        elif (o.x, o.y, o.rotation, o.mirrored) != (n.x, n.y, n.rotation, n.mirrored):
            add(Change("moved", "item", key, b.label(n.id),
                       {"position": [[o.x, o.y], [n.x, n.y]]}, how, [key],
                       o.id, n.id))

    # -- pipes ---------------------------------------------------------------
    def pipe_label(side, p):
        return p.line_number or f"{side.label(p.from_item)}—{side.label(p.to_item)}"

    def pipe_desc(side):
        return lambda p: (pipe_label(side, p),
                          {"ends": [side.port(p.from_item, p.from_port),
                                    side.port(p.to_item, p.to_port)]},
                          _known(side.ref(p.from_item), side.ref(p.to_item)))

    pairs, gone, born = _pair(old.pipes, new.pipes, a, b, _pipe_key)
    unmatched(a, gone, "removed", "pipe", _pipe_key, pipe_desc(a), [])
    unmatched(b, born, "added", "pipe", _pipe_key, pipe_desc(b), [])
    for o, n, key, how in pairs:
        how = FALLBACK["pipe"] if how == "fallback" else how
        touches = _known(a.ref(o.from_item), a.ref(o.to_item),
                         b.ref(n.from_item), b.ref(n.to_item))
        label = pipe_label(b, n)
        if a.pipe_ends(o) != b.pipe_ends(n):
            add(Change("reconnected", "pipe", key, label,
                       {"ends": [[a.port(o.from_item, o.from_port),
                                  a.port(o.to_item, o.to_port)],
                                 [b.port(n.from_item, n.from_port),
                                  b.port(n.to_item, n.to_port)]]},
                       how, touches, o.id, n.id))
        fields = _field_changes(o, n, PIPE_FIELDS)
        fields.update(_attrs_changes(o.attrs, n.attrs))
        if fields:
            add(Change("changed", "pipe", key, label, fields, how, touches,
                       o.id, n.id))
        elif (a.pipe_ends(o) == b.pipe_ends(n)
              and (o.route_points or None) != (n.route_points or None)):
            add(Change("moved", "pipe", key, label, {}, how, touches, o.id, n.id))

    # -- instruments ---------------------------------------------------------
    def bubble_desc(side):
        return lambda x: (x.tag or x.id,
                          {"attached_to": side.label(x.attached_to)},
                          _known(side.ref(x.attached_to), side.ref(x.signal_to)))

    pairs, gone, born = _pair(old.bubbles, new.bubbles, a, b, _bubble_key)
    unmatched(a, gone, "removed", "bubble", _bubble_key, bubble_desc(a),
              out.unidentified_old)
    unmatched(b, born, "added", "bubble", _bubble_key, bubble_desc(b),
              out.unidentified_new)
    for o, n, key, how in pairs:
        how = FALLBACK["bubble"] if how == "fallback" else how
        fields = _field_changes(o, n, BUBBLE_FIELDS)
        for name in ("attached_to", "signal_to"):
            x, y = a.ref(getattr(o, name)), b.ref(getattr(n, name))
            if x != y:
                fields[name] = [a.label(getattr(o, name)), b.label(getattr(n, name))]
        fields.update(_attrs_changes(o.attrs, n.attrs))
        touches = [key] + _known(a.ref(o.attached_to), a.ref(o.signal_to),
                                 b.ref(n.attached_to), b.ref(n.signal_to))
        if fields:
            add(Change("changed", "bubble", key, n.tag, fields, how, touches,
                       o.id, n.id))
        elif (o.x, o.y) != (n.x, n.y):
            add(Change("moved", "bubble", key, n.tag, {}, how, [key], o.id, n.id))

    # -- lines left open -----------------------------------------------------
    def open_desc(side):
        return lambda e: (e.line_number or side.label(e.item) or e.id,
                          {"at": side.port(e.item, e.port), "open": e.side},
                          _known(side.ref(e.item)))

    pairs, gone, born = _pair(old.open_ends, new.open_ends, a, b, _open_key)
    unmatched(a, gone, "removed", "open_end", _open_key, open_desc(a), [])
    unmatched(b, born, "added", "open_end", _open_key, open_desc(b), [])
    for o, n, key, how in pairs:
        how = FALLBACK["open_end"] if how == "fallback" else how
        fields = _field_changes(o, n, OPEN_END_FIELDS)
        if ((a.ref(o.item), o.item and a.port_key(o.item, o.port))
                != (b.ref(n.item), n.item and b.port_key(n.item, n.port))):
            fields["at"] = [a.port(o.item, o.port), b.port(n.item, n.port)]
        if fields:
            add(Change("changed", "open_end", key,
                       n.line_number or b.label(n.item) or n.id, fields, how,
                       _known(a.ref(o.item), b.ref(n.item)), o.id, n.id))

    # -- relations: actuators, composite parts, references -------------------
    def relations(side: _Side) -> dict[tuple, str]:
        rels = {("OperatedValve", side.ref(act), side.ref(valve)):
                f"{side.label(act)} → {side.label(valve)}"
                for act, valve in side.d.actuations}
        rels.update({(r.role, side.ref(r.owner), side.ref(r.target)):
                     f"{side.label(r.owner)} {r.role} {side.label(r.target)}"
                     for r in side.d.relations})
        return rels

    ro, rn = relations(a), relations(b)
    for kind, keys, names in (("removed", ro.keys() - rn.keys(), ro),
                              ("added", rn.keys() - ro.keys(), rn)):
        for rel in sorted(keys, key=str):
            add(Change(kind, "relation", ":".join(map(str, rel)), names[rel],
                       {}, "ends", _known(rel[1], rel[2])))

    # -- signals between functions, and trips -------------------------------
    def links(side) -> dict[tuple, str]:
        name = side.d._end_label
        return {(name(s), name(z)): f"{name(s)} → {name(z)}"
                for s, z, ref in side.d.signal_links() if not ref.startswith("drive:")}

    lo, ln = links(a), links(b)
    for kind, keys, names in (("removed", lo.keys() - ln.keys(), lo),
                              ("added", ln.keys() - lo.keys(), ln)):
        for key in sorted(keys):
            add(Change(kind, "signal", "signal:" + "→".join(key), names[key], {}, "name"))
    to, tn = ({t.text for t in side.d.trips} for side in (a, b))
    for kind, texts in (("removed", to - tn), ("added", tn - to)):
        for text in sorted(texts):
            add(Change(kind, "trip", "trip:" + text, text, {}, "name"))

    # -- notes: what the sheet says in words ----------------------------------
    def note_desc(n):
        return ((n.lines() or [""])[0][:30], {"text": n.text}, [])

    pairs, gone, born = _pair(old.notes, new.notes, a, b, _note_key)
    unmatched(a, gone, "removed", "note", _note_key, note_desc, [])
    unmatched(b, born, "added", "note", _note_key, note_desc, [])
    def about(side, note) -> list[str]:
        """What a note is about, by the names a reader knows: tags, line numbers."""
        lines = {p.id: p.line_number or p.id for p in side.d.pipes}
        tags = {b.id: b.tag for b in side.d.bubbles}
        return sorted(lines.get(x) or tags.get(x) or side.label(x) or x for x in note.about)

    for o, n, key, how in pairs:
        how = FALLBACK["note"] if how == "fallback" else how
        fields = _field_changes(o, n, NOTE_FIELDS)
        if about(a, o) != about(b, n):
            fields["about"] = [", ".join(about(a, o)), ", ".join(about(b, n))]
        label = (n.lines() or [""])[0][:30]
        if fields:
            add(Change("changed", "note", key, label, fields, how, [], o.id, n.id))
        elif (o.x, o.y) != (n.x, n.y):
            add(Change("moved", "note", key, label, {}, how, [], o.id, n.id))

    # -- line and document attributes ----------------------------------------
    for name in sorted(set(old.lines) | set(new.lines)):
        lo, ln = old.lines.get(name), new.lines.get(name)
        fields = _attrs_changes(lo.attrs if lo else {}, ln.attrs if ln else {})
        if fields:
            add(Change("changed", "line", name, name, fields, "name"))
    fields = _attrs_changes(old.doc_attrs, new.doc_attrs)
    fields.update(_attrs_changes(old.meta_attrs, new.meta_attrs, "meta."))
    if fields:
        add(Change("changed", "drawing", new.drawing_no, new.drawing_no,
                   fields, "name"))

    out.changes.sort(key=lambda c: (KIND_ORDER.index(c.kind),
                                    WHAT_ORDER.index(c.what), str(c.label)))
    return out


# What the fallback key of each kind of object rests on.
FALLBACK = {"item": "tag", "bubble": "tag", "pipe": "ends", "open_end": "ends",
            "note": "number"}


def load_and_diff(old_path, new_path) -> Diff:
    """Read two files — Proteus or DEXPI XML — and compare them."""
    from .importer import load
    return diff(load(old_path)[0], load(new_path)[0])
