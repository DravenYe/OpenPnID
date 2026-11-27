"""English lists and PDF for handing over outside a Chinese team.

Only the tool's own words change. What somebody typed — tags, services,
fluid names, the title, a note — is the drawing's content and goes out as
it was written.
"""
import io

import pytest

from openpnid import server
from openpnid.demo import distillation, methanol_transfer
from openpnid.model import Drawing
from openpnid.reports import build
from openpnid.wording import caption, lang_of, say, symbol_name


def test_the_lists_speak_english_when_asked():
    tables = {t.key: t for t in build(distillation(), lang="en")}
    assert [t.title for t in tables.values()] == [
        "Equipment list", "Line list", "Valve list", "Instrument index"]
    for t in tables.values():
        assert not [c for c in t.columns if any("一" <= ch <= "鿿" for ch in c)], t.columns
    valve = dict(zip(tables["valve"].columns, tables["valve"].rows[0]))
    assert valve["Name"] == "Check valve" and valve["Function"] == "Check"
    fc = next(dict(zip(tables["instrument"].columns, r)) for r in tables["instrument"].rows
              if r[0] == "FC-201")
    assert fc["Measured variable"] == "Flow" and fc["Function"] == "Control"


def test_what_was_typed_stays_as_typed():
    d = distillation()
    zh = {t.key: t for t in build(d)}
    en = {t.key: t for t in build(d, lang="en")}
    insulated = next(r for r in en["line"].rows if r[0] == "BZ-2002")
    assert "50mm 岩棉" in insulated, "保温是填进去的内容，不翻译"
    assert [r[0] for r in zh["equipment"].rows] == [r[0] for r in en["equipment"].rows]


def test_the_chinese_lists_keep_their_headers_and_say_what_a_valve_does_in_chinese():
    tables = {t.key: t for t in build(distillation())}
    assert tables["valve"].title == "阀门表" and tables["valve"].columns[0] == "位号"
    roles = {r[4] for r in tables["valve"].rows}
    assert roles <= {"隔离", "调节", "止回", "泄放"}, roles


def test_a_set_of_sheets_gets_its_drawing_number_column_in_english():
    from openpnid.package import Package
    pk = Package("set", [methanol_transfer(), distillation()])
    t = pk.reports(lang="en")[0]
    assert t.columns[0] == "Drawing no." and t.title == "Equipment list"


def test_the_words_themselves():
    assert lang_of("en-GB") == "en" and lang_of(None) == "zh" and lang_of("zh") == "zh"
    assert say("悬空", "en") == "open end" and say("悬空") == "悬空"
    assert caption("项目") == "项目 Project" and caption("项目", "en") == "Project"

    class Spec:
        label, dexpi_class = "某个没翻译的符号", "AirCoolingSystem"
    assert symbol_name(Spec, "en") == "Air cooling system"
    assert symbol_name(Spec) == "某个没翻译的符号"


def _pdf_text(path) -> str:
    fitz = pytest.importorskip("pymupdf")
    return "\n".join(page.get_text() for page in fitz.open(path))


def test_an_english_pdf_has_english_captions_and_notes(tmp_path):
    from openpnid import pdf
    d = methanol_transfer()
    d.add_note("脱盐水注入口示意图", 40, 120, number="1")
    en = _pdf_text(pdf.write(d, tmp_path / "en.pdf", "en"))
    zh = _pdf_text(pdf.write(d, tmp_path / "zh.pdf"))
    for word in ("Project", "Drawing no.", "Description", "Note 1: 脱盐水注入口示意图"):
        assert word in en, word
    for word in ("项目", "图号", "签字", "注1："):
        assert word not in en, word
        assert word in zh, word


def test_the_default_title_is_the_tool_s_and_is_translated():
    from openpnid.sheet import primitives
    d = Drawing(drawing_no="X")
    words = [p["s"] for p in primitives(d.width, d.height, d.title_block, "en") if p["type"] == "text"]
    assert "Piping and instrumentation diagram" in words
    d.title_block.title = "原料油换热"
    words = [p["s"] for p in primitives(d.width, d.height, d.title_block, "en") if p["type"] == "text"]
    assert "原料油换热" in words, "填进去的图名不翻译"


def test_the_editor_hands_over_english_when_the_page_is_english(monkeypatch):
    from openpyxl import load_workbook
    monkeypatch.setattr(server, "_drawing", distillation())
    c = server.app.test_client()
    book = load_workbook(io.BytesIO(c.get("/api/report.xlsx?lang=en").data))
    assert book.sheetnames == ["Equipment list", "Line list", "Valve list", "Instrument index"]
    assert load_workbook(io.BytesIO(c.get("/api/report.xlsx").data)).sheetnames[0] == "设备表"
    assert c.get("/api/export.pdf?lang=en").data[:4] == b"%PDF"
    page = server.app.test_client().get("/").get_data(as_text=True)
    assert "exportLang()" in page
