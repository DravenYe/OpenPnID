"""The plant's pipe table checked against a rebuilt sheet: it asks, it never joins."""
import csv
import importlib.util
import json
import sys
from pathlib import Path

import pytest

from openpnid import cad_import
from openpnid.cad.tables import (codes, disagreements, equipment_class, listed_name,
                                read_equipment_table, read_pipe_table)
from openpnid.model import Drawing

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("raw, want", [
    ("管P6053", ["P6053"]), ("泵P6005A", ["P6005A"]), ("P8003A.B", ["P8003A", "P8003B"]),
    ("E8002A/B", ["E8002A", "E8002B"]), ("E6003AB壳程", ["E6003A", "E6003B"]),
    ("T8201A～C", ["T8201A", "T8201B", "T8201C"]), ("管P6001/1", ["P6001/1"]),
    ("装置外来", []), ("MeOH-1004", ["MEOH1004"])])
def test_a_table_cell_is_read_as_the_tags_it_names(raw, want):
    assert codes(raw) == want


@pytest.mark.parametrize("name, cls", [
    ("脱硫化氢塔顶回流罐", "PressureVessel"), ("脱硫化氢汽提塔顶后冷器", "TubularHeatExchanger"),
    ("产品分馏塔顶空冷器", "AirCoolingSystem"), ("产品分馏塔", "ProcessColumn"),
    ("加氢进料泵", "CentrifugalPump"), ("原料油过滤器", "LiquidFilter"),
    ("净化压缩空气过滤器", "GasFilter"), ("反应流出物/ 分馏塔进料换热器", "TubularHeatExchanger"),
    ("取样冷却器（壳程）", "TubularHeatExchanger"), ("绝热加氢反应器", "PressureVessel"),
    ("精制汽油采样器", None), ("消音器(C1101蒸汽)", None), ("阻火器", None), ("脱硫化氢汽提塔顶", None), ("", None)])
def test_an_equipment_name_is_read_by_how_it_ends(name, cls):
    assert equipment_class(name) == cls


def test_the_equipment_table_is_read_tag_by_tag(tmp_path):
    path = tmp_path / "equipment.csv"
    path.write_text("设备一览表\n序号,名称,位号,规格\n1,氧化锌脱硫反应器,\"R8002A,B\",立式\n"
                    "2,加氢进料泵,P6001AB,\n3,,V9999,\n4,吸附塔,T8021      A～C,\n", encoding="utf-8-sig")
    table = read_equipment_table(path)
    assert table == {"R8002A": "氧化锌脱硫反应器", "R8002B": "氧化锌脱硫反应器",
                     "P6001A": "加氢进料泵", "P6001B": "加氢进料泵",
                     "T8021A": "吸附塔", "T8021B": "吸附塔", "T8021C": "吸附塔"}
    assert listed_name(table, "R8002B") == "氧化锌脱硫反应器"
    assert listed_name(table, "P6001A,B") == listed_name(table, "P6001") == "加氢进料泵"
    assert listed_name(table, "P400") is None and listed_name(table, "V9999") is None


def _table(tmp_path, rows, name="pipes.csv"):
    path = tmp_path / name
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["管道表", "", ""])                      # a title row above the header
        w.writerow(["管线号", "起点", "终点"])
        w.writerows(rows)
    return path


def test_the_header_is_found_below_a_title_and_excel_reads_the_same(tmp_path):
    rows = [["P6001", "装置外来", "V6001"], ["P6002", "管P6001", "P6005A"]]
    from_csv = read_pipe_table(_table(tmp_path, rows))
    assert from_csv == [{"line": "P6001", "起点": "装置外来", "终点": "V6001"},
                        {"line": "P6002", "起点": "管P6001", "终点": "P6005A"}]
    from openpyxl import Workbook
    book = Workbook()
    book.active.append(["管道表"])
    book.active.append(["管线号", "起点", "终点"])
    for r in rows:
        book.active.append(r)
    book.save(tmp_path / "pipes.xlsx")
    assert read_pipe_table(tmp_path / "pipes.xlsx") == from_csv


