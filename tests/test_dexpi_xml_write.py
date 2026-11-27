"""What goes out as DEXPI XML: valid by DEXPI's own definitions, and complete.

A file can pass the XML schema and still give a pump a property no pump has, so
everything here goes through both `schema_errors()` and `errors()`. Both were
checked against the published reference P&ID, which passes, and a broken file,
which does not.
"""
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from openpnid import dexpi_model, dexpi_xml_write as writer
from openpnid.demo import distillation, methanol_transfer, pump_loop
from openpnid.importer import load
from test_import import FILES

ROOT = Path(__file__).resolve().parent.parent
REFERENCE = ROOT / "openpnid/samples/reference_pid.xml"
SOURCES = {
    "pump": pump_loop, "methanol": methanol_transfer, "distillation": distillation,
    "reference": lambda: load(REFERENCE)[0],
    "c01-proteus": lambda: load(FILES["dexpi-ref"][0])[0],
}


def _drawing(name):
    if name == "c01-proteus" and not FILES["dexpi-ref"][0].exists():
        pytest.skip("缺样本")
    return SOURCES[name]()


@pytest.fixture
def written(request, tmp_path):
    drawing = _drawing(request.param)
    return drawing, writer.write(drawing, tmp_path / "out.dexpi.xml")


def test_the_checks_pass_the_published_file():
    pytest.importorskip("lxml")
    assert not dexpi_model.schema_errors(REFERENCE)
    assert not dexpi_model.errors(REFERENCE)


@pytest.mark.parametrize("edit, says", [
    (lambda o: o.set("type", "Plant/Piping.NoSuchValve"), "没有这个类"),
    (lambda o: o.set("type", "Plant/Piping.PipingComponent"), "抽象类"),
    (lambda o: ET.SubElement(ET.SubElement(o, "Data", property="Wrong"), "String"), "没有属性"),
    (lambda o: ET.SubElement(o, "References", objects="#Nobody", property="PerformedRoles"),
     "不存在"),
])
def test_the_model_check_catches_what_the_schema_lets_through(tmp_path, edit, says):
    tree = ET.parse(REFERENCE)
    edit(next(o for o in tree.getroot().iter("Object") if o.get("id") == "BallValve1"))
    path = tmp_path / "broken.xml"
    tree.write(path, encoding="utf-8")
    assert any(says in line for line in dexpi_model.errors(path))


@pytest.mark.parametrize("written", list(SOURCES), indirect=True)
def test_it_passes_the_published_schema(written):
    pytest.importorskip("lxml")
    assert not dexpi_model.schema_errors(written[1])


@pytest.mark.parametrize("written", list(SOURCES), indirect=True)
def test_it_says_nothing_dexpi_does_not_define(written):
    assert not dexpi_model.errors(written[1])


def _by_position(drawing):
    return {(round(i.x, 1), round(i.y, 1), i.dexpi_class): i for i in drawing.items
            if not drawing.owner_of(i.id) and i.dexpi_class != "Chamber"}


@pytest.mark.parametrize("written", list(SOURCES), indirect=True)
def test_every_object_comes_back_where_it_was_with_its_name(written):
    drawing, path = written
    back = _by_position(load(path)[0])
    for key, item in _by_position(drawing).items():
        assert key in back, key
        name = item.tag or (item.off_page.number if item.off_page else None)
        if name:
            assert back[key].tag == name, key


@pytest.mark.parametrize("written", list(SOURCES), indirect=True)
def test_every_line_comes_back(written):
    drawing, path = written
    back = load(path)[0]

    def spot(d, item_id):
        i = d.get(item_id)
        return round(i.x, 1), round(i.y, 1)

    def lines(d):
        return {(frozenset((spot(d, p.from_item), spot(d, p.to_item))),
                 p.line_number, p.fluid_code, p.dn) for p in d.pipes}

    assert lines(drawing) == lines(back)


@pytest.mark.parametrize("written", list(SOURCES), indirect=True)
def test_instruments_come_back_wired(written):
    drawing, path = written
    back = load(path)[0]

    def wiring(d):
        return sorted((b.tag, b.first, b.location, round(b.x, 1), round(b.y, 1), b.loop)
                      for b in d.bubbles)

    assert wiring(drawing) == wiring(back)
    assert len(back.actuations) == len(drawing.actuations)


