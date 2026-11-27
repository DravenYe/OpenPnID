"""Reading other people's DEXPI files.

The fixtures are the DEXPI TrainingTestCases, which are CC BY 4.0 but are not
copied into this repo (see RESOURCES.md). Without them these skip.

What is asserted is deliberately not "it parsed": a P&ID that loads but whose
graph has holes is useless for isolation analysis, so the topology is what the
thresholds guard.
"""
from pathlib import Path

import pytest

from openpnid.importer import load
from openpnid.shapes import forget_runtime
from eip import SAMPLE_C01

CASES = Path(__file__).resolve().parent.parent / "data/TrainingTestCases-master"
C12 = CASES / "dexpi 1.2/example pids/C01 the complete DEXPI PnID"
C13 = CASES / "dexpi 1.3/example pids/C01 DEXPI Reference P&ID"

# Floors, not targets: a number here may only ever go up. Each is the
# measured result minus nothing — they were 0.85 / 0.95 / 0.55 on topology
# until the pre-4.1 off-page connector was understood.
FILES = {
    "dexpi-ref": (SAMPLE_C01, 1.00, 1.00),
    "vendor-a-4.0": (C12 / "C01V01-HEX.EX03.xml", 1.00, 1.00),   # 合规导出
    "vendor-b-4.0": (C12 / "C01V01-SAG.EX01.XML", 0.90, 1.00),
    "vendor-a-3.3": (C12 / "C01V01-HEX.EX01.xml", 0.80, 0.79),   # 老式原生导出
}

pytestmark = pytest.mark.skipif(
    not CASES.exists(), reason="没有 DEXPI TrainingTestCases")


@pytest.fixture(autouse=True)
def _clean():
    forget_runtime()
    yield
    forget_runtime()


@pytest.mark.parametrize("name", sorted(FILES))
def test_reads_each_vendor(name):
    path, min_symbols, min_topology = FILES[name]
    if not path.exists():
        pytest.skip(f"缺 {path.name}")
    drawing, rep = load(path)
    assert rep.items > 10, "几乎什么都没读到"
    assert rep.understood >= min_symbols, (
        f"{name} 符号只认得 {rep.understood:.0%}：{sorted(rep.placeholders)}")
    assert rep.topology_fair >= min_topology, (
        f"{name} 拓扑只有 {rep.topology_fair:.0%}，隔离分析会有缺口")


def test_units_are_converted():
    """One writer uses metres. Getting this wrong puts everything at 1/1000 scale."""
    path = FILES["vendor-a-4.0"][0]
    if not path.exists():
        pytest.skip("缺样本")
    drawing, rep = load(path)
    assert rep.scale_to_mm == 1000.0
    assert 100 < drawing.width < 2000, f"图幅 {drawing.width} 不像毫米"
    xs = [i.x for i in drawing.items if i.x]
    assert max(xs) > 50, "坐标没换算成毫米"


def test_tags_survive():
    path = FILES["vendor-a-4.0"][0]
    if not path.exists():
        pytest.skip("缺样本")
    drawing, _ = load(path)
    tags = {i.tag for i in drawing.items if i.tag}
    assert "T4750" in tags and "P4711" in tags, sorted(tags)[:10]


def test_foreign_geometry_is_adopted_not_faked():
    """A class we lack is drawn from the file's own ShapeCatalogue."""
    path = FILES["vendor-b-4.0"][0]
    if not path.exists():
        pytest.skip("缺样本")
    drawing, rep = load(path)
    assert rep.adopted_shapes, "文件带了几何却没沿用"
    from openpnid.shapes import all_known
    for cls in rep.adopted_shapes:
        sym = next((s for s in all_known().values()
                    if s.dexpi_class == cls or s.key == cls), None)
        assert sym is not None and sym.geometry, f"{cls} 没有几何"
        assert not sym.rdl_verified, f"{cls} 的 RDL 不该被当成已核实"


def test_imported_drawing_keeps_its_routing():
    path = FILES["vendor-a-4.0"][0]
    if not path.exists():
        pytest.skip("缺样本")
    drawing, _ = load(path)
    routed = [p for p in drawing.pipes if p.route_points]
    assert routed, "原图走线被丢掉了"
    for pipe in routed:
        assert drawing.route(pipe) == [tuple(p) for p in pipe.route_points]


