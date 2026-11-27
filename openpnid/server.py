"""Minimal editor at http://localhost:5174"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

from flask import Flask, Response, jsonify, request, send_from_directory

from .catalog import catalog_payload
from .demo import distillation, methanol_transfer, pump_loop
from .model import CENTRAL, Drawing, FIELD
from .proteus import dumps as dumps_xml
from .svg import dumps as dumps_svg
from .paths import C01, DEXPI_REFERENCE, docs_dir, work_dir

WEB = Path(__file__).resolve().parent / "web"
app = Flask(__name__, static_folder=None)

# The samples offered in the editor are DEXPI's own reference P&ID, read the
# way any file is read; the drawings built in demo.py stay for the tests.
# (file, name in the undo list, title when the file has none: theirs, in English)
SAMPLES = {"dexpi-reference": (DEXPI_REFERENCE, "DEXPI 2.0.1 参考 P&ID", "DEXPI 2.0.1 reference P&ID"),
           "c01": (C01, "DEXPI 参考 P&ID C01，Proteus 格式", "DEXPI reference P&ID C01")}


def _first_sheet():
    """What the editor opens with: DEXPI's own reference P&ID."""
    from .importer import load
    drawing, report = load(DEXPI_REFERENCE)
    if drawing.title_block.title == "导入的图纸":
        drawing.title_block.title = SAMPLES["dexpi-reference"][2]
    return drawing, report


# the sheet on screen (the project's others wait in _sheets), and the
# importer's report when it came from a file
_drawing, _imported = _first_sheet()
_review = None            # the CAD sheet under review, when there is one

# Undo is snapshot based: Drawing.to_dict/from_dict round-trips losslessly
# (tests/test_undo.py pins that), so a snapshot is the whole state and there
# is no per-command inverse to get wrong.
_undo: list[dict] = []
_redo: list[dict] = []
UNDO_DEPTH = 40

# The drawing is written here after every successful edit, so closing the
# browser or restarting the server does not lose hand work. Nothing is
# restored on its own: the editor offers it and the person decides.
AUTOSAVE = work_dir() / "autosave"


# A sample just loaded or a sheet just started is not work yet: saving it
# would overwrite the last real drawing in the one autosave slot.
_fresh = [False]

# -- the project: several sheets, each with its own history ------------------
# The editor works on one sheet at a time (`_drawing`, `_undo`, ...). The
# others wait in `_sheets` with everything that belongs to them, so switching
# never mixes one sheet's undo into another's.
_project = {"name": "未命名工程"}
_sheets: list[dict] = [{"drawing": None, "undo": [], "redo": [], "imported": None,
                        "review": None, "fresh": False}]
_current = [0]
_sheets[0]["drawing"] = _drawing


def _stash() -> None:
    """Put the sheet being edited back into its place in the project."""
    _sheets[_current[0]].update(drawing=_drawing, undo=list(_undo), redo=list(_redo),
                                imported=_imported, review=_review, fresh=_fresh[0])


def _load(index: int) -> None:
    global _drawing, _imported, _review
    slot = _sheets[index]
    _current[0] = index
    _drawing, _imported, _review = slot["drawing"], slot["imported"], slot["review"]
    _undo[:] = slot["undo"]
    _redo[:] = slot["redo"]
    _fresh[0] = slot["fresh"]


def _all_sheets() -> list[Drawing]:
    return [_drawing if i == _current[0] else slot["drawing"] for i, slot in enumerate(_sheets)]


def _set_project(name: str, drawings: list[Drawing], current: int = 0) -> None:
    """A whole project replaced: opened from a file, restored, or started anew."""
    _project["name"] = name or "未命名工程"
    _sheets[:] = [{"drawing": d, "undo": [], "redo": [], "imported": None, "review": None,
                   "fresh": False} for d in drawings]
    _load(min(max(current, 0), len(_sheets) - 1))


def _project_dict() -> dict:
    return {"format": "openpnid-project", "version": 1, "name": _project["name"],
            "current": _current[0], "sheets": [d.to_dict() for d in _all_sheets()]}


def _worth_keeping() -> bool:
    """The untouched built-in example is not work. An edit, an import or a CAD
    review is — and so is undoing every edit: with nothing left to undo the
    drawing looked untouched, the save was skipped, and "接着做" offered the
    state that had just been undone."""
    if _fresh[0]:
        return False
    return (bool(_undo) or bool(_redo) or _imported is not None or _review is not None or len(_sheets) > 1
            or any(slot["undo"] for i, slot in enumerate(_sheets) if i != _current[0]))


