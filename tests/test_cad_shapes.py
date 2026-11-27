"""What a sheet draws in loose lines, each read from a small drawing of its own."""
import ezdxf
import pytest

from openpnid import cad_conditions, cad_import, importer, proteus
from openpnid.cad_import import Mapping
from openpnid.model import Drawing

BASE = dict(pipe_layers=["0"], line_pattern=r"^(?P<dn>\d+)-(?P<fluid>[A-Z]+)(?P<no>\d+)",
            tag_pattern=r"^[A-Z]{1,3}-\d{5}$", window=[0, 0, 400, 300],
            bowtie="StraightwayValve", spectacle="LineBlind",
            sheet_ref=r"^[A-Z]{1,3}-\d+/\d+$")


def line(msp, *points):
    for a, b in zip(points, points[1:]):
        msp.add_line(a, b)


def read(tmp_path, draw, **mapping):
    doc = ezdxf.new()
    draw(doc, doc.modelspace())
    path = tmp_path / "sheet.dxf"
    doc.saveas(path)
    return cad_import.load(path, Mapping(**(BASE | mapping)))


def classes(drawing):
    return sorted(i.dexpi_class for i in drawing.items)


def kinds(report):
    return [r["kind"] for r in report.review]


def bowtie(msp, x, y):
    for a, b in (((x - 3, y - 1.5), (x + 3, y + 1.5)), ((x - 3, y + 1.5), (x + 3, y - 1.5)),
                 ((x - 3, y - 1.5), (x - 3, y + 1.5)), ((x + 3, y - 1.5), (x + 3, y + 1.5))):
        msp.add_line(a, b)


def box(msp, x, y, title, ref, zone="1D", layer="0"):
    """The off-page table: a zone column, then what, where and which sheet."""
    on = {"layer": layer}
    for dy in (0, 5, 10, 15):
        msp.add_line((x + 5, y + dy), (x + 35, y + dy), dxfattribs=on)
    msp.add_line((x, y), (x + 5, y), dxfattribs=on)
    msp.add_line((x, y + 15), (x + 5, y + 15), dxfattribs=on)
    for dx in (0, 5, 35):
        msp.add_line((x + dx, y), (x + dx, y + 15), dxfattribs=on)
    msp.add_text("工艺气", height=2).set_placement((x + 12, y + 11))
    msp.add_text(title, height=2).set_placement((x + 10, y + 6))
    msp.add_text(ref, height=2).set_placement((x + 12, y + 1))
    msp.add_text(zone, height=2, dxfattribs={"rotation": 90}).set_placement((x + 3, y + 5))


def test_a_valve_drawn_in_lines_stays_in_its_pipe(tmp_path):
    def draw(doc, msp):
        box(msp, 10, 92, "至E-10010", "AB-00/11")
        line(msp, (45, 100), (97, 100))
        bowtie(msp, 100, 100)
        line(msp, (103, 100), (200, 100))
        box(msp, 200, 92, "自E-10001来", "AB-00/13", "2C")
    drawing, report = read(tmp_path, draw)
    assert "StraightwayValve" in classes(drawing) and report.bowties == 1
    assert "open_end" not in kinds(report)


def test_an_off_page_box_says_where_and_which_way(tmp_path):
    def draw(doc, msp):
        box(msp, 10, 92, "至E-10010", "AB-00/11")
        line(msp, (45, 100), (120, 100))
        box(msp, 120, 92, "自E-10001来", "AB-00/13", "2C")
    drawing, report = read(tmp_path, draw)
    assert report.connectors == 2
    out = next(i for i in drawing.items if i.tag == "至E-10010")
    back = next(i for i in drawing.items if i.tag == "自E-10001来")
    assert out.dexpi_class.startswith("FlowOut") and back.dexpi_class.startswith("FlowIn")
    assert (out.off_page.ref_drawing, out.off_page.ref_connector) == ("AB-00/11", "1D")


def test_an_off_page_box_on_an_annotation_layer_is_still_read(tmp_path):
    """The pipe is on a pipe layer, the box on a layer of its own: the box is
    still where the line goes, and its sides are still not pipe."""
    def draw(doc, msp):
        box(msp, 10, 92, "至E-10010", "AB-00/11", layer="PID")
        line(msp, (45, 100), (120, 100))
        box(msp, 120, 92, "自E-10001来", "AB-00/13", "2C", layer="PID")
    drawing, report = read(tmp_path, draw)
    assert report.connectors == 2 and len(drawing.pipes) == 1
    assert "open_end" not in kinds(report)


def test_an_off_page_box_that_says_signal_is_asked_about(tmp_path):
    """“联锁信号来”：框是信号的，接它的线多半是信号线，不是管道。

    先照管道画（漏一根真管道比多一根假的更糟），在待确认清单里单独问；
    答“是信号线”（记进 drop）后，这根线和这个框都不上图。
    样本装置 试点图 A 上有两处，pyDEXPI 连接图对比时查出来的。
    """
    def draw(doc, msp):
        box(msp, 10, 92, "至E-10010", "AB-00/11")
        line(msp, (45, 100), (120, 100))
        box(msp, 120, 92, "泵本身联锁信号来", "AB-00/13", "2C")

    drawing, report = read(tmp_path, draw)
    asked = [r for r in report.review if r["kind"] == "signal_connector"]
    assert len(asked) == 1 and "联锁信号来" in asked[0]["detail"]
    assert any(i.tag == "泵本身联锁信号来" for i in drawing.items), "没回答前照管道画"
    assert drawing.pipes

    doc = ezdxf.new()
    draw(doc, doc.modelspace())
    path = tmp_path / "again.dxf"
    doc.saveas(path)
    drawing, report = cad_import.load(path, Mapping(**BASE), {"drop": [asked[0]["ref"]]})
    assert "signal_connector" not in kinds(report)
    assert not any(i.tag == "泵本身联锁信号来" for i in drawing.items)
    assert not drawing.pipes
    assert not [s for s in report.stale if s["ref"] == asked[0]["ref"]], "答案被当成过期"


def test_a_signal_box_no_pipe_reaches_is_left_off_and_not_asked_about(tmp_path):
    """The signal line itself is dashed and never read, so the box joins nothing.
    Leaving it off loses no pipe; putting it in would be a pipe connector that
    leads nowhere, which DEXPI cannot even place as a segment's end. pilot sheet A
    has two ("泵本身联锁信号来", "C6001停机信号来"), another sheet of the pilot package two more."""
    def draw(doc, msp):
        box(msp, 10, 92, "至E-10010", "AB-00/11")
        line(msp, (45, 100), (120, 100))
        box(msp, 120, 92, "自E-10001来", "AB-00/13", "2C")
        box(msp, 120, 192, "泵本身联锁信号来", "AB-00/13", "3C")

    drawing, report = read(tmp_path, draw)
    assert not any(i.tag == "泵本身联锁信号来" for i in drawing.items)
    assert "signal_connector" not in kinds(report) and "unconnected" not in kinds(report)
    assert report.connectors == 3 and report.signal_boxes == 1
    assert len(drawing.pipes) == 1


