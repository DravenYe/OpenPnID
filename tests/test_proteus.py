import pytest
import xml.etree.ElementTree as ET

from openpnid.demo import pump_loop
from openpnid.model import Drawing
from openpnid.proteus import dumps


def test_pump_loop_xml_has_objects_and_connections():
    xml = dumps(pump_loop())
    root = ET.fromstring(xml)
    classes = [el.get("ComponentClass") for el in root.iter() if el.get("ComponentClass")]
    assert "ReciprocatingPump" in classes
    assert "Tank" in classes
    assert "BallValve" in classes
    assert classes.count("BallValve") == 2
    assert classes.count("PipingNetworkSegment") == 4
    conns = list(root.iter("Connection"))
    assert len(conns) == 4
    assert all(c.get("FromID") and c.get("ToID") for c in conns)


def _plant(root):
    """The plant model without the ShapeCatalogue, which reuses the same tags."""
    catalogue = root.find("ShapeCatalogue")
    shapes = set() if catalogue is None else {id(e) for e in catalogue.iter()}
    return [e for e in root.iter() if id(e) not in shapes]


def test_each_valve_id_appears_once():
    root = ET.fromstring(dumps(pump_loop()))
    pc = [el.get("ID") for el in _plant(root) if el.tag == "PipingComponent"]
    assert sorted(pc) == ["BallValve-1", "BallValve-2"]


def test_equipment_has_nozzles_and_coordinates():
    root = ET.fromstring(dumps(pump_loop()))
    pump = root.find(".//Equipment[@ComponentClass='ReciprocatingPump']")
    assert pump is not None
    assert pump.find("Position/Location") is not None
    assert len(pump.findall("Nozzle")) == 2
    assert pump.find("GenericAttributes/GenericAttribute[@Name='TagNameAssignmentClass']").get("Value") == "P-101"


# --- the three classes added to close the non-equipment gap -----------------

def _break_and_signals():
    from openpnid.model import OffPageRef
    d = Drawing(drawing_no="SIG-01")
    d.place("StorageTank", 100, 120, tag="T-1", item_id="T-1")
    d.place("PropertyBreak", 200, 120, tag="PB-1", item_id="PB-1")
    d.place("CentrifugalPump", 300, 120, tag="P-1", item_id="P-1")
    d.connect("T-1", "out", "PB-1", "in", line_number="PL-001", dn=80)
    d.connect("PB-1", "out", "P-1", "suction", line_number="PL-002", dn=80)
    d.place("FlowInSignalOffPageConnector", 120, 200, tag="SC-1",
            item_id="SC-1")
    out = d.place("FlowOutSignalOffPageConnector", 320, 200, tag="SC-2",
                  item_id="SC-2")
    out.off_page = OffPageRef(number="2", ref_connector="7",
                              ref_drawing="PID-002")
    # DEXPI makes a signal connector part of the instrument whose signal it
    # carries; one no instrument reaches has no place in the file. Here the
    # signal arrives from another sheet at SC-1 and leaves for one at SC-2.
    d.add_bubble("PIC-1", "P", "IC", 220, 200, attached_to="SC-1",
                 signal_to="SC-2")
    return d


def test_a_property_break_is_written_inside_its_segment():
    """PropertyBreak is a PipingNetworkSegmentItem, not a PipingComponent.

    DEXPI writes it as <PropertyBreak> nested in the segment. Writing it as a
    <PipingComponent> would put a made-up class on the line, and writing it at
    root level would detach it from the pipe whose properties it breaks.
    """
    root = ET.fromstring(dumps(_break_and_signals()))
    parent = {c: p for p in root.iter() for c in p}
    placed = [e for e in root.iter("PropertyBreak") if e.get("ID") == "PB-1"]
    assert len(placed) == 1, "物性分界没写出来，或写了两遍"
    assert parent[placed[0]].tag == "PipingNetworkSegment"
    assert placed[0].get("ComponentClassURI").endswith("/PropertyBreak")