def _autosave() -> None:
    import datetime
    import os
    if not _worth_keeping():
        return
    AUTOSAVE.mkdir(parents=True, exist_ok=True)
    note = {"saved_at": datetime.datetime.now().isoformat(timespec="seconds"),
            "drawing_no": _drawing.drawing_no, "title": _drawing.title_block.title,
            "items": len(_drawing.items), "from_cad": _review is not None,
            "sheets": len(_sheets), "drawing": _drawing.to_dict(),
            "project": _project_dict()}       # every sheet, not just the one on screen
    tmp = AUTOSAVE / "modeler.json.tmp"
    tmp.write_text(json.dumps(note, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, AUTOSAVE / "modeler.json")      # a crash mid-write keeps the old file


@app.after_request
def _keep_work(response):
    if (request.method == "POST" and response.status_code < 300
            and request.path.startswith("/api/") and not request.path.startswith("/api/autosave")):
        try:
            _autosave()
        except Exception:                           # noqa: BLE001  saving must never break an edit
            pass
    return response


# -- action log, for timing a pilot -------------------------------------------
# Off unless OPENPNID_ACTION_LOG names a file. Then every edit (and every
# download) is appended to it as one JSON line: when, what, how long the
# server took, whether it worked, and how big the sheet is afterwards. The
# gaps between lines are the drawer's time; the lines themselves say what it
# was spent on. Nothing here changes what an edit does.
LOG_DOWNLOADS = (".pdf", ".xlsx", ".zip", ".xml", ".dxf", ".svg", ".json")


def _short(value, depth: int = 0):
    """The request body, cut down to what says what was done."""
    if isinstance(value, dict):
        if depth >= 3:
            return "{…}"
        return {k: _short(v, depth + 1) for k, v in list(value.items())[:12]}
    if isinstance(value, list):
        return [_short(v, depth + 1) for v in value[:5]] + (["…"] if len(value) > 5 else [])
    if isinstance(value, str) and len(value) > 80:
        return value[:80] + "…"
    return value


@app.before_request
def _clock_in():
    import time
    request.environ["openpnid.t0"] = time.perf_counter()


@app.after_request
def _log_action(response):
    import os
    target = os.environ.get("OPENPNID_ACTION_LOG")
    if not target or not request.path.startswith("/api/"):
        return response
    download = request.method == "GET" and request.path.endswith(LOG_DOWNLOADS) \
        and request.path not in ("/api/canvas.svg", "/api/cad/underlay.svg")
    if request.method != "POST" and not download:
        return response
    try:
        import datetime
        import time
        t0 = request.environ.get("openpnid.t0")
        body = request.get_json(silent=True) if request.method == "POST" else None
        line = {"t": datetime.datetime.now().isoformat(timespec="milliseconds"),
                "method": request.method, "path": request.path, "status": response.status_code,
                "ms": round((time.perf_counter() - t0) * 1000) if t0 else None,
                "body": _short(body) if body is not None else None,
                "sheet": _current[0], "sheets": len(_sheets),
                "items": len(_drawing.items), "pipes": len(_drawing.pipes),
                "bubbles": len(_drawing.bubbles)}
        if response.status_code >= 400 and response.is_json:
            line["error"] = _short(response.get_json(silent=True))
        with open(target, "a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
    except Exception:                               # noqa: BLE001  logging must never break an edit
        pass
    return response


@app.get("/api/autosave")
def autosave_info():
    """What was kept last time, if anything and if it is not what is open now."""
    file = AUTOSAVE / "modeler.json"
    if not file.exists():
        return jsonify({"exists": False})
    try:
        note = json.loads(file.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return jsonify({"exists": False})
    return jsonify({"exists": True, "sheets": note.get("sheets", 1)}
                   | {k: note[k] for k in ("saved_at", "drawing_no", "title", "items", "from_cad")})


@app.post("/api/autosave/restore")
def autosave_restore():
    try:
        note = json.loads((AUTOSAVE / "modeler.json").read_text(encoding="utf-8"))
        project = note.get("project")
        if project:                 # a whole project
            sheets = [Drawing.from_dict(x) for x in project["sheets"]]
            _set_project(project.get("name"), sheets, project.get("current", 0))
        else:                       # saved before projects: one drawing
            _set_project(_project["name"], [Drawing.from_dict(note["drawing"])])
    except Exception as exc:                        # noqa: BLE001
        return jsonify({"error": f"上次保存的图读不回来：{exc}"}), 400
    return jsonify(_drawing.to_dict())


@app.post("/api/autosave/discard")
def autosave_discard():
    (AUTOSAVE / "modeler.json").unlink(missing_ok=True)
    return jsonify({"ok": True})


def _checkpoint(label: str) -> None:
    _fresh[0] = False
    _undo.append({"label": label, "state": _drawing.to_dict()})
    del _undo[:-UNDO_DEPTH]
    _redo.clear()


def _history() -> dict:
    return {"undo": [h["label"] for h in _undo[-8:]][::-1],
            "redo": [h["label"] for h in _redo[-8:]][::-1],
            "can_undo": bool(_undo), "can_redo": bool(_redo)}


@app.get("/")
def index():
    return send_from_directory(WEB, "index.html")


@app.get("/help")
def manual():
    """The manual, for reading while using the tool."""
    return send_from_directory(docs_dir(), "使用说明.html")


@app.get("/使用说明-图/<path:name>")
def manual_picture(name: str):
    return send_from_directory(docs_dir() / "使用说明-图", name)


@app.get("/help/en")
def manual_en():
    """The same guide in English."""
    return send_from_directory(docs_dir(), "user-guide.html")


@app.get("/user-guide-img/<path:name>")
@app.get("/help/user-guide-img/<path:name>")
def manual_en_picture(name: str):
    return send_from_directory(docs_dir() / "user-guide-img", name)


@app.get("/theme.css")
def theme_css():
    return send_from_directory(WEB, "theme.css")


@app.get("/base.js")
def base_script():
    return send_from_directory(WEB, "base.js")


@app.get("/i18n.js")
def i18n_script():
    return send_from_directory(WEB, "i18n.js")


@app.get("/i18n-en.json")
def i18n_words():
    return send_from_directory(WEB, "i18n-en.json")


@app.get("/cad-review.js")
def review_script():
    return send_from_directory(WEB, "cad-review.js")


@app.get("/api/catalog")
def catalog():
    return jsonify(catalog_payload())


@app.post("/api/delete/<obj_id>")
def delete(obj_id: str):
    is_note = any(n.id == obj_id for n in _drawing.notes)
    _checkpoint("删除注释" if is_note else f"删除 {obj_id}")
    try:
        gone = _drawing.remove(obj_id)
    except KeyError:
        _undo.pop()
        return jsonify({"error": f"找不到 {obj_id}"}), 404
    return jsonify(_drawing.to_dict() | {"removed": gone,
                                         "history": _history()})


@app.post("/api/undo")
def undo():
    global _drawing
    _fresh[0] = False                 # whatever comes back is work again
    if not _undo:
        return jsonify({"error": "没有可撤销的操作"}), 400
    entry = _undo.pop()
    _redo.append({"label": entry["label"], "state": _drawing.to_dict()})
    _drawing = Drawing.from_dict(entry["state"])
    return jsonify(_drawing.to_dict() | {"undone": entry["label"],
                                         "history": _history()})


@app.post("/api/redo")
def redo():
    global _drawing
    _fresh[0] = False                 # whatever comes back is work again
    if not _redo:
        return jsonify({"error": "没有可重做的操作"}), 400
    entry = _redo.pop()
    _undo.append({"label": entry["label"], "state": _drawing.to_dict()})
    _drawing = Drawing.from_dict(entry["state"])
    return jsonify(_drawing.to_dict() | {"redone": entry["label"],
                                         "history": _history()})


@app.get("/api/history")
def history():
    return jsonify(_history())


@app.get("/api/report")
def report_json():
    from .reports import build
    kinds = request.args.getlist("kind") or None
    return jsonify([t.to_dict() for t in build(_drawing, kinds)])


def _lang() -> str:
    """The language the page asked for its exports in: ?lang=en, else Chinese."""
    from .wording import lang_of
    return lang_of(request.args.get("lang"))


@app.get("/api/report.xlsx")
def report_xlsx():
    from .reports import build, write_xlsx
    with tempfile.TemporaryDirectory() as tmp:
        path = write_xlsx(build(_drawing, lang=_lang()),
                          Path(tmp) / f"{_drawing.drawing_no}-清单.xlsx",
                          _drawing)
        data = path.read_bytes()
    return Response(data, mimetype="application/vnd.openxmlformats-"
                    "officedocument.spreadsheetml.sheet", headers={
        "Content-Disposition":
            f'attachment; filename="{_drawing.drawing_no}-lists.xlsx"'})


@app.get("/api/check")
def check():
    """One verdict on the current drawing: fit for isolation analysis?"""
    from .quality import PROFILES, assess
    profile = request.args.get("profile", "dexpi")
    if profile not in PROFILES:
        return jsonify({"error": f"没有 profile «{profile}»"}), 400
    from .tags import number_untagged_valves
    # Everything when asked: a cut list with "73 more" and no way to see them
    # is a list nobody can work through (pilot sheet B).
    limit = None if request.args.get("all") else 40
    return jsonify(assess(_drawing, _imported, limit=limit,
                          profile=profile).to_dict()
                   | {"profiles": {k: v.question for k, v in PROFILES.items()},
                      "numberable": len(number_untagged_valves(_drawing, dry_run=True)[0])})


@app.post("/api/number_valves")
def number_valves():
    """Tag every untagged hand valve, line blind, check valve and safety valve
    by its line (V-P6023-01), each marked to be checked in the field."""
    from .tags import number_untagged_valves
    _checkpoint("给没位号的阀编号")
    done, skipped = number_untagged_valves(_drawing)
    if not done:
        _undo.pop()
        return jsonify({"error": "没有可以按管线编号的阀" + (
            f"（{len(skipped)} 个不在有线号的管线上）" if skipped else "")}), 400
    return jsonify(_drawing.to_dict() | {"numbered": done, "skipped": skipped})


@app.post("/api/import")
def import_file():
    """Take a Proteus/DEXPI file straight from the browser.

    This is the path for a unit that already has an intelligent P&ID: upload the
    export, look at it, see the verdict — without redrawing anything.
    """
    global _drawing, _imported, _review
    from .importer import load
    upload = request.files.get("file")
    if upload is None or not upload.filename:
        return jsonify({"error": "没有选文件"}), 400
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / Path(upload.filename).name
        upload.save(path)
        try:
            _drawing, _imported = load(path)
            _review = None
        except Exception as exc:                      # noqa: BLE001
            return jsonify({"error": f"读不了这个文件：{exc}"}), 400
    _drawing.title_block.title = f"导入自 {Path(upload.filename).name}"
    _undo.clear(); _redo.clear()
    return jsonify(_drawing.to_dict() | {"report": _imported.text()})


@app.post("/api/backfill")
def backfill_list():
    """Fill the open drawing from an equipment or valve list (xlsx).

    Rows are matched by tag. What the list adds is added; where it disagrees
    with the drawing nothing changes and the disagreement is reported. One undo
    step takes the whole thing back.
    """
    from .backfill import apply, read_rows
    upload = request.files.get("file")
    if upload is None or not upload.filename:
        return jsonify({"error": "没有选文件"}), 400
    if not upload.filename.lower().endswith((".xlsx", ".xlsm")):
        return jsonify({"error": "只接受 Excel 表（.xlsx）"}), 400
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "list.xlsx"
        upload.save(path)
        try:
            rows = read_rows(path)
        except Exception as exc:                      # noqa: BLE001
            return jsonify({"error": f"读不了这张表：{exc}"}), 400
    if not rows:
        return jsonify({"error": "表里没有带位号的行"}), 400
    _checkpoint(f"用表回填 {Path(upload.filename).name}")
    report = apply(_drawing, rows)
    if not (report.filled or report.identified or report.actuated):
        _undo.pop()                  # nothing changed: no step to take back
    return jsonify({"rows": len(rows), "filled": report.filled,
                    "identified": report.identified, "actuated": report.actuated,
                    "conflicts": report.conflicts, "not_on_drawing": report.not_on_drawing,
                    "not_in_list": report.not_in_list})


def _edited_since_import() -> bool:
    # A new run rebuilds the drawing from the CAD file, so what was changed by
    # hand after the last run would be gone.
    return bool(_undo) and not (request.get_json(silent=True) or {}).get("force")


def _rebuilt() -> None:
    global _drawing, _imported
    _drawing, _imported = _review.drawing, None
    _undo.clear(); _redo.clear()


@app.post("/api/cad/open")
def cad_open():
    """Take a CAD file. Nothing is rebuilt until somebody has said what it means."""
    global _review
    from .cad_review import AnswerError, Review
    upload = request.files.get("file")
    if upload is None or not upload.filename:
        return jsonify({"error": "没有选文件"}), 400
    name = Path(upload.filename).name
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / name
        upload.save(path)
        try:
            _review = Review.open(path, name)
            found = _review.scan()
        except AnswerError as exc:
            return jsonify({"error": str(exc)}), 400
        except Exception as exc:                      # noqa: BLE001
            return jsonify({"error": f"读不了这个文件：{exc}"}), 400
    return jsonify(found | {"name": name, "mapping": _review.saved_mapping,
                            "reused_from": _review.reused_from, "fit": _review.fit})


@app.post("/api/cad/run")
def cad_run():
    from .cad_review import AnswerError
    if _review is None:
        return jsonify({"error": "还没有打开 CAD 文件"}), 400
    if _edited_since_import():
        return jsonify({"edited": len(_undo)}), 409
    try:
        _review.start(request.get_json()["mapping"])
    except AnswerError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:                          # noqa: BLE001
        return jsonify({"error": f"重建失败：{exc}"}), 400
    _rebuilt()
    return jsonify(_review.state())


@app.get("/api/cad/review")
def cad_state():
    if _review is None or _review.report is None:
        return jsonify({"open": False})
    return jsonify(_review.state() | {"open": True})


@app.post("/api/cad/focus")
def cad_focus():
    """Which equipment the list is put in order for. Not an answer: nothing is
    rebuilt, and the sheet is the same."""
    from .cad_review import AnswerError
    if _review is None or _review.report is None:
        return jsonify({"error": "还没有打开 CAD 文件"}), 400
    body = request.get_json()
    try:
        _review.set_focus(body.get("tag"), int(body.get("depth", 0)))
    except (AnswerError, ValueError) as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(_review.state())


@app.post("/api/cad/answer")
def cad_answer():
    """One answer from the list. The sheet is rebuilt with it straight away, so
    what it changed, and what it newly raises, shows at once."""
    from .cad_review import AnswerError
    if _review is None or _review.report is None:
        return jsonify({"error": "还没有打开 CAD 文件"}), 400
    if _edited_since_import():
        return jsonify({"edited": len(_undo)}), 409
    body = request.get_json()
    try:
        if body.get("withdraw_many"):
            _review.withdraw_many(body["withdraw_many"])
        elif body.get("withdraw"):
            _review.withdraw(body["key"], body["ref"])
        elif body.get("batch"):
            _review.answer_many(body["batch"])
        else:
            _review.answer(body["op"], body.get("ref"), body.get("value"))
    except AnswerError as exc:
        return jsonify({"error": str(exc)}), 400
    _rebuilt()
    return jsonify(_review.state())


@app.get("/api/cad/truth")
def cad_truth_state():
    if _review is None or _review.report is None:
        return jsonify({"error": "还没有打开 CAD 文件"}), 400
    return jsonify(_review.truth_state())


@app.post("/api/cad/truth")
def cad_truth_mark():
    """What a person says about the sheet. Nothing is rebuilt: this judges the
    recogniser, it does not correct the drawing."""
    from .cad_review import AnswerError
    if _review is None or _review.report is None:
        return jsonify({"error": "还没有打开 CAD 文件"}), 400
    body = request.get_json()
    try:
        _review.truth_mark(body["op"], body.get("at"), body.get("type"))
    except AnswerError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(_review.truth_state())


@app.get("/api/cad/package")
def cad_package_zip():
    """Everything an engineer needs to check this sheet without this tool."""
    from .cad_package import build
    if _review is None or _review.report is None:
        return jsonify({"error": "还没有打开 CAD 文件"}), 400
    with tempfile.TemporaryDirectory() as tmp:
        archive = build(_review, Path(tmp) / "package", Path(_review.name).stem)
        data = archive.read_bytes()
    return Response(data, mimetype="application/zip", headers={
        "Content-Disposition": 'attachment; filename="review-package.zip"'})


@app.post("/api/cad/package")
def cad_package_back():
    """The workbook, filled in and returned."""
    from .cad_package import read_back
    upload = request.files.get("file")
    if _review is None or _review.report is None or upload is None:
        return jsonify({"error": "没有打开 CAD 文件，或没有选文件"}), 400
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "filled.xlsx"
        upload.save(path)
        try:
            return jsonify(read_back(path, _review))
        except KeyError as exc:
            return jsonify({"error": f"这不是核对表：缺 {exc}"}), 400


@app.get("/api/cad/underlay.svg")
def cad_underlay():
    if _review is None or _review.report is None:
        return Response("", mimetype="image/svg+xml")
    return Response(_review.underlay(), mimetype="image/svg+xml")


@app.get("/api/cad/answers.json")
def cad_answers():
    if _review is None:
        return jsonify({"error": "还没有打开 CAD 文件"}), 400
    return Response(json.dumps(_review.answers, ensure_ascii=False, indent=2),
                    mimetype="application/json", headers={
        "Content-Disposition": 'attachment; filename="corrections.json"'})


@app.get("/api/drawing")
def get_drawing():
    return jsonify(_drawing.to_dict())


@app.post("/api/drawing")
def set_drawing():
    global _drawing, _imported, _review
    _drawing = Drawing.from_dict(request.get_json(force=True))
    _imported = None
    _review = None
    return jsonify(_drawing.to_dict())


@app.post("/api/place")
def place():
    from .tags import next_tag, taken
    body = request.get_json(force=True)
    tag = (body.get("tag") or "").strip()
    if tag and taken(_drawing, tag):
        return jsonify({"error": f"位号 {tag} 图上已经有了"}), 400
    # Left empty, the next number in the sheet's own sequence (P-101, P-102).
    tag = tag or next_tag(_drawing, body["dexpi_class"], actuated=bool(body.get("actuated")))
    _checkpoint(f"放置 {body['dexpi_class']}")
    item = _drawing.place(body["dexpi_class"], float(body["x"]), float(body["y"]),
                          tag=tag, rotation=float(body.get("rotation") or 0.0))
    item.mirrored = bool(body.get("mirrored"))
    # An actuator dropped on or next to a valve is that valve's: without the
    # link the valve is not a control valve and no loop can drive it.
    if item.kind == "actuator":
        valve = _drawing.nearest_free_valve(item.x, item.y)
        if valve:
            _drawing.make_control_valve(valve, item.id)
    # The palette's control valve: one drop, valve and actuator together.
    if body.get("actuated") and _drawing.can_actuate(item.id):
        _drawing.make_control_valve(item.id)
    return jsonify(_drawing.to_dict() | {"placed": item.id})


@app.post("/api/insert")
def insert_on_pipe():
    """Drop a valve or fitting onto a drawn line: the line splits around it."""
    from .tags import next_tag, taken
    body = request.get_json(force=True) or {}
    tag = (body.get("tag") or "").strip()
    if tag and taken(_drawing, tag):
        return jsonify({"error": f"位号 {tag} 图上已经有了"}), 400
    cls = body.get("dexpi_class") or ""
    if not any(p.id == body.get("pipe") for p in _drawing.pipes):
        return jsonify({"error": "找不到这段管线"}), 400
    moving = body.get("item")          # one already on the sheet, dragged onto the line
    _checkpoint(f"插到管线上 {moving or cls}")
    try:
        item, _ = _drawing.insert_on_pipe(
            body["pipe"], cls or None, float(body["x"]), float(body["y"]),
            tag=None if moving else (tag or next_tag(_drawing, cls, actuated=bool(body.get("actuated")))),
            item_id=moving)
        if body.get("actuated") and _drawing.can_actuate(item.id):
            _drawing.make_control_valve(item.id)
    except (KeyError, ValueError) as exc:
        _undo.pop()
        return jsonify({"error": str(exc)}), 400
    return jsonify(_drawing.to_dict() | {"placed": item.id})


@app.post("/api/branch")
def branch():
    """A tee where a line was clicked, with its free ports for the branch."""
    from .tags import next_tag
    body = request.get_json(force=True) or {}
    if not any(p.id == body.get("pipe") for p in _drawing.pipes):
        return jsonify({"error": "找不到这段管线"}), 400
    _checkpoint("从管线引支管")
    tee, free = _drawing.branch_from_pipe(body["pipe"], float(body["x"]), float(body["y"]),
                                          tag=next_tag(_drawing, "PipeTee"))
    return jsonify(_drawing.to_dict() | {"placed": tee.id, "ports": free})


@app.post("/api/actuate")
def actuate():
    """Give a valve an actuator: it becomes a control valve."""
    body = request.get_json(force=True) or {}
    try:
        valve = _drawing.get(body.get("valve") or "")
    except KeyError:
        return jsonify({"error": "先选中一个阀门"}), 400
    if not _drawing.can_actuate(valve.id):
        return jsonify({"error": f"{valve.tag or valve.id} 不能加执行机构"}), 400
    _checkpoint(f"加执行机构 {valve.tag or valve.id}")
    act = _drawing.make_control_valve(valve.id)
    return jsonify(_drawing.to_dict() | {"placed": act.id})


@app.post("/api/bubble")
def add_bubble():
    """Put an instrument balloon on the sheet.

    A balloon is not an item: it has no nozzles and nothing flows through
    it, so it gets its own endpoint rather than being squeezed through
    `/api/place`.
    """
    body = request.get_json(force=True) or {}
    tag = (body.get("tag") or "").strip()
    if not tag:
        return jsonify({"error": "仪表要有位号"}), 400
    _checkpoint(f"放仪表 {tag}")
    try:
        b = _drawing.add_bubble(
            tag, (body.get("first") or "").strip().upper(),
            (body.get("succ") or "").strip().upper(),
            float(body["x"]), float(body["y"]),
            attached_to=(body.get("attached_to") or None),
            attached_port=(body.get("attached_port") or None),
            modifier=((body.get("modifier") or "").strip().upper() or None),
            signal_to=(body.get("signal_to") or None),
            loop=(body.get("loop") or None),
            location=CENTRAL if body.get("panel") else FIELD,
            kind=body.get("kind") or "instrument")
    except (KeyError, ValueError) as exc:
        _undo.pop()             # the checkpoint above must not stick
        return jsonify({"error": str(exc)}), 400
    return jsonify(_drawing.to_dict() | {"placed": b.id})


@app.post("/api/trip")
def add_trip():
    """An electrical action of an interlock (停泵 P6001A), next to it and wired from it."""
    body = request.get_json(force=True) or {}
    _checkpoint("加电气动作")
    try:
        trip = _drawing.add_trip(body.get("text") or "", _snap(float(body["x"])),
                                 _snap(float(body["y"])))
        if body.get("from"):
            _drawing.add_signal(body["from"], trip.id)
    except (KeyError, ValueError, TypeError) as exc:
        _undo.pop()
        return jsonify({"error": str(exc)}), 400
    return jsonify(_drawing.to_dict() | {"placed": trip.id})


@app.get("/api/trip/<trip_id>")
def trip_card(trip_id: str):
    trip = next((t for t in _drawing.trips if t.id == trip_id), None)
    if trip is None:
        return jsonify({"error": f"找不到 {trip_id}"}), 404
    tags = {b.id: b.tag for b in _drawing.bubbles}
    return jsonify({"id": trip.id, "kind": "trip", "text": trip.text,
                    "from": [{"id": s.id, "label": tags.get(s.source, s.source)}
                             for s in _drawing.signals if s.target == trip.id]})


@app.post("/api/trip/<trip_id>")
def patch_trip(trip_id: str):
    body = request.get_json(force=True) or {}
    _checkpoint("改电气动作")
    try:
        _drawing.update_trip(trip_id, **{k: v for k, v in body.items() if k == "text"})
    except (KeyError, ValueError) as exc:
        _undo.pop()
        return jsonify({"error": str(exc) if isinstance(exc, ValueError)
                        else f"找不到 {trip_id}"}), 400
    return jsonify(_drawing.to_dict())


@app.post("/api/note")
def add_note():
    """Put a note on the sheet: words that are no object's attribute (DEXPI Core/Note)."""
    body = request.get_json(force=True) or {}
    _checkpoint("加注释")
    try:
        note = _drawing.add_note(body.get("text") or "注释", _snap(float(body["x"])),
                                 _snap(float(body["y"])), number=body.get("number"),
                                 size=body.get("size") or 3.0)
    except (KeyError, ValueError, TypeError) as exc:
        _undo.pop()
        return jsonify({"error": str(exc)}), 400
    return jsonify(_drawing.to_dict() | {"placed": note.id})


@app.get("/api/note/<note_id>")
def note_card(note_id: str):
    try:
        return jsonify(_drawing.note_card(note_id))
    except KeyError:
        return jsonify({"error": f"找不到 {note_id}"}), 404


@app.post("/api/note/<note_id>")
def patch_note(note_id: str):
    body = request.get_json(force=True) or {}
    _checkpoint(f"改注释 {note_id}")
    try:
        _drawing.update_note(note_id, **{k: v for k, v in body.items()
                                         if k in ("text", "number", "size", "about")})
    except (KeyError, ValueError) as exc:
        _undo.pop()
        return jsonify({"error": str(exc) if isinstance(exc, ValueError)
                        else f"找不到 {note_id}"}), 400
    return jsonify(_drawing.to_dict())


def _all_or_nothing(label: str, work):
    """One undo step for several changes; if any is refused, none stays."""
    global _drawing
    _checkpoint(label)
    try:
        out = work()
    except (KeyError, ValueError, StopIteration) as exc:
        _drawing = Drawing.from_dict(_undo.pop()["state"])
        return jsonify({"error": str(exc).strip("'\"")}), 400
    return jsonify(_drawing.to_dict() | ({"placed": out} if out else {}))


@app.post("/api/batch")
def batch():
    """Edits from the table view, saved together as one step."""
    changes = (request.get_json(force=True) or {}).get("changes") or []
    if not changes:
        return jsonify({"error": "没有修改"}), 400
    return _all_or_nothing(f"表格里改 {len(changes)} 处", lambda: _drawing.apply_batch(changes))


@app.post("/api/move_many")
def move_many():
    body = request.get_json(force=True) or {}
    ids = body.get("ids") or []
    dx, dy = _drawing.keep_on_sheet(ids, float(body.get("dx") or 0), float(body.get("dy") or 0))
    return _all_or_nothing(f"移动 {len(ids)} 个对象", lambda: _drawing.move_many(ids, dx, dy))


@app.post("/api/delete_many")
def delete_many():
    ids = (request.get_json(force=True) or {}).get("ids") or []
    return _all_or_nothing(f"删除 {len(ids)} 个对象", lambda: _drawing.remove_many(ids))


@app.post("/api/duplicate")
def duplicate():
    """Copy and paste, or Ctrl+D: the chosen objects again, shifted."""
    body = request.get_json(force=True) or {}
    ids = body.get("ids") or []
    if not ids:
        return jsonify({"error": "先选中要复制的对象"}), 400
    return _all_or_nothing(f"复制 {len(ids)} 个对象", lambda: _drawing.duplicate(
        ids, float(body.get("dx", 20)), float(body.get("dy", -20))))


@app.post("/api/nozzle")
def nozzle():
    """Nozzles on a piece of equipment: add where it was clicked, renumber,
    retype, or take off. Each one an undoable step."""
    body = request.get_json(force=True) or {}
    item, action = body.get("item") or "", body.get("action") or "add"
    if action == "add":
        return _all_or_nothing(f"加管嘴 {item}", lambda: _drawing.add_nozzle_at(
            item, float(body["x"]), float(body["y"]),
            body.get("nozzle_class") or "InstrumentNozzle").name)
    if action == "remove":
        return _all_or_nothing(f"删管嘴 {item}", lambda: _drawing.remove_nozzle(item, body.get("name") or ""))
    if action == "update":
        return _all_or_nothing(f"改管嘴 {item}", lambda: _drawing.update_nozzle(
            item, body.get("name") or "", body.get("sub_tag"), body.get("nozzle_class"),
            body.get("flow")) and None)
    return jsonify({"error": f"不认识的操作 {action}"}), 400


@app.get("/api/units")
def units():
    """The process unit templates there are, and what each one asks."""
    from .unit_templates import catalog
    return jsonify(catalog())


@app.post("/api/unit")
def place_unit():
    """Draft a typical unit onto the sheet from a template and its form."""
    from .unit_templates import catalog, build
    body = request.get_json(force=True) or {}
    name = body.get("name") or ""
    label = next((t["label"] for t in catalog() if t["name"] == name), name)
    return _all_or_nothing(f"放单元 {label}", lambda: build(
        _drawing, name, body.get("params") or {},
        _snap(float(body.get("x") or 0)), _snap(float(body.get("y") or 0))))   # on the grid


@app.post("/api/wire")
def wire():
    """One stroke on the sheet wires an instrument.

    `measure`: from a pipe, a nozzle or a component to the balloon — what it
    measures (a pipe is a segment in DEXPI, a nozzle its tapping point).
    `signal`: from the balloon to a valve — what it drives; a valve without
    an actuator gets one, since only a control valve can be driven.
    """
    body = request.get_json(force=True) or {}
    bubble = next((b for b in _drawing.bubbles if b.id == body.get("bubble")), None)
    if bubble is None:
        return jsonify({"error": "线的一头要是仪表泡"}), 400
    kind = body.get("kind")
    try:
        if kind == "measure" and body.get("pipe"):
            pipe = next(p for p in _drawing.pipes if p.id == body["pipe"])
            _checkpoint(f"接测点 {bubble.tag}")
            _drawing.update_bubble(bubble.id, attached_to=pipe.id)
            if body.get("x") is not None:
                bubble.tap = _drawing.point_on(pipe, float(body["x"]), float(body["y"]))
        elif kind == "measure":
            item = _drawing.get(body.get("item") or "")
            port = body.get("port") if item.kind == "equipment" else None
            _drawing._must_be_nozzle(item.id, port)      # before anything changes
            _checkpoint(f"接测点 {bubble.tag}")
            _drawing.update_bubble(bubble.id, attached_to=item.id, attached_port=port or "")
        elif kind == "signal":
            item = _drawing.get(body.get("item") or "")
            valve = next((v for a, v in _drawing.actuations if a == item.id), item.id)
            if not (_drawing.actuator_of(valve) or _drawing.can_actuate(valve)):
                return jsonify({"error": f"{item.tag or item.id} 不是阀门，仪表驱动不了它"}), 400
            _checkpoint(f"接驱动 {bubble.tag}")
            if bubble.interlock and bubble.signal_to and bubble.signal_to != valve:
                _drawing.add_signal(bubble.id, valve)      # an interlock closes several
            else:
                if not _drawing.actuator_of(valve):
                    _drawing.make_control_valve(valve)
                _drawing.update_bubble(bubble.id, signal_to=valve)
        elif kind == "link":
            # From a balloon to a balloon, an interlock, a trip or a signal
            # connector. A connector that brings a signal in sends it here.
            other = body.get("target") or ""
            _checkpoint(f"接信号 {bubble.tag}")
            if _drawing._signal_connector(other, "In"):
                _drawing.add_signal(other, bubble.id)
            else:
                _drawing.add_signal(bubble.id, other)
        else:
            return jsonify({"error": "不知道接什么"}), 400
    except (StopIteration, KeyError, ValueError) as exc:
        if _undo and _undo[-1]["label"].endswith(bubble.tag):
            _undo.pop()
        return jsonify({"error": f"接不上：{exc}"}), 400
    return jsonify(_drawing.to_dict())


@app.get("/api/isa")
def isa_letters():
    """What an instrument tag's letters mean, for the hint while typing it."""
    from .isa import explain
    return jsonify(explain(request.args.get("tag", "")))


@app.get("/api/bubble/<bubble_id>")
def bubble_card(bubble_id: str):
    try:
        return jsonify(_drawing.bubble_card(bubble_id))
    except KeyError:
        return jsonify({"error": bubble_id}), 404


@app.post("/api/bubble/<bubble_id>")
def patch_bubble(bubble_id: str):
    body = request.get_json(force=True) or {}
    _checkpoint(f"改仪表 {bubble_id}")
    try:
        _drawing.update_bubble(bubble_id, **body)
    except (KeyError, ValueError) as exc:
        _undo.pop()
        return jsonify({"error": str(exc)}), 400
    return jsonify(_drawing.to_dict())


@app.post("/api/mirror")
def mirror():
    """Flip a placed object left to right.

    On an object already on the sheet, because that is when you find out it
    faces the wrong way — a pump discharging into the wall.
    """
    body = request.get_json(force=True)
    item = _drawing.get(body["item"])
    _checkpoint(f"镜像 {item.tag or item.id}")
    item.mirrored = not item.mirrored
    return jsonify(_drawing.to_dict())


@app.post("/api/reverse")
def reverse():
    """Turn a component in a line, or a pipe, to run the other way: a check
    valve put in against the flow, without deleting it and starting over."""
    body = request.get_json(force=True) or {}
    obj = body.get("id") or ""
    named = next((i.tag for i in _drawing.items if i.id == obj and i.tag), None)
    _checkpoint(f"调向 {named or obj}")
    try:
        _drawing.reverse(obj)
    except (KeyError, ValueError) as exc:
        _undo.pop()
        msg = str(exc).strip("'") if isinstance(exc, ValueError) else "先选中管线上的一个管件或一段管线"
        return jsonify({"error": msg}), 400
    return jsonify(_drawing.to_dict())


@app.post("/api/align_flow")
def align_flow():
    """Turn every pipe drawn against the flow the drawing makes plain."""
    _checkpoint("理顺流向")
    turned = _drawing.align_to_flow()
    if not turned:
        _undo.pop()
        return jsonify({"error": "没有能确定画反了的管段"}), 400
    return jsonify(_drawing.to_dict() | {"turned": turned})


GRID = 2.5


def _snap(v: float) -> float:
    """Everything lands on the 2.5 mm grid the symbols are drawn on.

    Free placement looks fine on screen and then will not line up: two
    nozzles half a millimetre apart give a pipe a bend nobody asked for.
    """
    return round(float(v) / GRID) * GRID


@app.post("/api/rotate")
def rotate():
    """Turn a placed object a quarter turn (or `by` degrees), undoably."""
    body = request.get_json(force=True) or {}
    try:
        item = _drawing.get(body.get("item") or "")
    except KeyError:
        return jsonify({"error": "先选中图上的一个对象（仪表泡和管线不转）"}), 400
    _checkpoint(f"旋转 {item.tag or item.id}")
    try:
        _drawing.rotate(item.id, float(body.get("by") or 90))
    except ValueError as exc:
        _undo.pop()
        return jsonify({"error": str(exc)}), 400
    return jsonify(_drawing.to_dict())


@app.post("/api/move")
def move():
    """Drag a placed object somewhere else. Its pipes re-route themselves."""
    body = request.get_json(force=True)
    # Dropped past the edge — dragged out over the side panel — it stops at
    # the frame instead of vanishing off the paper (pilot sheet C).
    x, y = (_snap(v) for v in _drawing.on_sheet(float(body["x"]), float(body["y"])))
    bubble = next((b for b in _drawing.bubbles if b.id == body.get("item")), None)
    if bubble is not None:            # an instrument balloon moves too
        _checkpoint(f"移动 {bubble.tag}")
        bubble.x, bubble.y = x, y
        return jsonify(_drawing.to_dict())
    note = next((n for n in _drawing.notes if n.id == body.get("item")), None) or \
        next((t for t in _drawing.trips if t.id == body.get("item")), None)
    if note is not None:              # and so does a note, and a trip
        _checkpoint("移动注释" if note in _drawing.notes else "移动电气动作")
        note.x, note.y = x, y
        return jsonify(_drawing.to_dict())
    try:
        item = _drawing.get(body["item"])
    except KeyError:
        return jsonify({"error": f"找不到 {body.get('item')}"}), 404
    _checkpoint(f"移动 {item.tag or item.id}")
    # Through the model, so what goes with it — composed parts, a control
    # valve's actuator — goes with it.
    _drawing.move(item.id, x, y)
    return jsonify(_drawing.to_dict())


@app.post("/api/pull_in")
def pull_in():
    """Bring back everything that has ended up off the paper."""
    _checkpoint("挪回图框")
    moved = _drawing.pull_onto_sheet()
    if not moved:
        _undo.pop()
        return jsonify({"error": "没有在图纸外面的对象"}), 400
    return jsonify(_drawing.to_dict() | {"moved": moved})


@app.post("/api/route")
def set_route():
    """Pin a pipe's centre line, or hand it back to the router.

    A pinned route is left exactly as given — the router does not touch a
    line someone has placed by hand, which is the point of placing it.
    """
    body = request.get_json(force=True)
    pipe = next(p for p in _drawing.pipes if p.id == body["pipe"])
    points = body.get("points")
    if points:
        _checkpoint(f"布管 {pipe.line_number or pipe.id}")
        pipe.route_points = [(_snap(x), _snap(y)) for x, y in points]
        # Remember where the nozzles were, so that moving the object later
        # carries this route with it instead of leaving it behind.
        pipe.route_anchor = _drawing.endpoints(pipe)
    else:
        _checkpoint(f"恢复自动走线 {pipe.line_number or pipe.id}")
        pipe.route_points = pipe.route_anchor = None
    return jsonify(_drawing.to_dict())


@app.post("/api/connect")
def connect():
    body = request.get_json(force=True)
    _checkpoint(f"连管 {body['from_item']}→{body['to_item']}")
    try:
        _drawing.connect(body["from_item"], body["from_port"],
                         body["to_item"], body["to_port"],
                         line_number=body.get("line_number"),
                         fluid_code=body.get("fluid_code"),
                         dn=body.get("dn"),
                         piping_class=body.get("piping_class"),
                         insulation=body.get("insulation"),
                         follow_flow=True)
    except (KeyError, ValueError) as exc:
        # Said, not crashed: a 500 page came back to the browser as HTML and
        # the drawer saw "Unexpected token '<'" (pilot sheet B).
        _undo.pop()
        msg = str(exc).strip("'") if isinstance(exc, ValueError) else f"找不到 {exc}"
        return jsonify({"error": msg}), 400
    return jsonify(_drawing.to_dict())


@app.get("/api/item/<item_id>")
def item_card(item_id: str):
    try:
        return jsonify(_drawing.item_card(item_id))
    except KeyError:
        return jsonify({"error": item_id}), 404


@app.post("/api/item/<item_id>")
def patch_item(item_id: str):
    from .tags import taken
    body = request.get_json(force=True) or {}
    if body.get("tag") and taken(_drawing, body["tag"], but=item_id):
        return jsonify({"error": f"位号 {body['tag'].strip()} 图上已经有了"}), 400
    try:
        _checkpoint(f"改属性 {item_id}")
        _drawing.update_item(item_id, tag=body.get("tag"), attrs=body.get("attrs"))
        return jsonify(_drawing.item_card(item_id))
    except KeyError:
        return jsonify({"error": item_id}), 404


@app.get("/api/pipe/<pipe_id>")
def pipe_card(pipe_id: str):
    try:
        return jsonify(_drawing.pipe_card(pipe_id))
    except KeyError:
        return jsonify({"error": pipe_id}), 404


@app.post("/api/pipe/<pipe_id>")
def patch_pipe(pipe_id: str):
    body = request.get_json(force=True) or {}
    try:
        _checkpoint(f"改管段 {pipe_id}")
        _drawing.update_pipe(pipe_id, **body)
        return jsonify(_drawing.to_dict())
    except StopIteration:
        return jsonify({"error": pipe_id}), 404


@app.get("/api/export.xml")
def export_xml():
    return Response(dumps_xml(_drawing), mimetype="application/xml")


@app.get("/api/export.dexpi.xml")
def export_dexpi_xml():
    from .dexpi_xml_write import dumps
    return Response(dumps(_drawing), mimetype="application/xml")


@app.get("/api/export.dexpi.report")
def export_dexpi_report():
    """What the DEXPI XML export could not put anywhere, asked before the download
    so the page can say so: a value left out without a word is a value lost."""
    from .dexpi_xml_write import build
    _, report = build(_drawing)
    return jsonify({"dropped": report.dropped, "stand_ins": report.stand_ins})


@app.get("/api/export.svg")
def export_svg():
    return Response(dumps_svg(_drawing), mimetype="image/svg+xml")


@app.get("/api/canvas.svg")
def canvas_svg():
    """The sheet as the editor works on it, with handles to grab."""
    return Response(dumps_svg(_drawing, editor=True), mimetype="image/svg+xml")


def _download(writer, suffix: str, mimetype: str) -> Response:
    """DXF and PDF are written by file, so stage one and hand back the bytes."""
    with tempfile.TemporaryDirectory() as tmp:
        path = writer(_drawing, Path(tmp) / f"{_drawing.drawing_no}{suffix}")
        data = path.read_bytes()
    return Response(data, mimetype=mimetype, headers={
        "Content-Disposition":
            f'attachment; filename="{_drawing.drawing_no}{suffix}"'})


@app.get("/api/export.dxf")
def export_dxf():
    from .dxf import write as write_dxf
    return _download(write_dxf, ".dxf", "image/vnd.dxf")


@app.get("/api/export.pdf")
def export_pdf():
    from .pdf import write as write_pdf
    lang = _lang()
    return _download(lambda d, path: write_pdf(d, path, lang), ".pdf", "application/pdf")


@app.post("/api/new")
def new_drawing():
    """A blank sheet. Undoable: what was on screen is one step back."""
    global _drawing, _imported, _review
    from .sheet import SIZES
    body = request.get_json(force=True) or {}
    size = body.get("size") or "A1"
    if size not in SIZES:
        return jsonify({"error": f"没有图幅 {size}"}), 400
    taken = {d.drawing_no for d in _all_sheets()}
    number = (body.get("drawing_no") or "").strip() or next(
        f"PID-{n:03d}" for n in range(1, 1000) if f"PID-{n:03d}" not in taken)
    if number in taken:
        return jsonify({"error": f"工程里已经有图号 {number}"}), 400
    # A new sheet joins the project; the one that was open stays in it.
    _stash()
    width, height = SIZES[size]
    sheet = Drawing(drawing_no=number, width=width, height=height)
    title = (body.get("title") or "").strip()
    if title:
        sheet.title_block.title = title
    _sheets.append({"drawing": sheet, "undo": [], "redo": [], "imported": None,
                    "review": None, "fresh": False})
    _load(len(_sheets) - 1)
    return jsonify(_drawing.to_dict())


@app.get("/api/project")
def project_info():
    """The sheets of the project and how their off-page connectors pair up."""
    from .package import Package
    sheets = _all_sheets()
    # On copies: pairing writes the partner into each connector.
    match = Package(_project["name"], [Drawing.from_dict(d.to_dict()) for d in sheets]).match()
    return jsonify({
        "name": _project["name"], "current": _current[0],
        "sheets": [{"index": i, "drawing_no": d.drawing_no, "title": d.title_block.title,
                    "items": len(d.items)} for i, d in enumerate(sheets)],
        "crossings": [vars(c) for c in match.crossings],
        "battery_limit": [{"sheet": s, "item": i, "name": n} for s, i, n in match.battery_limit],
        "ambiguous": match.ambiguous,
        "unnamed": [{"sheet": s, "item": i} for s, i in match.unnamed],
    })


@app.post("/api/sheet")
def sheet_action():
    """Switch to another sheet, take one out, or rename the project."""
    body = request.get_json(force=True) or {}
    action, index = body.get("action"), body.get("index")
    if action == "switch":
        if not isinstance(index, int) or not 0 <= index < len(_sheets):
            return jsonify({"error": "没有这张图纸"}), 400
        _stash()
        _load(index)
        return jsonify(_drawing.to_dict())
    if action == "remove":
        if len(_sheets) < 2:
            return jsonify({"error": "工程里至少要留一张图纸"}), 400
        if not isinstance(index, int) or not 0 <= index < len(_sheets):
            return jsonify({"error": "没有这张图纸"}), 400
        _stash()
        del _sheets[index]
        _load(min(_current[0] if _current[0] < index else max(_current[0] - 1, 0),
                  len(_sheets) - 1))
        return jsonify(_drawing.to_dict())
    if action == "rename":
        _project["name"] = (body.get("name") or "").strip() or _project["name"]
        return jsonify({"name": _project["name"]})
    return jsonify({"error": f"不认识的操作 {action}"}), 400


@app.get("/api/project.openpnid.json")
def project_save():
    """The whole project as one file, to keep and to open again."""
    data = json.dumps(_project_dict(), ensure_ascii=False, indent=1)
    from urllib.parse import quote
    return Response(data, mimetype="application/json", headers={
        "Content-Disposition": "attachment; filename=\"project.openpnid.json\"; "
                               f"filename*=UTF-8''{quote(_project['name'])}.openpnid.json"})


@app.post("/api/project/open")
def project_open():
    """Open a project file: every sheet in it, each starting a fresh history."""
    upload = request.files.get("file")
    try:
        data = json.loads(upload.read().decode("utf-8")) if upload else request.get_json(force=True)
        if data.get("format") != "openpnid-project" or not data.get("sheets"):
            raise ValueError("不是 OpenPnID 工程文件")
        sheets = [Drawing.from_dict(x) for x in data["sheets"]]
    except (ValueError, KeyError, TypeError, AttributeError, UnicodeDecodeError) as exc:
        return jsonify({"error": f"打不开这个工程文件：{exc}"}), 400
    _set_project(data.get("name"), sheets, data.get("current", 0))
    return jsonify(_drawing.to_dict())


@app.post("/api/project/new")
def project_new():
    """A new project with one blank sheet. The open one is gone, so the page asks first."""
    body = request.get_json(force=True) or {}
    _set_project((body.get("name") or "").strip() or "未命名工程",
                 [Drawing(drawing_no="PID-001", width=841.0, height=594.0)])
    return jsonify(_drawing.to_dict())


def _package():
    """The project as a package, on copies: pairing and sheet numbers go into
    what is exported, not into the drawings being edited."""
    from .package import Package
    pkg = Package(_project["name"], [Drawing.from_dict(d.to_dict()) for d in _all_sheets()])
    pkg.match()
    return pkg


@app.get("/api/project.pdf")
def project_pdf():
    from .package import write_pdf
    with tempfile.TemporaryDirectory() as tmp:
        data = write_pdf(_package(), Path(tmp) / "set.pdf", _lang()).read_bytes()
    return Response(data, mimetype="application/pdf", headers={
        "Content-Disposition": 'attachment; filename="project.pdf"'})


@app.get("/api/project.xlsx")
def project_xlsx():
    from .reports import write_xlsx
    with tempfile.TemporaryDirectory() as tmp:
        data = write_xlsx(_package().reports(lang=_lang()), Path(tmp) / "lists.xlsx").read_bytes()
    return Response(data, mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="project-lists.xlsx"'})


@app.get("/api/project.zip")
def project_zip():
    """Every sheet as DEXPI XML and Proteus XML, the cross-sheet links filled in."""
    import io
    import zipfile
    from . import dexpi_xml_write, proteus as proteus_mod
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for d in _package().sheets:
            z.writestr(f"{d.drawing_no}.dexpi.xml", dexpi_xml_write.dumps(d))
            z.writestr(f"{d.drawing_no}.proteus.xml", proteus_mod.dumps(d))
    return Response(buf.getvalue(), mimetype="application/zip", headers={
        "Content-Disposition": 'attachment; filename="project-dexpi.zip"'})


@app.post("/api/title_block")
def title_block():
    body = request.get_json(force=True) or {}
    number = (body.get("drawing_no") or "").strip()
    if number and any(d.drawing_no == number for i, d in enumerate(_all_sheets()) if i != _current[0]):
        return jsonify({"error": f"工程里另一张图已经是 {number}"}), 400
    _checkpoint("改图头")
    try:
        _drawing.set_title_block(**body)
    except ValueError as exc:
        _undo.pop()
        return jsonify({"error": str(exc)}), 400
    return jsonify(_drawing.to_dict())


@app.post("/api/sample/<name>")
def load_sample(name: str):
    global _drawing, _imported, _review
    if name not in SAMPLES:
        return jsonify({"error": name}), 404
    from .importer import load
    path, label, title = SAMPLES[name]
    _checkpoint(f"打开示例 {label}")        # undoable, like any sample
    _drawing, _imported = load(path)
    if _drawing.title_block.title == "导入的图纸":
        _drawing.title_block.title = title
    _fresh[0] = True
    _review = None
    return jsonify(_drawing.to_dict() | {"report": _imported.text()})


@app.post("/api/demo/<name>")
def load_demo(name: str):
    global _drawing, _imported, _review
    builders = {"methanol": methanol_transfer, "pump": pump_loop,
                "distillation": distillation}
    if name not in builders:
        return jsonify({"error": name}), 404
    # Undoable: a sample clicked by mistake must not cost the drawing that
    # was open. Untouched, it is not saved over the last autosave either.
    _checkpoint(f"打开示例 {name}")
    _drawing = builders[name]()
    _fresh[0] = True
    _imported = None
    _review = None
    return jsonify(_drawing.to_dict())


def main(argv: list[str] | None = None) -> None:
    """Run the editor. `--port` used to be accepted and silently ignored:
    the port was hard-coded, so asking for another one either took 5174
    anyway or failed with a message about a port you had not asked for."""
    import argparse

    ap = argparse.ArgumentParser(prog="openpnid.server", description=__doc__)
    ap.add_argument("--port", type=int, default=5174)
    ap.add_argument("--host", default="127.0.0.1",
                    help="默认只监听本机。改成 0.0.0.0 会让同网段的人也能打开")
    args = ap.parse_args(argv)
    print(f"OpenPnID → http://{args.host}:{args.port}")
    app.run(host=args.host, port=args.port, debug=False)


if __name__ == "__main__":
    main()