def test_hatching_is_not_read_as_valves(tmp_path):
    def draw(doc, msp):
        msp.add_circle((100, 100), 1.5)
        for k in (-1.0, -0.5, 0, 0.5, 1.0):
            msp.add_line((100 + k - 0.8, 99.2), (100 + k + 0.8, 100.8))
            msp.add_line((100 + k - 0.8, 100.8), (100 + k + 0.8, 99.2))
    drawing, report = read(tmp_path, draw)
    assert report.bowties == 0 and not drawing.items


def test_a_spectacle_blind_carries_the_pipe_through(tmp_path):
    def draw(doc, msp):
        box(msp, 10, 92, "至E-10010", "AB-00/11")
        line(msp, (45, 100), (98, 100))          # pipe to the first flange
        line(msp, (98, 97.5), (98, 102.5))       # flanges
        line(msp, (102, 97.5), (102, 102.5))
        line(msp, (102, 100), (200, 100))
        box(msp, 200, 92, "自E-10001来", "AB-00/13", "2C")
        line(msp, (100, 97), (100, 106))         # the stem, then the two discs
        msp.add_circle((100, 107.5), 1.5)
        msp.add_circle((100, 110.5), 1.5)
    drawing, report = read(tmp_path, draw)
    assert "LineBlind" in classes(drawing)
    assert "open_end" not in kinds(report)


def test_a_flange_pair_does_not_break_the_line(tmp_path):
    def draw(doc, msp):
        box(msp, 10, 92, "至E-10010", "AB-00/11")
        line(msp, (45, 100), (99, 100))
        line(msp, (99, 98), (99, 102))
        line(msp, (101, 98), (101, 102))
        line(msp, (101, 100), (200, 100))
        box(msp, 200, 92, "自E-10001来", "AB-00/13", "2C")
    drawing, report = read(tmp_path, draw)
    assert report.flanges == 1 and report.tees == 0
    assert "open_end" not in kinds(report) and len(drawing.pipes) == 1


def test_a_real_branch_is_not_taken_for_a_flange(tmp_path):
    """A short branch that goes on to something stays a branch."""
    def draw(doc, msp):
        box(msp, 10, 92, "至E-10010", "AB-00/11")
        line(msp, (45, 100), (200, 100))
        box(msp, 200, 92, "自E-10001来", "AB-00/13", "2C")
        line(msp, (100, 100), (100, 106))
        line(msp, (100, 106), (120, 106))
    drawing, report = read(tmp_path, draw)
    assert report.tees == 1 and "open_end" in kinds(report)


def test_a_stem_to_an_instrument_is_not_a_branch(tmp_path):
    def draw(doc, msp):
        block = doc.blocks.new("BALLOON")
        block.add_circle((0, 0), 4)
        box(msp, 10, 92, "至E-10010", "AB-00/11")
        line(msp, (45, 100), (200, 100))
        box(msp, 200, 92, "自E-10001来", "AB-00/13", "2C")
        msp.add_blockref("BALLOON", (100, 120))
        line(msp, (100, 116), (100, 100))
    drawing, report = read(tmp_path, draw, instrument_blocks=["BALLOON"])
    assert report.leaders == 1 and report.tees == 0


def test_an_underline_is_not_a_question(tmp_path):
    def draw(doc, msp):
        msp.add_text("E-10003", height=3).set_placement((100, 200))
        line(msp, (99, 198.5), (116, 198.5))
    _, report = read(tmp_path, draw)
    assert report.underlines == 1 and "stray" not in kinds(report)


def test_a_lone_long_line_is_still_a_question(tmp_path):
    """Being unconnected is no reason to drop a line without saying so."""
    def draw(doc, msp):
        line(msp, (20, 50), (300, 50))
    _, report = read(tmp_path, draw)
    assert "stray" in kinds(report)


def test_a_tag_listed_twice_is_asked_once(tmp_path):
    def draw(doc, msp):
        msp.add_text("E-10003", height=3).set_placement((100, 280))
        msp.add_text("E-10003", height=3).set_placement((300, 40))
    _, report = read(tmp_path, draw)
    assert kinds(report).count("orphan_tag") == 1


def test_every_sheet_in_the_model_is_found(tmp_path):
    doc = ezdxf.new()
    msp = doc.modelspace()
    for x0 in (0, 1000):
        msp.add_lwpolyline([(x0 - 15, -10), (x0 + 825, -10), (x0 + 825, 584), (x0 - 15, 584)],
                           close=True)                     # the trim line
        msp.add_lwpolyline([(x0, 0), (x0 + 806, 0), (x0 + 806, 574), (x0, 574)], close=True)
        msp.add_text(f"第{x0}号流程图", height=4).set_placement((x0 + 700, 10))
    path = tmp_path / "set.dxf"
    doc.saveas(path)
    sheets = cad_import.scan(path)["sheets"]
    assert [s["window"] for s in sheets] == [[1, 1, 805, 573], [1001, 1, 1805, 573]]
    assert sheets[0]["title"] == "第0号流程图"


@pytest.mark.parametrize("name", ["no.dxf"])
def test_cached_read_notices_a_changed_file(tmp_path, name):
    path = tmp_path / name
    first = ezdxf.new()
    first.modelspace().add_line((0, 0), (10, 0))
    first.saveas(path)
    assert len(cad_import._read(path).modelspace()) == 1
    second = ezdxf.new()
    second.modelspace().add_line((0, 0), (10, 0))
    second.modelspace().add_line((0, 5), (10, 5))
    second.saveas(path)
    assert len(cad_import._read(path).modelspace()) == 2


# --- symbols the drawing set defines for itself -------------------------------

LEGEND = [1000, 0, 1400, 300]


def legend(doc, msp):
    """A legend page: real blocks with their captions on the left."""
    valve = doc.blocks.new("V0")
    bowtie(valve, 0, 0)
    powered = doc.blocks.new("V1")
    bowtie(powered, 0, 0)
    powered.add_line((0, 0), (0, 4))
    powered.add_circle((0, 5.5), 1.5)
    check = doc.blocks.new("C0")
    for a, b in (((0, 1.4), (0, 0)), ((0, 0), (-5, 2.9)), ((-5, 2.9), (-5, 0)), ((0, 1.4), (0, 2.9))):
        check.add_line(a, b)
    for y, name, block in ((250, "闸阀.截止阀", "V0"), (220, "止回阀", "C0"), (190, "电动阀", "V1")):
        msp.add_text(name, height=3).set_placement((1040, y))
        msp.add_blockref(block, (1100, y))


def ends(msp):
    box(msp, 10, 92, "至E-10010", "AB-00/11")
    box(msp, 200, 92, "自E-10001来", "AB-00/13", "2C")


def test_a_symbol_is_read_from_the_sets_own_legend_turned_and_stretched(tmp_path):
    def draw(doc, msp):
        legend(doc, msp)
        ends(msp)
        line(msp, (45, 100), (100, 100))
        # the legend's check valve, on its side and a bit taller than drawn there
        line(msp, (100, 100), (100, 101.6))
        line(msp, (100, 98.4), (100, 100))
        line(msp, (100, 101.6), (106, 98.4))
        line(msp, (106, 98.4), (106, 101.6))
        line(msp, (106, 100), (200, 100))
    drawing, report = read(tmp_path, draw, legend=LEGEND, bowtie=None)
    assert report.from_legend == {"止回阀": 1}
    assert "SwingCheckValve" in classes(drawing)


