"""在原图 SVG 上叠加隔离标记，并导出 PDF。

图和清单必须从同一份方案渲染（项目说明 §6 第一阶段第 4 步），
所以这里只接受 Plan，不接受另外一份标记列表。
"""
from __future__ import annotations

import re
import tempfile
from pathlib import Path

from .plan import Plan

# 措施类别 -> 标记颜色
COLORS = {
    "process": "#d81e2c",
    "electrical": "#1256c4",
}
UNCOVERED = "#e08a00"

# 给"图例""不落图措施表"这类我们自己加的中文文字用的字体名。浏览器看 SVG 时
# 会顺着 fallback 链找到系统字体，正常显示；导出 PDF 时 svglib 只认注册过的
# 名字——找不到系统 CJK 字体就退回默认字体，中文会挤在一起，但不会报错崩溃。
CJK_FONT = "EIP-CJK"
BADGE_DX = 6.5      # 点号牌放在位号右边，位号居中写在阀上方，不能被盖住
CJK_FONT_STACK = f'{CJK_FONT},PingFang SC,Microsoft YaHei,sans-serif'
_CJK_FONT_CANDIDATES = [
    "/System/Library/Fonts/STHeiti Light.ttc",
    "/System/Library/Fonts/Supplemental/Songti.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJKsc-Regular.otf",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "C:/Windows/Fonts/msyh.ttc",
]
_cjk_font_ready: bool | None = None


def _ensure_cjk_font() -> bool:
    """给 PDF 导出注册一个能显示中文的字体。找不到就算了，不阻断导出。"""
    global _cjk_font_ready
    if _cjk_font_ready is not None:
        return _cjk_font_ready
    from svglib.svglib import register_font
    _cjk_font_ready = False
    for path in _CJK_FONT_CANDIDATES:
        if not Path(path).exists():
            continue
        try:
            _, ok = register_font(CJK_FONT, font_path=path)
        except Exception:
            continue
        if ok:
            _cjk_font_ready = True
            break
    return _cjk_font_ready


def _esc(s) -> str:
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def _hit_layer(plan: Plan, lang: str = "zh") -> str:
    """透明热区层，供编辑界面点图选点。

    管段热区在下、对象热区在上——两者重叠时优先命中对象（阀门比管段更常被选）。
    """
    topo = plan.topo
    iso = topo.isolatable_nodes()
    out = ['<g id="eip-hit">']
    for a, b in topo.graph.edges():
        na, nb = topo.nodes.get(a), topo.nodes.get(b)
        if not (na and nb and na.xy_svg and nb.xy_svg):
            continue
        out.append(
            f'<line class="eip-hit" data-kind="edge" data-edge="{_esc(a)}|{_esc(b)}" '
            f'x1="{na.xy_svg[0]:.2f}" y1="{na.xy_svg[1]:.2f}" '
            f'x2="{nb.xy_svg[0]:.2f}" y2="{nb.xy_svg[1]:.2f}" '
            f'stroke="transparent" stroke-width="3.2">'
            f'<title>{_w("管段", lang)} {_esc(na.label())} — {_esc(nb.label())}</title></line>')
    for u, n in topo.nodes.items():
        if not n.xy_svg:
            continue
        note = _w("可作隔离点", lang) if u in iso else n.dexpi_class
        out.append(
            f'<circle class="eip-hit" data-kind="node" data-uuid="{_esc(u)}" '
            f'data-isolatable="{1 if u in iso else 0}" '
            f'cx="{n.xy_svg[0]:.2f}" cy="{n.xy_svg[1]:.2f}" r="5.5" fill="transparent">'
            f'<title>{_esc(n.label())} · {_esc(note)}</title></circle>')
    out.append("</g>")
    return "\n".join(out)


