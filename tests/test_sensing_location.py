"""D-01：测点位置（SensingLocation）不能是设备。

DEXPI 2.0.1 第 286 页：ProcessSignalGeneratingFunction 的 SensingLocation 指向一个
SensingLocation；它的具体类是管嘴、Mount（第 645 页）、管道元件和管段，设备不在其中。
测在设备上时，选了管嘴就指管嘴，没选就在设备上写一个 Mount 指过去。
Proteus 4.1 没有 Mount，没选管嘴时只能仍指设备，见 test_pydexpi_crosscheck.py。
"""
import xml.etree.ElementTree as ET

import pytest

from openpnid import dexpi_xml_write, importer, proteus
from openpnid.demo import distillation, methanol_transfer
from openpnid.dexpi_model import model

SENSING = "Plant/Instrumentation.SensingLocation"


def read_back(text: str, path):
    path.write_text(text, encoding="utf-8")
    return importer.load(path)[0]


def sensing_targets(text: str) -> list[tuple[str, str]]:
    """(the bubble's tag, the type of what its SensingLocation names)."""
    root = ET.fromstring(text)
    by_id = {o.get("id"): o for o in root.iter("Object") if o.get("id")}
    out = []
    for pif in root.iter("Object"):
        if pif.get("type") != "Plant/Instrumentation.ProcessInstrumentationFunction":
            continue
        tag = pif.findtext(".//Data[@property='ProcessInstrumentationFunctionNumber']/String")
        for ref in pif.iter("References"):
            if ref.get("property") == "SensingLocation":
                out.append((tag, by_id[ref.get("objects").lstrip("#")].get("type")))
    return out


@pytest.mark.parametrize("drawing", [methanol_transfer, distillation])
def test_every_sensing_location_is_one_by_the_model(drawing):
    found = sensing_targets(dexpi_xml_write.dumps(drawing()))
    assert found
    m = model()
    wrong = [(tag, cls) for tag, cls in found if not m.is_a(cls, SENSING)]
    assert not wrong, wrong


def test_on_equipment_with_no_nozzle_chosen_it_is_a_mount_of_that_equipment(tmp_path):
    d = distillation()
    for b in d.bubbles:            # the samples name their nozzles now; take them away
        b.attached_port = None
    text = dexpi_xml_write.dumps(d)
    assert ("LC-201", "Plant/ProcessEquipment.Mount") in sensing_targets(text)
    root = ET.fromstring(text)
    column = next(o for o in root.iter("Object") if o.get("id") == "T_201")
    mounts = [o for o in column.iter("Object") if o.get("type").endswith(".Mount")]
    assert len(mounts) == 1          # PC-201 and LC-202 share the column's one
    back = read_back(text, tmp_path / "d.xml")
    pc = next(b for b in back.bubbles if b.tag == "PC-201")
    assert (back.get(pc.attached_to).tag, pc.attached_port) == ("T-201", None)


def test_a_chosen_nozzle_is_what_both_formats_name_and_it_comes_back(tmp_path):
    d = distillation()
    d.update_bubble("LC-201", attached_port="drain")
    nozzle = d.get("V-201").port("drain").nozzle_id

    text = dexpi_xml_write.dumps(d)
    assert ("LC-201", "Plant/ProcessEquipment.ProcessNozzle") in sensing_targets(text)
    back = read_back(text, tmp_path / "d.xml")
    lc = next(b for b in back.bubbles if b.tag == "LC-201")
    vessel = back.get(lc.attached_to)
    assert vessel.tag == "V-201" and lc.attached_port in {p.name for p in vessel.ports}
    # no Mount left over for V-201 once its only measurement has a nozzle
    v201 = next(o for o in ET.fromstring(text).iter("Object") if o.get("id") == "V_201")
    assert not [o for o in v201.iter("Object") if o.get("type").endswith(".Mount")]

    xml = proteus.dumps(d)
    gen = next(p for p in ET.fromstring(xml).iter("ProcessInstrumentationFunction")
               if p.get("ID") == "LC-201").find("ProcessSignalGeneratingFunction")
    located = [a.get("ItemID") for a in gen.findall("Association")
               if a.get("Type") == "is located in"]
    assert located == [nozzle]
    again = read_back(xml, tmp_path / "p.xml")
    lc = next(b for b in again.bubbles if b.tag == "LC-201")
    assert lc.attached_to == "V-201"
    assert again.get("V-201").port(lc.attached_port).nozzle_id == nozzle   # named by the file's id


def test_the_editor_only_takes_a_nozzle_the_equipment_has():
    d = distillation()
    with pytest.raises(ValueError):
        d.update_bubble("LC-201", attached_port="no-such")
    with pytest.raises(ValueError):          # FE-201 is not equipment
        d.update_bubble("FC-201", attached_port="in")
    d.update_bubble("LC-201", attached_port="drain")
    d.update_bubble("LC-201", attached_to="T-201")      # another object: the nozzle goes
    assert d.bubbles[[b.tag for b in d.bubbles].index("LC-201")].attached_port is None
    card = d.bubble_card("LC-201")
    assert "drain" in card["nozzles"]["V-201"] and card["attached_port"] == ""


def on_pipe():
    """PI-1 measured on the pipe from the tank to the pump."""
    from openpnid.model import Drawing
    d = Drawing()
    tank, pump = d.place("Tank", 100, 100, "V-1"), d.place("CentrifugalPump", 200, 100, "P-1")
    pipe = d.connect(tank.id, "out", pump.id, "suction")
    d.add_bubble("PI-1", "P", "I", 150, 130, attached_to=pipe.id)
    d.bubbles[0].tap = (150.0, 100.0)
    return d, pipe


def test_a_measurement_on_a_pipe_is_its_segment_in_both_formats(tmp_path):
    d, pipe = on_pipe()
    assert ("PI-1", "Plant/Piping.PipingNetworkSegment") in sensing_targets(dexpi_xml_write.dumps(d))
    back = read_back(dexpi_xml_write.dumps(d), tmp_path / "d.xml")
    assert back.bubbles[0].attached_to in {p.id for p in back.pipes}
    xml = proteus.dumps(d)
    gen = next(ET.fromstring(xml).iter("ProcessSignalGeneratingFunction"))
    located = next(a.get("ItemID") for a in gen.findall("Association") if a.get("Type") == "is located in")
    assert located.startswith("PipingNetworkSegment-")
    again = read_back(xml, tmp_path / "p.xml")
    assert again.bubbles[0].attached_to in {p.id for p in again.pipes}


def test_the_measuring_line_starts_where_the_pipe_is_tapped():
    from openpnid.layout import signal_lines
    d, _ = on_pipe()
    line = next(s for s in signal_lines(d) if s.kind == "measuring")
    assert line.points[0] == (150.0, 100.0)


def test_deleting_or_splitting_the_pipe_keeps_the_measurement_honest():
    d, pipe = on_pipe()
    d.bubbles[0].tap = (180.0, 100.0)
    _, rest = d.insert_on_pipe(pipe.id, "GateValve", 140, 100)
    assert d.bubbles[0].attached_to == rest.id          # tapped downstream of the new valve
    d.remove(rest.id)
    assert d.bubbles[0].attached_to is None