def test_signal_connectors_use_the_signal_classes_not_the_pipe_ones():
    """DEXPI does not share one reference class between pipes and signals.

    Getting this wrong produces a file that parses and looks right, and tells
    the receiving system a signal break is a pipe break.
    """
    root = ET.fromstring(dumps(_break_and_signals()))
    # The ShapeCatalogue uses the same element name for its entries; those
    # carry no ComponentClass, which is what tells them apart.
    els = {e.get("ID"): e for e in root.iter("SignalOffPageConnector")
           if e.get("ComponentClass")}
    assert set(els) == {"SC-1", "SC-2"}
    assert els["SC-1"].get("ComponentClass") == "FlowInSignalOffPageConnector"
    assert els["SC-2"].get("ComponentClass") == "FlowOutSignalOffPageConnector"

    body = ET.tostring(els["SC-2"], encoding="unicode")
    assert "SignalOffPageConnectorReferenceByNumber" in body
    assert "SignalConnectorNumberAssignmentClass" in body
    assert "Pipe" not in body, "信号连接器里混进了管道连接器的类名"


def test_a_numeric_nominal_diameter_exports():
    """`dn=80` is the natural way to write it. It used to kill the export
    deep inside ElementTree with a message naming neither pipe nor attribute.
    """
    d = Drawing(drawing_no="DN")
    d.place("StorageTank", 100, 120, item_id="T-1")
    d.place("CentrifugalPump", 300, 120, item_id="P-1")
    d.connect("T-1", "out", "P-1", "suction", line_number="L1", dn=80)
    assert 'Value="80"' in dumps(d)


def test_a_signal_connector_no_instrument_reaches_is_left_out_and_said_so(
        tmp_path):
    """Proteus can only write a SignalOffPageConnector inside the
    ProcessInstrumentationFunction that owns it — DEXPI's own model makes it
    part of the instrument. Written at the root it made the whole file fail
    the schema, including a drawing whose only object was that connector.
    So it is left out, and the check says so before anybody exports."""
    from openpnid import validate

    d = Drawing(drawing_no="X")
    d.place("FlowInSignalOffPageConnector", 120, 200, item_id="SC-1")
    out = tmp_path / "x.xml"
    out.write_text(dumps(d), encoding="utf-8")
    if validate.available():
        assert validate.errors(out) == []
    root = ET.parse(out).getroot()
    assert not [e for e in root.iter("SignalOffPageConnector")
                if e.get("ID") == "SC-1"]
    issue = next(i for i in d.issues() if i["item"] == "SC-1") \
        if any(i.get("item") == "SC-1" for i in d.issues()) else None
    assert issue and "写不进文件" in issue["detail"]


def test_a_pipe_connector_on_no_line_still_validates(tmp_path):
    """Placing a connector is a normal first step. It used to produce a file
    the schema rejects: a PipeOffPageConnector may only sit in a segment."""
    from openpnid import validate

    if not validate.available():
        pytest.skip("没有 lxml")
    d = Drawing(drawing_no="X")
    d.place("FlowInPipeOffPageConnector", 100, 100, item_id="OPC-1")
    out = tmp_path / "x.xml"
    out.write_text(dumps(d), encoding="utf-8")
    assert validate.errors(out) == []


def test_a_dangling_signal_connector_is_reported():
    d = Drawing(drawing_no="X")
    d.place("StorageTank", 100, 120, item_id="T-1")
    d.place("CentrifugalPump", 300, 120, item_id="P-1")
    d.connect("T-1", "out", "P-1", "suction", line_number="L1", dn=80)
    d.place("FlowInSignalOffPageConnector", 120, 200, item_id="SC-1")
    kinds = [i["kind"] for i in d.issues()]
    assert "signal_connector_dangling" in kinds


# --- mirroring --------------------------------------------------------------

def _mirror_case(cls="CentrifugalPump", rotation=0.0):
    from openpnid.model import Drawing
    d = Drawing(drawing_no="MIR")
    d.place("StorageTank", 100, 150, item_id="T-1")
    it = d.place(cls, 250, 150, item_id="X-1", rotation=rotation)
    it.mirrored = True
    return d


def test_the_model_and_the_proteus_frame_agree_exactly():
    """Proteus states a placement as a local frame, not as angles: Reference
    is the local X, Axis the local Z, and Y follows as Z cross X.

    If our transform and that frame disagree the symbol lands one way on our
    sheet and the other way in the DEXPI file — and both look deliberate, so
    nobody would go looking. The two are reconstructed independently here
    and compared.
    """
    from openpnid.shapes import place_point, rotate_point

    for rotation in (0, 30, 45, 90, 135, 180, 270, 315):
        for mirrored in (False, True):
            angle = rotation + 180.0 if mirrored else rotation
            rx, ry = rotate_point(1.0, 0.0, angle)      # Reference
            az = -1.0 if mirrored else 1.0              # Axis Z
            yx, yy = -az * ry, az * rx                  # Y = Z x X
            for px, py in ((5, 0), (0, 7.5), (-12.5, 3), (4, -9)):
                ours = place_point(px, py, rotation, mirrored)
                theirs = (px * rx + py * yx, px * ry + py * yy)
                assert ours == pytest.approx(theirs, abs=1e-9), (
                    rotation, mirrored, (px, py))


