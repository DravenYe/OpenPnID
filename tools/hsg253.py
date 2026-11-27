#!/usr/bin/env python
"""Look things up in HSG 253 by paragraph number or keyword.

The review skill must quote the standard from here, not from memory. The PDF is
a local file and is not in the repository (`eip/rules/hsg253.pdf`, or HSG253_PDF).

    python tools/hsg253.py para 165 172        # the text of those paragraphs
    python tools/hsg253.py find "control valve" # which paragraphs mention it
    python tools/hsg253.py page 21              # a whole page

A paragraph number can occur more than once (the appendices number again from
1), so `para` prints every candidate with its page and the reader has to say
which one is meant.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def find_pdf() -> Path | None:
    """HSG253_PDF, else this checkout, else the main checkout when this is a worktree."""
    import os
    import subprocess
    candidates = [os.environ.get("HSG253_PDF"), ROOT / "eip" / "rules" / "hsg253.pdf"]
    common = subprocess.run(["git", "rev-parse", "--git-common-dir"], cwd=ROOT, text=True,
                            capture_output=True).stdout.strip()
    if common:
        candidates.append((ROOT / common).resolve().parent / "eip" / "rules" / "hsg253.pdf")
    return next((Path(c) for c in candidates if c and Path(c).exists()), None)
START = re.compile(r"(?m)^\s*(\d{1,3})\s+(?=\S)")


def pages() -> list[str]:
    try:
        import pymupdf as fitz
    except ImportError:                      # older installs
        import fitz
    pdf = find_pdf()
    if pdf is None:
        raise SystemExit("找不到 HSG 253 原文。这份 PDF 不在仓库里，请放到 eip/rules/hsg253.pdf，"
                         "或用环境变量 HSG253_PDF 指定。")
    return [p.get_text() for p in fitz.open(pdf)]


def paragraphs() -> list[dict]:
    """[{n, page, text}] in reading order. A paragraph runs to the next number."""
    out = []
    for page, text in enumerate(pages(), 1):
        marks = list(START.finditer(text))
        for i, m in enumerate(marks):
            end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
            body = " ".join(text[m.end():end].split())
            if len(body) > 25:               # a bare table cell or a list number is not a paragraph
                out.append({"n": int(m.group(1)), "page": page, "text": body})
    return out


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[0] not in ("para", "find", "page"):
        print(__doc__)
        return 2
    cmd, args = argv[0], argv[1:]
    if cmd == "page":
        print(pages()[int(args[0]) - 1])
        return 0
    paras = paragraphs()
    if cmd == "para":
        for n in map(int, args):
            hits = [p for p in paras if p["n"] == n]
            if not hits:
                print(f"[{n}] 没找到这个段号")
            for p in hits:
                print(f"[段 {n} · PDF 第 {p['page']} 页]\n{p['text'][:900]}\n")
        return 0
    word = " ".join(args).lower()
    hits = [p for p in paras if word in p["text"].lower()]
    print(f"「{word}」出现在 {len(hits)} 个段落：")
    for p in hits[:30]:
        at = p["text"].lower().index(word)
        print(f"  段 {p['n']:>3} · 第 {p['page']:>2} 页  …{p['text'][max(0, at - 50):at + 90]}…")
    # Tables and appendices are not cut into paragraphs, so a paragraph search alone
    # misses them. Pages that mention the word but have no hit above are listed too.
    covered = {p["page"] for p in hits}
    loose = []
    for page, text in enumerate(pages(), 1):
        flat = " ".join(text.split())
        if page not in covered and word in flat.lower():
            at = flat.lower().index(word)
            loose.append((page, flat[max(0, at - 60):at + 100]))
    if loose:
        print(f"另有 {len(loose)} 页提到它，但不在上面的段落里（表格或附录，用 `page N` 读整页）：")
        for page, snippet in loose[:15]:
            print(f"  第 {page:>2} 页  …{snippet}…")
    if not hits and not loose:
        print("原文里没有这个词（也试试同义词、单复数、英文写法）。")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