def _marker_xy(plan: Plan, point, drawing_no: str) -> tuple[float, float] | None:
    """这个点在 `drawing_no` 这张图上的坐标；不在这张图上就返回 None。

    邻图上的对象有自己的 xy_svg（在它自己的坐标系里），但那是另一张图纸的
    坐标空间，直接叠到本页图上画出来的位置是错的、会误导现场——之前就是
    这么干的。落不到当前页的点只进"不落图措施"表，不瞎画。
    """
    node = plan.topo.nodes.get(point.node_uuid) if point.node_uuid else None
    if node:
        return node.xy_svg if node.drawing_no == drawing_no else None
    if point.edge:
        a = plan.topo.nodes.get(point.edge[0])
        b = plan.topo.nodes.get(point.edge[1])
        if (a and b and a.xy_svg and b.xy_svg
                and a.drawing_no == drawing_no and b.drawing_no == drawing_no):
            return ((a.xy_svg[0] + b.xy_svg[0]) / 2,
                    (a.xy_svg[1] + b.xy_svg[1]) / 2)
    return None


def _point_page(plan: Plan, point) -> str | None:
    """这个点落在哪张图纸上；不落在任何图上（如电气点）返回 None。"""
    node = plan.topo.nodes.get(point.node_uuid) if point.node_uuid else None
    if node:
        return node.drawing_no
    if point.edge:
        a = plan.topo.nodes.get(point.edge[0])
        if a:
            return a.drawing_no
    return None


# What the overlay itself writes on the drawing, in English for an English page
# or export. The drawing underneath is the customer's and is never translated.
WORDS_EN = {
    "工艺隔离点": "Process isolation point",
    "电气隔离点": "Electrical isolation point",
    "虚线＝冗余/重复/未切断（非必需）": "Dashed = redundant / duplicate / not cutting (not required)",
    "圆圈加横杠＝盲板类（落在管段上）": "Circle with bar = blind type (on a pipe segment)",
    "橙色虚线框＝该能量源仍未隔离": "Orange dashed box = energy source not yet isolated",
    "不落在本页图上的措施": "Measures not on this sheet",
    "不落在图上（如电气隔离）": "not on the drawing (e.g. electrical)",
    "坐标缺失": "no coordinates",
    "未隔离": "Not isolated",
    "管段": "Pipe segment",
    "可作隔离点": "can be an isolation point",
}


def _w(text: str, lang: str) -> str:
    return WORDS_EN.get(text, text) if lang == "en" else text


def _legend(x: float, y: float, lang: str = "zh") -> list[str]:
    """图例：红=工艺、蓝=电气，实线=必需、虚线=冗余等，橙框=未隔离。"""
    rows = [
        ("circle", COLORS["process"], _w("工艺隔离点", lang)),
        ("circle", COLORS["electrical"], _w("电气隔离点", lang)),
        ("dash", "#888", _w("虚线＝冗余/重复/未切断（非必需）", lang)),
        ("bar", "#888", _w("圆圈加横杠＝盲板类（落在管段上）", lang)),
        ("box", UNCOVERED, _w("橙色虚线框＝该能量源仍未隔离", lang)),
    ]
    out = [f'<g font-family="{CJK_FONT_STACK}" font-size="3.4">',
           f'<rect x="{x-2:.1f}" y="{y-5:.1f}" width="62" height="{6*len(rows)+4:.1f}" '
           f'fill="#fff" fill-opacity="0.92" stroke="#999" stroke-width="0.3"/>']
    for i, (kind, color, label) in enumerate(rows):
        ly = y + i * 6
        if kind == "circle":
            out.append(f'<circle cx="{x+3:.1f}" cy="{ly:.1f}" r="2.2" fill="none" '
                       f'stroke="{color}" stroke-width="0.8"/>')
        elif kind == "dash":
            out.append(f'<circle cx="{x+3:.1f}" cy="{ly:.1f}" r="2.2" fill="none" '
                       f'stroke="{color}" stroke-width="0.8" stroke-dasharray="1,0.8"/>')
        elif kind == "bar":
            out.append(f'<circle cx="{x+3:.1f}" cy="{ly:.1f}" r="2.2" fill="none" '
                       f'stroke="{color}" stroke-width="0.8"/>'
                       f'<line x1="{x+1.5:.1f}" y1="{ly:.1f}" x2="{x+4.5:.1f}" y2="{ly:.1f}" '
                       f'stroke="{color}" stroke-width="0.9"/>')
        elif kind == "box":
            out.append(f'<rect x="{x+1.2:.1f}" y="{ly-2.2:.1f}" width="4.4" height="4.4" '
                       f'fill="none" stroke="{color}" stroke-width="0.6" stroke-dasharray="1,0.6"/>')
        out.append(f'<text x="{x+8:.1f}" y="{ly+1.2:.1f}">{_esc(label)}</text>')
    out.append("</g>")
    return out