def test_imported_drawing_re_exports():
    import xml.etree.ElementTree as ET
    from openpnid.proteus import dumps
    path = FILES["vendor-a-4.0"][0]
    if not path.exists():
        pytest.skip("缺样本")
    drawing, _ = load(path)
    root = ET.fromstring(dumps(drawing))
    assert root.tag == "PlantModel"
    assert root.find("ShapeCatalogue") is not None


def test_we_can_read_back_everything_we_write(tmp_path):
    """Our own exporter is the importer's hardest case, not its easiest.

    The importer used to look for a fixed list of element names. A
    PropertyBreak is written as <PropertyBreak>, not <PipingComponent>, so it
    was not just skipped — every Connection pointing at it failed to resolve
    and the drawing came back with zero pipes, at 0% topology, while the
    report still said 100% understood. A tool that cannot re-read its own
    file has no business claiming it reads other vendors'.
    """
    from openpnid.model import Drawing, OffPageRef
    from openpnid import proteus

    d = Drawing(drawing_no="RT-01")
    d.place("StorageTank", 120, 150, tag="T-101", item_id="T-1")
    d.place("PropertyBreak", 230, 150, tag="PB-101", item_id="PB-1")
    d.place("CentrifugalPump", 330, 150, tag="P-101", item_id="P-1")
    d.connect("T-1", "out", "PB-1", "in", line_number="PL-1001", dn=80)
    d.connect("PB-1", "out", "P-1", "suction", line_number="PL-1002", dn=80)
    out = d.place("FlowOutSignalOffPageConnector", 330, 210, tag="SC-2",
                  item_id="SC-2")
    out.off_page = OffPageRef(number="2")
    # a signal connector belongs to the instrument that signals through it
    d.add_bubble("LT-1", "L", "T", 200, 210, attached_to="T-1",
                 signal_to="SC-2")

    path = tmp_path / "rt.xml"
    proteus.write(d, path)
    back, report = load(path)

    assert report.topology == 1.0, report.skipped
    assert {i.id for i in back.items} == {i.id for i in d.items}
    assert len(back.pipes) == len(d.pipes)
    assert back.get("PB-1").dexpi_class == "PropertyBreak"


def test_the_importer_knows_every_element_the_library_can_write():
    """The element list is derived, so this is really a guard on that
    derivation: if it ever goes back to being hand-written, a symbol using a
    new Proteus element would start vanishing on import again."""
    from openpnid.catalog import all_symbols
    from openpnid.importer import _object_elements

    known = {tag for tag, _ in _object_elements()}
    for sym in all_symbols().values():
        if sym.kind in ("piping_component", "off_page", "actuator"):
            assert sym.element in known, f"{sym.key} 的元素导入器不认识"


# --- the pre-4.1 off-page connector ----------------------------------------

def test_the_legacy_off_page_connector_element_is_read():
    """Proteus had off-page connectors as an annotation before DEXPI modelled
    them, and 4.1 added the modelled element *beside* the old one. A writer
    that still emits `PipeConnectorSymbol` used to lose the object and, with
    it, every connection pointing at it — which is where this drawing's last
    two topology holes came from.
    """
    path = FILES["vendor-a-4.0"][0]
    if not path.exists():
        pytest.skip("缺样本")
    drawing, rep = load(path)
    opc = [i for i in drawing.items if i.kind == "off_page"]
    assert len(opc) == 2, [i.dexpi_class for i in opc]
    assert {i.dexpi_class for i in opc} == {"FlowInPipeOffPageConnector",
                                            "FlowOutPipeOffPageConnector"}
    assert rep.topology_fair == 1.0, rep.skipped
    assert not rep.skipped, rep.skipped


def test_a_connector_numbered_on_the_sheet_is_not_reported_as_nameless():
    """That writer prints the connector number inside the balloon instead of
    declaring it as an attribute. It is still the connector's number, and a
    drawing whose connectors all carry one must not be reported as untagged.
    """
    from openpnid.quality import tag_report

    path = FILES["vendor-a-4.0"][0]
    if not path.exists():
        pytest.skip("缺样本")
    drawing, _ = load(path)
    numbers = {i.off_page.number for i in drawing.items
               if i.kind == "off_page" and i.off_page}
    assert numbers == {"100", "101"}
    untagged = {i.ref for i in tag_report(drawing, "dexpi").issues}
    assert not untagged & {i.id for i in drawing.items if i.kind == "off_page"}