def test_a_plain_valve_is_not_taken_for_its_powered_variant(tmp_path):
    """One stroke and a circle tell them apart, so close is not enough."""
    def draw(doc, msp):
        legend(doc, msp)
        ends(msp)
        line(msp, (45, 100), (97, 100))
        bowtie(msp, 100, 100)
        line(msp, (103, 100), (200, 100))
    _, report = read(tmp_path, draw, legend=LEGEND, bowtie=None)
    assert report.from_legend == {"闸阀.截止阀": 1}


def test_two_valves_back_to_back_are_two(tmp_path):
    """They share a side, and finding the first must not use it up."""
    def draw(doc, msp):
        legend(doc, msp)
        ends(msp)
        line(msp, (45, 100), (97, 100))
        bowtie(msp, 100, 100)
        bowtie(msp, 106, 100)
        line(msp, (109, 100), (200, 100))
    _, report = read(tmp_path, draw, legend=LEGEND, bowtie=None)
    assert report.from_legend == {"闸阀.截止阀": 2}


def test_a_caption_nobody_has_mapped_is_not_read(tmp_path):
    doc = ezdxf.new()
    msp = doc.modelspace()
    block = doc.blocks.new("X")
    bowtie(block, 0, 0)
    msp.add_text("不认识的阀", height=3).set_placement((1040, 250))
    msp.add_blockref("X", (1100, 250))
    assert cad_import.read_legend(doc, LEGEND)[0] == []


def test_a_box_of_two_rows_with_no_sheet_number_still_ends_the_line(tmp_path):
    def draw(doc, msp):
        for y in (92, 98, 104):
            msp.add_line((10, y), (40, y))
        msp.add_line((10, 92), (10, 104))
        msp.add_line((40, 92), (40, 104))
        msp.add_text("循环水", height=2).set_placement((15, 99))
        msp.add_text("至循环水总管", height=2).set_placement((12, 93))
        line(msp, (40, 95), (120, 95))
        box(msp, 120, 87, "自E-10001来", "AB-00/13", "2C")
    drawing, report = read(tmp_path, draw)
    assert report.connectors == 2
    assert any(i.tag == "至循环水总管" for i in drawing.items)
    assert "open_end" not in kinds(report)


def test_a_table_stood_on_end_is_read_too(tmp_path):
    def draw(doc, msp):
        for x in (100, 105, 110):
            msp.add_line((x, 200), (x, 230))
        msp.add_line((100, 200), (110, 200))
        msp.add_line((100, 230), (110, 230))
        turned = {"rotation": 90}
        msp.add_text("氮气", height=2, dxfattribs=turned).set_placement((104, 205))
        msp.add_text("自氮气总管来", height=2, dxfattribs=turned).set_placement((109, 203))
        line(msp, (105, 200), (105, 120))
        box(msp, 90, 105, "至E-10010", "AB-00/11")
    drawing, report = read(tmp_path, draw)
    assert any(i.tag == "自氮气总管来" for i in drawing.items)
    assert "open_end" not in kinds(report)


def test_two_tables_side_by_side_stay_two(tmp_path):
    def draw(doc, msp):
        for y0, name in ((92, "至甲总管"), (108, "自乙总管来")):
            for y in (y0, y0 + 6, y0 + 12):
                msp.add_line((10, y), (40, y))
            msp.add_line((10, y0), (10, y0 + 12))
            msp.add_line((40, y0), (40, y0 + 12))
            msp.add_text(name, height=2).set_placement((13, y0 + 1))
    _, report = read(tmp_path, draw)
    assert report.connectors == 2


def test_a_table_next_to_a_balloon_keeps_its_edge(tmp_path):
    def draw(doc, msp):
        block = doc.blocks.new("BALLOON")
        block.add_circle((0, 0), 4)
        box(msp, 10, 92, "至E-10010", "AB-00/11")
        msp.add_blockref("BALLOON", (49.5, 95))
        line(msp, (45, 100), (120, 100))
        box(msp, 120, 92, "自E-10001来", "AB-00/13", "2C")
    drawing, report = read(tmp_path, draw, instrument_blocks=["BALLOON"])
    assert report.connectors == 2 and "open_end" not in kinds(report)


def test_an_outline_is_offered_for_an_unplaced_equipment_tag_but_not_placed(tmp_path):
    def draw(doc, msp):
        msp.add_text("R-10001", height=3).set_placement((150, 200))
        msp.add_arc((200, 240), 20, 0, 180)      # top head
        msp.add_arc((200, 160), 20, 180, 360)    # bottom head
        line(msp, (180, 240), (180, 160))
        line(msp, (220, 240), (220, 160))
    drawing, report = read(tmp_path, draw)
    asked = next(r for r in report.review if r["kind"] == "orphan_tag")
    assert asked["suggest"]["box"] == [180, 140, 220, 260]
    assert not any(i.tag == "R-10001" for i in drawing.items)


def test_lines_inside_a_box_of_equipment_make_no_nozzles(tmp_path):
    """A line with both ends on the equipment is its own, not a connection."""
    def draw(doc, msp):
        box(msp, 10, 92, "至E-10010", "AB-00/11")
        line(msp, (45, 100), (120, 100))
        line(msp, (120, 110), (125, 110), (125, 90), (120, 90))    # crosses the edge twice
    doc_path = tmp_path / "s.dxf"
    doc = ezdxf.new()
    draw(doc, doc.modelspace())
    doc.saveas(doc_path)
    drawing, _ = cad_import.load(doc_path, Mapping(**BASE), {"equipment": [
        {"box": [120, 80, 160, 120], "class": "Tank", "tag": "T-10001"}]})
    tank = next(i for i in drawing.items if i.tag == "T-10001")
    assert len(tank.ports) == 1


def test_a_pipe_broken_round_another_crosses_it_without_joining(tmp_path):
    """The legend's crossing: no branch, and the broken line carries on."""
    def draw(doc, msp):
        box(msp, 10, 92, "至E-10010", "AB-00/11")
        line(msp, (45, 100), (200, 100))
        box(msp, 200, 92, "自E-10001来", "AB-00/13", "2C")
        box(msp, 80, 20, "至E-10020", "AB-00/12", "3C")
        line(msp, (100, 35), (100, 98.6))
        line(msp, (100, 102), (100, 200))
        box(msp, 80, 200, "自E-10030来", "AB-00/14", "4C")
    drawing, report = read(tmp_path, draw)
    assert report.tees == 0 and "open_end" not in kinds(report)
    assert len(drawing.pipes) == 2


def test_a_gap_with_nothing_through_it_is_not_a_crossing(tmp_path):
    """Two ends that just stop stay two ends: a person has to say."""
    def draw(doc, msp):
        box(msp, 10, 92, "至E-10010", "AB-00/11")
        line(msp, (45, 100), (98, 100))
        line(msp, (102, 100), (200, 100))
        box(msp, 200, 92, "自E-10001来", "AB-00/13", "2C")
    _, report = read(tmp_path, draw)
    assert kinds(report).count("open_end") == 2


