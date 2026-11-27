"""最简编辑界面的后端（项目说明 §6 第一阶段第 3 步）。

约定：coverage_verified_by_tool / covers 只由 Plan.recompute() 写，
API 不接受前端传入，避免"人说切断了就算切断了"。
"""
from __future__ import annotations

import io
import json
import re
import zipfile
from datetime import date
from pathlib import Path

from flask import Flask, jsonify, request, send_file, send_from_directory

import xml.etree.ElementTree as ET

from .dexpi_io import load_drawing
from .exporter import write_xlsx
from .plan import Plan, Point
from .render import build_svg, pages_with_content, write_pdf
from .rules import DEFAULT_RULES, available_rule_sets, load_rules, rule_file
from openpnid.paths import docs_dir, work_dir

from . import SAMPLE_C01
from .topology import DrawingNotSupported, Topology

ROOT = Path(__file__).resolve().parent.parent
OUT = work_dir()
DEFAULT_XML = SAMPLE_C01

app = Flask(__name__, static_folder=None)
STATE: dict = {}


# 可作检修范围的对象类：设备，不是管件
SCOPE_CLASSES = ("Pump", "Tank", "Vessel", "Column", "Exchanger", "Compressor",
                 "Filter", "Reactor")


def _safe_name(name: str, maxlen: int = 60) -> str:
    """清洗用户输入落到文件名上的部分——不清洗就等于开了路径穿越的口子。"""
    safe = re.sub(r"[^\w一-鿿 \-]", "", str(name)).strip()[:maxlen]
    if not safe:
        raise ValueError("名称不能为空，也不能只由符号组成")
    return safe


def _plan_path(name: str) -> Path:
    """方案存档路径。名字只保留中文、字母数字、空格和横杠。"""
    return OUT / "plans" / f"{_safe_name(name)}.json"