def test_a_cross_page_link_we_cannot_write_is_reported_not_dropped():
    """The counterpart is named by its PersistentID on another sheet, and
    Proteus 4.1.1 gives `PipeOffPageConnector` nowhere to put that. Keeping
    it in the model and saying so beats writing a reference to an object this
    file does not contain."""
    path = FILES["vendor-a-4.0"][0]
    if not path.exists():
        pytest.skip("缺样本")
    drawing, rep = load(path)
    linked = [i.off_page.linked_persistent for i in drawing.items
              if i.kind == "off_page" and i.off_page]
    assert all(linked), linked
    assert len(rep.unwritten_links) == 2
    assert "跨页对侧" in rep.text()


# --- PersistentID -----------------------------------------------------------

@pytest.mark.parametrize("name", ["vendor-a-4.0", "vendor-b-4.0"])
def test_persistent_ids_are_carried_and_written_back_unchanged(name, tmp_path):
    """The identity the sending system matches on when the file returns.

    Without it a re-import is not an update, it is a second copy of the whole
    drawing — and nothing errors, which is what makes it worth a test.
    """
    import xml.etree.ElementTree as ET

    from openpnid import proteus

    path = FILES[name][0]
    if not path.exists():
        pytest.skip("缺样本")
    drawing, rep = load(path)
    assert rep.persistent_ids > 40
    assert rep.persistent_context

    out = tmp_path / "back.xml"
    proteus.write(drawing, out)
    written = [(p.get("Identifier"), p.get("Context"))
               for p in ET.parse(out).getroot().iter("PersistentID")]
    source = {p.get("Identifier")
              for p in ET.parse(path).getroot().iter("PersistentID")}

    assert len(written) == rep.persistent_ids, "报告说的和写出去的对不上"
    assert {i for i, _ in written} <= source, "写出了源文件里没有的标识"
    assert {c for _, c in written} == {rep.persistent_context}


def test_one_persistent_id_may_cover_several_elements():
    """Not a defect to de-duplicate. One writer stamps a tee and the centre
    lines either side of it with a single identifier, because in its own
    model that whole branch is one persisted object."""
    path = FILES["vendor-a-4.0"][0]
    if not path.exists():
        pytest.skip("缺样本")
    drawing, _ = load(path)
    tees = [i.persistent_id for i in drawing.items
            if i.dexpi_class == "PipeTee"]
    assert len(tees) > 1 and len(set(tees)) == 1, tees


def test_the_model_survives_a_json_round_trip_with_identities():
    from openpnid.model import Drawing

    path = FILES["vendor-a-4.0"][0]
    if not path.exists():
        pytest.skip("缺样本")
    drawing, _ = load(path)
    back = Drawing.from_dict(drawing.to_dict())
    assert back.persistent_context == drawing.persistent_context
    assert ([i.persistent_id for i in back.items]
            == [i.persistent_id for i in drawing.items])
    assert ([p.persistent_id for p in back.pipes]
            == [p.persistent_id for p in drawing.pipes])
    assert ([p.persistent_id for i in back.items for p in i.ports]
            == [p.persistent_id for i in drawing.items for p in i.ports])


# --- attributes come back as the attributes they were -----------------------

def _written(path):
    """Every attribute value in a file, by (owning element, name).

    The ShapeCatalogue is left out: those attributes belong to the writer's
    symbol library, not to the drawing, and OpenPnID writes its own
    catalogue. Counting them would make the round trip look worse than it
    is by thousands.
    """
    import collections
    import xml.etree.ElementTree as ET

    root = ET.parse(path).getroot()
    parent = {id(c): p for p in root.iter() for c in p}
    out = collections.Counter()
    for ga in root.iter("GenericAttribute"):
        if not (ga.get("Value") or "").strip():
            continue
        owner, node, skip = None, parent.get(id(ga)), False
        while node is not None:
            if node.tag == "ShapeCatalogue":
                skip = True
                break
            if owner is None and node.tag != "GenericAttributes":
                owner = node.tag
            node = parent.get(id(node))
        if not skip and owner not in ("Label", "PipeFlowArrow", "Text"):
            out[(owner, ga.get("Name"))] += 1
    return out


# Measured floors, and they may only go up. Before the attributes were
# carried these were 8% and 2%: everything the source said about a design
# pressure, a material or a piping class was dropped on the way in.
KEPT = {"vendor-a-4.0": 0.90, "vendor-b-4.0": 0.84,
        "vendor-a-3.3": 0.71, "dexpi-ref": 0.91}


