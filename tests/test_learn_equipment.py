"""The equipment unit (stage one): the category of each piece of equipment is re-derived
here from the ISO 10628-2 symbol it is drawn with, and checked against the DEXPI class
hierarchy; the pictures carry no tag and no pipe running through the equipment."""
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from learn import units
from openpnid import demo

ROOT = Path(__file__).resolve().parent.parent
UNIT = units.unit("equipment")
ITEMS = UNIT["items"]

# ISO 10628-2:2012 table 2, read off the local screenshots: registration number -> group
ISO_GROUP = {"2062": "vessel",      # 1.5 Tank, vessel with dished ends
             "X8101": "column",     # 2.2 Tray column (general)
             "2512": "exchanger",   # 3.4 Heat exchanger of floating head type
             "2322": "pump",        # 15.2 Pump, centrifugal type
             "X8094": "pump"}       # 15.6 Pump, reciprocating piston type
SUPER = {"Vessel": "vessel", "Pump": "pump", "HeatExchanger": "exchanger"}


def _obj(item):
    d = getattr(demo, item["sample"])()
    return d, next(i for i in d.items if i.tag == item["tag"])


def _iso(dexpi_class):
    sym = json.loads((ROOT / "openpnid" / "symbols" / f"{dexpi_class}.json").read_text(encoding="utf-8"))
    return sym["iso_symbol"].split("-")[1]                 # ISO10628:2012-2062-B -> 2062


def test_equipment_unit_covers_all_four_categories_from_more_than_one_sample():
    assert {i["answer"] for i in ITEMS} == {"vessel", "column", "exchanger", "pump"}
    assert len({i["sample"] for i in ITEMS}) >= 2               # not one drawing for everything


def test_equipment_answer_is_the_group_of_the_iso_symbol_it_is_drawn_with():
    for item in ITEMS:
        _, obj = _obj(item)
        assert ISO_GROUP[_iso(obj.dexpi_class)] == item["answer"], item["tag"]


def test_equipment_registration_numbers_in_the_explanation_are_the_ones_in_the_symbol_library():
    for item in ITEMS:
        _, obj = _obj(item)
        cited = re.findall(r"登记号 (X?\d+)", item["why"])
        assert cited and cited[0] == _iso(obj.dexpi_class), item["tag"]


def test_equipment_picture_hides_the_tag_and_rings_the_equipment():
    for item in ITEMS:
        assert "<style>text{display:none}</style>" in item["svg"], item["id"]
        assert 'stroke="#d81e2c"' in item["svg"]


def test_equipment_no_pipe_runs_through_the_equipment_in_the_picture():
    """A pipe drawn across a vessel would teach the learner that pipes go through equipment.
    The router used to draw three such routes on the distillation sample (fixed in 32d9f79)."""
    def through(seg, box, m=0.6):
        (x1, y1), (x2, y2) = seg
        x0, y0, xa, ya = box
        if abs(y1 - y2) < 1e-6:
            return y0 + m < y1 < ya - m and max(min(x1, x2), x0) + m < min(max(x1, x2), xa) - m
        if abs(x1 - x2) < 1e-6:
            return x0 + m < x1 < xa - m and max(min(y1, y2), y0) + m < min(max(y1, y2), ya) - m
        return False
    for item in ITEMS:
        d, obj = _obj(item)
        box = next((o.x0, o.y0, o.x1, o.y1) for o in d._obstacles() if o.owner == obj.id)
        for pipe in d.pipes:
            r = d.route(pipe)
            assert not any(through(s, box) for s in zip(r, r[1:])), (item["tag"], pipe.line_number)


def test_equipment_page_gets_no_answers_and_concepts_are_registered():
    page = units.public("equipment")
    assert page["review"] == "unreviewed"
    for it in page["items"]:
        assert set(it) <= {"id", "options"}
    text = str(page["items"])
    for secret in ("tag", "sample", "why", "concepts"):
        assert secret not in text
    for item in ITEMS:
        assert item["concepts"] and set(item["concepts"]) <= set(units.CONCEPTS)


def test_equipment_answering_gives_the_category_name():
    item = ITEMS[0]
    got = units.check("equipment", item["id"], item["answer"])
    assert got["correct"] and got["answer_label"] == units.unit("equipment")["labels"][item["answer"]]
    assert units.check("equipment", item["id"], "valve") is None             # not one of the options


def _spec_tool():
    spec = importlib.util.spec_from_file_location("dexpi_spec", ROOT / "tools" / "dexpi_spec.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["dexpi_spec"] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.skipif(_spec_tool().find_pdf() is None, reason="the DEXPI specification PDF is a local file")
def test_equipment_dexpi_classes_pages_and_supertypes_match_the_specification():
    def look(name):
        return subprocess.run([sys.executable, "-W", "ignore", str(ROOT / "tools" / "dexpi_spec.py"), "class", name],
                              capture_output=True, text=True, cwd=ROOT).stdout
    for item in ITEMS:
        _, obj = _obj(item)
        out = look(obj.dexpi_class)
        parent = re.search(r"上级类（[^）]*）：(\w+)", out).group(1)   # the Supertypes column (D-09)
        assert SUPER.get(parent, "column" if obj.dexpi_class == "ProcessColumn" else None) == item["answer"]
        for name, page in re.findall(r"([A-Z][A-Za-z]+)（第 (\d+) 页）", item["why"]):
            assert f"（规范第 {page} 页）" in look(name), (item["tag"], name, page)
