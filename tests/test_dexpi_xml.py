"""DEXPI XML, checked against the same plant read from Proteus.

The reference P&ID and C01 are one drawing in two formats, so the Proteus reader
is the answer key: what comes out of the two must agree.
"""
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from openpnid import proteus
from openpnid.importer import load
from test_import import FILES

ROOT = Path(__file__).resolve().parent.parent
REFERENCE = ROOT / "openpnid/samples/reference_pid.xml"
C01 = FILES["dexpi-ref"][0]


def _same_id(name: str) -> str:
    return re.sub(r"-(\d+)", r"\1", name)     # BallValve-1 here, BallValve1 there


def _edges(drawing, rename=str) -> set[frozenset]:
    return {frozenset((rename(p.from_item), rename(p.to_item))) for p in drawing.pipes}


@pytest.fixture
def reference():
    return load(REFERENCE)


@pytest.fixture
def both(reference):
    if not C01.exists():
        pytest.skip("缺样本")
    return load(C01)[0], reference[0]


def test_it_reads_the_official_reference_drawing(reference):
    drawing, report = reference
    assert (report.pipes, report.connections, report.nozzles) == (27, 31, 19)
    assert (len(drawing.bubbles), len(drawing.actuations)) == (4, 3)
    assert report.format == "DEXPI XML" and report.schema_version == "2.0.1"
    assert not report.skipped


def test_a_file_that_is_neither_format_is_refused(tmp_path):
    path = tmp_path / "other.xml"
    path.write_text("<Something/>", encoding="utf-8")
    with pytest.raises(ValueError, match="不是 DEXPI 文件"):
        load(path)


def test_the_two_formats_connect_the_same_objects(both):
    from_proteus, from_xml = both
    assert _edges(from_proteus, _same_id) == _edges(from_xml)


def test_the_two_formats_agree_on_every_line(both):
    def lines(drawing, rename=str):
        return {(rename(p.from_item), rename(p.to_item)):
                (p.line_number, p.fluid_code, p.dn, p.piping_class)
                for p in drawing.pipes}

    assert lines(both[0], _same_id) == lines(both[1])


def test_the_two_formats_place_things_in_the_same_spot(both):
    from_proteus, from_xml = both
    tags = {i.tag: i for i in from_proteus.items if i.tag}
    for item in from_xml.items:
        if item.kind == "equipment":
            assert (item.x, item.y) == pytest.approx((tags[item.tag].x, tags[item.tag].y))


def test_the_same_lines_are_left_open(both, reference):
    open_ends = {e["line_number"] for e in reference[1].open_ends}
    assert open_ends == {"47130", "47131", "47140", "47141"}


def test_nozzles_know_what_kind_they_are(reference):
    drawing, _ = reference
    tank = next(i for i in drawing.items if i.tag == "T4750")
    kinds = {p.sub_tag: p.nozzle_class for p in tank.ports}
    assert kinds["N7"] == "InstrumentNozzle"
    assert kinds["N8"] == "AccessNozzle"


def test_a_heat_exchanger_keeps_its_two_sides(reference):
    drawing, _ = reference
    exchanger = next(i for i in drawing.items if i.tag == "H1007")
    assert len({p.chamber_id for p in exchanger.ports} - {None}) == 2


def test_instruments_are_wired_as_in_the_other_format(both):
    def wiring(drawing, rename=str):
        return sorted((b.tag, b.first, b.loop, b.location, b.sensor_tag, b.actuator_tag,
                       rename(b.attached_to or ""), rename(b.signal_to or ""))
                      for b in drawing.bubbles)

    assert wiring(both[0], _same_id) == wiring(both[1])


def test_it_goes_out_as_valid_proteus_and_comes_back_the_same(reference, tmp_path):
    pytest.importorskip("lxml")
    from openpnid.validate import errors

    drawing, _ = reference
    path = proteus.write(drawing, tmp_path / "out.xml")
    assert not errors(path)
    assert _edges(load(path)[0]) == _edges(drawing)


def _with(tmp_path, edit) -> Path:
    tree = ET.parse(REFERENCE)
    edit({o.get("id"): o for o in tree.getroot().iter("Object") if o.get("id")})
    path = tmp_path / "edited.xml"
    tree.write(path, encoding="utf-8")
    return path


def _identify(obj, *pairs) -> None:
    holder = ET.SubElement(obj, "Components", property="PersistentIdentifiers")
    for context, value in pairs:
        ident = ET.SubElement(holder, "Object", type="Core/PersistentIdentifier")
        for name, text in (("Context", context), ("Value", value)):
            ET.SubElement(ET.SubElement(ident, "Data", property=name), "String").text = text


def test_a_persistent_identifier_is_the_objects_identity(tmp_path):
    path = _with(tmp_path, lambda o: _identify(o["BallValve1"], ("cmms", "84187274")))
    drawing, report = load(path)
    valve = drawing.get("BallValve1")
    assert (valve.persistent_context, valve.persistent_id) == ("cmms", "84187274")
    assert report.persistent_ids == 1

    written = proteus.dumps(drawing)
    assert 'Identifier="84187274"' in written and 'Context="cmms"' in written


def test_a_second_identifier_is_reported_not_quietly_lost(tmp_path):
    path = _with(tmp_path, lambda o: _identify(
        o["BallValve1"], ("cmms", "1"), ("erp", "2")))
    _, report = load(path)
    assert any("BallValve1" in line for line in report.skipped)


def test_a_connection_naming_several_ends_is_read_as_written(tmp_path):
    """The model allows one end per connection, so such a file is wrong. Taking
    the first would hide a line; every pairing keeps all of them in view."""
    def fan_out(objects):
        pipe = objects["Pipe6"]
        target = next(r for r in pipe.findall("References")
                      if r.get("property") == "TargetItem")
        target.set("objects", target.get("objects") + " #BallValve2")

    drawing, _ = load(_with(tmp_path, fan_out))
    edges = _edges(drawing)
    assert frozenset(("ButterflyValve1", "SwingCheckValve1")) in edges
    assert frozenset(("ButterflyValve1", "BallValve2")) in edges