@pytest.mark.parametrize("name", sorted(KEPT))
def test_attributes_survive_the_round_trip(name, tmp_path):
    from openpnid import proteus

    path = FILES[name][0]
    if not path.exists():
        pytest.skip("缺样本")
    drawing, rep = load(path)
    out = tmp_path / "back.xml"
    proteus.write(drawing, out)

    before, after = _written(path), _written(out)
    kept = sum(min(n, after.get(k, 0)) for k, n in before.items())
    share = kept / sum(before.values())
    assert share >= KEPT[name], (
        f"{name} 只带回 {share:.0%}，低于实测过的 {KEPT[name]:.0%}")
    assert rep.attrs_in_file == sum(before.values())


def test_an_attribute_goes_back_into_the_set_it_came_from(tmp_path):
    """One writer keeps twenty attribute sets of its own — `ComosProperties`,
    `Systemdata`, `Processdata`. Tipping them all into `DexpiAttributes`
    would assert that a vendor's private field is a DEXPI attribute."""
    import xml.etree.ElementTree as ET

    from openpnid import proteus

    path = FILES["vendor-b-4.0"][0]
    if not path.exists():
        pytest.skip("缺样本")
    drawing, _ = load(path)
    out = tmp_path / "back.xml"
    proteus.write(drawing, out)

    sets = {b.get("Set") for b in ET.parse(out).getroot().iter("GenericAttributes")}
    assert {"DexpiAttributes", "ComosProperties", "Systemdata"} <= sets, sets


def test_a_dexpi_attribute_keeps_its_uri_type_and_unit(tmp_path):
    """Name and value alone are not the attribute. A receiving system looks
    it up by `AttributeURI`; without that it is a string in a bag."""
    import xml.etree.ElementTree as ET

    from openpnid import proteus

    path = FILES["vendor-a-4.0"][0]
    if not path.exists():
        pytest.skip("缺样本")
    drawing, _ = load(path)
    out = tmp_path / "back.xml"
    proteus.write(drawing, out)

    found = {g.get("Name"): g for g in ET.parse(out).getroot()
             .iter("GenericAttribute")}
    volume = found["NominalCapacity(Volume)"]
    assert volume.get("Format") == "double"
    assert volume.get("Units") == "MetreCubed"
    assert volume.get("UnitsURI", "").startswith("http")
    # a value that is itself an RDL concept keeps the concept, not just the
    # word — and one writer's concept URIs are not derivable from the word
    tracing = found["HeatTracingTypeSpecialization"]
    assert tracing.get("Format") == "anyURI"
    assert tracing.get("ValueURI", "").endswith("/NoHeatTracingSystem")


def test_the_design_conditions_actually_arrive():
    """Not a count: the numbers an EHS reader would look for."""
    path = FILES["vendor-a-4.0"][0]
    if not path.exists():
        pytest.skip("缺样本")
    drawing, _ = load(path)
    values = {k: v for i in drawing.items for k, v in i.attrs.items()}
    assert values.get("MaterialOfConstructionCodeAssignmentClass")
    assert "UpperLimitDesignPressure" in values
    assert "UpperLimitDesignTemperature" in values
    # The piping class and the insulation land in the pipe's own fields, not
    # in the bag: the piping list prints them and the sheet draws an
    # insulation band from them.
    assert {p.piping_class for p in drawing.pipes} >= {"75HB13", "73KH12"}
    assert any(p.insulation for p in drawing.pipes)
    # What has no field stays in the bag, whole.
    piping = {k for ln in drawing.lines.values() for k in ln.attrs}
    assert "HeatTracingTypeSpecialization" in piping


def test_editing_an_imported_attribute_writes_it_back_in_place(tmp_path):
    import xml.etree.ElementTree as ET

    from openpnid import proteus

    path = FILES["vendor-a-4.0"][0]
    if not path.exists():
        pytest.skip("缺样本")
    drawing, _ = load(path)
    item = next(i for i in drawing.items
                if "MaterialOfConstructionCodeAssignmentClass" in i.attrs)
    drawing.update_item(item.id,
                        attrs={"MaterialOfConstructionCodeAssignmentClass":
                               "1.4404"})
    out = tmp_path / "back.xml"
    proteus.write(drawing, out)
    root = ET.parse(out).getroot()
    el = root.find(f".//*[@ID='{item.id}']")
    ga = next(g for g in el.iter("GenericAttribute")
              if g.get("Name") == "MaterialOfConstructionCodeAssignmentClass")
    assert ga.get("Value") == "1.4404"
    assert ga.get("AttributeURI"), "改过值就丢了 URI，等于改成了一条备注"


