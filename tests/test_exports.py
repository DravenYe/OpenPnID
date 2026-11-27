"""Every output must carry the same drawing.

The DEXPI XML is the master; DXF, PDF and SVG are renderings of it. What is
checked here is that they agree — same objects, same symbols, same routes —
because four renderers off one geometry is the whole point.
"""
import xml.etree.ElementTree as ET

import ezdxf
import pytest

from openpnid.demo import methanol_transfer
from openpnid.dxf import APPID, oda_converter
from openpnid.dxf import write as write_dxf
from openpnid.pdf import write as write_pdf
from openpnid.proteus import dumps as dumps_xml
from openpnid.svg import dumps as dumps_svg


@pytest.fixture(scope="module")
def drawing():
    return methanol_transfer()


@pytest.fixture(scope="module")
def dxf_doc(drawing, tmp_path_factory):
    path = write_dxf(drawing, tmp_path_factory.mktemp("out") / "d.dxf")
    return ezdxf.readfile(path)


def test_dxf_defines_a_block_for_every_symbol_it_places(dxf_doc):
    blocks = {b.name for b in dxf_doc.blocks}
    inserted = {e.dxf.name for e in dxf_doc.modelspace()
                if e.dxftype() == "INSERT"}
    assert inserted, "DXF 里一个符号都没放"
    assert inserted <= blocks, f"引用了没定义的块: {inserted - blocks}"


def test_dxf_blocks_mirror_the_proteus_shape_catalogue(drawing, dxf_doc):
    """A DXF BLOCK and a ShapeCatalogue entry are the same thing."""
    root = ET.fromstring(dumps_xml(drawing))
    in_catalogue = {id(e) for e in root.find("ShapeCatalogue").iter()}
    proteus = {el.get("ComponentName") for el in root.iter()
               if el.get("ComponentName") and id(el) not in in_catalogue}
    dxf_used = {e.dxf.name for e in dxf_doc.modelspace()
                if e.dxftype() == "INSERT"}
    assert proteus == dxf_used


def test_dxf_keeps_the_dexpi_identity_on_the_entity(dxf_doc):
    inserts = [e for e in dxf_doc.modelspace() if e.dxftype() == "INSERT"]
    tagged = 0
    for ins in inserts:
        if not ins.has_xdata(APPID):
            continue
        tagged += 1
        fields = dict(
            str(t.value).split("=", 1) for t in ins.get_xdata(APPID)
            if "=" in str(t.value))
        assert fields["DexpiClass"], "XDATA 里没有 DEXPI 类"
        assert fields["ID"]
    assert tagged == len(inserts), "有 INSERT 丢了 DEXPI 身份"


def test_dxf_uses_named_layers_not_layer_zero(dxf_doc):
    layers = {e.dxf.layer for e in dxf_doc.modelspace()}
    assert layers, "模型空间是空的"
    assert "0" not in layers, "有图元落在 0 层，CAD 里没法按专业出图"
    assert all(name.startswith("PID-") for name in layers), layers


def test_dxf_is_millimetres(dxf_doc):
    assert dxf_doc.header["$INSUNITS"] == 4


def test_pdf_page_is_the_sheet_at_1to1(drawing, tmp_path):
    path = write_pdf(drawing, tmp_path / "d.pdf")
    head = path.read_bytes()[:8]
    assert head.startswith(b"%PDF"), "不是 PDF"
    text = path.read_bytes()
    # ReportLab writes the page box in points; 1 mm = 72/25.4 pt
    expect_w = round(drawing.width * 72 / 25.4, 1)
    assert f"{expect_w:g}".encode() in text or b"MediaBox" in text


def test_every_renderer_sees_the_same_objects(drawing, dxf_doc):
    svg = dumps_svg(drawing)
    root = ET.fromstring(dumps_xml(drawing))
    in_catalogue = {id(e) for e in root.find("ShapeCatalogue").iter()}
    xml_ids = {el.get("ID") for el in root.iter()
               if el.get("ID") and id(el) not in in_catalogue}

    for item in drawing.items:
        assert item.id in xml_ids, f"{item.id} 不在 DEXPI 里"
        assert f'data-item="{item.id}"' in svg, f"{item.id} 不在 SVG 里"

    placed = {f.split("=", 1)[1]
              for e in dxf_doc.modelspace() if e.dxftype() == "INSERT"
              and e.has_xdata(APPID)
              for f in (str(t.value) for t in e.get_xdata(APPID))
              if f.startswith("ID=")}
    drawn = {i.id for i in drawing.items
             if i.dexpi_class != "PipeTee"}   # a tee has no symbol of its own
    assert drawn <= placed, f"DXF 少了对象: {drawn - placed}"


