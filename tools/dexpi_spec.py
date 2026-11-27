#!/usr/bin/env python
"""Look things up in the DEXPI 2.0.1 specification.

The DEXPI learning unit must quote the standard from here, not from memory. The
PDF is `DEXPI 2.0.1/DEXPI_Specification_2.0.1.pdf` in the repository (or
`data/reference/...`, or DEXPI_SPEC_PDF).

    python tools/dexpi_spec.py class GateValve     # definition, RDL, supertypes, XML spelling, page
    python tools/dexpi_spec.py attr TagName        # a property: what it is, its type, who declares it
    python tools/dexpi_spec.py find "persistent"   # which pages mention it
    python tools/dexpi_spec.py page 326            # a whole page

Page numbers are the PDF's own (what `page` takes), which run a few ahead of the
numbers printed at the foot of each page.

`class` reads the entry the specification gives each class: the heading
"Plant::Piping::GateValve", the definition, the RDL address, the supertypes and
the example in DEXPI XML. The diagrams between them come out of the PDF as loose
words, so the entry is cut by markers and anything that does not fit is left to
`page`. A class that is not found is not proof the specification lacks it.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAME = "data/reference/DEXPI_Specification_2.0.1.pdf"
IN_REPO = "DEXPI 2.0.1/DEXPI_Specification_2.0.1.pdf"
# A class's heading can be cut from its "Overview" by a page break, which puts the
# page number, the chapter line and the running title between them.
FURNITURE = (r"(?:\d+\n|Chapter \d+\. [^\n]*\n|\d+(?:\.\d+)*\. [^\n]*\n"
             r"|DEXPI Specification, Release [\d.]+\n|\n)*")
HEADING = re.compile(r"(?m)^(?:\d+(?:\.\d+)*\s+)?(?P<short>[A-Z]\w*)\n(?P<full>(?:[A-Z]\w*::)+(?P=short))\n" + FURNITURE + r"(?=Overview)")


FOOTER = re.compile(r"\d+|\d+(?:\.\d+)*\. [\w ]+|Chapter \d+\. .+|DEXPI Specification, Release [\d.]+")


def find_pdf() -> Path | None:
    """DEXPI_SPEC_PDF, else the copy in the repository, else data/reference, else
    the main checkout's when this is a worktree. One lookup for every tool that
    reads the PDF (tools/spec_attrs.py looked in another place, FINDINGS D-08)."""
    candidates = [os.environ.get("DEXPI_SPEC_PDF"), ROOT / IN_REPO, ROOT / NAME]
    common = subprocess.run(["git", "rev-parse", "--git-common-dir"], cwd=ROOT, text=True,
                            capture_output=True).stdout.strip()
    if common:
        candidates.append((ROOT / common).resolve().parent / NAME)
    return next((Path(c) for c in candidates if c and Path(c).exists()), None)


def pages() -> list[str]:
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
    pdf = find_pdf()
    if pdf is None:
        raise SystemExit("找不到 DEXPI 规范 PDF。请放到 data/reference/DEXPI_Specification_2.0.1.pdf，"
                         "或用环境变量 DEXPI_SPEC_PDF 指定。")
    return [p.get_text() for p in fitz.open(pdf)]


def entries(texts: list[str]) -> dict[str, dict]:
    """{ClassName: {full, page, text}} cut at the next heading, across page breaks."""
    marks, whole = [], ""
    for n, t in enumerate(texts, 1):
        marks.append((len(whole), n))
        whole += t + "\n"
    def page_at(offset):
        return max(n for start, n in marks if start <= offset)
    found = list(HEADING.finditer(whole))
    out = {}
    for i, m in enumerate(found):
        end = found[i + 1].start() if i + 1 < len(found) else len(whole)
        out.setdefault(m["short"], {"full": m["full"], "page": page_at(m.start()), "text": whole[m.start():end]})
    return out


def _definition(text: str, rdl) -> str:
    """The text the specification gives a class. With an RDL address it comes after the
    label (GATE VALVE); without one it follows the class kind line directly."""
    label = ""
    if rdl:
        after = text[rdl.end():].lstrip("\n").split("\n")
        if len(after) > 1 and re.fullmatch(r"[A-Z0-9 ,\-/()']+", after[0]):
            label, after = after[0].title() + "：", after[1:]
    else:
        m = re.search(r"Overview\n[^\n]+\n", text)
        after = text[m.end():].split("\n") if m else []
    body = []
    for line in after:
        line = line.strip()
        # the class diagram follows the definition as one-word lines (ConceptualObject, ...)
        if not line or re.fullmatch(r"[A-Za-z]\w*", line):
            break
        if FOOTER.fullmatch(line):                  # a page break inside the definition
            continue
        body.append(line)
    if body:
        return label + " ".join(body)
    return label + "规范没有给文字定义，只有 RDL 地址和属性表" if label else "未能从版面里切出，请用 page 读原页"


def summarise(entry: dict) -> str:
    text = entry["text"]
    kind = re.search(r"Overview\n(.+)", text)
    rdl = re.search(r"RDL: (\S+)", text)
    definition = _definition(text, rdl)
    supers = re.findall(r"Supertypes\n((?:•[^\n]+\n?)+)", text)
    xml = re.findall(r'<Object type="[^"]+"/?>', text)
    lines = [f"{entry['full']}　（规范第 {entry['page']} 页）"]
    lines.append(f"类别：{kind.group(1).strip() if kind else '未识别'}")
    lines.append(f"RDL：{rdl.group(1) if rdl else '无'}")
    lines.append(f"定义：{definition or '未能从版面里切出，请用 page 读原页'}")
    if supers:
        # The specification's own Supertypes list: the direct parent class and
        # the abstract roles (mixins) the class plays, as printed. Not the whole
        # chain — that follows from the model (FINDINGS D-09).
        lines.append("上级类（规范 Supertypes 一栏原文：直接上级和它扮演的抽象角色）："
                     + "、".join(s.strip("• ").strip() for s in supers[-1].strip().splitlines()))
    chain = lineage(entry["full"].rsplit("::", 1)[-1])
    if chain:
        lines.append("完整继承链（官方模型 Plant.xml / Core.xml）：" + " → ".join(chain))
    lines.append("DEXPI XML 写法：" + (xml[-1] if xml else "未找到示例"))
    return "\n".join(lines)


def lineage(name: str) -> list[str]:
    """The class and every ancestor, from the official model files."""
    try:
        sys.path.insert(0, str(ROOT))
        from openpnid.dexpi_model import model
    except ImportError:
        return []
    m = model()
    qualified = m.qualified(name)
    return [c.rsplit(".", 1)[-1].rsplit("/", 1)[-1] for c in m.lineage(qualified)] if qualified else []


PROPERTY_ENTRY = re.compile(
    r"(?m)^(?P<name>[A-Z]\w*)\n(?P<kind>Data|Reference|Composition) Property\n"
    r"(?P<body>(?:.|\n)*?)\nType: (?P<type>.*?)\n")


def attribute(texts: list[str], name: str) -> list[dict]:
    """What the specification says about a property, wherever it describes it:
    the text, its type and the page. A property shared by many classes is
    described once per class that declares it, usually in the same words."""
    out = []
    for n, text in enumerate(texts, 1):
        for m in PROPERTY_ENTRY.finditer(text):
            if m["name"] != name:
                continue
            body = " ".join(line.strip() for line in m["body"].splitlines()
                            if line.strip() and not FOOTER.fullmatch(line.strip()))
            out.append({"page": n, "kind": m["kind"], "text": body,
                        "type": " ".join(m["type"].split())})
    return out


def declared_by(name: str) -> tuple[list[str], int]:
    """(the classes that declare the property themselves, how many have it in all)."""
    try:
        sys.path.insert(0, str(ROOT))
        from openpnid.dexpi_model import model
    except ImportError:
        return [], 0
    m = model()
    own = sorted(c.rsplit(".", 1)[-1] for c, k in m.classes.items() if name in k.properties)
    every = [c for c in m.classes if name in m.all_properties(c)]
    return own, len(every)


def summarise_attribute(texts: list[str], name: str) -> str:
    found = attribute(texts, name)
    own, total = declared_by(name)
    if not found and not own:
        return f"[{name}] 规范和模型里都没有这个属性。用 find 搜原文试试。"
    lines = [f"属性 {name}"]
    if found:
        lines.append(f"种类：{found[0]['kind']} Property　类型：{found[0]['type']}")
        texts_seen: dict[str, list[int]] = {}
        for f in found:
            texts_seen.setdefault(f["text"], []).append(f["page"])
        for text, pages_ in texts_seen.items():
            shown = "、".join(str(p) for p in pages_[:6]) + ("……" if len(pages_) > 6 else "")
            lines.append(f"说明（规范第 {shown} 页）：{text}")
    else:
        lines.append("规范正文里没切出这个属性的说明条目，请用 find 搜原文")
    if own:
        lines.append(f"直接声明它的类（官方模型）：{'、'.join(own[:20])}"
                     + (f" 等 {len(own)} 个" if len(own) > 20 else ""))
        lines.append(f"连同继承，共 {total} 个类有它")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[0] not in ("class", "attr", "find", "page"):
        print(__doc__)
        return 2
    cmd, args = argv[0], argv[1:]
    texts = pages()
    if cmd == "page":
        print(texts[int(args[0]) - 1])
        return 0
    if cmd == "attr":
        for name in args:
            print(summarise_attribute(texts, name) + "\n")
        return 0
    if cmd == "class":
        table = entries(texts)
        for name in args:
            if name in table:
                print(summarise(table[name]) + "\n")
            else:
                close = [k for k in table if name.lower() in k.lower()][:8]
                print(f"[{name}] 没找到这个类。" + (f"名字相近的：{'、'.join(close)}" if close else ""))
        return 0
    word = " ".join(args).lower()
    hits = [(n, " ".join(t.split())) for n, t in enumerate(texts, 1) if word in " ".join(t.split()).lower()]
    print(f"「{word}」出现在 {len(hits)} 页：")
    for n, flat in hits[:25]:
        at = flat.lower().index(word)
        print(f"  第 {n:>4} 页  …{flat[max(0, at - 50):at + 100]}…")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
