#!/usr/bin/env python
"""Draw every symbol in the library on one sheet — the legend, and the check.

Filling in the rest of DEXPI means typing coordinates. This is the feedback
loop for that: run it and look. Nozzles show as blue dots, the bounding box as
a grey rectangle, so a symbol whose ports have drifted off its geometry is
obvious at a glance.

    PYTHONPATH=. python tools/symbol_sheet.py            # -> out/symbols.svg
    PYTHONPATH=. python tools/symbol_sheet.py --missing  # + what is still todo
"""
from __future__ import annotations

import argparse
from pathlib import Path

from openpnid.shapes import Symbol, library, svg_markup

PAPER = "#fbfaf6"
CELL_W, CELL_H = 62.0, 68.0
COLS = 6
MARGIN = 14.0
# Fixed rules inside a cell, measured from its top edge: the symbol is centred
# on SYMBOL_Y, the caption always starts at CAPTION_Y. Symbols bigger than the
# well are scaled down to fit — a column is 100 mm tall and would otherwise
# run through the caption and into the next row.
SYMBOL_Y, CAPTION_Y = 24.0, 47.0
WELL_W, WELL_H = CELL_W - 10.0, 38.0


def _esc(s: str) -> str:
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def _cell(sym: Symbol, left: float, top: float) -> str:
    """One symbol, centred in its cell, with bbox and ports drawn on top."""
    minx, miny, maxx, maxy = sym.bbox()
    cx = left + CELL_W / 2
    w, h = max(maxx - minx, 0.1), max(maxy - miny, 0.1)
    fit = min(1.0, WELL_W / w, WELL_H / h)
    # centre the geometry, not the origin, so lopsided symbols still sit right
    ox = cx - (minx + maxx) / 2 * fit
    oy = top + SYMBOL_Y + (miny + maxy) / 2 * fit
    spin = f" scale({fit:.4f})" if fit < 1 else ""
    parts = [f'<g transform="translate({ox:.2f},{oy:.2f}){spin}">']
    if maxx > minx or maxy > miny:
        parts.append(
            f'<rect x="{minx:.2f}" y="{-maxy:.2f}" width="{maxx - minx:.2f}" '
            f'height="{maxy - miny:.2f}" fill="none" stroke="#c9c5b8" '
            f'stroke-width="0.15" stroke-dasharray="1 1"/>'
        )
    parts.append(svg_markup(sym, "#111", PAPER))
    for p in sym.ports:
        parts.append(
            f'<circle cx="{p.dx:.2f}" cy="{-p.dy:.2f}" r="0.9" fill="{PAPER}" '
            f'stroke="#2563eb" stroke-width="0.3"/>'
        )
    parts.append("</g>")

    label_y = top + CAPTION_Y
    font = 'font-family="Arial, Helvetica, sans-serif"'
    parts.append(
        f'<text x="{cx:.2f}" y="{label_y:.2f}" font-size="3" {font} '
        f'text-anchor="middle" font-weight="bold" fill="#111">'
        f'{_esc(sym.label)}</text>'
    )
    parts.append(
        f'<text x="{cx:.2f}" y="{label_y + 4:.2f}" font-size="2.4" {font} '
        f'text-anchor="middle" fill="#555">{_esc(sym.key)}</text>'
    )
    note = sym.iso_symbol or ""
    if fit < 1:
        note = (note + "  " if note else "") + f"缩至 {fit:.0%}"
    if note:
        parts.append(
            f'<text x="{cx:.2f}" y="{label_y + 7.6:.2f}" font-size="2.1" {font} '
            f'text-anchor="middle" fill="#888">{_esc(note)}</text>'
        )
    elif sym.draft:  # noqa: SIM114
        parts.append(
            f'<text x="{cx:.2f}" y="{label_y + 7.6:.2f}" font-size="2.1" {font} '
            f'text-anchor="middle" fill="#b45309">待画</text>'
        )
    elif not sym.geometry:
        parts.append(
            f'<text x="{cx:.2f}" y="{label_y + 7.6:.2f}" font-size="2.1" {font} '
            f'text-anchor="middle" fill="#b45309">无几何（由管线形成）</text>'
        )
    return "\n".join(parts)


def sheet(symbols: list[Symbol]) -> str:
    rows = (len(symbols) + COLS - 1) // COLS
    w = MARGIN * 2 + COLS * CELL_W
    h = MARGIN * 2 + 16 + rows * CELL_H
    font = 'font-family="Arial, Helvetica, sans-serif"'
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="100%" '
        f'viewBox="0 0 {w:.0f} {h:.0f}" preserveAspectRatio="xMidYMid meet">',
        f'<rect width="100%" height="100%" fill="{PAPER}"/>',
        f'<text x="{MARGIN}" y="{MARGIN}" font-size="5" {font} '
        f'font-weight="bold" fill="#111">OpenPnID 符号库 · {len(symbols)} 个</text>',
        f'<text x="{MARGIN}" y="{MARGIN + 6}" font-size="2.6" {font} fill="#555">'
        f'几何来自 DEXPI C01 参考图（CC BY 4.0）· 蓝点 = 管嘴 · 虚线框 = 符号外廓'
        f'</text>',
    ]
    top = MARGIN + 16
    for i, sym in enumerate(symbols):
        col, row = i % COLS, i // COLS
        left = MARGIN + col * CELL_W
        cell_top = top + row * CELL_H
        parts.append(
            f'<rect x="{left:.2f}" y="{cell_top:.2f}" '
            f'width="{CELL_W:.2f}" height="{CELL_H:.2f}" fill="none" '
            f'stroke="#e5e1d5" stroke-width="0.3"/>'
        )
        parts.append(_cell(sym, left, cell_top))
    parts.append("</svg>")
    return "\n".join(parts)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("-o", "--out", default="out/symbols.svg")
    ap.add_argument("--missing", action="store_true",
                    help="also print how many DEXPI classes still have none")
    args = ap.parse_args()

    # drafts last: the sheet doubles as the queue of what is left to draw
    symbols = sorted(library().values(), key=lambda s: (s.draft, s.kind, s.key))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(sheet(symbols), encoding="utf-8")
    drawn = sum(1 for s in symbols if s.geometry)
    todo = sum(1 for s in symbols if s.draft)
    print(f"wrote {out} — {len(symbols)} 个符号，{drawn} 个有几何"
          + (f"，{todo} 个待画" if todo else ""))

    if args.missing:
        import subprocess
        subprocess.run([__import__("sys").executable,
                        str(Path(__file__).with_name("dexpi_coverage.py"))])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