def _sheet():
    """Line A from tank T-1 through valve V-1; line B on its own; line C reaching pump P-1."""
    d = Drawing()
    tank, valve = d.place("Tank", 0, 0, tag="T-1"), d.place("GateValve", 50, 0, tag="V-1")
    tee, pump = d.place("PipeTee", 100, 0), d.place("CentrifugalPump", 200, 0, tag="P-1")
    lone_a, lone_b = d.place("GateValve", 100, 100), d.place("GateValve", 150, 100)
    d.connect(tank.id, "out", valve.id, "in", line_number="P-6001")
    d.connect(valve.id, "out", tee.id, "a", line_number="P-6001")
    d.connect(tee.id, "b", pump.id, "suction", line_number="P-6003")
    d.connect(lone_a.id, "out", lone_b.id, "in", line_number="P-6002")
    return d


def _found(d, rows):
    table = [{"line": a, "起点": b, "终点": c} for a, b, c in rows]
    return [(f.kind, f.line, f.other) for f in disagreements(d, table)]


def test_lines_the_sheet_joins_raise_nothing_even_through_a_valve():
    assert _found(_sheet(), [("P6001", "T-1", "管P6003"), ("P6003", "管P6001", "P-1")]) == []


def test_a_line_the_table_joins_and_the_sheet_does_not_is_asked_about():
    assert _found(_sheet(), [("P6002", "管P6001", "")]) == [("table_join", "P-6002", "P-6001")]


def test_a_line_that_does_not_reach_its_equipment_is_asked_about():
    assert _found(_sheet(), [("P6002", "T-1", "")]) == [("table_end", "P-6002", "T-1")]


def test_a_path_through_equipment_does_not_join_two_lines():
    d = _sheet()
    tank = next(i for i in d.items if i.tag == "T-1")
    lone = next(i for i in d.items if i.dexpi_class == "GateValve" and i.x == 150)
    d.connect(lone.id, "out", tank.id, "in", line_number="P-6002")
    assert _found(d, [("P6002", "管P6001", "")]) == [("table_join", "P-6002", "P-6001")]
    assert _found(d, [("P6002", "T-1", "")]) == []


def test_what_is_not_on_this_sheet_is_not_checked():
    assert _found(_sheet(), [("P4999", "管P6001", ""), ("P6001", "管P4888", "V4999"),
                             ("P6001", "装置外来", "")]) == []


def test_a_pair_is_asked_about_once_from_whichever_side():
    assert len(_found(_sheet(), [("P6002", "管P6001", ""), ("P6001", "", "管P6002")])) == 1


def _sample(tmp_path):
    spec = importlib.util.spec_from_file_location("cad_sample", ROOT / "examples" / "cad_sample.py")
    sample = importlib.util.module_from_spec(spec)
    sys.modules["cad_sample"] = sample
    spec.loader.exec_module(sample)
    dxf = sample.write(tmp_path)[0]
    fields = {k: v for k, v in sample.MAPPING.items() if k in cad_import.Mapping.__dataclass_fields__}
    return dxf, fields


def test_on_a_cad_sheet_the_table_only_adds_questions_and_a_keep_clears_them(tmp_path):
    dxf, fields = _sample(tmp_path)
    plain, before = cad_import.load(dxf, cad_import.Mapping(**fields))
    # The vent line stops short on the sample; the table joins it to the nitrogen line.
    _table(tmp_path, [["VENT-3002", "T-101", "管N2-3001"], ["MeOH-1004", "", "E-101"]])
    mapping = cad_import.Mapping(**fields, pipe_table="pipes.csv")
    drawing, after = cad_import.load(dxf, mapping)
    added = [q for q in after.review if q["kind"].startswith("table_")]
    assert [q["kind"] for q in added] == ["table_join"] and set(added[0]["lines"]) == {"VENT-3002", "N2-3001"}
    assert [q for q in after.review if not q["kind"].startswith("table_")] == before.review
    assert len(drawing.pipes) == len(plain.pipes)                  # nothing joined on the table's word
    kept = cad_import.load(dxf, mapping, {"keep": [f"table_join|{added[0]['ref']}"]})[1]
    assert not [q for q in kept.review if q["kind"].startswith("table_")]
    assert json.dumps(added, ensure_ascii=False)
