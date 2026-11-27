"""Does the exported file actually satisfy the Proteus XML schema?

Reading the specification says what should be in the file; running the schema
says what is. They came apart in three places the first time this ran, all in
the sheet frame: `<Drawing>` carried an `ID` the schema forbids, lacked the
required `Type`, and put `Extent` where `Presentation` belongs. Everything
else — two thousand lines of equipment, piping, instrumentation, labels and
shapes — was already clean.

The control matters as much as the check: the DEXPI C01 reference P&ID has to
validate here too. Without that, a harness that passes everything looks the
same as one that is correct.
"""
import pytest

from openpnid import proteus, validate
from openpnid.importer import load
from openpnid.demo import distillation, methanol_transfer, pump_loop
from tests.test_import import FILES

pytestmark = pytest.mark.skipif(
    not validate.available(),
    reason="需要 lxml 和 openpnid/schema/ProteusPIDSchema*.xsd")

DEMOS = {"methanol": methanol_transfer, "distillation": distillation,
         "pump": pump_loop}


@pytest.mark.parametrize("name", sorted(DEMOS))
def test_our_export_satisfies_the_proteus_schema(name, tmp_path):
    path = tmp_path / f"{name}.xml"
    proteus.write(DEMOS[name](), path)
    assert validate.errors(path) == []


def test_the_reference_drawing_validates_too():
    """The control. If C01 failed here the harness would be wrong, and every
    result it gave about our own files would be worthless."""
    path = FILES["dexpi-ref"][0]
    if not path.exists():
        pytest.skip("缺 C01 样本")
    assert validate.errors(path) == []


def test_the_sheet_frame_carries_what_the_schema_demands(tmp_path):
    """The three attributes that were wrong, pinned by name.

    A plain schema pass would go green again if someone dropped the frame
    altogether, so the frame's own required attributes are checked here.
    """
    import xml.etree.ElementTree as ET

    path = tmp_path / "frame.xml"
    proteus.write(distillation(), path)
    root = ET.parse(path).getroot()

    drawing = root.find("Drawing")
    assert drawing is not None, "图框整个没写出来"
    assert drawing.get("Type") == "PID", "Drawing 的 Type 是必填且固定为 PID"
    assert drawing.get("Name"), "Drawing 的 Name 是必填"
    assert drawing.get("ID") is None, "schema 不允许 Drawing 带 ID"
    # Presentation first, Extent after it — the schema states a sequence.
    assert [c.tag for c in drawing][:2] == ["Presentation", "Extent"]
    extent = drawing.find("Extent")
    assert extent.find("Min") is not None and extent.find("Max") is not None, \
        "空的 Extent 不是 Extent"

    border = drawing.find("DrawingBorder")
    assert border is not None
    assert border.get("ID") is None, "schema 不允许 DrawingBorder 带 ID"
    assert border.get("Name"), "改用 Name 承载它的名字"


@pytest.mark.parametrize("key", ["dexpi-ref", "vendor-a-4.0", "vendor-b-4.0",
                                 "vendor-a-3.3"])
def test_re_exporting_a_foreign_file_still_validates(key, tmp_path):
    """Reading someone else's file and writing it back out is the path this
    tool exists for, and it was the one that did not hold up.

    Three separate faults, none visible without the schema:

    * One writer emits `<Equipment ComponentName="22">` with no ComponentClass.
      The importer took the shape name as the class, which made the exporter
      raise KeyError — a crash, on a file that imported at 92%.
    * C01 already owns a node called `SwingCheckValve-1-DefaultNode`. The
      importer reads it as a port, the exporter then added its own synthetic
      default with the same name, and the file carried one xs:ID twice.
    * A valve on no line was written directly under PlantModel, where the
      schema has no place for a PipingComponent at all.
    """
    path = FILES[key][0]
    if not path.exists():
        pytest.skip("缺样本")
    drawing, _report = load(path)
    out = tmp_path / f"{key}.xml"
    proteus.write(drawing, out)          # must not raise
    assert validate.errors(out) == []


def test_node_ids_are_unique(tmp_path):
    """xs:ID is unique across the whole document, so a repeat is not a style
    question: every reader that resolves a reference gets one of the two and
    no way to know which."""
    import collections
    import xml.etree.ElementTree as ET

    path = FILES["dexpi-ref"][0]
    if not path.exists():
        pytest.skip("缺样本")
    drawing, _ = load(path)
    out = tmp_path / "ids.xml"
    proteus.write(drawing, out)
    ids = collections.Counter(e.get("ID") for e in ET.parse(out).getroot().iter()
                              if e.get("ID"))
    assert [k for k, n in ids.items() if n > 1] == []


def test_a_valve_on_no_line_is_kept_and_placed_legally(tmp_path):
    """It must still reach the file — a symbol that shows on screen and
    vanishes on export is the worst kind of bug — but inside a segment."""
    import xml.etree.ElementTree as ET

    from openpnid.model import Drawing

    d = Drawing(drawing_no="LONE")
    d.place("StorageTank", 100, 150, item_id="T-1")
    d.place("CentrifugalPump", 300, 150, item_id="P-1")
    d.connect("T-1", "out", "P-1", "suction", line_number="L1", dn=80)
    d.place("GateValve", 200, 250, tag="V-9", item_id="V-9")   # on no line

    out = tmp_path / "lone.xml"
    proteus.write(d, out)
    assert validate.errors(out) == []
    root = ET.parse(out).getroot()
    found = [e for e in root.iter("PipingComponent") if e.get("ID") == "V-9"]
    assert len(found) == 1, "游离阀门丢了或写了两遍"
    parent = {c: p for p in root.iter() for c in p}[found[0]]
    assert parent.tag == "PipingNetworkSegment"