def test_a_short_pipe_between_two_valves_with_a_branch_stays(tmp_path):
    """It looks like a flange bar with a pipe on it. It is not."""
    def draw(doc, msp):
        box(msp, 10, 92, "至E-10010", "AB-00/11")
        line(msp, (45, 100), (97, 100))
        bowtie(msp, 100, 100)
        line(msp, (103, 100), (108, 100))        # the short pipe
        bowtie(msp, 111, 100)
        line(msp, (114, 100), (200, 100))
        box(msp, 200, 92, "自E-10001来", "AB-00/13", "2C")
        line(msp, (105.5, 100), (105.5, 60))
        box(msp, 90, 45, "至E-10020", "AB-00/12", "3C")
    drawing, report = read(tmp_path, draw)
    assert report.flanges == 0 and report.tees == 1 and len(drawing.pipes) == 5


def test_two_valves_touching_are_connected(tmp_path):
    def draw(doc, msp):
        box(msp, 10, 92, "至E-10010", "AB-00/11")
        line(msp, (45, 100), (97, 100))
        bowtie(msp, 100, 100)
        bowtie(msp, 106, 100)
        line(msp, (109, 100), (200, 100))
        box(msp, 200, 92, "自E-10001来", "AB-00/13", "2C")
    drawing, _ = read(tmp_path, draw)
    valves = [i.id for i in drawing.items if i.dexpi_class == "StraightwayValve"]
    assert any({p.from_item, p.to_item} == set(valves) for p in drawing.pipes)


def test_valves_side_by_side_on_parallel_lines_stay_apart(tmp_path):
    def draw(doc, msp):
        for y in (100, 104.5):
            line(msp, (45, y), (97, y))
            bowtie(msp, 100, y)
            line(msp, (103, y), (200, y))
    drawing, _ = read(tmp_path, draw)
    valves = {i.id for i in drawing.items if i.dexpi_class == "StraightwayValve"}
    assert len(valves) == 2
    assert not any({p.from_item, p.to_item} == valves for p in drawing.pipes)


def crossing_lines(doc, msp):
    box(msp, 10, 92, "至E-10010", "AB-00/11")
    line(msp, (45, 100), (200, 100))
    box(msp, 200, 92, "自E-10001来", "AB-00/13", "2C")
    box(msp, 80, 20, "至E-10020", "AB-00/12", "3C")
    line(msp, (100, 35), (100, 200))
    box(msp, 80, 200, "自E-10030来", "AB-00/14", "4C")


def test_an_unbroken_crossing_is_asked_and_not_decided(tmp_path):
    drawing, report = read(tmp_path, crossing_lines, broken_crossings=True)
    assert kinds(report).count("crossing") == 1 and len(drawing.pipes) == 2


def test_no_question_where_a_set_does_not_break_its_crossings(tmp_path):
    drawing, report = read(tmp_path, crossing_lines)
    assert "crossing" not in kinds(report) and len(drawing.pipes) == 2


def test_the_answer_decides_a_crossing_either_way(tmp_path):
    doc = ezdxf.new()
    crossing_lines(doc, doc.modelspace())
    path = tmp_path / "s.dxf"
    doc.saveas(path)
    mapping = Mapping(**(BASE | {"broken_crossings": True}))
    ref = next(r["ref"] for r in cad_import.load(path, mapping)[1].review if r["kind"] == "crossing")
    joined, report = cad_import.load(path, mapping, {"crossings": {ref: True}})
    apart, _ = cad_import.load(path, mapping, {"crossings": {ref: False}})
    assert len(joined.pipes) == 4 and len(apart.pipes) == 2
    assert "crossing" not in kinds(report)


def test_two_loose_ends_said_to_be_one_pipe_are_one_pipe(tmp_path):
    """A reducer stands between them that nothing here reads."""
    doc = ezdxf.new()
    msp = doc.modelspace()
    box(msp, 10, 92, "至E-10010", "AB-00/11")
    line(msp, (45, 100), (98, 100))
    line(msp, (102, 100), (200, 100))
    box(msp, 200, 92, "自E-10001来", "AB-00/13", "2C")
    path = tmp_path / "s.dxf"
    doc.saveas(path)
    mapping = Mapping(**BASE)
    first = cad_import.load(path, mapping)[1]
    a, b = [r["ref"] for r in first.review if r["kind"] == "open_end"]
    drawing, report = cad_import.load(path, mapping, {"links": [[a, b]]})
    assert "open_end" not in kinds(report) and len(drawing.pipes) == 1 and not report.stale


def test_linetypes_are_listed_with_what_they_look_like(tmp_path):
    doc = ezdxf.new(setup=True)
    doc.modelspace().add_line((0, 0), (10, 0), dxfattribs={"linetype": "DASHED"})
    doc.modelspace().add_line((0, 5), (10, 5))
    path = tmp_path / "s.dxf"
    doc.saveas(path)
    types = cad_import.scan(path)["linetypes"]
    assert types["DASHED"]["count"] == 1 and not types["DASHED"]["plain"]
    assert types["BYLAYER"]["plain"]


def test_a_branch_just_under_a_valve_is_a_tee_not_a_third_connection(tmp_path):
    def draw(doc, msp):
        box(msp, 80, 200, "自E-10030来", "AB-00/14", "4C")
        line(msp, (100, 200), (100, 153))
        bowtie_up(msp, 100, 150)
        line(msp, (100, 147), (100, 90))
        box(msp, 80, 75, "至E-10020", "AB-00/12", "3C")
        line(msp, (100, 146), (200, 146))        # within the tolerance of the valve
        box(msp, 200, 138, "自E-10001来", "AB-00/13", "2C")
    drawing, report = read(tmp_path, draw)
    assert "extra_branch" not in kinds(report) and report.tees == 1


def bowtie_up(msp, x, y):
    for a, b in (((x - 1.5, y - 3), (x + 1.5, y + 3)), ((x + 1.5, y - 3), (x - 1.5, y + 3)),
                 ((x - 1.5, y - 3), (x + 1.5, y - 3)), ((x - 1.5, y + 3), (x + 1.5, y + 3))):
        msp.add_line(a, b)


def test_class_break_brackets_are_not_pipe(tmp_path):
    def draw(doc, msp):
        box(msp, 10, 92, "至E-10010", "AB-00/11")
        line(msp, (45, 100), (200, 100))
        box(msp, 200, 92, "自E-10001来", "AB-00/13", "2C")
        msp.add_text("5H2", height=4.5).set_placement((100, 102))
        line(msp, (104, 100), (104, 106))
    _, report = read(tmp_path, draw, spec_pattern=r"^\d[A-Z]\d$")
    assert report.tees == 0 and "open_end" not in kinds(report)


def test_a_stub_that_stops_short_of_a_line_does_not_cross_it(tmp_path):
    """Its end stands off the line but the end facing it reaches the line: that
    one is a branch, and the stub is a stub."""
    def draw(doc, msp):
        box(msp, 10, 92, "至E-10010", "AB-00/11")
        line(msp, (45, 100), (200, 100))
        box(msp, 200, 92, "自E-10001来", "AB-00/13", "2C")
        line(msp, (100, 103), (100, 150))         # stops 3 above the line
        line(msp, (100, 100), (100, 60))          # leaves the line downward
    _, report = read(tmp_path, draw)
    assert report.tees == 1


