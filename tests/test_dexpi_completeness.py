"""What has to be *in* the DEXPI file, not just on our own sheet.

Measured against the C01 reference: a file that carries topology but no text
opens in a DEXPI viewer as unlabelled symbols, and instrumentation that lives
only in our SVG is instrumentation nobody downstream can read.
"""
import collections
import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from openpnid.demo import distillation, methanol_transfer
from openpnid.layout import pipe_label_text
from openpnid.proteus import dumps


@pytest.fixture(scope="module")
def drawing():
    return distillation()


@pytest.fixture(scope="module")
def plant(drawing):
    """The model without the ShapeCatalogue, which reuses the same tags."""
    root = ET.fromstring(dumps(drawing))
    cat = root.find("ShapeCatalogue")
    skip = {id(e) for e in cat.iter()} if cat is not None else set()
    return root, skip


def _in_plant(plant, tag):
    root, skip = plant
    return [e for e in root.iter(tag) if id(e) not in skip]


def test_every_tagged_object_gets_a_drawn_label(drawing, plant):
    """All but a control valve's actuator: the valve's own tag and bubble name
    it, and a third label beside them is what crowded pilot sheet A's
    control valve station. Its tag is still in the file, as an attribute."""
    labelled = {t.get("String") for t in _in_plant(plant, "Text")}
    for item in drawing.items:
        if not item.tag:
            continue
        if item.kind == "actuator":
            assert item.tag in dumps(drawing)
            continue
        assert item.tag in labelled, f"{item.tag} 在文件里没有文字标注"


def test_a_label_is_tied_to_the_attribute_it_shows(plant):
    """Not free text: the label points at the attribute, so they cannot drift.

    Sheet furniture is exempt — "项目 Project" is a printed caption, not a
    view of anybody's attribute.
    """
    labels = [l for l in _in_plant(plant, "Label")
              if not (l.get("ID") or "").startswith("Label-Border")]
    assert labels
    for lab in labels:
        ref = lab.find("Text/TextStringFormatSpecification/"
                       "ObjectAttributesReference")
        assert ref is not None, f"{lab.get('ID')} 是游离文字"
        assert ref.get("ItemID") and ref.get("DependantAttribute")


def test_the_sheet_frame_travels_in_the_file(plant):
    """A reader must be able to draw the sheet, not just know its bounds."""
    border = _in_plant(plant, "DrawingBorder")[0]
    assert len(border.findall("PolyLine")) > 20, "图框只有范围、没有线"
    captions = [l for l in _in_plant(plant, "Label")
                if (l.get("ID") or "").startswith("Label-Border")]
    assert captions, "标题栏文字没进文件"


def test_one_label_per_line_number_not_per_segment(drawing, plant):
    texts = [t.get("String") for t in _in_plant(plant, "Text")]
    wanted = {pipe_label_text(p) for p in drawing.pipes if p.line_number}
    for text in wanted:
        assert texts.count(text) == 1, f"管线号 {text} 标了 {texts.count(text)} 次"


def test_the_line_number_does_not_repeat_the_fluid_code(drawing):
    for pipe in drawing.pipes:
        if pipe.fluid_code and pipe.line_number:
            text = pipe_label_text(pipe)
            assert not text.startswith(pipe.fluid_code + "-" + pipe.fluid_code)


def test_instrument_bubbles_reach_the_file(drawing, plant):
    pifs = _in_plant(plant, "ProcessInstrumentationFunction")
    assert len(pifs) == len(drawing.bubbles), "仪表泡只画在我们自己的图上"
    ids = {p.get("ID") for p in pifs}
    assert ids == {b.id for b in drawing.bubbles}
    loops = _in_plant(plant, "InstrumentationLoopFunction")
    assert len(loops) == sum(1 for b in drawing.bubbles if b.loop)


def test_a_bubble_states_its_loop_in_three_parts(drawing, plant):
    """检测功能 → 信息流 → 执行功能，各自成对象，不是泡上一条笼统的关联。"""
    pifs = {p.get("ID"): p for p in
            _in_plant(plant, "ProcessInstrumentationFunction")}
    for b in drawing.bubbles:
        pif = pifs[b.id]
        if b.attached_to:
            gen = pif.find("ProcessSignalGeneratingFunction")
            assert gen is not None, f"{b.tag} 没有检测功能"
            located = {a.get("ItemID") for a in gen.findall("Association")
                       if a.get("Type") == "is located in"}
            # What it measures, or the nozzle of it the measurement is taken at (D-01).
            item = next((i for i in drawing.items if i.id == b.attached_to), None)
            nozzle = item.port(b.attached_port).nozzle_id if item and b.attached_port else None
            assert located & {b.attached_to, nozzle}, f"{b.tag} 没说它测的是什么"
            flows = [f for f in pif.findall("InformationFlow")
                     if f.get("ComponentClass") == "MeasuringLineFunction"]
            assert flows, f"{b.tag} 没有测量线"
            assert flows[0].find("CenterLine") is not None, "测量线没有几何"
        if b.signal_to:
            act = pif.find("ActuatingFunction")
            assert act is not None, f"{b.tag} 没有执行功能"
            flows = [f for f in pif.findall("InformationFlow")
                     if f.get("ComponentClass") == "SignalLineFunction"]
            assert flows, f"{b.tag} 没有信号线"
            ends = {a.get("ItemID") for a in flows[0].findall("Association")}
            assert act.get("ID") in ends


