"""A line with an end that joins nothing stays on the drawing.

For isolation it is an energy path whose far side nobody can see. It used to
live only in the import report, so it was gone from the sheet, the line list
and every file written from the drawing, and a plant read back showed no gap.
"""
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from openpnid import dexpi_model, dexpi_xml_write, proteus, reports, svg
from openpnid.importer import load
from openpnid.model import Drawing
from test_import import FILES

ROOT = Path(__file__).resolve().parent.parent
REFERENCE = ROOT / "openpnid/samples/reference_pid.xml"
LINES = {"47130", "47131", "47140", "47141"}
WRITERS = {"proteus": proteus.write, "dexpi": dexpi_xml_write.write}


def _sources():
    paths = [REFERENCE]
    if FILES["dexpi-ref"][0].exists():
        paths.append(FILES["dexpi-ref"][0])
    return paths


@pytest.fixture(params=_sources(), ids=lambda p: p.suffix + p.stem[:6])
def drawing(request):
    return load(request.param)[0]


def _lines(d) -> set:
    return {e.line_number for e in d.open_ends}


def test_they_are_part_of_the_drawing(drawing):
    assert _lines(drawing) == LINES
    assert all(e.item and e.route for e in drawing.open_ends)


def test_the_open_side_is_the_one_the_file_left_out():
    """C01 names only the `ToID` of these, so it is the source that is open."""
    if not FILES["dexpi-ref"][0].exists():
        pytest.skip("缺样本")
    drawing, _ = load(FILES["dexpi-ref"][0])
    assert {e.line_number: e.side for e in drawing.open_ends}["47130"] == "source"


@pytest.mark.parametrize("fmt", WRITERS)
def test_they_survive_a_file(drawing, fmt, tmp_path):
    back, report = load(WRITERS[fmt](drawing, tmp_path / "out.xml"))
    assert _lines(back) == LINES
    assert report.dangling == 4
    assert {(e.line_number, e.side) for e in back.open_ends} == {
        (e.line_number, e.side) for e in drawing.open_ends}


@pytest.mark.parametrize("fmt", WRITERS)
def test_they_survive_a_second_trip(drawing, fmt, tmp_path):
    once = load(WRITERS[fmt](drawing, tmp_path / "one.xml"))[0]
    twice = load(WRITERS[fmt](once, tmp_path / "two.xml"))[0]
    assert _lines(twice) == LINES


def test_the_files_stay_valid(drawing, tmp_path):
    pytest.importorskip("lxml")
    from openpnid.validate import errors

    assert not errors(proteus.write(drawing, tmp_path / "p.xml"))
    path = dexpi_xml_write.write(drawing, tmp_path / "d.xml")
    assert not dexpi_model.schema_errors(path)
    assert not dexpi_model.errors(path)


def test_they_survive_a_save_and_undo(drawing):
    back = Drawing.from_dict(drawing.to_dict())
    assert back.open_ends == drawing.open_ends


def test_they_are_drawn(drawing):
    sheet = svg.dumps(drawing)
    assert sheet.count('class="pipeline open-end"') == 4
    assert "47130" in sheet


def test_they_are_in_the_line_list(drawing):
    table = reports.line_list(drawing)
    assert LINES <= {str(row[0]) for row in table.rows}
    assert any("悬空" in map(str, row) for row in table.rows)


def test_the_joined_end_follows_what_it_is_joined_to(drawing):
    end = next(e for e in drawing.open_ends if e.line_number == "47130")
    k = -1 if end.side == "source" else 0
    before = drawing.open_route(end)
    item = drawing.get(end.item)
    drawing.move(item.id, item.x + 20, item.y)
    after = drawing.open_route(end)
    assert after[k] == (before[k][0] + 20, before[k][1])
    assert after[1 + k if k == 0 else 0] == before[1 + k if k == 0 else 0]


def test_an_unmoved_line_is_exactly_as_drawn(drawing):
    """Snapped onto a computed nozzle position, a rotated exchanger's lines
    came out slanted. The route in the file is already right."""
    for end in drawing.open_ends:
        assert drawing.open_route(end) == end.route


def test_removing_what_it_joined_leaves_the_line(drawing):
    end = next(e for e in drawing.open_ends if e.line_number == "47130")
    drawing.remove(end.item)
    assert end in drawing.open_ends
    assert (end.item, end.side) == (None, "both")


def test_a_guess_stays_a_guess_in_the_file(tmp_path):
    """A coordinate may put a nozzle at the open end. Written as a plain
    Connection, the next reader would take that for what the drawing said."""
    d = Drawing()
    a = d.place("BallValve", 100, 100, tag="V-1")
    b = d.place("BallValve", 150, 100, tag="V-2")
    pipe = d.connect(a.id, "out", b.id, "in")
    pipe.inferred_end = "target"

    root = ET.fromstring(proteus.dumps(d))
    connection = next(root.iter("Connection"))
    assert connection.get("FromID") and connection.get("ToID") is None

    d2, _ = load(dexpi_xml_write.write(d, tmp_path / "d.xml"))
    assert not d2.pipes and len(d2.open_ends) == 1