def test_chambers_and_nozzle_kinds_survive(tmp_path):
    drawing = load(REFERENCE)[0]
    back = load(writer.write(drawing, tmp_path / "out.xml"))[0]
    tags = {i.tag: i for i in back.items}
    assert len({p.chamber_id for p in tags["H1007"].ports} - {None}) == 2
    assert {p.nozzle_class for p in tags["T4750"].ports} >= {"InstrumentNozzle", "AccessNozzle"}


def test_a_drawn_objects_identity_survives(tmp_path):
    drawing = methanol_transfer()
    back = load(writer.write(drawing, tmp_path / "out.xml"))[0]
    ours = {i.persistent_id for i in drawing.items if i.kind != "actuator"}
    assert ours <= {i.persistent_id for i in back.items}
    assert {p.persistent_id for p in drawing.pipes} == {p.persistent_id for p in back.pipes}


def test_quantities_keep_their_units(tmp_path):
    drawing = load(REFERENCE)[0]
    back = load(writer.write(drawing, tmp_path / "out.xml"))[0]
    tank = next(i for i in back.items if i.tag == "T4750")
    # NominalCapacityVolume is the tank's 容积 field since 2026-11-24 (D-14).
    first = next(i for i in drawing.items if i.tag == "T4750").attrs["Volume"]
    assert tank.attrs["Volume"] == first and first.split()[-1] in ("MetreCubed", "Litre")


def test_what_the_format_cannot_hold_is_reported():
    _, report = writer.build(methanol_transfer())
    assert any("Service" in line for line in report.dropped)


def test_a_symbol_nobody_could_name_is_flagged(tmp_path):
    import sys
    sys.path.insert(0, str(ROOT / "examples"))
    import cad_sample
    from openpnid import cad_import

    dxf, _ = cad_sample.write(tmp_path)
    drawing, _ = cad_import.load(dxf, cad_import.Mapping(**cad_sample.MAPPING),
                                 cad_sample.CORRECTIONS)
    _, report = writer.build(drawing)
    assert set(report.stand_ins) == {"V-105", "CV-102"}
    assert not dexpi_model.errors(writer.write(drawing, tmp_path / "cad.xml"))


def test_the_command_line_offers_both(tmp_path):
    from openpnid.__main__ import main

    assert main(["export", "pump", "-f", "xml", "dexpi", "-o", str(tmp_path),
                 "--name", "p"]) == 0
    assert ET.parse(tmp_path / "p.xml").getroot().tag == "PlantModel"
    assert ET.parse(tmp_path / "p.dexpi.xml").getroot().tag == "Model"


def test_the_editor_offers_both():
    from openpnid import server

    client = server.app.test_client()
    assert b"PlantModel" in client.get("/api/export.xml").data
    assert b"<Model " in client.get("/api/export.dexpi.xml").data
    page = (ROOT / "openpnid/web/index.html").read_text(encoding="utf-8")
    assert '"exportDexpi"' in page.replace("id=", "") or "exportDexpi" in page
    assert ">Proteus XML<" in page


# -- FINDINGS-DEXPI D-05, D-11, D-14, D-15 ------------------------------------

def _objects(text: str) -> dict[str, ET.Element]:
    return {o.get("id"): o for o in ET.fromstring(text).iter("Object") if o.get("id")}


def test_a_valve_tag_is_its_component_number_and_an_old_file_still_reads(tmp_path):
    """D-05: p. 340 makes PipingComponentNumber the identifier and the name a
    classification; the reference P&ID and pyDEXPI write tags there."""
    valve = _objects(writer.dumps(distillation()))["V_201A"]
    said = {d.get("property"): d.findtext("String") for d in valve.findall("Data")}
    assert said.get("PipingComponentNumber") == "V-201A" and "PipingComponentName" not in said
    old = writer.dumps(distillation()).replace('property="PipingComponentNumber"',
                                               'property="PipingComponentName"')
    (tmp_path / "old.xml").write_text(old, encoding="utf-8")
    assert "V-201A" in {i.tag for i in load(tmp_path / "old.xml")[0].items}


