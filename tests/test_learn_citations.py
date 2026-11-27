"""Every learning unit quotes its sources the same checkable way. This checks the
quotations against the originals: a DEXPI name cited with a page must be on that page,
an HSG 253 paragraph cited must exist, an ISO registration number must be one the symbol
library carries."""
import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

from learn import units

ROOT = Path(__file__).resolve().parent.parent


def _tool(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _texts():
    for u in units.catalog():
        unit = units.unit(u["id"])
        for c in unit["concepts"]:
            yield u["id"], c["body"]
        for it in unit["items"]:
            yield f"{u['id']}/{it['id']}", it["why"]


DEXPI_CITE = re.compile(r"([A-Z][A-Za-z]+)（(?:规范)?第 (\d+)(?:、(\d+))? 页")
HSG_PARA = re.compile(r"HSG 253 第 (\d+)(?:–(\d+))? 段|第 (\d+) 段（第 \d+ 页）")


def test_iso_registration_numbers_quoted_are_in_the_symbol_library():
    known = set()
    for path in (ROOT / "openpnid" / "symbols").glob("*.json"):
        if path.name.startswith("_"):
            continue
        iso = json.loads(path.read_text(encoding="utf-8")).get("iso_symbol")
        if iso:
            known.add(iso.split("-")[1])
    # quoted from ISO 10628-2 table 2 (local screenshots) for a symbol this tool draws its own way
    known |= {"241"}          # 25.3 Flowmotion in direction of arrow
    for where, text in _texts():
        for number in re.findall(r"登记号 ([XC]?\d+)", text):
            assert number in known, (where, number)


@pytest.mark.skipif(_tool("dexpi_spec").find_pdf() is None, reason="the DEXPI specification PDF is a local file")
def test_dexpi_names_cited_with_a_page_are_on_that_page():
    pages = [" ".join(p.split()) for p in _tool("dexpi_spec").pages()]
    for where, text in _texts():
        for m in DEXPI_CITE.finditer(text):
            name = m.group(1)
            if name in ("DN",):
                continue
            for page in filter(None, (m.group(2), m.group(3))):
                n = int(page)
                window = " ".join(pages[n - 1:n + 1])          # an entry may run onto the next page
                assert name in window, (where, name, page)


@pytest.mark.skipif(_tool("hsg253").find_pdf() is None, reason="HSG 253 PDF is a local file")
def test_hsg_253_main_text_paragraphs_cited_exist():
    paras = {p["n"] for p in _tool("hsg253").paragraphs()}
    for where, text in _texts():
        for m in re.finditer(r"第 (\d+)(?:[–、](\d+))? 段", text):
            before = text[max(0, m.start() - 12):m.start()]
            if "附录" in before:                             # appendix paragraphs restart at 1
                continue
            for n in filter(None, (m.group(1), m.group(2))):
                assert int(n) in paras, (where, n)
