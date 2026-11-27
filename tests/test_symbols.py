"""Guardrails for the symbol library.

These are what make it safe to add the remaining ~110 DEXPI classes: a new
JSON file either satisfies all of this or the suite says which rule it broke.
"""
import re
import json
import xml.etree.ElementTree as ET

import pytest

from openpnid.demo import methanol_transfer
from openpnid.proteus import dumps
from openpnid.shapes import SYMBOL_DIR, library, svg_markup

KINDS = {"equipment", "piping_component", "off_page", "actuator", "annotation"}
# `text` is here because ISO 10628 separates a motor from a generator by the
# letter in the circle, and Proteus allows <Text> inside a Shape — the
# official reference files use it.
PRIMITIVES = {"polyline", "circle", "arc", "text"}
SIDES = {"west", "east", "north", "south"}


def symbols():
    return list(library().values())


def test_every_json_loads_and_the_key_matches_its_filename():
    for path in sorted(SYMBOL_DIR.glob("*.json")):
        if path.name.startswith("_"):
            continue
        doc = json.loads(path.read_text(encoding="utf-8"))
        assert doc["key"] == path.stem, f"{path.name} 的 key 与文件名不一致"


@pytest.mark.parametrize("sym", symbols(), ids=lambda s: s.key)
def test_symbol_is_well_formed(sym):
    assert sym.kind in KINDS
    for prim in sym.geometry:
        assert prim["type"] in PRIMITIVES
        if prim["type"] == "polyline":
            assert len(prim["points"]) >= 2
            assert all(len(p) == 2 for p in prim["points"])
        elif prim["type"] == "text":
            # Short, because it is a legend letter inside a symbol, not a
            # label: anything longer belongs in a Label, which is a separate
            # DEXPI object that can be edited and re-placed.
            assert len(prim["at"]) == 2
            assert 1 <= len(prim["text"]) <= 3, prim["text"]
            assert prim.get("height", 3.5) > 0
        else:
            assert len(prim["center"]) == 2
            assert prim["radius"] > 0
    for port in sym.ports:
        assert port.side in SIDES
    names = [p.name for p in sym.ports]
    assert len(names) == len(set(names)), f"{sym.key} 管嘴重名"


@pytest.mark.parametrize("sym", symbols(), ids=lambda s: s.key)
def test_placeable_symbol_carries_its_dexpi_identity(sym):
    if sym.draft:
        # A stub is a work item, not a symbol: it stays out of the catalogue
        # until its `todo` list is cleared, so it cannot break a drawing.
        assert sym.dexpi_class, f"{sym.key} 是草稿但没有 dexpi_class"
        assert not sym.placeable
        return
    if not sym.placeable:
        return
    assert sym.dexpi_class, f"{sym.key} 缺 dexpi_class"
    assert sym.rdl, f"{sym.key} 缺 RDL URI"
    if sym.piped:
        # Anything that carries process fluid must have nozzles. A symbol that
        # joins the plant through a DEXPI relation instead — an agitator the
        # vessel refers to, an actuator on a valve — says so with
        # `"piped": false`, so a forgotten port list still fails here.
        assert sym.ports, f"{sym.key} 没有管嘴，连不上管"
    else:
        assert not sym.ports, f"{sym.key} 声明了 piped:false 却带管嘴"


@pytest.mark.parametrize("sym", symbols(), ids=lambda s: s.key)
def test_ports_sit_on_the_symbol(sym):
    """A nozzle floating off its symbol is the drift this catches."""
    if not sym.geometry or not sym.ports:
        return
    minx, miny, maxx, maxy = sym.bbox()
    slack = 0.5
    for p in sym.ports:
        assert minx - slack <= p.dx <= maxx + slack, f"{sym.key}.{p.name} 在符号外"
        assert miny - slack <= p.dy <= maxy + slack, f"{sym.key}.{p.name} 在符号外"


@pytest.mark.parametrize("sym", symbols(), ids=lambda s: s.key)
def test_svg_markup_is_parseable(sym):
    ET.fromstring(f"<g>{svg_markup(sym)}</g>")