def test_the_reference_valves_keep_number_as_tag_and_name_as_classification(tmp_path):
    back = load(writer.write(load(REFERENCE)[0], tmp_path / "out.xml"))[0]
    butterfly = next(i for i in load(REFERENCE)[0].items if i.attrs.get("PipingComponentName") == "66KL21")
    again = next(i for i in back.items if i.attrs.get("PipingComponentName") == "66KL21")
    assert butterfly.tag == again.tag and butterfly.tag != "66KL21"


def test_instrument_lines_are_written_with_their_ends_and_drawn(tmp_path):
    """D-11: both kinds of line, Source and Target as p. 293 allows."""
    text = writer.dumps(distillation())
    objs = _objects(text)
    lines = [o for o in objs.values() if o.get("type").endswith(("MeasuringLineFunction", "SignalLineFunction"))]
    assert len(lines) == 9
    for line in lines:
        ends = {r.get("property"): objs[r.get("objects").lstrip("#")].get("type") for r in line.findall("References")}
        if line.get("type").endswith("MeasuringLineFunction"):
            assert ends == {"Source": "Plant/Instrumentation.ProcessSignalGeneratingFunction",
                            "Target": "Plant/Instrumentation.ProcessInstrumentationFunction"}
        else:
            assert ends == {"Source": "Plant/Instrumentation.ProcessInstrumentationFunction",
                            "Target": "Plant/Instrumentation.ActuatingFunction"}
    drawn = {r.get("objects").lstrip("#") for r in ET.fromstring(text).iter("References")
             if r.get("property") == "Represents"}
    assert all(line.get("id") in drawn for line in lines)
    path = writer.write(distillation(), tmp_path / "out.xml")
    assert not dexpi_model.schema_errors(path) and not dexpi_model.errors(path)


@pytest.mark.parametrize("value, kept", [("1.6 MPa", "1.6 Megapascal"), ("0.6MPa(g)", "0.6 Megapascal"),
                                         ("10 barg", "10.0 Bar"), ("0.5 MegaPascal", "0.5 Megapascal")])
def test_a_design_pressure_with_a_unit_goes_to_the_chamber_and_comes_back(tmp_path, value, kept):
    """D-14: the design conditions are a chamber's (p. 491, 497), the service the description."""
    d = distillation()
    tower = next(i for i in d.items if i.tag == "T-201")
    tower.attrs.update(Service="脱苯塔", DesignP=value, DesignT="150 ℃", Material="SS304")
    _, report = writer.build(d)
    assert not [x for x in report.dropped if x.startswith("T-201.")]
    path = writer.write(d, tmp_path / "out.xml")
    assert not dexpi_model.schema_errors(path) and not dexpi_model.errors(path)
    back = next(i for i in load(path)[0].items if i.tag == "T-201")
    assert (back.attrs["Service"], back.attrs["DesignP"], back.attrs["Material"]) == ("脱苯塔", kept, "SS304")
    assert back.attrs["DesignT"] == "150.0 DegreeCelsius"


@pytest.mark.parametrize("value", ["常压", "0.1 MPa(a)", "未知（未给）", "1.6"])
def test_a_design_pressure_that_is_not_a_gauge_number_is_reported_not_guessed(value):
    d = distillation()
    next(i for i in d.items if i.tag == "T-201").attrs["DesignP"] = value
    _, report = writer.build(d)
    assert f"T-201.DesignP（{value}）" in report.dropped
    assert "UpperLimitDesignPressure" not in writer.dumps(d)


def test_one_design_pressure_for_two_chambers_is_not_put_on_either():
    d = methanol_transfer()
    exchanger = next(i for i in d.items if i.tag == "E-101")
    assert len({p.chamber_id for p in exchanger.ports if p.chamber_id}) == 2
    exchanger.attrs["DesignP"] = "1.0 MPa"
    _, report = writer.build(d)
    assert any(x.startswith("E-101.DesignP（") for x in report.dropped)