def saved_plans() -> list[dict]:
    """已存档的方案。一个方案一个文件，互不覆盖。"""
    out = []
    for f in sorted((OUT / "plans").glob("*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue          # 坏文件不该让整个列表打不开
        out.append({"name": f.stem, "title": d.get("title", ""),
                    "plan_id": d.get("plan_id", ""),
                    "scope": [o.get("tag") or o.get("proteus_id")
                              for o in d.get("scope", {}).get("target_objects", [])],
                    "points": len(d.get("isolation_points", [])),
                    "rule_set": d.get("rule_set", ""),
                    "saved_on": d.get("generated_on", "")})
    return out


def boot(xml_path: Path = DEFAULT_XML, scope_tag: str = "P4712",
         rules_path: Path | None = None) -> None:
    drawing = load_drawing(xml_path, xml_path.stem.split("-")[0])
    rules = load_rules(rules_path)
    STATE.update(drawing=drawing, rules=rules, topo=Topology(drawing, rules),
                 drawing_file=str(xml_path), drawing_name=xml_path.name,
                 scope_fallback=None, extra_drawings=[], plan_name=None,
                 rules_file=Path(rules_path).name if rules_path else DEFAULT_RULES.name)
    try:
        set_scope(scope_tag)
    except KeyError:
        # 换一张图纸时默认位号多半不存在。退到图上第一台设备可以，
        # 但要留下痕迹，不能让人以为编的是原来那台。
        choices = scope_choices()
        if not choices:
            raise
        STATE["scope_fallback"] = (
            f"图上没有位号 {scope_tag}，已改用 {choices[0]['tag']}，请确认检修范围")
        set_scope(choices[0]["tag"])


def set_rules(filename: str) -> None:
    """换规则集要重建拓扑——可隔离阀、能量源、控制阀策略全都跟着变。

    已接入的邻图要跟着重建，不然换一次规则集，跨页配对就悄悄丢了。
    """
    rules = load_rules(rule_file(filename))
    scope_tags = STATE.get("scope_tags") or ["P4712"]
    extra = STATE.get("extra_drawings") or []
    STATE.update(rules=rules, rules_file=filename,
                 topo=Topology(STATE["drawing"], rules, extra_drawings=extra))
    set_scope(scope_tags)


def set_scope(scope_tags: str | list[str]) -> None:
    """设定检修范围。可以是多台设备——一次检修常常连着泵和它的过滤器。

    多设备时能量源要排除**所有**范围内对象，通路也要算到任意一台，
    算法层本来就按列表处理，这里只是把入口打开。
    """
    tags = [scope_tags] if isinstance(scope_tags, str) else list(scope_tags)
    tags = [t for t in dict.fromkeys(t.strip() for t in tags if t and t.strip())]
    if not tags:
        raise KeyError("检修范围不能为空")

    # 换检修范围＝另一台设备的隔离方案，不是同一份的修改。清掉存档名，
    # 免得接着按"保存"把上一个方案覆盖掉。
    STATE["plan_name"] = None
    topo, rules = STATE["topo"], STATE["rules"]
    scope: list[str] = []
    for tag in tags:
        found = topo.find_by_tag(tag) or topo.find_by_label(tag)
        if not found:
            # 以前找不到位号会静默落到"图上所有往复泵"——工程师以为在给 P4712
            # 编方案，实际算的是别的设备。宁可报错也不能换台设备接着算。
            raise KeyError(f"图纸 {topo.drawing.drawing_no} 上没有位号 {tag} 的对象")
        scope.extend(u for u in found if u not in scope)

    STATE["scope_tags"] = tags
    plan = Plan(topo, rules, scope,
                title=f"{'、'.join(tags)} 检修隔离方案", plan_id="ISO-2026-0001")
    plan.seed_from_algorithm()
    STATE["plan"] = plan


def scope_choices() -> list[dict]:
    """可作检修范围的设备，按位号去重。

    多腔设备被拆成了几个图节点（换热器壳程/管程），但它们在图纸上是**一台**
    设备——检修范围按位号选，选中时两侧都会进范围。
    """
    topo = STATE["topo"]
    by_tag: dict[str, dict] = {}
    for n in topo.nodes.values():
        if not any(k in n.dexpi_class for k in SCOPE_CLASSES):
            continue
        tag = n.tag or n.base_proteus_id or n.proteus_id
        base = n.tag or n.base_proteus_id or n.proteus_id
        by_tag.setdefault(tag, {"tag": tag,
                                "label": f"{base}（{n.dexpi_class}）"})
    return sorted(by_tag.values(), key=lambda x: x["label"])


def _plan() -> Plan:
    return STATE["plan"]


@app.get("/method")
def method():
    """HSG 253 方法论，随工具离线可看。"""
    return send_from_directory(docs_dir(), "HSG253-方法论.html")


@app.get("/theme.css")
def theme_css():
    return send_from_directory(ROOT / "openpnid" / "web", "theme.css")


@app.get("/base.js")
def base_script():
    return send_from_directory(ROOT / "openpnid" / "web", "base.js")


@app.get("/i18n.js")
def i18n_script():
    return send_from_directory(ROOT / "openpnid" / "web", "i18n.js")


@app.get("/i18n-en.json")
def i18n_words():
    return send_from_directory(ROOT / "openpnid" / "web", "i18n-en.json")


@app.get("/help")
def manual():
    """使用说明，和编辑器是同一份。"""
    return send_from_directory(docs_dir(), "使用说明.html")


@app.get("/使用说明-图/<path:name>")
def manual_picture(name: str):
    return send_from_directory(docs_dir() / "使用说明-图", name)


@app.get("/help/en")
def manual_en():
    return send_from_directory(docs_dir(), "user-guide.html")


@app.get("/user-guide-img/<path:name>")
@app.get("/help/user-guide-img/<path:name>")
def manual_en_picture(name: str):
    return send_from_directory(docs_dir() / "user-guide-img", name)


@app.get("/")
def index():
    return send_from_directory(Path(__file__).resolve().parent / "web", "index.html")


@app.get("/api/state")
def state():
    plan, topo = _plan(), STATE["topo"]
    return jsonify({
        "plan": plan.to_dict(),
        "rules": {"id": STATE["rules"].id, "label": STATE["rules"].label,
                  "methods": STATE["rules"].methods,
                  "common_execution_fields": STATE["rules"].common_execution_fields},
        "rule_sets": available_rule_sets(),
        "rule_set_file": STATE.get("rules_file"),
        "scope_choices": scope_choices(),
        "scope_tags": STATE.get("scope_tags", []),
        "scope_fallback": STATE.get("scope_fallback"),
        "drawing_name": STATE.get("drawing_name"),
        "linked_drawings": [d.drawing_no for d in (STATE.get("extra_drawings") or [])],
        "cross_page": {"matched": len(topo.off_page_matched),
                       "unmatched": len(topo.off_page_unmatched)},
        "plan_name": STATE.get("plan_name"),
        "saved_plans": saved_plans(),
        # 点图加点时用的默认措施。由规则集推导，前端不硬编码措施 id
        "defaults": {"node": plan._default_node_method(),
                     "edge": plan._default_edge_method()},
        "picker": {
            "nodes": sorted(
                [{"uuid": u, "label": f"{n.label()} ({n.dexpi_class})",
                  "dexpi_class": n.dexpi_class, "isolatable": u in topo.isolatable_nodes()}
                 for u, n in topo.nodes.items()],
                key=lambda x: (not x["isolatable"], x["label"])),
            "edges": [
                {"edge": [a, b],
                 "label": f"{topo.nodes[a].label()} — {topo.nodes[b].label()}"}
                for a, b in topo.graph.edges()
            ],
        },
    })


@app.get("/api/svg")
def svg():
    # 界面用的图带热区（可点选），导出用的图不带——见 render.build_svg
    lang = "en" if request.args.get("lang") == "en" else "zh"
    return (build_svg(_plan(), interactive=True, lang=lang), 200,
            {"Content-Type": "image/svg+xml; charset=utf-8"})


def _point_from_json(data: dict, point_id: str = "") -> Point:
    edge = data.get("edge")
    node_uuid = data.get("node_uuid")
    topo = STATE["topo"]
    info = topo.nodes.get(node_uuid) if node_uuid else None
    spec = STATE["rules"].method(data["method"]) or {}
    return Point(
        point_id=point_id,
        method=data["method"],
        origin=data.get("origin", "manual"),
        domain=spec.get("domain", "process"),
        component_type=data.get("component_type") or (info.dexpi_class if info else ""),
        node_uuid=node_uuid,
        edge=tuple(edge) if edge else None,
        proteus_id=info.proteus_id if info else None,
        stable_id=info.stable_id if info else None,
        tag=data.get("tag") or (info.tag if info else None),
        drawing_no=STATE["drawing"].drawing_no if (info or edge) else None,
        method_detail=data.get("method_detail", {}),
        reason=data.get("reason", ""),
        confidence=data.get("confidence", "medium"),
        field_verified=bool(data.get("field_verified")),
        resolves_issue=data.get("resolves_issue"),
    )


@app.post("/api/point")
def add_point():
    p = _plan().add_point(_point_from_json(request.get_json(force=True)))
    return jsonify({"ok": True, "point_id": p.point_id})


@app.patch("/api/point/<point_id>")
def update_point(point_id: str):
    data = request.get_json(force=True)
    allowed = {k: v for k, v in data.items() if k in (
        "method", "method_detail", "reason", "confidence", "field_verified",
        "node_uuid", "extra_nodes", "edge", "tag", "resolves_issue")}
    if "edge" in allowed and allowed["edge"]:
        allowed["edge"] = tuple(allowed["edge"])
    if "method" in allowed:
        spec = STATE["rules"].method(allowed["method"]) or {}
        allowed["domain"] = spec.get("domain", "process")
    if "node_uuid" in allowed:
        # 挪动位置必须连带更新持久化用的 stable_id/proteus_id/tag/drawing_no——
        # node_uuid 每次加载都会变，存盘和重载全靠它们（§2.4）。只改 node_uuid
        # 会导致保存再载入时又解析回旧对象。
        info = STATE["topo"].nodes.get(allowed["node_uuid"]) if allowed["node_uuid"] else None
        allowed["proteus_id"] = info.proteus_id if info else None
        allowed["stable_id"] = info.stable_id if info else None
        allowed["tag"] = info.tag if info else None
        allowed["drawing_no"] = STATE["drawing"].drawing_no if info else None
        allowed["component_type"] = info.dexpi_class if info else ""
    _plan().update_point(point_id, **allowed)
    return jsonify({"ok": True})


@app.delete("/api/point/<point_id>")
def delete_point(point_id: str):
    _plan().remove_point(point_id)
    return jsonify({"ok": True})


@app.post("/api/release")
def set_release_detail():
    """填写能量释放确认（泄压、置换、验电……）的某一项。"""
    data = request.get_json(force=True)
    step_id, key = data.get("step_id"), data.get("key")
    if step_id not in STATE["rules"].energy_release_steps:
        return jsonify({"ok": False, "error": f"未知的确认步骤 {step_id}"}), 400
    _plan().release_detail.setdefault(step_id, {})[key] = data.get("value", "")
    return jsonify({"ok": True})


@app.post("/api/boundary-qra")
def set_boundary_qra():
    """填写某条能量源边界的 QRA 基线评估输入（介质类别/管径/压力/位置因子）。

    比 work_type 精确——风险是按能量源、管线算的，不是按"这次作业算哪种类型"
    一刀切。规则集没有 qra_matrix 时照样接受输入，只是查不出结果（前端会看到
    resolved:false），不在这一层强行拒绝。
    """
    data = request.get_json(force=True)
    boundary_id, key = data.get("boundary_id"), data.get("key")
    if not boundary_id or not key:
        return jsonify({"ok": False, "error": "缺 boundary_id 或 key"}), 400
    plan = _plan()
    if not any(b.boundary_id == boundary_id for b in plan.boundaries):
        return jsonify({"ok": False, "error": f"没有边界 {boundary_id}"}), 400
    plan.boundary_qra.setdefault(boundary_id, {})[key] = data.get("value", "")
    return jsonify({"ok": True})


@app.post("/api/work-type")
def change_work_type():
    """作业类型决定本方案要求的最低隔离等级（进罐/动火要 I 级）。"""
    work_type = request.get_json(force=True).get("work_type") or None
    if work_type is not None and work_type not in STATE["rules"].work_types:
        return jsonify({"ok": False, "error": f"未知的作业类型 {work_type}"}), 400
    _plan().work_type = work_type
    return jsonify({"ok": True, "requirement": _plan().category_requirement()})


@app.post("/api/scope")
def change_scope():
    data = request.get_json(force=True)
    try:
        set_scope(data.get("tags") or data["tag"])
    except KeyError as exc:
        return jsonify({"ok": False, "error": str(exc.args[0])}), 400
    return jsonify({"ok": True, "scope_tags": STATE["scope_tags"]})


@app.post("/api/rules")
def change_rules():
    set_rules(request.get_json(force=True)["file"])
    return jsonify({"ok": True})


@app.post("/api/drawing")
def upload_drawing():
    """上传 DEXPI/Proteus XML（可连带配套 SVG）。图纸不再写死 C01。

    换图＝换一张图的方案，当前方案一定丢——前端会先确认。解析不了的图要
    明确说解析不了，不能留下一个空图
    让人以为"这张图没有能量源"。

    只传 XML 也能算隔离（拓扑不靠 SVG），但出不了标注图——本模块不渲染
    图形，底图必须来自 CAE 导出的 SVG，跟 XML 文件名主干（stem）必须一致
    才认得到。
    """
    file = request.files.get("file")
    if not file or not file.filename:
        return jsonify({"ok": False, "error": "没有收到文件"}), 400
    if not file.filename.lower().endswith(".xml"):
        return jsonify({"ok": False, "error": "只接受 DEXPI/Proteus XML"}), 400

    safe = re.sub(r"[^\w一-鿿 .\-]", "", Path(file.filename).name)[:120]
    target = OUT / "drawings" / safe
    target.parent.mkdir(parents=True, exist_ok=True)
    file.save(target)

    svg_file = request.files.get("svg")
    if svg_file and svg_file.filename:
        svg_file.save(target.with_suffix(".svg"))

    # link＝把它作为邻图并入拓扑（跨页匹配），replace＝换成主图
    link = request.form.get("mode") == "link"
    previous = {k: STATE.get(k) for k in ("drawing", "topo", "plan", "extra_drawings",
                                          "drawing_file", "drawing_name", "scope_tags")}
    try:
        loaded = load_drawing(target, target.stem.split("-")[0])
        if link:
            extra = list(STATE.get("extra_drawings") or []) + [loaded]
            topo = Topology(STATE["drawing"], STATE["rules"], extra_drawings=extra)
            STATE.update(topo=topo, extra_drawings=extra)
            set_scope(STATE["scope_tags"])        # 范围不变，只是拓扑变大了
        else:
            topo = Topology(loaded, STATE["rules"])
            STATE.update(drawing=loaded, topo=topo, extra_drawings=[],
                         drawing_file=str(target), drawing_name=target.name,
                         plan_name=None, scope_fallback=None, scope_tags=None)
            choices = scope_choices()
            if not choices:
                raise DrawingNotSupported(
                    f"{loaded.drawing_no} 上没有可作检修范围的设备"
                    "（泵、罐、塔、换热器等），无法编制隔离方案")
            set_scope(choices[0]["tag"])
    except (DrawingNotSupported, KeyError, ValueError, ET.ParseError) as exc:
        STATE.update(previous)          # 换图失败就退回原来那张，别留半个状态
        return jsonify({"ok": False, "error": str(getattr(exc, "args", [exc])[0])}), 400

    topo = STATE["topo"]
    return jsonify({"ok": True, "drawing_no": STATE["drawing"].drawing_no,
                    "linked": link, "scope_tags": STATE["scope_tags"],
                    "nodes": topo.graph.number_of_nodes(),
                    "edges": topo.graph.number_of_edges(),
                    "cross_page_matched": len(topo.off_page_matched),
                    "cross_page_unmatched": len(topo.off_page_unmatched),
                    "has_svg": bool(loaded.svg_path)})


@app.post("/api/adopt/<int:index>")
def adopt(index: int):
    _plan().adopt_alternative(index)
    return jsonify({"ok": True})


@app.post("/api/save")
def save_plan():
    name = (request.get_json(silent=True) or {}).get("name") or STATE.get("plan_name")
    if not name:
        return jsonify({"ok": False, "error": "请先给方案起个名字"}), 400
    try:
        path = _plan_path(name)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    path.parent.mkdir(parents=True, exist_ok=True)
    _plan().save(path)
    STATE["plan_name"] = path.stem
    return jsonify({"ok": True, "name": path.stem, "file": str(path)})


@app.post("/api/load")
def load_plan():
    name = (request.get_json(silent=True) or {}).get("name")
    if not name:
        return jsonify({"ok": False, "error": "请指定要载入的方案"}), 400
    try:
        path = _plan_path(name)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    if not path.exists():
        return jsonify({"ok": False, "error": f"方案「{name}」不存在"}), 404
    STATE["plan"] = Plan.load(path, STATE["topo"], STATE["rules"])
    STATE["plan_name"] = path.stem
    return jsonify({"ok": True, "warnings": STATE["plan"].load_warnings})


@app.get("/api/export.zip")
def export_zip():
    """把导出打成一个 zip 交给浏览器下载。

    以前"导出"只把文件写到服务器的 out/ 目录——本机跑还要自己去翻，
    换成域名访问根本拿不到文件。这里改成真正的下载：图 + 清单 + JSON
    一次性打包，文件名带方案名和日期。
    """
    plan = _plan()
    comp = plan.completeness()
    unresolved = plan.unresolved_issues()
    blocking = comp["design_blocking_count"] or len(unresolved)
    force = request.args.get("force") == "1"
    if blocking and not force:
        return jsonify({
            "ok": False,
            "error": f"方案有 {comp['design_blocking_count']} 项设计阶段阻断、"
                     f"{len(unresolved)} 条未解决边界，不能作为正式隔离清单/标注图导出。"
                     "确认要导出未完成方案请传 force=1",
            "design_blocking_count": comp["design_blocking_count"],
            "unresolved_issue_count": len(unresolved),
        }), 409

    import tempfile
    # 载了邻图时，落在邻图上的点画不到主图上——每张有隔离点的图纸单独出一页，
    # 不然那些点就只在清单里看得见，图上现场对不上号
    pages = pages_with_content(plan)
    lang = "en" if request.args.get("lang") == "en" else "zh"     # words on the drawing
    buf = io.BytesIO()
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        json_path = plan.save(tmp / "plan.json")
        xlsx_path = write_xlsx(plan, tmp / "x.xlsx")
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.write(json_path, "方案.json")
            zf.write(xlsx_path, "隔离清单.xlsx")
            for page in pages:
                suffix = f"-{page}" if len(pages) > 1 else ""
                pdf_path = write_pdf(plan, tmp / f"{page}.pdf", drawing_no=page, lang=lang)
                zf.write(pdf_path, f"标注图{suffix}.pdf")
                zf.writestr(f"标注图{suffix}.svg", build_svg(plan, drawing_no=page, lang=lang))
    buf.seek(0)

    try:
        name = _safe_name(plan.title or plan.plan_id, maxlen=40)
    except ValueError:
        name = plan.plan_id
    filename = f"{name}-{date.today().isoformat()}.zip"
    return send_file(buf, mimetype="application/zip", as_attachment=True,
                     download_name=filename)


if __name__ == "__main__":
    boot()
    app.run(port=5173, debug=False)
