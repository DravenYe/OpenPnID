"""What goes to the process engineer who checks a rebuilt sheet.

They will not have this tool, and should not need it. So the package is what any
office has the means to open: the sheet alone as DWG and PDF, the same sheet
with every object and stretch of pipe numbered, and a workbook to answer in.
The filled workbook comes back and becomes the sheet's standard answers.

Nothing in it is sent anywhere from here.
"""
from __future__ import annotations

import shutil
import subprocess
import zipfile
from pathlib import Path

import ezdxf
from ezdxf import bbox as dxf_bbox
from ezdxf.addons import Importer
from ezdxf.addons.drawing import Frontend, RenderContext, layout, pymupdf
from ezdxf.addons.drawing.config import BackgroundPolicy, ColorPolicy, Configuration
from ezdxf.math import BoundingBox2d
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

from . import cad_truth
from .cad_import import _read
from .cad_review import KINDS, Review

MARGIN = (25.0, 15.0, 15.0, 15.0)    # left, bottom, right, top: out to the trim line
HEAD = PatternFill("solid", fgColor="DDE4EA")
ANSWER = PatternFill("solid", fgColor="FFF6D6")


def _spot(e):
    kind = e.dxftype()
    if kind in ("INSERT", "TEXT", "MTEXT", "ATTDEF"):
        return e.dxf.insert
    if kind == "LINE":
        return e.dxf.start
    if kind in ("ARC", "CIRCLE", "ELLIPSE"):
        return e.dxf.center
    if kind == "LWPOLYLINE":
        points = e.get_points()
        return points[0][:2] if points else None
    if kind == "SOLID":
        return e.dxf.vtx0
    if kind == "POINT":
        return e.dxf.location
    if kind == "SPLINE":
        points = e.control_points or e.fit_points
        return points[0] if len(points) else None
    if kind == "HATCH":
        for path in e.paths:
            vertices = getattr(path, "vertices", None)
            if vertices:
                return vertices[0][:2]
            edges = getattr(path, "edges", None)
            if edges:
                return getattr(edges[0], "start", None) or getattr(edges[0], "center", None)
    return None


def sheet_only(source: Path, window: list[float], target: Path) -> tuple[Path, list[float]]:
    """One sheet out of a set: its entities in a file of their own, with the
    blocks, layers and line styles they use. Coordinates stay as they were, so a
    reference made on the set still finds its place."""
    doc = _read(source)
    box = [window[0] - MARGIN[0], window[1] - MARGIN[1], window[2] + MARGIN[2], window[3] + MARGIN[3]]
    keep = []
    for e in doc.modelspace():
        at = _spot(e)
        if at is not None and box[0] <= at[0] <= box[2] and box[1] <= at[1] <= box[3]:
            keep.append(e)
    out = ezdxf.new(dxfversion=doc.dxfversion, setup=False)
    # Chinese stays Chinese in the file. Under the default code page it is saved
    # as \\U+ escapes, and a converter or viewer may show those as they are.
    out.header["$DWGCODEPAGE"] = "ANSI_936"
    out.encoding = "gbk"
    importer = Importer(doc, out)
    importer.import_entities(keep)
    importer.finalize()
    out.saveas(target)
    return target, box


def to_dwg(dxf: Path, target: Path) -> Path | None:
    """DWG needs a converter on this machine. Without one the DXF goes instead."""
    tool = shutil.which("dxf2dwg")
    if tool is None:
        return None
    subprocess.run([tool, "-y", "--as", "r2000", "-o", str(target), str(dxf)],
                   capture_output=True, timeout=300, check=False)
    return target if target.exists() and target.stat().st_size else None


def to_pdf(dxf: Path, target: Path, box: list[float]) -> Path:
    """The page is the sheet, at 1:1, black on white."""
    doc = ezdxf.readfile(dxf)
    backend = pymupdf.PyMuPdfBackend()
    config = Configuration(background_policy=BackgroundPolicy.WHITE,
                           color_policy=ColorPolicy.BLACK)
    Frontend(RenderContext(doc), backend, config=config).draw_layout(doc.modelspace())
    width, height = box[2] - box[0], box[3] - box[1]
    page = layout.Page(width, height, layout.Units.mm, layout.Margins.all(0))
    # The box, not whatever the content reaches: the numbers on the marked-up
    # copy are placed by this box, and a page fitted to the content moves them.
    area = BoundingBox2d([(box[0], box[1]), (box[2], box[3])])
    target.write_bytes(backend.get_pdf_bytes(page, settings=layout.Settings(fit_page=True),
                                             render_box=area))
    return target


