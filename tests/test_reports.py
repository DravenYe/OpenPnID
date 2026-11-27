"""The lists a P&ID has to produce.

The rule these are written to: a list that silently drops the awkward rows is
worse than no list, because nobody checks a list they believe is complete.
"""
import pytest
from openpyxl import load_workbook

from openpnid.demo import distillation, methanol_transfer
from openpnid.model import Drawing
from openpnid.reports import (BUILDERS, build, equipment_list, instrument_index,
                             line_list, valve_list, write_csv, write_xlsx)


def test_every_piece_of_equipment_gets_a_row():
    from openpnid.catalog import spec
    d = distillation()
    want = {i.id for i in d.items if spec(i.dexpi_class).kind == "equipment"}
    rows = equipment_list(d).rows
    assert len(rows) == len(want)


def test_an_untagged_object_still_gets_a_row():
    """Empty cell, never a missing row — otherwise the gap is invisible."""
    d = Drawing(drawing_no="X")
    d.place("Tank", 100, 100, tag="T-1", item_id="T-1")
    d.place("Tank", 200, 100, item_id="nameless")      # 没有位号
    rows = equipment_list(d).rows
    assert len(rows) == 2
    assert any(r[0] == "" for r in rows), "没位号的设备被漏掉了"


def test_the_line_list_has_one_row_per_line_not_per_segment():
    d = distillation()
    table = line_list(d)
    lines = {p.line_number for p in d.pipes if p.line_number}
    assert len(table.rows) == len(lines)
    n = table.columns.index("段数")          # 按列名取，加列不会悄悄改变含义
    seg_counts = [int(r[n]) for r in table.rows]
    assert sum(seg_counts) == len(d.pipes), "有管段没算进任何一条管线"


def test_the_line_list_carries_insulation_and_slope():
    table = line_list(distillation())
    col = {c: i for i, c in enumerate(table.columns)}
    assert any(r[col["保温"]] for r in table.rows), "保温没进管道表"
    assert any(r[col["坡度"]] for r in table.rows), "坡度没进管道表"


def test_the_valve_list_holds_valves_only():
    d = distillation()
    tags = {r[0] for r in valve_list(d).rows}
    assert "FV-201" in tags and "V-201A" in tags
    assert "T-201" not in tags, "塔不是阀"
    assert "FE-201" not in tags, "孔板不是阀"


def test_a_control_valve_names_its_actuator():
    table = valve_list(distillation())
    row = next(r for r in table.rows if r[0] == "FV-201")
    assert row[table.columns.index("执行机构")], "调节阀没写出执行机构"


def test_the_instrument_index_decodes_the_letters():
    table = instrument_index(distillation())
    row = next(r for r in table.rows if r[0] == "TC-201")
    col = {c: i for i, c in enumerate(table.columns)}
    assert row[col["被测变量"]] == "温度" and "控制" in row[col["功能"]]
    assert row[col["测点"]] == "TW-201", "没写测点"
    assert row[col["作用于"]] == "TV-201", "没写作用于哪个阀"


def test_every_row_says_where_to_look_on_the_sheet():
    for table in build(distillation()):
        zone = table.columns.index("图区")
        for row in table.rows:
            assert row[zone], f"{table.title} 有行没有图区"


def test_nothing_is_invented():
    """Empty stays empty; a placeholder in a handover list is a lie."""
    for table in build(methanol_transfer()):
        flat = " ".join(str(c) for r in table.rows for c in r)
        for junk in ("TBD", "N/A", "待定", "None", "null"):
            assert junk not in flat, f"{table.title} 里有占位值 {junk}"


def test_csv_opens_in_excel_with_chinese_headers(tmp_path):
    paths = write_csv(build(distillation()), tmp_path, "d")
    assert len(paths) == len(BUILDERS) - 1, "没有联锁的图不出联锁一览"
    raw = paths[0].read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf"), "没有 BOM，Excel 会把中文表头显示成乱码"


def test_xlsx_has_one_sheet_per_list(tmp_path):
    path = write_xlsx(build(distillation()), tmp_path / "d.xlsx",
                      distillation())
    wb = load_workbook(path)
    assert set(wb.sheetnames) == {"设备表", "管道表", "阀门表", "仪表索引"}
    ws = wb["阀门表"]
    assert ws.freeze_panes == "A2" and ws.auto_filter.ref


def test_the_report_endpoint_returns_every_list():
    from openpnid.server import app
    with app.test_client() as c:
        c.post("/api/demo/distillation")
        data = c.get("/api/report").get_json()
        assert {t["key"] for t in data} == set(BUILDERS) - {"interlock"}   # no interlocks on it
        assert all(t["rows"] for t in data)
        res = c.get("/api/report.xlsx")
        assert res.status_code == 200
        assert res.data[:2] == b"PK", "不是 xlsx"
        c.post("/api/demo/methanol")


def test_reports_survive_an_imported_drawing():
    """Foreign drawings are exactly where the lists are wanted."""
    from pathlib import Path
    hexf = (Path(__file__).resolve().parent.parent / "data/TrainingTestCases-master/dexpi 1.2/"
                "example pids/C01 the complete DEXPI PnID/C01V01-HEX.EX03.xml")
    if not hexf.exists():
        pytest.skip("没有 TrainingTestCases")
    from openpnid.importer import load
    from openpnid.shapes import forget_runtime
    forget_runtime()
    try:
        d, _ = load(hexf)
        tables = build(d)
        assert any(t.rows for t in tables)
    finally:
        forget_runtime()