def test_a_mirrored_placement_is_written_as_a_left_handed_frame():
    """Axis = -Z is how Proteus says mirrored; C01 places its angle safety
    valve exactly this way."""
    root = ET.fromstring(dumps(_mirror_case()))
    el = next(e for e in root.iter("Equipment") if e.get("ID") == "X-1")
    assert el.find("Position/Axis").get("Z") == "-1"
    # Reference carries rotation + 180; getting that wrong flips the symbol
    # the other way, which still looks deliberate.
    ref = el.find("Position/Reference")
    assert (float(ref.get("X")), float(ref.get("Y"))) == pytest.approx((-1, 0),
                                                                       abs=1e-9)


def test_a_mirrored_letter_is_not_reversed():
    """A reversed G is not a G.

    Every CAD package treats text as a special case when mirroring
    (AutoCAD's MIRRTEXT defaults to off). Proteus has no such flag, so a
    symbol carrying a letter is written from a second Shape that is already
    mirrored, and placed upright.
    """
    from openpnid.shapes import drawn_as, get as get_symbol

    plain = get_symbol("AlternatingCurrentGenerator")
    variant, still_flip = drawn_as(plain, True)
    assert not still_flip, "带文字的符号不应再做几何镜像，否则字母反写"
    assert variant.shape.endswith("_MIRRORED")
    letters = [g["text"] for g in variant.geometry if g["type"] == "text"]
    assert letters == ["G"], "字母本身不能变"

    root = ET.fromstring(dumps(_mirror_case("AlternatingCurrentGenerator")))
    el = next(e for e in root.iter("Equipment") if e.get("ID") == "X-1")
    assert el.get("ComponentName").endswith("_MIRRORED")
    assert el.find("Position/Axis").get("Z") == "1", "已预镜像，不该再翻一次"
    names = {s.get("ComponentName") for cat in root.iter("ShapeCatalogue")
             for s in cat}
    assert el.get("ComponentName") in names, "引用了目录里没有的 Shape"


@pytest.mark.parametrize("cls,rotation", [
    ("CentrifugalPump", 0), ("CentrifugalPump", 90),
    ("AlternatingCurrentGenerator", 0), ("BatchWeigher", 270),
])
def test_mirroring_survives_the_round_trip(cls, rotation, tmp_path):
    """Both encodings have to be understood on the way back in. The
    pre-mirrored Shape is our own naming, so if the reader does not know it
    the file stays right and our re-render of it does not."""
    from openpnid import proteus
    from openpnid.importer import load

    d = _mirror_case(cls, rotation)
    path = tmp_path / "m.xml"
    proteus.write(d, path)
    back, _ = load(path)
    it = back.get("X-1")
    assert it.mirrored is True
    assert it.rotation == pytest.approx(rotation)


def test_mirroring_moves_the_ports_with_the_symbol():
    """A nozzle that stays put while its symbol flips is a pipe attached to
    thin air."""
    from openpnid.model import Drawing

    d = Drawing(drawing_no="P")
    a = d.place("CentrifugalPump", 100, 100, item_id="A")
    b = d.place("CentrifugalPump", 100, 100, item_id="B")
    b.mirrored = True
    for pa, pb in zip(a.ports, b.ports):
        ax, _ = a.xy(pa)
        bx, _ = b.xy(pb)
        assert (ax - 100) == pytest.approx(-(bx - 100)), pa.name
    assert a.port_angle(a.ports[0]) != b.port_angle(b.ports[0])


# --- one PipingNetworkSystem per line, not per segment ----------------------