def test_shape_catalogue_resolves_every_component_name():
    """Nothing in the plant model may point at a shape the file does not carry."""
    root = ET.fromstring(dumps(methanol_transfer()))
    catalogue = root.find("ShapeCatalogue")
    assert catalogue is not None, "导出的 DEXPI 没有 ShapeCatalogue，等于没有图形"

    defined = {el.get("ComponentName") for el in catalogue}
    in_catalogue = {id(el) for el in catalogue.iter()}
    referenced = {el.get("ComponentName") for el in root.iter()
                  if el.get("ComponentName") and id(el) not in in_catalogue}

    assert referenced, "没有任何对象引用符号"
    assert referenced <= defined, f"引用了未定义的符号: {referenced - defined}"
    assert defined == referenced, f"符号表里有没人用的条目: {defined - referenced}"


def test_shape_catalogue_lists_each_shape_once():
    root = ET.fromstring(dumps(methanol_transfer()))
    names = [el.get("ComponentName") for el in root.find("ShapeCatalogue")]
    assert len(names) == len(set(names))
    ids = [el.get("ID") for el in root.find("ShapeCatalogue")]
    assert all(ids) and len(ids) == len(set(ids))


def test_catalogue_entries_carry_geometry_and_provenance():
    root = ET.fromstring(dumps(methanol_transfer()))
    for el in root.find("ShapeCatalogue"):
        prims = [c.tag for c in el
                 if c.tag in ("PolyLine", "Circle", "TrimmedCurve")]
        assert prims, f"{el.get('ComponentName')} 在符号表里没有几何"
        iso = el.find("GenericAttributes/GenericAttribute"
                      "[@Name='SymbolRegistrationNumberAssignmentClass']")
        if iso is not None:
            assert iso.get("Value"), "ISO 登记号为空"


# --- the symbol must agree with the DEXPI model ------------------------------

def _model_kinds():
    """dexpi_class -> (kind, Proteus element), straight from DEXPI 2.0.1."""
    import sys
    sys.path.insert(0, str(SYMBOL_DIR.parent.parent / "tools"))
    from dexpi_coverage import Model, ROOTS, XMI
    model = Model(XMI)
    out = {}
    for root, (kind, element) in ROOTS.items():
        for eid in model.leaves(root):
            out[model.name[eid]] = (kind, element)
    return out


@pytest.mark.parametrize("sym", symbols(), ids=lambda s: s.key)
def test_kind_matches_the_dexpi_model(sym):
    """A static mixer is Equipment in DEXPI, not a piping component.

    Get this wrong and the object is written into a PipingNetworkSegment
    instead of standing on its own with nozzles — wrong in the exported file,
    invisible on the sheet.
    """
    expected = _model_kinds().get(sym.dexpi_class)
    if expected is None:
        return          # annotation, or a class DEXPI models elsewhere
    kind, element = expected
    assert (sym.kind, sym.element) == (kind, element), (
        f"{sym.key}: DEXPI 说它是 {kind}/{element}，符号里写的是 "
        f"{sym.kind}/{sym.element}")


def test_the_extractor_still_runs():
    """It regenerates 26 of the symbols, so a broken one is a live hazard.

    Nothing else imports it, so without this a syntax error sits unnoticed
    until someone reruns the extraction and loses the library.
    """
    import subprocess
    import sys
    script = SYMBOL_DIR.parent.parent / "tools" / "extract_c01_shapes.py"
    res = subprocess.run([sys.executable, "-c",
                          f"import ast;ast.parse(open({str(script)!r}).read())"],
                         capture_output=True, text=True)
    assert res.returncode == 0, res.stderr


def test_no_symbol_carries_a_downstream_specific_field():
    """The library serves any DEXPI consumer, not one of them.

    `IsolationRole` used to sit in 83 datasheets and nothing read it — not even
    the eip module, which decides isolatability from the DEXPI class. A field that
    belongs to one use case does not belong in the shared library.
    """
    for sym in symbols():
        assert "IsolationRole" not in sym.datasheet, sym.key