def _off_page_table(x: float, y: float, rows: list[tuple[str, str, str]],
                    lang: str = "zh") -> list[str]:
    """不落在本页图上的措施——电气点、以及邻图上的点。清单有、图上没有，
    不写出来现场会以为漏了。"""
    if not rows:
        return []
    lh = 5.2
    out = [f'<g font-family="{CJK_FONT_STACK}" font-size="3.2">',
           f'<rect x="{x-2:.1f}" y="{y-5:.1f}" width="88" height="{lh*(len(rows)+1)+4:.1f}" '
           f'fill="#fff" fill-opacity="0.92" stroke="#999" stroke-width="0.3"/>',
           f'<text x="{x:.1f}" y="{y:.1f}" font-weight="bold">{_w("不落在本页图上的措施", lang)}</text>']
    for i, (pid, where, label) in enumerate(rows):
        ty = y + (i + 1) * lh
        out.append(f'<text x="{x:.1f}" y="{ty:.1f}">'
                   f'<tspan font-weight="bold">{_esc(pid)}</tspan> '
                   f'{_esc(where)}{": " if lang == "en" else "："}{_esc(label)}</text>')
    out.append("</g>")
    return out


def build_svg(plan: Plan, interactive: bool = False, drawing_no: str | None = None,
              lang: str = "zh") -> str:
    """在原图 SVG 上叠加隔离标记。

    interactive=True 时追加一层透明热区供界面点图选点；导出 PDF / 正式附图
    一律用 False——热区是交互用的，不该出现在给现场看的图上。

    drawing_no 指定画哪一张图（默认主图）；载了邻图之后，点可能落在邻图的
    对象上——那些点不画在这一页上（坐标空间不一样），进"不落图措施"表。
    """
    drawings = {d.drawing_no: d for d in plan.topo.drawings}
    drawing_no = drawing_no or plan.topo.drawing.drawing_no
    drawing = drawings.get(drawing_no, plan.topo.drawing)
    if not drawing.svg_path:
        raise FileNotFoundError(
            f"{drawing.drawing_no} 没有配套 SVG；本模块不渲染原图（§3），"
            "需由 CAE 导出 SVG 或另行实现渲染")
    svg = drawing.svg_path.read_text(encoding="utf-8")

    off_page: list[tuple[str, str, str]] = []
    parts = ['<g id="eip-overlay" font-family="Helvetica,Arial,sans-serif">']
    for p in plan.points:
        xy = _marker_xy(plan, p, drawing_no)
        if xy is None:
            page = _point_page(plan, p)
            if page and page != drawing_no:
                continue   # 属于别的图纸的页，在那一页会正常画出来，这页不用管
            method = (plan.rules.method(p.method) or {}).get("label", p.method)
            note = _w("不落在图上（如电气隔离）" if page is None else "坐标缺失", lang)
            off_page.append((p.point_id, note, method))
            continue
        x, y = xy
        color = COLORS.get(p.domain, COLORS["process"])
        dashed = "" if p.necessity == "required" else ' stroke-dasharray="1.5,1"'
        parts.append(f'<g class="eip-mark" data-point-id="{_esc(p.point_id)}">')
        parts.append(
            f'<circle cx="{x:.2f}" cy="{y:.2f}" r="5" fill="none" '
            f'stroke="{color}" stroke-width="0.9"{dashed}/>')
        if p.edge:  # 盲板画一道横杠，与阀门上锁区分
            parts.append(
                f'<line x1="{x-3.2:.2f}" y1="{y:.2f}" x2="{x+3.2:.2f}" y2="{y:.2f}" '
                f'stroke="{color}" stroke-width="1.6"/>')
        else:
            parts.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="0.7" fill="{color}"/>')
        # 用 point_id（如 DBS-01）而不是序号——图、清单、JSON 要能靠同一个点号对上号，
        # 序号 1、2、3 只在这张图里稳定，换一次编辑顺序就对不上清单了。
        label = p.point_id
        badge_w = 3.6 + 1.65 * len(label)
        parts.append(
            f'<rect x="{x+BADGE_DX:.2f}" y="{y-8.3:.2f}" width="{badge_w:.2f}" height="5.6" '
            f'rx="1.4" fill="{color}"/>')
        parts.append(
            f'<text x="{x+BADGE_DX+badge_w/2:.2f}" y="{y-4.5:.2f}" font-size="3.6" fill="#fff" '
            f'text-anchor="middle">{label}</text>')
        parts.append("</g>")

    # 未覆盖的边界：在能量源上打警示圈，不能只写在清单里
    for b in plan.boundaries:
        if b.covered:
            continue
        info = plan.topo.nodes.get(b.source_uuid)
        if not info or not info.xy_svg:
            continue
        x, y = info.xy_svg
        parts.append(
            f'<rect x="{x-7:.2f}" y="{y-7:.2f}" width="14" height="14" rx="2" '
            f'fill="none" stroke="{UNCOVERED}" stroke-width="1" stroke-dasharray="2,1.2"/>')
        parts.append(
            f'<text x="{x:.2f}" y="{y+12:.2f}" font-size="3.6" fill="{UNCOVERED}" '
            f'text-anchor="middle">{_w("未隔离", lang)} {b.boundary_id}</text>')

    # 图例和"不落图措施"表放在左下角——标记、圈、虚线都不解释自己是什么，
    # 现场拿到图纸不该还要打电话问
    page_h = drawing.extent[1]
    parts += _legend(4, page_h - 6 * 5 - 8, lang)
    parts += _off_page_table(70, page_h - 6 * 5 - 8, off_page, lang)

    parts.append("</g>")
    if interactive:
        parts.append(_hit_layer(plan, lang))
    return svg.replace("</svg>", "\n".join(parts) + "\n</svg>")