def test_segments_of_one_line_live_under_one_system():
    """A `PipingNetworkSystem` is the line; its segments are the runs.

    Writing one system per segment made a line of three runs come back as
    three lines all claiming the same number, and a line number that is not
    unique is not a line number.
    """
    import xml.etree.ElementTree as ET

    from openpnid.model import Drawing

    d = Drawing(width=841, height=594)
    d.place("StorageTank", 120, 400, tag="T-101", item_id="T-1")
    d.place("GateValve", 260, 400, tag="V-101", item_id="V-1")
    d.place("GateValve", 380, 400, tag="V-102", item_id="V-2")
    d.place("CentrifugalPump", 500, 400, tag="P-101", item_id="P-1")
    for a, ap, b, bp in (("T-1", "out", "V-1", "in"),
                         ("V-1", "out", "V-2", "in"),
                         ("V-2", "out", "P-1", "suction")):
        d.connect(a, ap, b, bp, line_number="PL-1001", fluid_code="P", dn=80)

    root = ET.fromstring(dumps(d))
    systems = [s for s in root.iter("PipingNetworkSystem")]
    assert len(systems) == 1, [s.get("ID") for s in systems]
    assert len(systems[0].findall("PipingNetworkSegment")) == 3
    numbers = [g.get("Value") for g in root.iter("GenericAttribute")
               if g.get("Name") == "LineNumberAssignmentClass"]
    assert numbers == ["PL-1001"], numbers


def test_two_lines_stay_two_systems():
    import xml.etree.ElementTree as ET

    from openpnid.model import Drawing

    d = Drawing(width=841, height=594)
    d.place("StorageTank", 120, 400, tag="T-101", item_id="T-1")
    d.place("GateValve", 300, 400, tag="V-101", item_id="V-1")
    d.place("CentrifugalPump", 480, 400, tag="P-101", item_id="P-1")
    d.connect("T-1", "out", "V-1", "in", line_number="PL-1001", dn=80)
    d.connect("V-1", "out", "P-1", "suction", line_number="PL-1002", dn=80)
    root = ET.fromstring(dumps(d))
    assert len(list(root.iter("PipingNetworkSystem"))) == 2


def test_the_fluid_and_the_bore_are_stated_on_the_segment_too():
    """The DEXPI reference P&ID states both on every segment as well as on
    the line: a segment may differ from its line, which is what a reducer
    is."""
    import xml.etree.ElementTree as ET

    from openpnid.model import Drawing

    d = Drawing(width=841, height=594)
    d.place("StorageTank", 120, 400, tag="T-101", item_id="T-1")
    d.place("CentrifugalPump", 400, 400, tag="P-101", item_id="P-1")
    d.connect("T-1", "out", "P-1", "suction",
              line_number="PL-1001", fluid_code="P", dn=80)
    root = ET.fromstring(dumps(d))
    seg = root.find(".//PipingNetworkSegment")
    names = {g.get("Name") for g in seg.findall("GenericAttributes/GenericAttribute")}
    assert "FluidCodeAssignmentClass" in names
    assert "NominalDiameterNumericalValueRepresentationAssignmentClass" in names


def test_our_own_datasheet_fields_do_not_pose_as_dexpi_attributes():
    """`Service` and `DesignP` are OpenPnID's, not DEXPI's. They keep their
    own attribute set so a reader can tell whose they are."""
    import xml.etree.ElementTree as ET

    from openpnid.model import Drawing

    d = Drawing(width=841, height=594)
    it = d.place("StorageTank", 120, 400, tag="T-101", item_id="T-1")
    it.attrs["Service"] = "甲醇"
    root = ET.fromstring(dumps(d))
    box = next(b for b in root.iter("GenericAttributes")
               if any(g.get("Name") == "Service" for g in b))
    assert box.get("Set") == "OpenPnID"


def test_pipe_added_after_a_reload_does_not_reuse_a_line_id(tmp_path):
    """改版时给载入的图加新管子，新管子的系统 ID 不能撞上已有的线。

    载入的管子叫 PNS-n，线叫 PipingNetworkSystem-n；序号只看管子时，第一根新管子
    拿到 PipingNetworkSystem-1，改版文件里这个系统就定义了两次。
    """
    from openpnid.demo import methanol_transfer
    from openpnid.importer import load

    path = tmp_path / "rev0.xml"
    path.write_text(dumps(methanol_transfer()), encoding="utf-8")
    revised, _ = load(path)
    a, b = revised.get("V-REC"), revised.get("V-104")
    revised.connect(a.id, a.ports[1].name, b.id, b.ports[0].name)
    root = ET.fromstring(dumps(revised))
    ids = [s.get("ID") for s in root.iter("PipingNetworkSystem")]
    assert len(ids) == len(set(ids)), sorted(i for i in ids if ids.count(i) > 1)