def test_a_line_number_runs_straight_through_a_tee_but_not_up_the_branch(tmp_path):
    def draw(doc, msp):
        box(msp, 10, 92, "至E-10010", "AB-00/11")
        line(msp, (45, 100), (200, 100))
        box(msp, 200, 92, "自E-10001来", "AB-00/13", "2C")
        line(msp, (120, 100), (120, 60))
        box(msp, 100, 45, "至E-10020", "AB-00/12", "3C")
        msp.add_text("100-P2115-5B5", height=3).set_placement((60, 102))
    drawing, report = read(tmp_path, draw)
    numbered = [p for p in drawing.pipes if p.line_number]
    assert len(numbered) == 2 and len(drawing.pipes) == 3


def _header_with_branch(msp, x=120):
    box(msp, 10, 92, "至E-10010", "AB-00/11")
    line(msp, (45, 100), (200, 100))
    box(msp, 200, 92, "自E-10001来", "AB-00/13", "2C")
    line(msp, (x, 100), (x, 60))
    box(msp, x - 20, 45, "至E-10020", "AB-00/12", "3C")


def test_a_number_written_up_a_branch_is_the_branchs_not_the_headers(tmp_path):
    """Written along the branch, its end just short of the header it joins: the
    end is nearer the header than the letters are to the branch. A flare header
    took every branch number below it this way, one stretch at a time."""
    def draw(doc, msp):
        _header_with_branch(msp, x=121.3)
        msp.add_text("80-P2116-2B4", height=3,
                     dxfattribs={"rotation": 90}).set_placement((120, 78))
    drawing, report = read(tmp_path, draw)
    branch = next(p for p in drawing.pipes
                  if {round(x) for x, _ in p.route_points} == {121})
    assert branch.line_number == "P-2116"
    assert not any(p.line_number for p in drawing.pipes if p is not branch)


def test_a_narrowed_number_does_not_reach_a_line_only_its_full_width_would(tmp_path):
    """Width factor 0.6: the letters end well short of where full-width ones
    would, and the line past them is not the one they name."""
    def draw(doc, msp):
        _header_with_branch(msp, x=128)
        msp.add_text("100-P2115-5B5", height=3,
                     dxfattribs={"width": 0.6}).set_placement((100, 80))
    drawing, report = read(tmp_path, draw)
    assert not any(p.line_number for p in drawing.pipes)
    assert "orphan_line" in kinds(report)


def test_a_symbol_touching_an_off_page_box_is_connected_to_it(tmp_path):
    def draw(doc, msp):
        box(msp, 10, 92, "至E-10010", "AB-00/11")
        line(msp, (45, 100), (97, 100))
        bowtie(msp, 100, 100)
        line(msp, (103, 100), (150, 100))
        box(msp, 153, 92, "自E-10001来", "AB-00/13", "2C")
        line(msp, (150, 100), (153, 100))
    drawing, report = read(tmp_path, draw)
    assert "unconnected" not in kinds(report)


def test_exchanger_sides_can_be_given_nozzle_by_nozzle_without_line_numbers(tmp_path):
    def draw(doc, msp):
        box(msp, 10, 92, "至E-10010", "AB-00/11")
        line(msp, (45, 100), (120, 100))
        box(msp, 180, 92, "自E-10001来", "AB-00/13", "2C")
        line(msp, (160, 100), (180, 100))
    path = tmp_path / "s.dxf"
    doc = ezdxf.new()
    draw(doc, doc.modelspace())
    doc.saveas(path)
    equipment = {"equipment": [{"box": [120, 90, 160, 110], "class": "TubularHeatExchanger",
                                "tag": "E-10001"}]}
    mapping = Mapping(**BASE)
    first = cad_import.load(path, mapping, equipment)[1]
    asked = next(r for r in first.review if r["kind"] == "chambers")
    assert len(asked["nozzles"]) == 2
    sides = {"shell": [asked["nozzles"][0]], "tube": [asked["nozzles"][1]]}
    drawing, report = cad_import.load(path, mapping, equipment | {"chambers": {"E-10001": sides}})
    item = next(i for i in drawing.items if i.tag == "E-10001")
    assert {p.chamber_id for p in item.ports} == {f"{item.id}-shell", f"{item.id}-tube"}
    assert "chambers" not in kinds(report)


def fluid_table(msp):
    """The legend's two code tables, with one code meaning something else in each."""
    msp.add_text("设备名称", height=3).set_placement((1100, 200))
    msp.add_text("设备代号", height=3).set_placement((1170, 200))
    msp.add_text("取样冷却器", height=3).set_placement((1100, 190))
    msp.add_text("SC", height=3).set_placement((1175, 190))
    msp.add_text("介质名称", height=3).set_placement((1100, 150))
    msp.add_text("介质代号", height=3).set_placement((1170, 150))
    for y, name, code in ((140, "工艺流体", "P"), (130, "蒸汽凝结水", "SC"),
                          (120.5, "酸性水", "SOW"), (110, "循环水  供水", "CW")):
        msp.add_text(name, height=3).set_placement((1100, y))
        msp.add_text(code, height=3).set_placement((1175, y + 2 if code == "SOW" else y))
    msp.add_text("(   )", height=3).set_placement((1112, 110))


def test_the_legends_two_code_tables_are_read_apart():
    doc = ezdxf.new()
    fluid_table(doc.modelspace())
    _, equipment, fluids = cad_import.read_legend(doc, LEGEND)
    assert equipment == {"SC": "取样冷却器"}
    assert fluids == {"P": "工艺流体", "SC": "蒸汽凝结水", "SOW": "酸性水", "CW": "循环水供水"}


def test_a_line_shows_the_fluid_its_code_stands_for(tmp_path):
    def draw(doc, msp):
        fluid_table(msp)
        ends(msp)
        line(msp, (45, 100), (200, 100))
        msp.add_text("400-P2112-5H2", height=3).set_placement((80, 102))
    drawing, report = read(tmp_path, draw, legend=LEGEND)
    assert drawing.pipes[0].fluid_code == "P"
    assert drawing.fluid_label("P") == "P 工艺流体"
    assert "unknown_fluid" not in kinds(report)


def test_a_fluid_code_the_legend_does_not_have_is_asked(tmp_path):
    def draw(doc, msp):
        fluid_table(msp)
        ends(msp)
        line(msp, (45, 100), (200, 100))
        msp.add_text("400-ZZ2112-5H2", height=3).set_placement((80, 102))
    drawing, report = read(tmp_path, draw, legend=LEGEND)
    assert kinds(report).count("unknown_fluid") == 1
    assert drawing.fluid_label("ZZ") == "ZZ"


def test_the_fluid_table_survives_a_trip_through_a_file(tmp_path):
    def draw(doc, msp):
        fluid_table(msp)
        ends(msp)
        line(msp, (45, 100), (200, 100))
        msp.add_text("400-P2112-5H2", height=3).set_placement((80, 102))
    drawing, _ = read(tmp_path, draw, legend=LEGEND)
    again, _ = importer.load(proteus.write(drawing, tmp_path / "out.xml"))
    assert again.fluid_label("P") == "P 工艺流体"
    assert Drawing.from_dict(drawing.to_dict()).fluid_label("SC") == "SC 蒸汽凝结水"