def write_svg(plan: Plan, path: str | Path, drawing_no: str | None = None,
              lang: str = "zh") -> Path:
    path = Path(path)
    path.write_text(build_svg(plan, drawing_no=drawing_no, lang=lang), encoding="utf-8")
    return path


def pages_with_content(plan: Plan) -> list[str]:
    """哪些图纸上真的有隔离点，值得单独导出一页。至少含主图。"""
    primary = plan.topo.drawing.drawing_no
    pages = {primary}
    for p in plan.points:
        page = _point_page(plan, p)
        if page:
            pages.add(page)
    order = [d.drawing_no for d in plan.topo.drawings]
    return [d for d in order if d in pages]


# A3 是 420x297 mm；svglib 按 96 dpi 把 SVG 单位当 px，需要放大回实际尺寸
MM_TO_PT = 72.0 / 25.4
SVGLIB_PX_TO_PT = 0.75
SCALE = MM_TO_PT / SVGLIB_PX_TO_PT   # 3.7795...


def _for_svglib(svg: str) -> str:
    """svglib 不读样式表，字体也不做回退：底图的文字若写着 Arial，中文就成了方块，
    粗体又会落到不带中文的字形上。PDF 里所有文字一律用中文字体。"""
    if not _cjk_font_ready:
        return svg
    svg = re.sub(r'\s(font-family|font-weight)="[^"]*"', "", svg)
    return svg.replace("<text ", f'<text font-family="{CJK_FONT}" ')


def write_pdf(plan: Plan, path: str | Path, drawing_no: str | None = None,
              lang: str = "zh") -> Path:
    from reportlab.graphics import renderPDF
    from svglib.svglib import svg2rlg

    _ensure_cjk_font()   # 找不到就算了，svglib 会退回默认字体，不阻断导出
    path = Path(path)
    tmp_svg = path.with_suffix(".svg")
    write_svg(plan, tmp_svg, drawing_no=drawing_no, lang=lang)
    with tempfile.TemporaryDirectory() as folder:
        for_pdf = Path(folder) / "plan.svg"
        for_pdf.write_text(_for_svglib(tmp_svg.read_text(encoding="utf-8")),
                           encoding="utf-8")
        drawing = svg2rlg(str(for_pdf))
    drawing.scale(SCALE, SCALE)
    drawing.width *= SCALE
    drawing.height *= SCALE
    renderPDF.drawToFile(drawing, str(path))
    return path