def test_reload_does_not_write_the_title_block_attributes_twice(tmp_path):
    """读回再写出，图纸编号、标题、版本号各在文件里出现一次。"""
    from openpnid.demo import methanol_transfer
    from openpnid.importer import load

    path = tmp_path / "rev0.xml"
    path.write_text(dumps(methanol_transfer()), encoding="utf-8")
    revised, _ = load(path)
    root = ET.fromstring(dumps(revised))
    names = [ga.get("Name") for ga in root.find("MetaData").iter("GenericAttribute")]
    assert len(names) == len(set(names)), names


def test_reload_keeps_a_tee_on_the_ports_the_file_names(tmp_path):
    """三通四个口各接各的：读回后每根管子还在原来的口上。

    Connection 的 FromNode/ToNode 写的是口在元件里的序号。读回时若忽略它，只按
    “下一个没用过的口”分配，支管就会落到别的口上，改版文件里三通接线就变了。
    """
    from openpnid.demo import methanol_transfer
    from openpnid.importer import load

    original = methanol_transfer()
    path = tmp_path / "rev0.xml"
    path.write_text(dumps(original), encoding="utf-8")
    again, _ = load(path)

    def ends(d):
        return {(p.from_item, p.to_item, port.name.rsplit("-", 1)[-1])
                for p in d.pipes for item, port_name in
                ((p.from_item, p.from_port), (p.to_item, p.to_port))
                if item == "TEE-102"
                for port in d.get(item).ports if port.name == port_name}

    assert ends(again) == ends(original), (ends(original), ends(again))


def test_a_loop_from_a_tee_back_to_itself_survives_the_reload(tmp_path):
    """管段两端是同一个三通的两个口：读回后还是一根管子，不是开口端。

    区域模型里有这种管段，DEXPI XML 读入口一直读得出，Proteus 读入口原来读成开口端，
    两个入口结果不一致（pyDEXPI 连接图对比时查出来的）。
    """
    from openpnid.importer import load

    d = Drawing(drawing_no="LOOP-01")
    d.place("StorageTank", 100, 120, tag="T-1", item_id="T-1")
    d.place("PipeTee", 200, 120, tag="TEE-1", item_id="TEE-1")
    tee = d.get("TEE-1")
    d.connect("T-1", "out", "TEE-1", tee.ports[0].name, line_number="L1", dn=50)
    d.connect("TEE-1", tee.ports[1].name, "TEE-1", tee.ports[2].name, line_number="L1", dn=50)
    path = tmp_path / "loop.xml"
    path.write_text(dumps(d), encoding="utf-8")

    again, _ = load(path)
    loops = [p for p in again.pipes if p.from_item == p.to_item == "TEE-1"]
    assert len(loops) == 1, [(p.from_item, p.to_item) for p in again.pipes]
    ends = {loops[0].from_port.rsplit("-", 1)[-1], loops[0].to_port.rsplit("-", 1)[-1]}
    assert ends == {tee.ports[1].name, tee.ports[2].name}
    assert not again.open_ends


def test_an_off_page_reference_is_one_element_with_its_own_id_and_reads_back(tmp_path):
    """跨图引用按 Proteus 4.1 和 DEXPI 例图的写法：一个带 ID 的引用元素，形式写在 ComponentClass。

    原来写成没有 ID 的外壳里再套一层，pyDEXPI 报“ID not found”后跳过；
    我们自己的导入器也读不回“去哪张图、对方编号”。
    """
    from openpnid.importer import load
    from openpnid.model import OffPageRef

    d = Drawing(drawing_no="A")
    d.place("StorageTank", 100, 120, tag="T-1", item_id="T-1")
    opc = d.place("FlowOutPipeOffPageConnector", 300, 120, tag="1", item_id="OPC-1")
    opc.off_page = OffPageRef(number="1", ref_drawing="B", ref_connector="9",
                              ref_item="OPC-on-B")      # 在另一份文件里，不能写成对象引用
    d.connect("T-1", "out", "OPC-1", opc.ports[0].name, line_number="L1")
    text = dumps(d)

    root = ET.fromstring(text)
    refs = [e for e in root.iter("PipeOffPageConnectorReference")]
    assert len(refs) == 1
    assert refs[0].get("ID") and refs[0].get("ComponentClass") == "PipeOffPageConnectorReferenceByNumber"
    assert not list(refs[0].iter("Association")), "指向别的文件的对象，本文件解析不了"

    path = tmp_path / "a.xml"
    path.write_text(text, encoding="utf-8")
    back = load(path)[0].get("OPC-1").off_page
    assert (back.number, back.ref_drawing, back.ref_connector) == ("1", "B", "9")