def test_a_disc_on_a_spindle_is_not_a_check_valve(tmp_path):
    """Same outline. The check valve has nothing at its centre."""
    def draw(doc, msp):
        legend(doc, msp)
        ends(msp)
        line(msp, (45, 100), (100, 100))
        line(msp, (100, 100), (100, 101.6))
        line(msp, (100, 98.4), (100, 100))
        line(msp, (100, 101.6), (106, 98.4))
        line(msp, (106, 98.4), (106, 101.6))
        line(msp, (106, 100), (200, 100))
        msp.add_circle((103, 100), 0.5)
    drawing, report = read(tmp_path, draw, legend=LEGEND, bowtie=None)
    assert "ButterflyValve" in classes(drawing) and "SwingCheckValve" not in classes(drawing)


def test_a_trapezoid_carries_the_pipe_through_a_change_of_size(tmp_path):
    def draw(doc, msp):
        ends(msp)
        line(msp, (45, 100), (100, 100))
        line(msp, (100, 96), (100, 104))           # wide end
        line(msp, (100, 104), (108, 102))
        line(msp, (100, 96), (108, 98))
        line(msp, (108, 98), (108, 102))           # narrow end
        line(msp, (108, 100), (200, 100))
    drawing, report = read(tmp_path, draw, reducer="PipeReducer")
    assert "PipeReducer" in classes(drawing) and "open_end" not in kinds(report)


def test_two_fluids_in_one_stretch_of_pipe_is_asked(tmp_path):
    def draw(doc, msp):
        box(msp, 10, 92, "至E-10010", "AB-00/11")
        line(msp, (45, 100), (200, 100))
        box(msp, 200, 92, "自E-10001来", "AB-00/13", "2C")
        line(msp, (120, 100), (120, 40))
        box(msp, 100, 25, "至E-10020", "AB-00/12", "3C")
        msp.add_text("400-P2112-5H2", height=3).set_placement((60, 102))
        msp.add_text("50-NG2112-5H2", height=3, dxfattribs={"rotation": 90}).set_placement((118, 60))
    drawing, report = read(tmp_path, draw)
    assert kinds(report).count("mixed_fluid") == 1
    assert len(drawing.pipes) == 3                 # still there: it is only a question


def test_a_valve_between_two_fluids_is_no_question(tmp_path):
    def draw(doc, msp):
        box(msp, 10, 92, "至E-10010", "AB-00/11")
        line(msp, (45, 100), (97, 100))
        bowtie(msp, 100, 100)
        line(msp, (103, 100), (200, 100))
        box(msp, 200, 92, "自E-10001来", "AB-00/13", "2C")
        msp.add_text("400-P2112-5H2", height=3).set_placement((60, 102))
        msp.add_text("50-NG2112-5H2", height=3).set_placement((140, 102))
    _, report = read(tmp_path, draw)
    assert "mixed_fluid" not in kinds(report)


def test_lines_of_two_fluids_crossing_need_no_answer(tmp_path):
    def draw(doc, msp):
        crossing_lines(doc, msp)
        msp.add_text("400-P2112-5H2", height=3).set_placement((60, 102))
        msp.add_text("50-NG2112-5H2", height=3, dxfattribs={"rotation": 90}).set_placement((98, 60))
    drawing, report = read(tmp_path, draw, broken_crossings=True)
    assert "crossing" not in kinds(report) and report.crossings_by_fluid == 1
    assert len(drawing.pipes) == 2


def test_a_body_of_straight_lines_is_offered_for_its_tag(tmp_path):
    def draw(doc, msp):
        msp.add_text("E-10015", height=3).set_placement((105, 225))
        line(msp, (100, 180), (130, 180), (130, 220), (100, 220), (100, 180))
    _, report = read(tmp_path, draw)
    asked = next(r for r in report.review if r["kind"] == "orphan_tag")
    assert asked["suggest"]["box"] == [100, 180, 130, 220]


def drum_with_elliptical_heads(msp):
    """A vertical drum whose heads are half ellipses, the way many sets draw them."""
    import math
    msp.add_ellipse((110, 200), major_axis=(10, 0), ratio=0.5, start_param=0, end_param=math.pi)
    msp.add_ellipse((110, 150), major_axis=(10, 0), ratio=0.5, start_param=math.pi, end_param=2 * math.pi)
    line(msp, (100, 150), (100, 200))
    line(msp, (120, 150), (120, 200))


def test_a_drum_with_elliptical_heads_is_offered_for_its_tag(tmp_path):
    def draw(doc, msp):
        drum_with_elliptical_heads(msp)
        msp.add_text("D-10001", height=3).set_placement((125, 175))
    _, report = read(tmp_path, draw)
    box = next(r for r in report.review if r["kind"] == "orphan_tag")["suggest"]["box"]
    assert box == [100.0, 145.0, 120.0, 205.0], "heads and walls together"


def test_a_tag_written_with_a_sheet_number_is_not_given_a_body(tmp_path):
    """"D-10001 00/17" in a little box names a drum on sheet 17: the drum beside
    it on this sheet is something else."""
    def draw(doc, msp):
        drum_with_elliptical_heads(msp)
        msp.add_text("D-10001", height=3).set_placement((125, 175))
        msp.add_text("00/17", height=3).set_placement((125, 169))
    _, report = read(tmp_path, draw, sheet_ref=r"^\d{2}/\d{2}$")
    assert "suggest" not in next(r for r in report.review if r["kind"] == "orphan_tag")


def test_a_coil_is_offered_for_its_tag(tmp_path):
    def draw(doc, msp):
        msp.add_text("E-10015", height=3).set_placement((105, 245))
        line(msp, (100, 200), (110, 235), (120, 200), (130, 235))
    _, report = read(tmp_path, draw)
    asked = next(r for r in report.review if r["kind"] == "orphan_tag")
    assert asked["suggest"]["box"] == [100, 200, 130, 235]


def test_a_fan_is_offered_for_its_tag_but_a_lone_circle_is_not(tmp_path):
    def draw(doc, msp):
        msp.add_text("K-10015", height=3).set_placement((105, 240))
        msp.add_circle((110, 220), 6)
        msp.add_circle((110, 220), 3)
    _, report = read(tmp_path, draw)
    asked = next(r for r in report.review if r["kind"] == "orphan_tag")
    assert asked["suggest"]["box"] == [104, 214, 116, 226]


# --- conditions on a flow diagram ---------------------------------------------

def flag(msp, x, y, text):
    """A square flag on a stem above the line at height y."""
    line(msp, (x, y), (x, y + 6))
    line(msp, (x - 5, y + 6), (x + 5, y + 6), (x + 5, y + 12), (x - 5, y + 12), (x - 5, y + 6))
    msp.add_text(text, height=4.5).set_placement((x - 4, y + 7))


def flow_sheet():
    doc = ezdxf.new()
    msp = doc.modelspace()
    line(msp, (100, 100), (300, 100))
    msp.add_text("转化气自E-10001来", height=4).set_placement((40, 98))
    flag(msp, 150, 100, "340")
    flag(msp, 180, 100, "2.87")                 # a pressure drawn with straight sides
    msp.add_text("5", height=4.5).set_placement((200, 110))     # a stream number
    msp.add_text("12.5", height=1.8).set_placement((20, 20))    # a table cell
    return doc


