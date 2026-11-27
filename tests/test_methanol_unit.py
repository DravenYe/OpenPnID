from openpnid.demo import methanol_transfer
from openpnid.proteus import dumps
from openpnid.svg import dumps as svg_dumps
import xml.etree.ElementTree as ET


def test_edit_attrs_show_up_on_card_and_svg():
    d = methanol_transfer()
    d.update_item("T-101", attrs={"Volume": "30 m3"})
    assert d.item_card("T-101")["attrs"]["Volume"] == "30 m3"
    assert "30 m3" in svg_dumps(d, editor=True)


def test_instrument_loop_and_display_classes():
    d = methanol_transfer()
    tags = {b.tag for b in d.bubbles}
    assert {"LG-101", "FT-101"} <= tags
    svg = svg_dumps(d)
    assert "role-isolatable" in svg and "data-view" in svg
    # each balloon is drawn, letters over loop number (the sheet carries no
    # loop table: the instrument list is in the 清单 export)
    assert svg.count('data-role="instrument"') >= len(d.bubbles)
    assert ">FT<" in svg and ">LG<" in svg and "loop-table" not in svg


def test_equipment_has_a_datasheet_in_the_editor():
    d = methanol_transfer()
    tank = next(i for i in d.items if i.tag == "T-101")
    assert tank.attrs["Service"] == "甲醇中间罐"
    card = d.item_card("T-101")
    assert card["pipes"]
    svg = svg_dumps(d, editor=True)
    assert "databar" in svg and "F</text>" in svg


def test_unit_has_parallel_spare_recycle_and_exchanger():
    d = methanol_transfer()
    tags = {i.tag for i in d.items}
    assert {"T-101", "P-101A", "P-101B", "E-101", "FV-101",
            "CV-101", "V-REC", "V-N2"}.issubset(tags)
    assert d.actuations
    assert len(d.pipes) >= 20
    hex_ = next(i for i in d.items if i.tag == "E-101")
    chambers = {p.chamber_id for p in hex_.ports}
    assert len(chambers) == 2


def test_xml_has_chambers_and_actuator():
    root = ET.fromstring(dumps(methanol_transfer()))
    assert root.find(".//Equipment[@ComponentClass='TubularHeatExchanger']") is not None
    assert root.find(".//Equipment[@ComponentClass='Chamber']") is not None
    assert root.find(".//ActuatingSystemComponent[@ComponentClass='ControlledActuator']") is not None
    assert root.find(".//Association[@Type='refers to']").get("ItemID") == "FV-101"
    assert {el.get("ComponentClass") for el in root.iter()}.issuperset(
        {"SwingCheckValve", "PipeTee", "BlindFlange", "Tank", "CentrifugalPump"})
