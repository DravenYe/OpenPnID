"""FINDINGS-DEXPI D-10：跨页符写明了对方的，按它配对；没写的才按管线号。

DEXPI 2.0.1 第 355 页：PipeOffPageConnectorReferenceByNumber 带 ReferencedDrawingNumber
（对方所在的图号）和 ReferencedConnectorNumber（对方的连接符编号）。原来的提示说
“DEXPI 的跨页符不带目标图纸号或连接符编号”，不对。
"""
from eip.topology import match_off_page


def connector(cid, sheet, direction, line=None, number=None, ref_drawing=None, ref_connector=None):
    return {"id": cid, "drawing_no": sheet, "direction": direction, "line_number": line,
            "fluid_code": None, "dn": None, "number": number,
            "ref_drawing": ref_drawing, "ref_connector": ref_connector}


def test_connectors_that_name_each_other_pair_without_a_line_number():
    a = connector("a", "PID-1", "out", number="97", ref_drawing="PID-2", ref_connector="98")
    b = connector("b", "PID-2", "in", number="98", ref_drawing="PID-1", ref_connector="97")
    matched, unmatched = match_off_page([a, b])
    assert [m["by"] for m in matched] == ["reference"] and not unmatched


def test_one_side_naming_the_other_is_enough():
    a = connector("a", "PID-1", "out", number="97", ref_drawing="PID-2")
    b = connector("b", "PID-2", "in", number="98")
    assert match_off_page([a, b])[0][0]["by"] == "reference"


def test_a_reference_that_names_another_connector_does_not_pair():
    a = connector("a", "PID-1", "out", ref_drawing="PID-2", ref_connector="99")
    b = connector("b", "PID-2", "in", number="98")
    matched, unmatched = match_off_page([a, b])
    assert not matched and len(unmatched) == 2           # no guessing


def test_without_references_the_line_number_still_pairs():
    a = connector("a", "PID-1", "out", line="P-1001")
    b = connector("b", "PID-2", "in", line="P-1001")
    assert match_off_page([a, b])[0][0]["by"] == "line_number"


def test_the_set_export_writes_references_the_isolation_module_reads(tmp_path):
    """End to end: the editor's 整套 DEXPI fills the references in; reading them
    back, the two sheets pair by reference even with different line numbers."""
    from eip.topology import off_page_connectors
    from openpnid.importer import load
    from openpnid.model import Drawing
    from openpnid.package import Package
    from openpnid import proteus

    one, two = Drawing(drawing_no="PID-1"), Drawing(drawing_no="PID-2")
    t = one.place("Tank", 50, 50, "T-1")
    out = one.place("FlowOutPipeOffPageConnector", 150, 50, "to-X1")
    one.connect(t.id, "out", out.id, "in", line_number="L-1")
    inn = two.place("FlowInPipeOffPageConnector", 50, 50, "from-X1")
    p = two.place("CentrifugalPump", 150, 50, "P-1")
    two.connect(inn.id, "out", p.id, "suction", line_number="L-2")      # renumbered on this sheet
    Package("t", [one, two]).match()
    connectors = []
    for d in (one, two):
        path = tmp_path / f"{d.drawing_no}.xml"
        path.write_text(proteus.dumps(d), encoding="utf-8")
        back = load(path)[0]

        class Sheet:                       # the slice of eip's Drawing these helpers read
            plant, drawing_no = back, d.drawing_no
            keys = {i.id: i.id for i in back.items}
        connectors += off_page_connectors(Sheet)
    matched, unmatched = match_off_page(connectors)
    assert [m["by"] for m in matched] == ["reference"] and not unmatched
