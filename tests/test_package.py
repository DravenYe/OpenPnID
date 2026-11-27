"""Multi-sheet: a unit is never one drawing.

The thing worth testing is not that two Drawings fit in a list — it is that
the tool knows which line leaving sheet 1 is the line arriving on sheet 2,
and says so when it cannot tell.
"""
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from openpnid.demo import distillation, methanol_transfer, two_sheet_unit
from openpnid.package import Package, write_dexpi, write_pdf
from openpnid.proteus import dumps


def test_a_line_leaving_one_sheet_is_matched_on_the_other():
    rep = two_sheet_unit().match()
    names = {c.name for c in rep.crossings}
    assert names == {"P101", "RECYCLE"}
    out = next(c for c in rep.crossings if c.name == "P101")
    assert out.out_sheet == "PID-U100-01" and out.in_sheet == "PID-U100-02"


def test_a_connector_with_no_partner_is_the_battery_limit_not_an_error():
    """N2 and CW come from the utility header; that is normal, not a defect.

    Reporting it as an error would teach people to ignore the report.
    """
    rep = two_sheet_unit().match()
    names = {n for _s, _i, n in rep.battery_limit}
    assert names == {"N2", "CW"}
    assert rep.ok, "接界区连接不该让整包判为不合格"


def test_the_same_name_on_both_sides_of_one_sheet_is_not_joined():
    """from-CW and to-CW on one sheet are two connections, not one line."""
    rep = two_sheet_unit().match()
    assert not any(c.name == "CW" for c in rep.crossings)


def test_a_duplicated_name_is_reported_rather_than_guessed():
    pk = Package("重名", [methanol_transfer(), distillation()])
    rep = pk.match()
    assert "CW" in rep.ambiguous
    assert not rep.ok, "配不了对却说没问题，比配错更糟"


def test_matching_writes_the_dexpi_connector_reference():
    pk = two_sheet_unit()
    pk.match()
    root = ET.fromstring(dumps(pk.sheets[0]))
    refs = [r for r in root.iter("PipeOffPageConnectorReference")
            if r.get("ComponentClass") == "PipeOffPageConnectorReferenceByNumber"]
    assert refs, "跨页引用没写进 DEXPI"
    assert refs[0].get("ID"), "引用要有自己的 ID，否则 pyDEXPI 跳过"
    vals = {g.get("Name"): g.get("Value")
            for g in refs[0].iter("GenericAttribute")}
    assert any("ReferencedConnectorNumber" in k for k in vals)
    assert any(v == "PID-U100-02" for v in vals.values()), "没说对页是哪张图"


def test_no_object_reference_into_another_file():
    """每张图单独成一个文件，对页的跨图符号不在这个文件里：按对象引用会指向本文件没有的 ID。

    配对后两边都知道对方编号，写按编号的那一种就够了。
    """
    pk = two_sheet_unit()
    pk.match()
    for sheet in pk.sheets:
        root = ET.fromstring(dumps(sheet))
        ids = {e.get("ID") for e in root.iter() if e.get("ID")}
        for ref in root.iter("PipeOffPageConnectorReference"):
            for a in ref.iter("Association"):
                assert a.get("ItemID") in ids, f"{sheet.drawing_no} 引用了文件外的 {a.get('ItemID')}"


def test_sheets_are_numbered_as_a_set():
    pk = two_sheet_unit()
    assert [d.title_block.sheet for d in pk.sheets] == ["1/2", "2/2"]


def test_the_lists_span_the_whole_package():
    pk = two_sheet_unit()
    tables = pk.reports()
    line = next(t for t in tables if t.key == "line")
    assert line.columns[0] == "图号", "整包清单要说明每行来自哪张图"
    sheets = {r[0] for r in line.rows}
    assert sheets == {d.drawing_no for d in pk.sheets}
    per_sheet = sum(len({p.line_number for p in d.pipes if p.line_number})
                    for d in pk.sheets)
    assert len(line.rows) == per_sheet


def test_one_pdf_holds_every_sheet(tmp_path):
    pk = two_sheet_unit()
    path = write_pdf(pk, tmp_path / "u.pdf")
    import fitz
    assert len(fitz.open(path)) == len(pk.sheets)


def test_each_sheet_exports_as_its_own_dexpi_file(tmp_path):
    pk = two_sheet_unit()
    paths = write_dexpi(pk, tmp_path)
    assert len(paths) == 2
    for p in paths:
        assert ET.parse(p).getroot().tag == "PlantModel"


def test_a_single_sheet_package_still_works():
    pk = Package("一张图", [methanol_transfer()])
    rep = pk.match()
    assert not rep.crossings
    assert pk.sheets[0].title_block.sheet == "1/1"