def numbered(review: Review) -> tuple[list[dict], list[dict]]:
    """Objects and stretches with the numbers the package uses throughout."""
    groups = cad_truth.pipe_groups(review.drawing)
    found = cad_truth.detections(review.drawing)
    found.sort(key=lambda d: (-d["at"][1], d["at"][0]))
    for n, d in enumerate(found, 1):
        d["no"] = f"N{n}"
    return found, groups


def annotate(plain: Path, target: Path, box: list[float], window: list[float], review: Review,
             found: list[dict], groups: list[dict]) -> Path:
    """The same sheet with the workbook's numbers on it, in colour over black."""
    import pymupdf as fitz

    pdf = fitz.open(plain)
    page = pdf[0]
    scale = page.rect.width / (box[2] - box[0])
    routes = {p.id: p for p in review.drawing.pipes}

    def spot(at) -> "fitz.Point":
        return fitz.Point((at[0] + window[0] - box[0]) * scale,
                          page.rect.height - (at[1] + window[1] - box[1]) * scale)

    red, blue = (0.82, 0.1, 0.1), (0.05, 0.3, 0.8)
    size = 1.9 * scale * 1.3
    for g in groups:
        route = max((routes[k].route_points or [] for k in g["pipes"]), key=len, default=[])
        longest = max(zip(route, route[1:]), default=None,
                      key=lambda ab: abs(ab[0][0] - ab[1][0]) + abs(ab[0][1] - ab[1][1]))
        if longest:
            mid = ((longest[0][0] + longest[1][0]) / 2, (longest[0][1] + longest[1][1]) / 2)
            page.insert_text(spot(mid) + (1, -2), g["no"], fontsize=size, color=blue)
    for d in found:
        p = spot(d["at"])
        page.draw_circle(p, 2.2 * scale, color=red, width=0.5)
        page.insert_text(p + (2.4 * scale, -1.2 * scale), d["no"], fontsize=size, color=red)
    pdf.save(target)
    return target


def _sheet(book, title: str, heads: list[str], widths: list[int]):
    ws = book.create_sheet(title)
    ws.append(heads)
    for n, (cell, width) in enumerate(zip(ws[1], widths)):
        cell.font = Font(bold=True)
        cell.fill = HEAD
        ws.column_dimensions[cell.column_letter].width = width
    ws.freeze_panes = "A2"
    return ws


def _answers(ws, column: str, rows: int) -> None:
    rule = DataValidation(type="list", formula1='"对,错"', allow_blank=True)
    ws.add_data_validation(rule)
    rule.add(f"{column}2:{column}{max(rows + 1, 2)}")
    for row in range(2, rows + 2):
        ws[f"{column}{row}"].fill = ANSWER


