"""仪表位号字母：放仪表时的提示（按 docs 里的速查表），以及 D-17 的导出。"""
import xml.etree.ElementTree as ET

import pytest

from openpnid import dexpi_xml_write, importer, isa, proteus
from openpnid.model import Drawing


@pytest.mark.parametrize("tag, first, modifier, succ, panel", [
    ("FIC-101", "F", "", "IC", True),
    ("PDIT-203A", "P", "D", "IT", False),
    ("PSV-1", "P", "S", "V", False),       # safety valve: S modifies P
    ("PSH-2", "P", "", "SH", False),       # high pressure switch: S is the switch
    ("ZSC-3", "Z", "", "SC", False),       # C after S is "close", not control
    ("FQIC-9", "F", "Q", "IC", True),
    ("LG-101", "L", "", "G", False),
    ("TR-4", "T", "", "R", True),
])
def test_a_tag_is_read_letter_by_letter(tag, first, modifier, succ, panel):
    out = isa.explain(tag)
    assert (out["first"], out["modifier"], out["succ"], out["panel"]) == (first, modifier, succ, panel)
    assert all(part["meaning"] for part in out["letters"])
    assert "速查" in out["source"]


def test_the_meanings_come_from_the_reference_in_docs():
    table = isa.letters()
    assert len(table) == 26
    assert "流量" in table["F"]["variable"] and "控制" in table["C"]["output"]


def loop() -> Drawing:
    d = Drawing()
    tank = d.place("Tank", 100, 100, "V-1")
    d.add_bubble("PDIC-7", "P", "IC", 50, 50, attached_to=tank.id, modifier="D")
    return d


def test_d17_the_native_file_writes_functions_and_modifier_apart(tmp_path):
    root, _ = dexpi_xml_write.build(loop())
    pif = next(o for o in root.iter("Object") if o.get("type", "").endswith("ProcessInstrumentationFunction"))
    data = {d.get("property"): d.findtext("String") for d in pif.findall("Data")}
    assert (data["ProcessInstrumentationFunctionCategory"], data["ProcessInstrumentationFunctionModifier"],
            data["ProcessInstrumentationFunctions"]) == ("P", "D", "IC")
    path = dexpi_xml_write.write(loop(), tmp_path / "x.xml")
    b = importer.load(path)[0].bubbles[0]
    assert (b.first, b.modifier, b.succ, b.letters) == ("P", "D", "IC", "PDIC")


def test_d17_proteus_too_and_old_files_still_read(tmp_path):
    path = tmp_path / "p.xml"
    path.write_text(proteus.dumps(loop()), encoding="utf-8")
    b = importer.load(path)[0].bubbles[0]
    assert (b.first, b.modifier, b.succ) == ("P", "D", "IC")
    old = path.read_text(encoding="utf-8").replace(
        'Name="ProcessInstrumentationFunctionModifierAssignmentClass"', 'Name="Gone"').replace(
        'ProcessInstrumentationFunctionsAssignmentClass', 'ProcessInstrumentationFunctionModifierAssignmentClass')
    path.write_text(old, encoding="utf-8")
    b = importer.load(path)[0].bubbles[0]
    assert (b.succ, b.modifier) == ("IC", None)