# --- SymbolRegistrationNumber, as DEXPI 2.0.1 defines it -----------------------

# DEXPI Specification 2.0 (2025-10-10), Core::Diagram::Shape:
#   "[standard]:[version]-[id]-[transform]"
# with transform one of A (none), B/C/D (rotated 90/180/270), E (mirrored),
# F/G/H (mirrored and rotated). Example: "ISO10628:2012-2322-A".
REGISTRATION = re.compile(r"^[A-Za-z0-9]+:[0-9]{4}-[A-Za-z0-9]+-[A-H]$")


@pytest.mark.parametrize("sym", symbols(), ids=lambda s: s.key)
def test_symbol_registration_number_has_the_shape_dexpi_prescribes(sym):
    """A wrong registration number is worse than none: it asserts that a
    named standard depicts this symbol that way.

    The spec makes SymbolRegistrationNumber multiplicity 1 on a Shape, so a
    symbol without one exports an incomplete Shape. That gap is tracked in
    the symbol library README rather than guessed at here — inventing a
    number would be a citation to a standard nobody checked.
    """
    if not sym.iso_symbol:
        return
    assert REGISTRATION.match(sym.iso_symbol), (
        f"{sym.iso_symbol} 不符合 DEXPI 2.0.1 规定的 "
        f"[standard]:[version]-[id]-[transform] 格式，transform 取 A-H")


# --- the RDL URI must be the one DEXPI declares -----------------------------

def _spec_rdl() -> dict:
    """The URI printed on each class's page in DEXPI Specification 2.0.

    Cached in `_spec_rdl.json` so this needs no PDF and no network;
    `python tools/spec_rdl.py --json` regenerates it.
    """
    path = SYMBOL_DIR / "_spec_rdl.json"
    if not path.exists():
        pytest.skip("_spec_rdl.json 不在，跑 tools/spec_rdl.py --json")
    return json.loads(path.read_text(encoding="utf-8"))["rdl"]


@pytest.mark.parametrize("sym", symbols(), ids=lambda s: s.key)
def test_rdl_uri_is_the_one_the_specification_declares(sym):
    """A plausible URI is not a correct one.

    `tools/resolve_rdl.py` finds a POSC Caesar concept whose label matches
    the class name, and for five classes that produced a real PCA URI that
    DEXPI does not use — DEXPI maps those to sandbox.dexpi.org instead.
    Writing the PCA URI asserts a mapping the standard declines to make, and
    nothing downstream would catch it: the file parses, the class is right,
    only the identity is someone else's.
    """
    want = _spec_rdl().get(sym.dexpi_class)
    if want is None:
        return          # the specification gives this class no RDL
    assert sym.rdl == want, (
        f"{sym.dexpi_class} 的 RDL 与规范不符；跑 tools/spec_rdl.py --fix")


def test_a_letter_in_a_symbol_survives_the_round_trip(tmp_path):
    """ISO 10628 separates a motor from a generator by the letter in the
    circle, so the letter is not decoration — drop it and the two classes
    are one symbol on the sheet.

    Proteus carries it as <Text> inside the Shape, which the official
    reference files do too. Three renderers and the reader all have to know
    the primitive; each of them dispatched on type with an `else` that
    assumed an arc, so an unknown type was a crash rather than a gap.
    """
    from openpnid.model import Drawing
    from openpnid import dxf, pdf, proteus, svg
    from openpnid.importer import load

    d = Drawing(drawing_no="TXT")
    d.place("StorageTank", 100, 150, item_id="T-1")
    d.place("Crusher", 200, 150, item_id="CR-1")
    d.place("AlternatingCurrentMotor", 200, 220, item_id="M-1")
    d.place("AlternatingCurrentGenerator", 300, 220, item_id="G-1")
    d.connect("T-1", "out", "CR-1", "in", line_number="S-001", dn=200)

    path = tmp_path / "txt.xml"
    proteus.write(d, path)
    for write, name in ((dxf.write, "txt.dxf"), (pdf.write, "txt.pdf"),
                        (svg.write, "txt.svg")):
        write(d, tmp_path / name)          # must not raise on a text primitive

    root = ET.parse(path).getroot()
    letters = {t.get("String") for cat in root.iter("ShapeCatalogue")
               for t in cat.iter("Text")}
    assert {"M", "G"} <= letters, letters

    back, report = load(path)
    assert report.topology == 1.0
    assert {i.id for i in back.items} == {i.id for i in d.items}