def workbook(review: Review, found: list[dict], groups: list[dict], target: Path, title: str) -> Path:
    book = Workbook()
    intro = book.active
    intro.title = "说明"
    names = cad_truth.TYPES
    by_id = {}
    for d in found:
        by_id[(d["type"], round(d["at"][0]), round(d["at"][1]))] = d["no"]

    def label(m) -> str:
        no = by_id.get((m["type"], round(m["at"][0]), round(m["at"][1])), "?")
        return f"{no} {names[m['type']]}" + (f" {m['tag']}" if m["tag"] else "")

    for line in (
        f"{title}：工具重建结果的人工核对",
        "",
        "这份表用来判断工具把 CAD 图读对了多少。工具是从线和文字推出来的，这里的内容都可能有错。",
        "请对照两份 PDF 填黄色的格子：原图，以及标了编号的标注图。红色 N 是对象，蓝色 G 是管线段。",
        "",
        "1. 符号：这个编号标的东西，类型对吗？不对就填“错”，并写实际是什么。",
        "2. 管线连接：一段管线是一段连续的管子（含 T 接），到阀门、设备等对象为止。这段连的对象都对吗？",
        "   多连了或连错了填“错”，并写明。只缺连接时这里填“对”，缺的写到“漏掉的连接”。",
        "3. 漏掉的符号、漏掉的连接：工具没认出的，请补在这两页。",
        "4. 待确认问题、预演回答：供参考，也欢迎指出不对的地方。预演回答不是人工确认的。",
        "5. 工艺条件：从原则流程图读的工艺值，不是设计值。",
        "",
        "跨图的管线到跨图框为止，这里不看另一张图。阀门多数没有位号，这是图上本来没有。",
        "拿不准的留空，并在说明栏写一句。留空的项不计入准确率。",
        "",
        "核对人：",
        "用时（大约几小时）：",
        "其他意见：",
    ):
        intro.append([line])
    intro.column_dimensions["A"].width = 100
    intro["A1"].font = Font(bold=True, size=13)

    ws = _sheet(book, "符号", ["编号", "类型", "位号", "X", "Y", "对/错", "实际是什么", "key"],
                [8, 12, 22, 8, 8, 8, 30, 4])
    for d in found:
        ws.append([d["no"], names[d["type"]], d["tag"] or "", d["at"][0], d["at"][1], None, None,
                   f"{d['type']}|{d['at'][0]}|{d['at'][1]}"])
    _answers(ws, "F", len(found))
    ws.column_dimensions["H"].hidden = True

    ws = _sheet(book, "管线连接", ["段号", "连接的对象", "管线号", "介质", "线头数", "对/错", "说明", "key"],
                [7, 70, 24, 22, 7, 8, 40, 4])
    rows = [g for g in groups if len(g["members"]) >= 2]
    for g in rows:
        ws.append([g["no"], "、".join(label(m) for m in g["members"]), "、".join(g["lines"]),
                   "、".join(g["fluids"]), g["ends"], None, None, g["key"]])
        ws.cell(ws.max_row, 2).alignment = Alignment(wrap_text=True, vertical="top")
    _answers(ws, "F", len(rows))
    ws.column_dimensions["H"].hidden = True

    ws = _sheet(book, "只接一个对象的管线", ["段号", "接的对象", "管线号", "线头数", "说明"], [7, 40, 24, 7, 50])
    for g in groups:
        if len(g["members"]) < 2:
            ws.append([g["no"], "、".join(label(m) for m in g["members"]) or "（没有接对象）",
                       "、".join(g["lines"]), g["ends"], None])

    ws = _sheet(book, "漏掉的连接", ["对象 A 的编号", "对象 B 的编号", "说明"], [16, 16, 60])
    ws = _sheet(book, "漏掉的符号", ["类型", "位号", "在图上的位置", "说明"], [14, 20, 30, 50])

    rep = review.report
    ws = _sheet(book, "待确认问题", ["类别", "内容", "位置"], [24, 70, 16])
    for r in rep.review:
        group, name = KINDS.get(r["kind"], ("name", r["kind"]))
        if group == "link":
            ws.append([name, r["detail"], r["ref"].split("@")[-1]])

    ws = _sheet(book, "预演回答", ["项目", "位置或对象", "回答"], [18, 30, 40])
    for g in review.given():
        ws.append([g["key"], str(g["ref"]), str(g["value"] if g["value"] is not None else "")])

    ws = _sheet(book, "工艺条件", ["跨图框", "压力 MPa(abs)", "温度 ℃", "流量", "流程图上的文字"], [24, 14, 10, 10, 40])
    for tag, c in review.drawing.process_conditions.items():
        ws.append([tag, c.get("pressure"), c.get("temperature"), c.get("flow"), c.get("label")])
    book.save(target)
    return target