# --- what stands in a segment ------------------------------------------------

def _neighbours(drawing, item_id):
    return {p.to_item if p.from_item == item_id else p.from_item
            for p in drawing.pipes if item_id in (p.from_item, p.to_item)}


def test_a_valve_inside_a_segment_is_on_the_line():
    """`Connection` names a segment's two ends and nothing between them. Reading
    only that joins the tee to the blind flange and leaves the valve touching
    nothing: every valve then fails to isolate anything, without an error."""
    path = FILES["dexpi-ref"][0]
    if not path.exists():
        pytest.skip("缺样本")
    drawing, _ = load(path)

    assert _neighbours(drawing, "BallValve-3") == {"PipeTee-3", "BlindFlange-1"}
    assert "BlindFlange-1" not in _neighbours(drawing, "PipeTee-3")


@pytest.mark.parametrize("name", list(FILES))
def test_no_inline_component_is_left_off_its_line(name):
    import xml.etree.ElementTree as ET

    path = FILES[name][0]
    if not path.exists():
        pytest.skip("缺样本")
    drawing, _ = load(path)
    on_a_line = {p.from_item for p in drawing.pipes} | {p.to_item for p in drawing.pipes}
    open_ended = {e["connected_item"] for e in _report(path).open_ends}
    known = {i.id for i in drawing.items}

    alone = []
    for seg in ET.parse(path).getroot().iter("PipingNetworkSegment"):
        members = [c.get("ID") for c in seg if c.get("ID") in known]
        if len(members) + len(seg.findall("CenterLine")) > 1:
            alone += [m for m in members if m not in on_a_line | open_ended]
    assert not alone


def _report(path):
    return load(path)[1]


def _segments(body: str):
    from openpnid.importer import _join_neighbours, _runs, Report
    import xml.etree.ElementTree as ET

    from openpnid.model import Item
    root = ET.fromstring(f"<S>{body}</S>")
    by_id = {e.get("ID"): Item(e.get("ID"), "BallValve", "piping_component", 0, 0)
             for e in root.iter("PipingComponent")}
    runs = [r for seg in root.iter("PipingNetworkSegment")
            for r in _runs(seg, by_id, Report(source="t"))]
    _join_neighbours(runs)
    return runs


def test_a_segment_listed_against_its_flow_is_turned_round():
    (run,) = _segments(
        '<PipingNetworkSegment><PipingComponent ID="B"/><CenterLine/>'
        '<PipingComponent ID="A"/><Connection FromID="A" ToID="B"/>'
        '</PipingNetworkSegment>')
    assert [s.get("ID") for s in run.steps if s.tag != "CenterLine"] == ["A", "B"]


def test_a_segment_starting_on_a_centre_line_starts_in_the_open():
    (run,) = _segments(
        '<PipingNetworkSegment><CenterLine/><PipingComponent ID="A"/>'
        '</PipingNetworkSegment>')
    assert run.source is None and run.target == "A"


def test_the_next_segment_continues_from_a_component_the_last_one_ended_on():
    first, second = _segments(
        '<PipingNetworkSegment><CenterLine/><PipingComponent ID="A"/>'
        '</PipingNetworkSegment>'
        '<PipingNetworkSegment><CenterLine/><PipingComponent ID="B"/>'
        '</PipingNetworkSegment>')
    assert second.source == "A"


def test_a_heat_exchangers_nozzles_know_their_chamber(tmp_path):
    from openpnid import proteus

    path = FILES["dexpi-ref"][0]
    if not path.exists():
        pytest.skip("缺样本")
    drawing, _ = load(path)
    exchanger = next(i for i in drawing.items if i.id == "TubularHeatExchanger-1")
    chambers = {p.chamber_id for p in exchanger.ports}
    assert len(chambers - {None}) == 2

    back, _ = load(proteus.write(drawing, tmp_path / "back.xml"))
    assert {p.chamber_id for p in back.get(exchanger.id).ports} == chambers


def test_open_ends_are_itemised_and_a_coordinate_match_is_marked():
    path = FILES["dexpi-ref"][0]
    if not path.exists():
        pytest.skip("缺样本")
    _, rep = load(path)
    assert {e["line_number"] for e in rep.open_ends} == {
        "47130", "47131", "47140", "47141"}
    for end in rep.open_ends:
        assert end["connected_item"] and end["open_end"] in ("source", "target")
        assert bool(end["pipe"]) == bool(end["inferred_to"])