def test_the_hand_drawn_equipment_claims_no_iso_number():
    """A symbol still drawn from general practice (自绘) carries no number.

    The ones that do carry one were redrawn to ISO 10628-2 Table 2 first,
    in `tools/make_iso_symbols.py`, and their provenance says so. Anything
    left in the "drawn by us, not checked against the standard" state is
    exactly the kind of drawing a number would misdescribe — the RDL URIs
    already showed what an unchecked citation costs."""
    import json as _json

    for path in sorted(SYMBOL_DIR.glob("*.json")):
        if path.name.startswith("_"):
            continue
        doc = _json.loads(path.read_text(encoding="utf-8"))
        if "自绘" in (doc.get("source") or ""):
            assert doc.get("iso_symbol") is None, (
                f"{doc['dexpi_class']}：自绘却声明了 ISO 登记号")


def test_mirroring_moves_the_registration_number_to_its_mirrored_letter():
    """DEXPI 2.0.1 p.111: the last part of a SymbolRegistrationNumber says how
    the Shape is transformed against the standard's depiction — A none,
    B/C/D rotated, E mirrored, F/G/H mirrored and rotated.

    So a mirrored Shape still has a registration number; it is a different
    one. Dropping it would throw away a citation we actually have, and
    keeping the unmirrored letter would claim the standard draws it this
    way round.
    """
    from openpnid.shapes import (drawn_as, get as get_symbol,
                                mirrored_registration)

    assert mirrored_registration("ISO10628:2012-2062-A") == \
        "ISO10628:2012-2062-E"
    assert mirrored_registration("ISO10628:2012-2062-B") == \
        "ISO10628:2012-2062-F"
    assert mirrored_registration(None) is None
    # Not a registration number: say nothing rather than invent a letter.
    assert mirrored_registration("nonsense") is None

    tank = get_symbol("StorageTank")
    assert tank.iso_symbol.endswith("-A")
    mirrored, _ = drawn_as(tank, True)
    # StorageTank carries no text, so drawn_as leaves it to the renderer;
    # the variant is still what a mirrored Shape would be called.
    from openpnid.shapes import mirrored_variant
    assert mirrored_variant(tank).iso_symbol.endswith("-E")


# --- ISO registration numbers: cited, never invented -------------------------

def _iso_tool():
    import sys
    sys.path.insert(0, str(SYMBOL_DIR.parent.parent / "tools"))
    import iso_symbols
    return iso_symbols


def test_every_registration_number_traces_to_a_source():
    """A registration number asserts that a named standard draws this symbol
    this way. One nobody checked is a citation nobody can defend.

    Two sources, and only two: the DEXPI C01 reference P&ID, and Table 2 of
    ISO 10628-2 for a symbol redrawn to it — where the number and the
    drawing are written in the same place. `PipeTee` used to carry
    ISO10628:2012-X8069-A — absent from C01, and in Table 2 the angle globe
    valve's number. That is the shape of the mistake this guards.
    """
    iso = _iso_tool()
    data = iso.report()
    assert not data["malformed"], data["malformed"]
    assert not data["off_c01"], (
        "这些登记号既不来自 C01，也不来自表 2 重绘: " + str(data["off_c01"]))