def guide(target: Path, title: str, found: list[dict], groups: list[dict],
          questions: list[str], files: dict[str, str]) -> Path:
    """The one page an engineer reads first: why, what to look at, what to do,
    what to send back. They have not seen this tool and owe it no time."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    body = ParagraphStyle("body", fontName="STSong-Light", fontSize=10.5, leading=16,
                          wordWrap="CJK")
    head = ParagraphStyle("head", parent=body, fontSize=12.5, leading=20, spaceBefore=8)
    big = ParagraphStyle("big", parent=body, fontSize=16, leading=24)
    item = ParagraphStyle("item", parent=body, leftIndent=12, firstLineIndent=-12)
    joined = len([g for g in groups if len(g["members"]) >= 2])
    flow = [Paragraph(f"{title}核对说明", big), Spacer(1, 4),
            Paragraph("这张 P&amp;ID 只有 CAD 线条，没有数据。我们的工具把它读成了结构化的数据：图上有哪些阀门、"
                      "设备，谁和谁相连。想请您判断它读对了多少。您的结论是这次验证的标准答案。", body),
            Paragraph("您要看什么", head)]
    flow += [Paragraph(f"· {name}：{what}", item) for name, what in files.items()]
    flow += [Paragraph("您要做什么", head)]
    for n, step in enumerate((
            f"打开标注图，红色 N 是工具认出的对象（{len(found)} 个），蓝色 G 是管线段。PDF 可以放大看。",
            "在核对表“符号”页，逐行看这个编号标的东西类型对不对，填“对”或“错”，错的写实际是什么。",
            f"在“管线连接”页，逐行看这一段管线连的对象对不对（{joined} 段）。一段管线指连续的管子，含 T 接，"
            "到阀门、设备等对象为止。多连或连错填“错”，并写明。",
            "工具漏掉的，补到“漏掉的符号”和“漏掉的连接”两页。",
            "回答下面的几个具体问题，写在“说明”页末尾或邮件里。"), 1):
        flow.append(Paragraph(f"{n}. {step}", item))
    if questions:
        flow.append(Paragraph("需要您判断的地方", head))
        flow += [Paragraph(f"· {q}", item) for q in questions]
    flow += [Paragraph("不用做的", head),
             Paragraph("· 不用看别的图，跨图的管线到跨图框为止。", item),
             Paragraph("· 不用补阀门位号和管线号，这一轮只看读得对不对。缺的那些图上本来就没有，或者要靠管道表、阀门表。", item),
             Paragraph("· 不用审隔离方案，等连接确认后再请您看。", item),
             Paragraph("· 拿不准的留空，写一句就行，留空的项不计入结果。", item),
             Paragraph("交回什么", head),
             Paragraph("把填好的核对表发回来，并告诉我们大约用了多长时间。这个时间很重要："
                       "我们要比较这样核对和人工重画一张图，哪个更省事。", body),
             Paragraph("请注意：表里的内容是工具推出来的，部分回答由模型预填，都没有经过人工确认，请不要当作结论。", body)]
    SimpleDocTemplate(str(target), pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm,
                      topMargin=16 * mm, bottomMargin=14 * mm, title=f"{title}核对说明").build(flow)
    return target


def read_back(path: Path, review: Review) -> dict:
    """A filled workbook, as this sheet's standard answers."""
    book = load_workbook(path)
    truth = review.truth()
    numbers = {}
    for row in book["符号"].iter_rows(min_row=2, values_only=True):
        no, verdict, key = row[0], row[5], row[7]
        if not key:
            continue
        kind, x, y = key.split("|")
        at = [float(x), float(y)]
        numbers[no] = at
        if verdict == "对":
            cad_truth.mark(truth, "right", at, kind)
        elif verdict == "错":
            cad_truth.mark(truth, "wrong", at, kind)
    said = truth.setdefault("groups", {})
    for row in book["管线连接"].iter_rows(min_row=2, values_only=True):
        if row[7] and row[5] in ("对", "错"):
            said[row[7]] = "right" if row[5] == "对" else "wrong"
    missing = truth.setdefault("missing", [])
    for row in book["漏掉的连接"].iter_rows(min_row=2, values_only=True):
        if row[0] and row[1]:
            missing.append([str(row[0]).strip(), str(row[1]).strip(), row[2] or ""])
    review.write_truth(truth)
    return review.truth_state()


def _whole(review: Review) -> list[float]:
    """A file of one sheet needs no window: the same box the rebuild measured from."""
    msp = _read(review.source).modelspace()
    frame = [e for e in msp if e.dxf.layer in review.mapping.frame_layers]
    box = dxf_bbox.extents(frame or msp)
    return [box.extmin.x, box.extmin.y, box.extmax.x, box.extmax.y]


FILES = {
    "标注图.pdf": "主要看这份，图上标了编号",
    "原图.pdf": "原图，1:1，没有标记",
    "原图.dwg": "原图，要在 CAD 里看时用；打不开就用同名的 DXF",
    "核对表.xlsx": "要填的表，黄色格子是要填的",
    "重建结果.dexpi.xml": "工具的输出，给您参考，可以不看",
}


def build(review: Review, out: Path, name: str, questions: list[str] | None = None) -> Path:
    """Everything for one sheet, in a folder and a zip of it."""
    out.mkdir(parents=True, exist_ok=True)
    window = review.mapping.window or _whole(review)
    dxf, box = sheet_only(review.source, window, out / f"{name}-原图.dxf")
    to_dwg(dxf, out / f"{name}-原图.dwg")
    plain = to_pdf(dxf, out / f"{name}-原图.pdf", box)
    found, groups = numbered(review)
    annotate(plain, out / f"{name}-标注图.pdf", box, window, review, found, groups)
    workbook(review, found, groups, out / f"{name}-核对表.xlsx", name)
    guide(out / f"{name}-先看这个.pdf", name, found, groups, questions or [],
          {f"{name}-{k}": v for k, v in FILES.items()})
    from .dexpi_xml_write import write
    write(review.drawing, out / f"{name}-重建结果.dexpi.xml")
    archive = out.with_suffix(".zip")
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(out.iterdir()):
            z.write(f, f"{name}/{f.name}")
    return archive