def test_each_chamber_takes_its_own_design_values_and_they_come_back(tmp_path):
    """D-14: tube and shell side each carry their own design conditions."""
    d = methanol_transfer()
    d.update_item("E-101", attrs={"DesignP@tube": "1.6 MPa", "DesignT@tube": "80 ℃",
                                  "DesignP@shell": "0.6 MPa", "Material@shell": "16MnR"})
    root, report = writer.build(d)
    assert not [x for x in report.dropped if "@" in x]
    exchanger = next(o for o in root.iter("Object")
                     if o.findtext("Data[@property='TagName']/String") == "E-101")
    chambers = {c.findtext("Data[@property='SubTagName']/String"): c
                for c in exchanger.iter("Object") if c.get("type").endswith(".Chamber")}
    assert set(chambers) == {"tube", "shell"}
    assert chambers["tube"].find("Data[@property='UpperLimitDesignPressure']") is not None
    assert chambers["shell"].find("Data[@property='UpperLimitDesignPressure']") is not None
    assert chambers["shell"].findtext("Data[@property='MaterialOfConstructionCode']/String") == "16MnR"
    assert chambers["tube"].find("Data[@property='MaterialOfConstructionCode']") is None

    path = writer.write(d, tmp_path / "x.xml")
    back = next(i for i in load(path)[0].items if i.tag == "E-101")
    assert sorted(back.chambers.values()) == ["shell", "tube"]
    assert back.attrs["DesignP@tube"].startswith("1.6") and back.attrs["Material@shell"] == "16MnR"
    assert "DesignP@shell" in back.attrs and "DesignT@shell" not in back.attrs


def test_a_new_exchanger_offers_each_side_s_design_fields():
    from openpnid.model import Drawing
    d = Drawing()
    e = d.place("TubularHeatExchanger", 100, 100, "E-1")
    assert sorted(e.chambers.values()) == ["shell", "tube"]
    assert {"DesignP@tube", "DesignP@shell", "Material@tube"} <= set(e.attrs)


def test_a_four_way_junction_is_two_tees_in_the_file_and_one_when_read(tmp_path):
    """D-15: PipeTee has three ends (p. 356) and DEXPI has no cross."""
    d = distillation()
    tees = [o for o in ET.fromstring(writer.dumps(d)).iter("Object")
            if o.get("type") == "Plant/Piping.PipeTee"]
    assert len(tees) == 2 and all(
        len([n for n in t.iter("Object") if n.get("type") == "Plant/Piping.PipingNode"]) == 3 for t in tees)
    back = load(writer.write(d, tmp_path / "out.xml"))[0]
    assert len([i for i in back.items if i.dexpi_class == "PipeTee"]) == 1
    assert len(back.pipes) == len(d.pipes)


def test_a_segment_says_where_it_starts_and_ends():
    """A segment's SourceItem is "the item at which the PipingNetworkSegment starts",
    its SourceNode the node, and Target the same for the end (2.0.1). Readers such as
    pyDEXPI hold the file to it."""
    root = ET.fromstring(writer.dumps(pump_loop()))
    ends = [{r.get("property"): r.get("objects") for r in s.findall("References")}
            for s in root.iter("Object") if s.get("type") == "Plant/Piping.PipingNetworkSegment"]
    # Tank nozzle -> V-101: starts with the pipe from the nozzle, ends at the valve it holds.
    assert ends[0] == {"SourceItem": "#Nozzle_2", "SourceNode": "#out_2", "TargetItem": "#BallValve_1"}
    # V-101 -> pump suction: a pipe between two things it does not hold.
    assert ends[1] == {"SourceItem": "#BallValve_1", "SourceNode": "#out",
                       "TargetItem": "#Nozzle_3", "TargetNode": "#suction"}


def test_an_end_only_a_coordinate_joined_is_left_open():
    """A guessed end is written as no end at all, so the segment names none there either."""
    d = pump_loop()
    d.pipes[1].inferred_end = "target"
    root = ET.fromstring(writer.dumps(d))
    second = [s for s in root.iter("Object") if s.get("type") == "Plant/Piping.PipingNetworkSegment"][1]
    assert {r.get("property") for r in second.findall("References")} == {"SourceItem", "SourceNode"}


def test_a_component_s_piping_class_is_the_standard_piping_class_code():
    """D-14: the field OpenPnID calls PipingClass is DEXPI's PipingClassCode."""
    from openpnid.model import Drawing
    d = Drawing()
    d.place("GateValve", 100, 100, "V-1").attrs["PipingClass"] = "A1B"
    root, report = writer.build(d)
    assert "V-1.PipingClass" not in report.dropped
    assert [o.findtext("String") for o in root.iter("Data")
            if o.get("property") == "PipingClassCode"] == ["A1B"]