def test_a_redrawn_symbol_carries_the_drawing_its_number_names():
    """The number and the geometry of a redrawn symbol come from one table,
    and nothing else may write either. The C01 extractor once put C01's
    stem-less butterfly back under Table 2's X8075 — a real number on the
    wrong drawing, which no format check would ever catch."""
    import json
    import sys
    from pathlib import Path

    tools = SYMBOL_DIR.parent.parent / "tools"
    sys.path.insert(0, str(tools))
    from make_iso_symbols import TABLE

    by_class = {}
    for path in SYMBOL_DIR.glob("*.json"):
        if path.name.startswith("_"):
            continue
        doc = json.loads(path.read_text(encoding="utf-8"))
        by_class.setdefault(doc.get("dexpi_class") or doc.get("key"), doc)
    for entry in TABLE:
        doc = by_class[entry.cls]
        assert doc["iso_symbol"] == entry.number, entry.cls
        assert doc["geometry"] == entry.geometry, (
            f"{entry.cls} 的几何不是按表 2 重绘的那一份")


def test_a_symbol_with_no_shape_claims_no_registration_number():
    """The number belongs to a Shape. A symbol drawn by the lines that meet
    at it — a tee — has no Shape and no catalogue entry, so a number on it
    could not be attached to anything even if it were right."""
    iso = _iso_tool()
    assert not iso.report()["shapeless"], iso.report()["shapeless"]


def test_the_writer_refuses_a_number_that_is_not_one():
    """Filling these in from the standard is careful work, and a typo is
    indistinguishable from a citation, so the tool checks rather than
    trusting."""
    iso = _iso_tool()
    for bad in ("ISO10628-X9999-A01",        # the vendor convention
                "ISO10628:2012-X9999-Z",     # transform outside A-H
                "ISO10628:2012-X9999",       # no transform
                "nonsense"):
        with pytest.raises(SystemExit):
            iso.set_numbers([f"BallValve={bad}"])


def test_re_running_the_extractor_changes_nothing():
    """『提取可重跑』只有在重跑真的安全时才是一句可以对外说的话。

    它曾经不安全：脚本不认 `--help`，于是那次调用直接执行了提取，把 16 个
    符号文件的 `source` 冲回初始值，还把一个已经删掉的、查不到出处的 ISO
    登记号写了回来——因为那个号硬编码在脚本里，上次只删了 JSON。

    现在人工整理过的字段（出处、RDL、登记号、中文名、角色、属性表）在重跑
    时保留，只有来自参考图的几何和管嘴会更新。
    """
    import subprocess
    import sys

    root = SYMBOL_DIR.parent.parent
    before = {p.name: p.read_bytes() for p in SYMBOL_DIR.glob("*.json")}
    run = subprocess.run([sys.executable, "tools/extract_c01_shapes.py"],
                         cwd=root, capture_output=True, text=True)
    after = {p.name: p.read_bytes() for p in SYMBOL_DIR.glob("*.json")}
    assert run.returncode == 0, run.stderr
    changed = [n for n in before if before[n] != after.get(n)]
    assert not changed, f"重跑改动了这些文件: {changed}"


def test_the_extractor_invents_no_registration_number():
    """删 JSON 不删脚本，等于没删。"""
    src = (SYMBOL_DIR.parent.parent / "tools" / "extract_c01_shapes.py")
    text = src.read_text(encoding="utf-8")
    # 注释里提到它是为了解释为什么删掉，代码里赋值才是问题
    assert 'iso_symbol="ISO10628:2012-X8069-A"' not in text


def test_every_symbol_without_a_number_says_why():
    """DEXPI 2.0.1 makes the registration number mandatory on a Shape. A
    Shape without one is incomplete, so each gap has to be a decision on
    record — Table 2 has no such symbol, or its symbol does not say how the
    pipe attaches — and not something nobody got round to."""
    import sys

    tools = SYMBOL_DIR.parent.parent / "tools"
    sys.path.insert(0, str(tools))
    from make_iso_symbols import NOT_NUMBERED, TABLE

    iso = _iso_tool()
    silent = [name for _kind, name, _shape in iso.report()["missing"]
              if name not in NOT_NUMBERED]
    assert not silent, f"这些符号没有登记号，也没写原因: {silent}"
    # and nothing is both numbered and excused
    assert not {e.cls for e in TABLE} & set(NOT_NUMBERED)