def test_conditions_are_read_off_the_line_by_the_frame_they_sit_in():
    lines = cad_conditions.read_lines(flow_sheet(), [0, 0, 400, 300])
    found = next(line for line in lines if "E-10001" in line.label)
    assert (found.pressure, found.temperature) == (2.87, 340)


def test_an_off_page_box_finds_its_line_by_the_words_at_the_end():
    lines = [cad_conditions.Line("转化气自E-10001来", 2.87, 340),
             cad_conditions.Line("酸性水至C-10001", None, 158)]
    assert cad_conditions.match("自E-10001 来", lines).pressure == 2.87
    assert cad_conditions.match("至C-10001", lines).temperature == 158
    assert cad_conditions.match("至E-10001", lines) is None     # the other direction


def test_two_lines_that_disagree_are_no_match():
    lines = [cad_conditions.Line("甲至V-10001", 1.0, 100), cad_conditions.Line("乙至V-10001", 2.0, 100)]
    assert cad_conditions.match("至V-10001", lines) is None


def test_conditions_reach_a_boundary_through_the_file(tmp_path):
    def draw(doc, msp):
        ends(msp)
        line(msp, (45, 100), (200, 100))
    doc = ezdxf.new()
    draw(doc, doc.modelspace())
    path = tmp_path / "s.dxf"
    doc.saveas(path)
    drawing, _ = cad_import.load(path, Mapping(**BASE))
    drawing.process_conditions = {"自E-10001来": {"pressure": 2.87}}
    again, _ = importer.load(proteus.write(drawing, tmp_path / "out.xml"))
    assert again.process_conditions["自E-10001来"]["pressure"] == 2.87


def test_two_lines_into_one_off_page_box_meet_before_it(tmp_path):
    """A connector has one connection. DEXPI will not take a second."""
    def draw(doc, msp):
        box(msp, 200, 92, "至E-10001", "AB-00/13", "2C")
        box(msp, 10, 92, "至E-10010", "AB-00/11")
        box(msp, 10, 62, "至E-10020", "AB-00/12", "3C")
        line(msp, (45, 100), (200, 100))
        line(msp, (45, 70), (120, 70), (120, 96), (200, 96))
    path = tmp_path / "s.dxf"
    doc = ezdxf.new()
    draw(doc, doc.modelspace())
    doc.saveas(path)
    drawing, report = cad_import.load(path, Mapping(**BASE))
    target = next(i for i in drawing.items if i.tag == "至E-10001")
    assert sum(target.id in (p.from_item, p.to_item) for p in drawing.pipes) == 1
    assert "PipeTee" in classes(drawing) and "extra_branch" not in kinds(report)


def test_a_line_runs_into_an_outgoing_box_whichever_way_it_was_walked(tmp_path):
    def draw(doc, msp):
        box(msp, 10, 92, "至E-10010", "AB-00/11")
        line(msp, (45, 100), (200, 100))
        box(msp, 200, 92, "自E-10001来", "AB-00/13", "2C")
    drawing, _ = read(tmp_path, draw)
    out = next(i for i in drawing.items if i.tag == "至E-10010")
    back = next(i for i in drawing.items if i.tag == "自E-10001来")
    assert (drawing.pipes[0].from_item, drawing.pipes[0].to_item) == (back.id, out.id)


def test_a_loose_end_on_a_line_leaving_the_sheet_is_where_it_comes_from(tmp_path):
    def draw(doc, msp):
        box(msp, 10, 92, "至E-10010", "AB-00/11")
        line(msp, (45, 100), (200, 100))
    drawing, _ = read(tmp_path, draw)
    loose = next(i for i in drawing.items if (i.tag or "").startswith("待确认"))
    assert loose.dexpi_class == "FlowInPipeOffPageConnector"
    assert drawing.pipes[0].from_item == loose.id


def test_a_small_loop_off_a_line_leaves_no_junction_behind(tmp_path):
    def draw(doc, msp):
        box(msp, 10, 92, "至E-10010", "AB-00/11")
        line(msp, (45, 100), (200, 100))
        box(msp, 200, 92, "自E-10001来", "AB-00/13", "2C")
        line(msp, (120, 100), (120, 110), (130, 110), (130, 104), (120, 104))
    drawing, _ = read(tmp_path, draw)
    wired = {e for p in drawing.pipes for e in (p.from_item, p.to_item)}
    assert all(i.id in wired for i in drawing.items if i.dexpi_class == "PipeTee")


def connected(drawing, a_tag, b_tag):
    """Can one walk along the pipes from one tagged item to the other?"""
    by_tag = {i.tag: i.id for i in drawing.items if i.tag}
    near = {}
    for p in drawing.pipes:
        near.setdefault(p.from_item, set()).add(p.to_item)
        near.setdefault(p.to_item, set()).add(p.from_item)
    seen, todo = set(), [by_tag[a_tag]]
    while todo:
        at = todo.pop()
        if at in seen:
            continue
        seen.add(at)
        todo += near.get(at, ())
    return by_tag[b_tag] in seen


def blind_on_valve(msp):
    """As drawn on a real sheet: the blind is bolted straight onto the valve,
    so the valve's end line is also the blind's first flange. The far flange
    is drawn in two halves, one each side of where the pipe meets it."""
    box(msp, 10, 92, "至E-10010", "AB-00/11")
    line(msp, (45, 100), (97, 100))
    bowtie(msp, 100, 100)                         # ends at x = 103
    line(msp, (105.15, 96), (105.15, 104))        # the stem, across the pipe
    msp.add_circle((105.15, 105.5), 1.5)
    msp.add_circle((105.15, 108.5), 1.5)
    line(msp, (107.25, 97.8), (107.25, 100))      # far flange, two halves
    line(msp, (107.25, 100), (107.25, 102.2))
    line(msp, (107.25, 100), (200, 100))
    box(msp, 200, 92, "自E-10001来", "AB-00/13", "2C")


def test_a_blind_bolted_onto_a_valve_keeps_both_and_the_line(tmp_path):
    """样本装置一根氮气管经阀门和 8 字盲板接进燃料气总管：盲板拿走了阀门的端线，
    阀门没了，管线在那里断开，清单里也没有问题。"""
    drawing, report = read(tmp_path, lambda doc, msp: blind_on_valve(msp))
    assert {"StraightwayValve", "LineBlind"} <= set(classes(drawing))
    assert connected(drawing, "至E-10010", "自E-10001来")
    assert not {"open_end", "half_open"} & set(kinds(report))


def test_a_valve_cut_off_by_something_unread_is_asked_about(tmp_path):
    """A blind nobody said how to read (no spectacle in the mapping): the line
    stops at the valve, and the sheet goes on drawing right past it."""
    drawing, report = read(tmp_path, lambda doc, msp: blind_on_valve(msp), spectacle=None)
    asked = [r for r in report.review if r["kind"] == "half_open"]
    assert len(asked) == 1 and "一侧" in asked[0]["detail"]


def test_a_valve_at_the_end_of_its_line_is_not_asked_about(tmp_path):
    def draw(doc, msp):
        box(msp, 10, 92, "至E-10010", "AB-00/11")
        line(msp, (45, 100), (97, 100))
        bowtie(msp, 100, 100)                     # a drain: nothing after it
    drawing, report = read(tmp_path, draw)
    assert "half_open" not in kinds(report)