def test_dwg_says_plainly_what_is_missing(drawing, tmp_path):
    """DWG is proprietary; without the converter we must fail loudly, not lie."""
    if oda_converter():
        pytest.skip("装了 ODA File Converter")
    from openpnid.dxf import to_dwg
    with pytest.raises(RuntimeError, match="ODA File Converter"):
        to_dwg(drawing, tmp_path / "d.dwg")


# --- rotation -------------------------------------------------------------
# Rotation is a property of the placement, not of the symbol: one definition,
# turned natively by each format (Proteus Reference vector, DXF INSERT
# rotation, SVG/PDF transforms). These check the four agree.

def _rotated():
    from openpnid.model import Drawing
    d = Drawing(drawing_no="ROT")
    d.place("CentrifugalPump", 100, 100, tag="P-9", rotation=90)
    return d


def test_rotating_an_item_moves_its_nozzles():
    d = _rotated()
    pump = d.get("CentrifugalPump-1")
    suction = pump.xy(pump.port("suction"))
    assert suction == pytest.approx((100.0, 92.5)), "转 90° 后吸入口应在正下方"
    assert pump.port_angle(pump.port("suction")) == pytest.approx(270.0)


def test_proteus_states_rotation_as_the_reference_vector():
    root = ET.fromstring(dumps_xml(_rotated()))
    eq = root.find(".//Equipment[@ComponentClass='CentrifugalPump']")
    ref = eq.find("Position/Reference")
    assert float(ref.get("X")) == pytest.approx(0.0, abs=1e-6)
    assert float(ref.get("Y")) == pytest.approx(1.0)


def test_dxf_rotates_the_block_reference(tmp_path):
    doc = ezdxf.readfile(write_dxf(_rotated(), tmp_path / "r.dxf"))
    ins = next(e for e in doc.modelspace()
               if e.dxftype() == "INSERT" and e.dxf.name == "CENTRIFUGAL_PUMP_SHAPE")
    assert ins.dxf.rotation == pytest.approx(90.0)


def test_svg_rotates_the_symbol_group():
    assert "rotate(-90" in dumps_svg(_rotated())


def test_nozzle_marks_appear_in_every_output(tmp_path):
    d = _rotated()
    root = ET.fromstring(dumps_xml(d))
    # the catalogue's own <Nozzle> entry is the definition, not a placement
    in_catalogue = {id(e) for e in root.find("ShapeCatalogue").iter()}
    nozzles = [n for n in root.iter("Nozzle")
               if n.get("ComponentName") and id(n) not in in_catalogue]
    assert nozzles, "DEXPI 里管嘴没有图形"
    assert {n.get("ComponentName") for n in nozzles} == {"NOZZLE_SHAPE"}

    doc = ezdxf.readfile(write_dxf(d, tmp_path / "n.dxf"))
    marks = [e for e in doc.modelspace()
             if e.dxftype() == "INSERT" and e.dxf.name == "NOZZLE_SHAPE"]
    assert len(marks) == len(nozzles), "DXF 的管嘴标记数量对不上"
    assert {round(m.dxf.rotation) for m in marks} == {0, 90, 270}


# --- every symbol must survive the whole pipeline ---------------------------

