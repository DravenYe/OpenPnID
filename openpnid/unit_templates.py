"""Typical process units, drafted onto the sheet from a short YAML file.

Each template in `openpnid/templates/` says what a unit is made of — the
equipment, the valves on its lines, the lines between them, the instruments
and what they measure and drive — with positions in millimetres from where it
is dropped (Y up, like the sheet). A few parameters (the unit number, line
number, fluid, sizes, where it comes from and goes to, whether it has a
control loop) are filled in from a form, and the result is ordinary drawing
content: everything can be moved, edited and exported like anything drawn by
hand. It is a skeleton to finish, not a design: valve choices, sizes and
instruments are this tool's starting point, and the engineer decides.

A template file:

    name, label, description
    params:  [{key, label, default, choices?}]
    items:   [{id, class, at: [x, y], tag?, rotation?, attrs?, actuated?, when?,
               nozzles?: [{name, side, at: [dx, dy]}]}]   # extra instrument nozzles
    pipes:   [{id?, from: "item.port", to: "item.port", line?, fluid?, dn?, class?, when?}]
    bubbles: [{tag, at: [x, y], measures?: item | pipe id, port?: nozzle, drives?: item,
               panel?, when?}]

Text is filled with the parameters by `{key}`. `when: key` keeps an entry only
if that parameter is yes, `unless: key` only if it is not.
"""
from __future__ import annotations

from pathlib import Path

import yaml

from .isa import split
from .model import CENTRAL, FIELD, Drawing, OffPageRef

HERE = Path(__file__).resolve().parent / "templates"
YES = {"yes", "true", "1", "是", "要", "有"}


def _load(name: str) -> dict:
    path = HERE / f"{name}.yaml"
    if not path.is_file() or path.parent != HERE:
        raise ValueError(f"没有单元模板 {name}")
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def catalog() -> list[dict]:
    """The templates there are, with the form each one asks for."""
    out = []
    for path in sorted(HERE.glob("*.yaml")):
        t = yaml.safe_load(path.read_text(encoding="utf-8"))
        out.append({"name": path.stem, "label": t["label"],
                    "description": t.get("description", ""), "params": t.get("params", [])})
    return out


def build(drawing: Drawing, name: str, values: dict | None, x: float, y: float) -> list[str]:
    """Draft template `name` at (x, y). Returns the ids of what was made.

    Refused before anything is placed if a tag it would use is already on
    the sheet: two units with the same number is a mistake to fix in the form.
    """
    t = _load(name)
    params = {p["key"]: str(p.get("default", "")) for p in t.get("params", [])}
    params.update({k: str(v).strip() for k, v in (values or {}).items() if str(v).strip()})
    for key, value in params.items():          # a default may name another: P-{unit}-01
        params[key] = value.format(**params)

    def on(entry: dict) -> bool:
        yes = lambda key: params.get(key, "").lower() in YES
        return (not entry.get("when") or yes(entry["when"])) and \
            (not entry.get("unless") or not yes(entry["unless"]))

    def fill(text):
        return None if text is None else str(text).format(**params)

    items = [e for e in t.get("items", []) if on(e)]
    pipes = [e for e in t.get("pipes", []) if on(e)]
    bubbles = [e for e in t.get("bubbles", []) if on(e)]

    tags = [fill(e["tag"]) for e in items if e.get("tag") and not _is_connector(e)]
    taken = {i.tag for i in drawing.items if i.tag} | {b.id for b in drawing.bubbles}
    clash = sorted({tag for tag in tags + [fill(b["tag"]) for b in bubbles] if tag in taken})
    if clash:
        raise ValueError(f"图上已经有 {'、'.join(clash)}，换一个单元号")

    made: dict[str, str] = {}
    out: list[str] = []
    used = {i.tag for i in drawing.items if i.tag}
    for e in items:
        dx, dy = e["at"]
        tag = fill(e.get("tag"))
        if tag and _is_connector(e) and tag in used:
            # Two lines leaving for the same place need two connector numbers.
            n = 2
            while f"{tag}-{n}" in used:
                n += 1
            tag = f"{tag}-{n}"
        if tag:
            used.add(tag)
        item = drawing.place(e["class"], x + dx, y + dy, tag=tag,
                             rotation=float(e.get("rotation", 0)))
        if _is_connector(e):
            item.off_page = OffPageRef(number=tag)
        for key, value in (e.get("attrs") or {}).items():
            item.attrs[key] = fill(value)
        for nz in e.get("nozzles") or []:          # an instrument's own nozzle
            drawing.add_nozzle(item.id, nz["name"], nz["side"], *nz["at"],
                               nozzle_class=nz.get("class", "InstrumentNozzle"))
        made[e["id"]] = item.id
        out.append(item.id)
    for e in items:
        if e.get("actuated"):
            act = drawing.make_control_valve(made[e["id"]])
            out.append(act.id)
    for e in pipes:
        (a, pa), (b, pb) = e["from"].split("."), e["to"].split(".")
        pipe = drawing.connect(made[a], pa, made[b], pb,
                               line_number=fill(e.get("line", params.get("line"))),
                               fluid_code=fill(e.get("fluid", params.get("fluid"))),
                               dn=fill(e.get("dn")),
                               piping_class=fill(e.get("class", params.get("piping_class"))))
        if e.get("id"):
            made[e["id"]] = pipe.id
        out.append(pipe.id)
    for e in bubbles:
        tag = fill(e["tag"])
        letters = split(tag)
        dx, dy = e["at"]
        b = drawing.add_bubble(tag, letters["first"], letters["succ"], x + dx, y + dy,
                               attached_to=made.get(e.get("measures")),
                               attached_port=e.get("port"),
                               signal_to=made.get(e.get("drives")),
                               location=CENTRAL if e.get("panel") else FIELD,
                               modifier=letters["modifier"] or None)
        out.append(b.id)
    return out


def _is_connector(entry: dict) -> bool:
    return "OffPageConnector" in entry["class"]
