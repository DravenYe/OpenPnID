"""OpenPnID command line.

    python -m openpnid export methanol -o out/          # all four formats
    python -m openpnid export pump --format dxf pdf
    python -m openpnid export methanol --format dwg     # needs ODA File Converter
    python -m openpnid symbols                          # legend sheet + coverage
    python -m openpnid diff rev1.xml rev2.xml           # what changed between revisions
    python -m openpnid serve

One drawing, four outputs, one geometry source:

    .xml  DEXPI / Proteus, with the <ShapeCatalogue> — the master
    .dxf  CAD, symbols as BLOCKs, DEXPI identity in XDATA
    .pdf  the issue/print copy, 1:1 in millimetres
    .svg  the screen and the web editor
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .demo import (distillation, methanol_transfer, pump_loop,
                   two_sheet_unit)

DEMOS = {"methanol": methanol_transfer, "pump": pump_loop,
         "distillation": distillation}
# `xml` is Proteus and `dexpi` is DEXPI XML. Both are DEXPI data; DEXPI says
# future versions keep only the second, and most software today reads the first.
FORMATS = ("xml", "dexpi", "svg", "dxf", "pdf", "dwg")
SUFFIX = {"dexpi": "dexpi.xml"}


def _writer(fmt: str):
    if fmt == "xml":
        from .proteus import write
    elif fmt == "dexpi":
        from .dexpi_xml_write import write
    elif fmt == "svg":
        from .svg import write
    elif fmt == "dxf":
        from .dxf import write
    elif fmt == "pdf":
        from .pdf import write
    elif fmt == "dwg":
        from .dxf import to_dwg as write
    else:
        raise ValueError(fmt)
    return write


def cmd_export(args) -> int:
    if args.drawing not in DEMOS:
        print(f"不认识的图: {args.drawing}（可选 {', '.join(DEMOS)}）",
              file=sys.stderr)
        return 1
    drawing = DEMOS[args.drawing]()
    out = Path(args.out)
    stem = args.name or drawing.drawing_no
    formats = args.format or ["xml", "svg", "dxf", "pdf"]

    failed = False
    for fmt in formats:
        try:
            path = _writer(fmt)(drawing, out / f"{stem}.{SUFFIX.get(fmt, fmt)}")
            print(f"  {path}  ({path.stat().st_size:,} bytes)")
        except Exception as exc:                       # noqa: BLE001
            failed = True
            print(f"  {fmt}: {exc}", file=sys.stderr)
    print(f"{drawing.drawing_no}: 对象 {len(drawing.items)}，"
          f"管段 {len(drawing.pipes)}，待办 {len(drawing.issues())}")
    return 1 if failed else 0


def cmd_scan(args) -> int:
    """What a CAD file holds, as a starting point for a mapping."""
    from .cad_import import scan
    found = scan(args.file)
    print(json.dumps(found, ensure_ascii=False, indent=2))
    return 0


def _read_cad(args):
    from .cad_import import Mapping, load
    if not args.map:
        raise SystemExit("读 CAD 图要先写映射：--map 映射.json，图块和图层用 scan 看")
    fixes = json.loads(Path(args.fix).read_text(encoding="utf-8")) if args.fix else {}
    return load(args.file, Mapping.load(args.map), fixes)


def cmd_import(args) -> int:
    from .importer import load
    from .quality import assess
    is_cad = Path(args.file).suffix.lower() == ".dxf"
    drawing, report = _read_cad(args) if is_cad else load(args.file)
    print(report.text())
    print()
    print(assess(drawing, None if is_cad else report).text())   # DEXPI 用途，最低门槛
    if args.list:
        from .backfill import apply, read_rows
        print()
        print(apply(drawing, read_rows(args.list)).text())
    for fmt in args.format or []:
        path = _writer(fmt)(drawing, Path(args.out) /
                            f"{Path(args.file).stem}.{SUFFIX.get(fmt, fmt)}")
        print(f"  {path}")
        if fmt == "dexpi":
            from .dexpi_xml_write import build
            print(build(drawing)[1].text())
    return 0


def cmd_check(args) -> int:
    """One verdict, judged against the profile the caller asked for."""
    from .quality import assess
    drawing, imported = _open_drawing(args.file)
    result = assess(drawing, imported, limit=args.limit, profile=args.profile)
    print(result.text())
    return 1 if result.blocked else 0


def _open_drawing(name: str):
    """A demo name or a Proteus file — the commands take either."""
    if name in DEMOS:
        return DEMOS[name](), None
    from .importer import load
    return load(name)


def cmd_diff(args) -> int:
    """Two revisions of one drawing; exit 1 when they differ, like `diff`."""
    from .diff import diff
    result = diff(_open_drawing(args.old)[0], _open_drawing(args.new)[0])
    if args.json:
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(result.text(limit=args.limit))
    return 0 if result.same else 1


def cmd_report(args) -> int:
    from .reports import build, write_csv, write_xlsx
    drawing, _ = _open_drawing(args.file)
    tables = build(drawing, args.kind)
    stem = Path(args.file).stem if args.file not in DEMOS else args.file
    if args.format == "md":
        for t in tables:
            print(f"\n## {t.title}（{len(t.rows)} 行）\n")
            print(t.to_markdown())
        return 0
    if args.format == "csv":
        for path in write_csv(tables, args.out, stem):
            print(f"  {path}")
    else:
        path = write_xlsx(tables, Path(args.out) / f"{stem}-清单.xlsx", drawing)
        print(f"  {path}")
    for t in tables:
        print(f"     {t.title:8} {len(t.rows):3} 行")
    return 0


def cmd_package(args) -> int:
    from .package import Package, write_dexpi, write_pdf
    from .reports import write_xlsx
    if args.files:
        from .importer import load
        sheets = []
        for f in args.files:
            d, rep = load(f)
            print(f"  读入 {Path(f).name}：{rep.items} 个对象")
            sheets.append(d)
        package = Package(args.name, sheets)
    else:
        package = two_sheet_unit()
    print(f"\n装置「{package.name}」共 {len(package.sheets)} 张图")
    for d in package.sheets:
        print(f"   {d.drawing_no}  {d.title_block.sheet}  "
              f"对象 {len(d.items)}  管段 {len(d.pipes)}")
    print()
    report = package.match()
    print(report.text())
    out = Path(args.out)
    for fmt in args.format:
        if fmt == "pdf":
            print(f"\n  {write_pdf(package, out / f'{package.name}.pdf')}")
        elif fmt == "xml":
            for p in write_dexpi(package, out):
                print(f"  {p}")
        elif fmt == "xlsx":
            tables = package.reports()
            print(f"  {write_xlsx(tables, out / f'{package.name}-清单.xlsx')}")
            for t in tables:
                print(f"     {t.title:8} {len(t.rows):3} 行")
    return 0 if report.ok else 1


def cmd_symbols(args) -> int:
    from .shapes import drafts, library, placeable
    lib = library()
    print(f"符号 {len(lib)} 个：可放置 {len(placeable())}，"
          f"草稿 {len(drafts())}")
    for sym in sorted(lib.values(), key=lambda s: (s.kind, s.key)):
        mark = "草稿" if sym.draft else ("无几何" if not sym.geometry else "")
        print(f"  {sym.key:34} {sym.kind:17} {sym.iso_symbol or '':24} {mark}")
    return 0


def cmd_serve(args) -> int:
    from .server import main
    main(["--port", str(args.port), "--host", args.host])
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="openpnid", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    ex = sub.add_parser("export", help="写出图纸文件")
    ex.add_argument("drawing", choices=sorted(DEMOS))
    ex.add_argument("-o", "--out", default="out")
    ex.add_argument("-n", "--name", help="文件名主干，默认用图号")
    ex.add_argument("-f", "--format", nargs="+", choices=FORMATS,
                    help="默认 xml svg dxf pdf")
    ex.set_defaults(func=cmd_export)

    ck = sub.add_parser("check", help="这张图能不能支撑作业票")
    ck.add_argument("file", help="Proteus/DEXPI 文件，或示例名")
    ck.add_argument("-n", "--limit", type=int, default=8,
                    help="最多列几条要补的")
    ck.add_argument("-p", "--profile", default="dexpi",
                    help="按什么用途判定：dexpi（默认）/ isolation")
    ck.set_defaults(func=cmd_check)

    sc = sub.add_parser("scan", help="列出 CAD 文件里的图块和图层，用来写映射")
    sc.add_argument("file")
    sc.set_defaults(func=cmd_scan)

    im = sub.add_parser("import", help="读入别人导出的 Proteus/DEXPI 文件，或 DXF")
    im.add_argument("file")
    im.add_argument("--map", help="DXF：图块和图层的映射（JSON）")
    im.add_argument("--fix", help="DXF：对待确认清单的回答（JSON）")
    im.add_argument("--list", help="用 Excel 清单回填位号属性并交叉核对")
    im.add_argument("-o", "--out", default="out")
    im.add_argument("-f", "--format", nargs="+", choices=FORMATS,
                    help="顺便转成什么，默认只读不写")
    im.set_defaults(func=cmd_import)

    df = sub.add_parser("diff", help="两版图纸之间改了什么")
    df.add_argument("old", help="旧版 Proteus/DEXPI 文件")
    df.add_argument("new", help="新版")
    df.add_argument("-n", "--limit", type=int, default=50,
                    help="最多列几条，默认 50")
    df.add_argument("--json", action="store_true", help="输出 JSON")
    df.set_defaults(func=cmd_diff)

    rp = sub.add_parser("report", help="出设备表/管道表/阀门表/仪表索引")
    rp.add_argument("file", help="Proteus/DEXPI 文件，或示例名")
    rp.add_argument("-o", "--out", default="out")
    rp.add_argument("-k", "--kind", nargs="+",
                    choices=["equipment", "line", "valve", "instrument"],
                    help="默认全出")
    rp.add_argument("-f", "--format", default="xlsx",
                    choices=["xlsx", "csv", "md"])
    rp.set_defaults(func=cmd_report)

    pk = sub.add_parser("package", help="多图纸：跨页配对、整包出图与清单")
    pk.add_argument("files", nargs="*",
                    help="若干 Proteus/DEXPI 文件；留空则用内置双页示例")
    pk.add_argument("-n", "--name", default="装置")
    pk.add_argument("-o", "--out", default="out")
    pk.add_argument("-f", "--format", nargs="+", default=["pdf"],
                    choices=["pdf", "xml", "xlsx", "none"])
    pk.set_defaults(func=cmd_package)

    sy = sub.add_parser("symbols", help="列出符号库")
    sy.set_defaults(func=cmd_symbols)

    sv = sub.add_parser("serve", help="启动编辑器")
    sv.add_argument("--port", type=int, default=5174)
    sv.add_argument("--host", default="127.0.0.1")
    sv.set_defaults(func=cmd_serve)

    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except FileNotFoundError as exc:
        # A command-line tool that answers "the file is not there" with a
        # Python traceback is asking the reader to do its job.
        print(f"找不到文件：{exc.filename}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