def test_an_actuating_function_points_at_the_system_that_fulfils_it(plant):
    for act in _in_plant(plant, "ActuatingFunction"):
        fulfilled = [a.get("ItemID") for a in act.findall("Association")
                     if a.get("Type") == "is fulfilled by"]
        if fulfilled:
            assert fulfilled[0].startswith("ActuatingSystem")


def test_the_sheet_itself_is_an_object(plant):
    assert _in_plant(plant, "MetaData"), "没有 MetaData"
    drw = _in_plant(plant, "Drawing")
    assert drw and drw[0].get("Name")
    assert _in_plant(plant, "DrawingBorder")


def test_we_now_emit_what_the_reference_drawing_emits():
    """The gap that started this: C01 has these, we had none of them."""
    root = ET.fromstring(dumps(methanol_transfer()))
    cat = root.find("ShapeCatalogue")
    skip = {id(e) for e in cat.iter()}
    have = collections.Counter(e.tag for e in root.iter() if id(e) not in skip)
    for tag in ("Label", "Text", "TextStringFormatSpecification",
                "ObjectAttributesReference", "MetaData", "Drawing",
                "DrawingBorder", "ProcessInstrumentationFunction"):
        assert have[tag] > 0, f"还是没有 {tag}"


# --- the audit's denominator must stay honest --------------------------------

def _tool():
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    import dexpi_coverage
    return dexpi_coverage


def test_every_dexpi_leaf_class_lands_in_a_bucket():
    """Coverage is a fraction, and a fraction is only honest if the
    denominator is complete.

    The old number, 83/129, counted three branches — the ones whose leaves
    need a ShapeCatalogue entry. That silently left out things that are just
    as much drawn (the instrument bubble, the actuator, the off-page
    connectors), so the percentage flattered us. Now every leaf class of
    DEXPI 2.0.1 is placed in exactly one bucket and only `symbol` is the
    denominator. An unclassified class means the rules missed something: fail
    loudly rather than quietly shrink the divisor.
    """
    dc = _tool()
    data = dc.audit(dc.Model(dc.XMI))
    assert data["unclassified"] == [], (
        "这些 DEXPI 2.0.1 叶子类没有归类，覆盖率的分母就不完整: "
        + ", ".join(data["unclassified"]))
    assert sum(len(v) for v in data["buckets"].values()) == data["leaves"]


def test_the_palette_groups_are_in_sync_with_the_library():
    """`_groups.json` is generated. Add a symbol, forget to regenerate, and it
    lands in the wrong drawer — with no error anywhere."""
    dc = _tool()
    from openpnid.catalog import palette_groups

    assert palette_groups()["groups"] == dc.groups_table(dc.Model(dc.XMI)), (
        "分组表过期了，跑 python tools/dexpi_coverage.py --groups")


def test_every_palette_entry_knows_its_drawer():
    from openpnid.catalog import catalog_payload
    for entry in catalog_payload():
        assert entry["group"], entry["id"]
        assert entry["group_label"], entry["id"]


def test_nothing_is_drawn_that_dexpi_says_is_not():
    """A symbol file for a class in the `internal` or `logical` bucket means
    one of the two is wrong, and both are worth knowing about.

    This caught Sensorwell: a thermowell has a symbol file and is drawn on
    every P&ID, but the audit had it filed as an equipment-internal part, so
    it sat outside the denominator and inflated the percentage.
    """
    dc = _tool()
    model = dc.Model(dc.XMI)
    data, buckets = dc.audit(model), dc.classify(model)
    stray = {c: buckets.get(c) for c in dc.covered()
             if c not in data["need_symbol"]}
    assert not stray, (
        "这些类有符号文件，却不在 symbol 桶里，分母和符号库对不上: "
        + ", ".join(f"{k}({v})" for k, v in sorted(stray.items())))


def test_the_process_package_is_reported_as_a_gap_not_hidden():
    """DEXPI 2.0.1's Process package (PFD/BFD) is part of the same standard.

    Calling it 'another model' would be a way of not counting it. It is a
    gap in OpenPnID, and the audit has to keep saying so.
    """
    dc = _tool()
    data = dc.audit(dc.Model(dc.XMI))
    assert data["buckets"]["process"], "Process 包消失了"
    assert "尚未实现" in dc.BUCKET_LABEL["process"]


def test_an_abstract_class_borrows_no_uri_from_its_neighbour():
    """An abstract class prints no RDL line. Read past its end, the next URI
    in the text is the following class's, and looks just as real."""
    import json

    rdl = json.loads((Path(__file__).resolve().parent.parent / "openpnid/symbols"
                      / "_spec_rdl.json").read_text(encoding="utf-8"))["rdl"]
    assert "SignalConveyingFunctionTarget" not in rdl
    assert "PipingNetworkSegmentItem" not in rdl
    assert rdl["ProcessSafetyFunction"].endswith("/ProcessSafetyFunction")