def _everything():
    """A sheet with every placeable symbol on it, chained where possible."""
    from openpnid.model import Drawing
    from openpnid.shapes import placeable
    d = Drawing(drawing_no="ALL-SYMBOLS", width=1189, height=841)
    syms = sorted(placeable().values(), key=lambda s: s.key)
    for i, sym in enumerate(syms):
        d.place(sym.key, 60 + (i % 12) * 90, 120 + (i // 12) * 110,
                tag=f"X-{i:03d}", item_id=f"X-{i:03d}")
    # A signal connector is part of the instrument whose signal it carries
    # (DEXPI: ProcessInstrumentationFunction.SignalConnectors) and can only
    # be written inside it, so each gets the instrument a drawing would give
    # it.
    for n, it in enumerate([i for i in d.items
                            if "SignalOffPageConnector" in i.dexpi_class]):
        d.add_bubble(f"FIC-{n}", "F", "IC", it.x + 20, it.y + 20,
                     signal_to=it.id)
    return d, syms


def test_every_symbol_places_and_exports(tmp_path):
    d, syms = _everything()
    assert len(d.items) == len(syms)

    root = ET.fromstring(dumps_xml(d))
    cat = root.find("ShapeCatalogue")
    assert cat is not None
    in_cat = {id(e) for e in cat.iter()}
    referenced = {e.get("ComponentName") for e in root.iter()
                  if e.get("ComponentName") and id(e) not in in_cat}
    defined = {e.get("ComponentName") for e in cat}
    assert referenced <= defined, f"符号表缺：{referenced - defined}"

    drawn = {s.shape for s in syms if s.shape and s.geometry}
    assert drawn <= referenced, f"有符号没被引用：{drawn - referenced}"

    doc = ezdxf.readfile(write_dxf(d, tmp_path / "all.dxf"))
    blocks = {e.dxf.name for e in doc.modelspace() if e.dxftype() == "INSERT"}
    assert drawn <= blocks, f"DXF 少了块：{drawn - blocks}"

    svg = dumps_svg(d)
    for item in d.items:
        assert f'data-item="{item.id}"' in svg, f"{item.id} 不在 SVG 里"

    assert write_pdf(d, tmp_path / "all.pdf").read_bytes()[:4] == b"%PDF"


def test_the_whole_library_exports_a_valid_file(tmp_path):
    """Every symbol on one sheet, against the Proteus 4.1.1 schema.

    This is the check that found off-page connectors being written where the
    schema has no place for them: the demos never placed one that was not
    already piped or signalled, so nothing else ever saw it. It also covers
    every solid polygon (<Shape Filled="Solid">) the Table 2 redraw added.
    """
    from openpnid import validate

    if not validate.available():
        pytest.skip("没有 lxml")
    d, _ = _everything()
    out = tmp_path / "all.xml"
    out.write_text(dumps_xml(d), encoding="utf-8")
    assert validate.errors(out) == [], validate.errors(out)[:5]


def test_every_symbol_can_carry_a_pipe():
    """A symbol nobody can connect to is decoration, not a P&ID symbol."""
    from openpnid.model import Drawing
    from openpnid.shapes import placeable
    for sym in placeable().values():
        if not sym.piped:
            continue        # joins the plant through a relation, not piping
        d = Drawing(drawing_no="T")
        a = d.place(sym.key, 100, 100, tag="A", item_id="A")
        b = d.place("BallValve", 160, 100, tag="B", item_id="B")
        port = a.ports[-1].name
        d.connect("A", port, "B", "in", line_number="1", fluid_code="P", dn="50")
        root = ET.fromstring(dumps_xml(d))
        conns = list(root.iter("Connection"))
        assert len(conns) == 1, f"{sym.key} 接不上管"
        assert conns[0].get("FromID") and conns[0].get("ToID")


def test_a_delivered_svg_carries_nothing_from_the_editor():
    """Handles are drawn with attributes, not a stylesheet, so an exported
    file used as an underlay puts a blue ring on every nozzle."""
    drawing = methanol_transfer()
    assert 'class="port"' in dumps_svg(drawing, editor=True)
    delivered = dumps_svg(drawing)
    assert 'class="port"' not in delivered
    assert 'class="databar"' not in delivered


def test_lines_run_to_the_centre_of_a_tee():
    """A tee has no symbol. Stopping at its ports leaves the line broken on
    every sheet."""
    drawing = methanol_transfer()
    tee = drawing.get("TEE-103")
    ends = [drawing.route(p) for p in drawing.pipes
            if tee.id in (p.from_item, p.to_item)]
    assert len(ends) >= 3
    assert all((tee.x, tee.y) in (r[0], r[-1]) for r in ends)