# -- equipment outlines offered for a tag -------------------------------------

def suggested(report, tag):
    return next((r.get("suggest") or {}).get("box") for r in report.review
                if r["kind"] == "orphan_tag" and r["tag"] == tag)


def test_a_tag_without_a_hyphen_still_says_what_it_is():
    assert cad_import.equipment_code("P6009") == "P"
    assert cad_import.equipment_code("P-101") == "P"
    assert cad_import.equipment_code("SC8003") == "SC"


def test_the_name_of_a_pair_gets_no_outline_of_its_own():
    group = cad_import._names_a_group
    assert group("P-101", ["P-101", "P-101A", "P-101B"])
    assert group("E6003A,B", ["E6003A,B", "E6003A"])
    assert not group("P6001A,B", ["P6001A,B"])
    assert not group("P-101A", ["P-101", "P-101A"])


def tank_and_pump(msp, caption_y=20):
    """A rectangular tank whose side a pipe meets (so the side is drawn in two
    pieces) and a pump drawn as a plain circle, both named in a row along the
    bottom of the sheet — the way many sets list their equipment."""
    line(msp, (100, 150), (100, 175))         # left wall, cut where the pipe meets it
    line(msp, (100, 175), (100, 200))
    line(msp, (125, 150), (125, 200))
    line(msp, (100, 150), (125, 150))
    line(msp, (98, 200), (127, 200))          # the lid overhangs a little
    line(msp, (60, 175), (100, 175))          # the pipe into the side
    msp.add_circle((250, 150), 5)             # a pump: nothing written in it
    msp.add_circle((300, 150), 5)             # a balloon says what it measures
    msp.add_text("PI", height=2).set_placement((299, 149))
    msp.add_text("V10001", height=2).set_placement((105, caption_y))
    msp.add_text("P10001", height=2).set_placement((245, caption_y))


def read_with_legend(tmp_path, draw):
    """The set's legend on a drawing of its own, with the codes table on it."""
    legend = ezdxf.new()
    msp = legend.modelspace()
    for y, (name, code) in zip((100, 90, 80), (("设备名称", "设备代号"), ("容器", "V"), ("泵", "P"))):
        msp.add_text(name, height=2).set_placement((10, y))
        msp.add_text(code, height=2).set_placement((60, y))
    legend.saveas(tmp_path / "legend.dxf")
    doc = ezdxf.new()
    draw(doc, doc.modelspace())
    doc.saveas(tmp_path / "sheet.dxf")
    return cad_import.load(tmp_path / "sheet.dxf", Mapping(**(BASE | dict(
        tag_pattern=r"^[A-Z]{1,3}\d{4,5}$", legend=[0, 0, 200, 200], legend_file="legend.dxf"))))


def test_equipment_named_along_the_sheet_edge_gets_its_outline(tmp_path):
    drawing, report = read_with_legend(tmp_path, lambda doc, msp: tank_and_pump(msp))
    tank = suggested(report, "V10001")
    assert tank and tank[0] <= 100 and tank[2] >= 125 and tank[1] <= 150 and tank[3] >= 200
    assert suggested(report, "P10001") == [245.0, 145.0, 255.0, 155.0]
    offered = next(r for r in report.review if r["kind"] == "orphan_tag" and r["tag"] == "V10001")
    assert offered["suggest"]["class"] == "PressureVessel", "class from the legend file's codes"


def test_a_name_along_the_bottom_finds_a_body_drawn_high_up_the_sheet(tmp_path):
    """加氢第 6 张 E6002：名称在图纸下边一排，换热器画在上半张，隔了 300 多。"""
    table = equipment_list(tmp_path, ("V10001", "原料油缓冲罐"), ("P10001", "原料油泵"))
    drawing, report = read(tmp_path, lambda doc, msp: tank_and_pump(msp, caption_y=-200),
                           tag_pattern=r"^[A-Z]{1,3}\d{4,5}$", equipment_table=table,
                           window=[0, -250, 400, 300])
    # On the sheet the window starts 250 lower, so everything sits 250 higher.
    assert suggested(report, "V10001") == [98.0, 400.0, 127.0, 450.0]
    assert suggested(report, "P10001") == [245.0, 395.0, 255.0, 405.0]


def test_a_box_with_a_name_written_in_it_is_not_offered(tmp_path):
    """软管站、限流孔板这类方框写着自己的名字：不是位号要找的设备。"""
    def draw(doc, msp):
        tank_and_pump(msp)
        msp.add_text("软管站", height=2).set_placement((108, 180))
    drawing, report = read_with_legend(tmp_path, draw)
    assert suggested(report, "V10001") is None


def equipment_list(tmp_path, *rows):
    with open(tmp_path / "equipment.csv", "w", encoding="utf-8-sig") as fh:
        fh.write("序号,名称,位号\n" + "".join(f"{n},{name},{tag}\n" for n, (tag, name) in enumerate(rows, 1)))
    return "equipment.csv"


def test_the_equipment_table_says_what_a_tag_is_where_there_is_no_legend(tmp_path):
    table = equipment_list(tmp_path, ("V10001", "原料油缓冲罐"), ("P10001A,B", "原料油泵"))
    drawing, report = read(tmp_path, lambda doc, msp: tank_and_pump(msp),
                           tag_pattern=r"^[A-Z]{1,3}\d{4,5}$", equipment_table=table)
    tank = next(r for r in report.review if r["kind"] == "orphan_tag" and r["tag"] == "V10001")
    assert tank["suggest"]["class"] == "PressureVessel" and "设备表写的是 原料油缓冲罐" in tank["detail"]
    pump = next(r for r in report.review if r["kind"] == "orphan_tag" and r["tag"] == "P10001")
    assert pump["suggest"]["class"] == "CentrifugalPump", "P10001 is listed as the pair P10001A,B"
    assert not [i for i in drawing.items if i.kind == "equipment"], "offered, not placed"


def test_the_equipment_table_outranks_what_the_legend_says_a_letter_means(tmp_path):
    equipment_list(tmp_path, ("V10001", "原料油过滤器"))

    def draw(doc, msp):
        tank_and_pump(msp)
    legend = ezdxf.new()
    msp = legend.modelspace()
    for y, (name, code) in zip((100, 90), (("设备名称", "设备代号"), ("容器", "V"))):
        msp.add_text(name, height=2).set_placement((10, y))
        msp.add_text(code, height=2).set_placement((60, y))
    legend.saveas(tmp_path / "legend.dxf")
    _, report = read(tmp_path, draw, tag_pattern=r"^[A-Z]{1,3}\d{4,5}$", legend=[0, 0, 200, 200],
                     legend_file="legend.dxf", equipment_table=["equipment.csv"])
    assert next(r for r in report.review if r["tag"] == "V10001")["suggest"]["class"] == "LiquidFilter"


def test_without_the_legend_a_far_outline_is_not_guessed(tmp_path):
    """Not knowing what kind of thing a tag names, nothing far off is offered:
    the column match needs to know a vessel from a pump."""
    drawing, report = read(tmp_path, lambda doc, msp: tank_and_pump(msp),
                           tag_pattern=r"^[A-Z]{1,3}\d{4,5}$")
    assert suggested(report, "V10001") is None
