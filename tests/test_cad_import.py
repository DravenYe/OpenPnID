"""A CAD file back to a drawing, checked against what the sample was drawn as.

The sample in examples/cad_sample.py is written with ezdxf alone, and the
answers in its TRUTH never reach the importer.
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "examples"))

import cad_sample  # noqa: E402

from openpnid import cad_import, proteus  # noqa: E402
from openpnid.backfill import apply, read_rows  # noqa: E402

MAPPING = cad_import.Mapping(**cad_sample.MAPPING)


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    return cad_sample.write(tmp_path_factory.mktemp("cad"))


@pytest.fixture
def raw(files):
    return cad_import.load(files[0], MAPPING)


@pytest.fixture
def checked(files):
    return cad_import.load(files[0], MAPPING, cad_sample.CORRECTIONS)[0]


def _by_tag(drawing):
    return {i.tag: i for i in drawing.items if i.tag}


def _edges(drawing) -> set[frozenset]:
    names = {i.id: i.tag or i.id for i in drawing.items}
    return {frozenset((names[p.from_item], names[p.to_item])) for p in drawing.pipes}


def _kinds(report) -> set[str]:
    return {r["kind"] for r in report.review}


def test_the_sample_owes_nothing_to_what_it_tests():
    source = (ROOT / "examples/cad_sample.py").read_text(encoding="utf-8")
    assert "import openpnid" not in source and "from openpnid" not in source


def test_scan_lists_what_is_there_and_decides_nothing(files):
    found = cad_import.scan(files[0])
    assert found["blocks"]["QF-2"] == 9
    assert "旧版图框A1" in found["unused_blocks"]
    assert "LINE" in found["layers"]["管线"]


def test_every_block_comes_back_as_its_class_with_its_tag(checked):
    tags = _by_tag(checked)
    for tag, cls in cad_sample.TRUTH["items"].items():
        assert tags[tag].dexpi_class == cls, tag


def test_the_lines_join_up_as_drawn(checked):
    edges = _edges(checked)
    for a, b in cad_sample.TRUTH["paths"]:
        assert frozenset((a, b)) in edges, (a, b)


def test_a_valve_drawn_on_an_unbroken_line_sits_in_it(checked):
    assert frozenset(("V-106", "FV-101")) in _edges(checked)
    tags = _by_tag(checked)
    ends = [p for p in checked.pipes if tags["V-106"].id in (p.from_item, p.to_item)]
    assert len(ends) == 2


def test_crossing_lines_do_not_connect(checked):
    edges = _edges(checked)
    for a, b in cad_sample.TRUTH["not_connected"]:
        assert frozenset((a, b)) not in edges
    assert sum(i.dexpi_class == "PipeTee" for i in checked.items) == 3


def test_a_symbol_that_lost_its_block_stays_on_the_line_as_unknown(checked):
    tags = _by_tag(checked)
    for tag in cad_sample.TRUTH["exploded"]:
        assert tags[tag].dexpi_class == cad_import.UNKNOWN
    assert frozenset(("CV-102", "V-105")) in _edges(checked)


def test_an_unmapped_block_is_asked_about_not_guessed(files):
    partial = cad_import.Mapping(**{
        **cad_sample.MAPPING,
        "blocks": {k: v for k, v in cad_sample.MAPPING["blocks"].items() if k != "止回"}})
    drawing, report = cad_import.load(files[0], partial)
    assert report.unmapped == {"止回": 1}
    assert _by_tag(drawing)["CV-101"].dexpi_class == cad_import.UNKNOWN


def test_everything_inferred_is_on_the_list(raw):
    _, report = raw
    assert {"loose_symbol", "no_tag", "open_end", "stray", "chambers"} <= _kinds(report)
    refs = {r["ref"] for r in report.review}
    assert {"open@84,330", "open@300,330", "open@118,360", "sym@195,160"} <= refs


def test_a_near_miss_says_what_it_nearly_reached(raw):
    _, report = raw
    gap = next(r for r in report.review if r["ref"] == "open@84,330")
    assert "V-N2" in gap["detail"]


def test_a_pipe_going_nowhere_is_a_source_of_unknown_origin(raw):
    drawing, _ = raw
    unknown = [i for i in drawing.items if (i.tag or "").startswith("待确认")]
    assert len(unknown) == 4
    assert all("OffPageConnector" in i.dexpi_class for i in unknown)


def test_answers_clear_the_questions_they_answer(checked, files):
    _, report = cad_import.load(files[0], MAPPING, cad_sample.CORRECTIONS)
    assert not {"open_end", "stray", "no_tag", "chambers"} & _kinds(report)
    assert not [i for i in checked.items if (i.tag or "").startswith("待确认")]
    assert frozenset(("V-N2", "T-101")) in _edges(checked)


def test_refs_hold_across_runs(files):
    first = cad_import.load(files[0], MAPPING)[1]
    again = cad_import.load(files[0], MAPPING)[1]
    assert [r["ref"] for r in first.review] == [r["ref"] for r in again.review]


def test_the_rebuilt_drawing_is_valid_dexpi(checked, tmp_path):
    pytest.importorskip("lxml")
    from openpnid.validate import errors

    assert not errors(proteus.write(checked, tmp_path / "rebuilt.xml"))


def test_the_list_names_the_symbols_the_drawing_could_not(checked, files):
    report = apply(checked, read_rows(files[1]))
    assert report.identified == cad_sample.TRUTH["exploded"]
    tags = _by_tag(checked)
    for tag, cls in cad_sample.TRUTH["exploded"].items():
        assert tags[tag].dexpi_class == cls


def test_the_list_and_the_drawing_disagreeing_is_reported_not_settled(checked, files):
    report = apply(checked, read_rows(files[1]))
    assert any("V-103" in line for line in report.conflicts)
    assert _by_tag(checked)["V-103"].dexpi_class == "BallValve"
    assert report.not_on_drawing == ["V-112"]
    assert report.not_in_list == ["V-REC"]
    assert _by_tag(checked)["V-102"].attrs["Size"] == "DN50"


def test_a_component_sits_on_its_line_whatever_its_block_carries(checked):
    """The control valve's block includes its actuator, so the block's middle
    is well above the pipe."""
    tags = _by_tag(checked)
    assert tags["FV-101"].y == pytest.approx(tags["V-106"].y)


def test_a_pipe_reaches_the_outline_of_our_symbol(checked):
    tags = _by_tag(checked)
    tank = tags["T-101"]
    left, low, right, high = cad_import.class_spec("Tank").bbox()
    for pipe in checked.pipes:
        if tank.id in (pipe.from_item, pipe.to_item):
            route = pipe.route_points
            end = route[0] if pipe.from_item == tank.id else route[-1]
            assert left <= end[0] - tank.x <= right
            assert low <= end[1] - tank.y <= high


def test_a_control_valve_keeps_its_actuator(checked):
    tags = _by_tag(checked)
    assert tags["FV-101"].id in {valve for _, valve in checked.actuations}


def test_the_list_gives_a_control_valve_the_actuator_the_drawing_could_not(files):
    mapping = cad_import.Mapping(**{**cad_sample.MAPPING, "actuated": []})
    drawing, _ = cad_import.load(files[0], mapping, cad_sample.CORRECTIONS)
    report = apply(drawing, read_rows(files[1]))
    assert report.actuated == ["FV-101"]
    assert _by_tag(drawing)["FV-101"].id in {v for _, v in drawing.actuations}


def test_a_tag_kept_in_a_block_attribute_is_read_like_any_other(tmp_path):
    import ezdxf

    doc = ezdxf.new("R2010")
    doc.layers.add("P")
    block = doc.blocks.new("VALVE")
    block.add_lwpolyline([(-4, -2), (4, -2), (4, 2), (-4, 2)], close=True)
    block.add_attdef("TAG", (0, 4))
    msp = doc.modelspace()
    msp.add_line((0, 0), (46, 0), dxfattribs={"layer": "P"})
    msp.add_line((54, 0), (100, 0), dxfattribs={"layer": "P"})
    msp.add_blockref("VALVE", (50, 0)).add_auto_attribs({"TAG": "V-7"})
    path = tmp_path / "attrib.dxf"
    doc.saveas(path)

    mapping = cad_import.Mapping(blocks={"VALVE": "BallValve"}, pipe_layers=["P"])
    drawing, _ = cad_import.load(path, mapping)
    assert "V-7" in _by_tag(drawing)


def test_an_inserted_block_with_nothing_in_it_is_skipped_not_a_crash(tmp_path):
    import ezdxf
    doc = ezdxf.new()
    doc.blocks.new("EMPTY")
    msp = doc.modelspace()
    msp.add_blockref("EMPTY", (10, 10))
    msp.add_line((0, 0), (100, 0))
    path = tmp_path / "empty-block.dxf"
    doc.saveas(path)
    drawing, report = cad_import.load(path, cad_import.Mapping(pipe_layers=["0"]))
    assert report.symbols == 0 and "EMPTY" not in report.unmapped


def test_lines_in_the_title_block_corner_are_not_pipe(tmp_path):
    import ezdxf
    doc = ezdxf.new()
    msp = doc.modelspace()
    msp.add_line((10, 50), (90, 50))              # a pipe
    for y in (5, 10, 15):                          # the title block's table
        msp.add_line((60, y), (100, y))
    path = tmp_path / "title-block.dxf"
    doc.saveas(path)
    window = [0, 0, 100, 80]
    with_block = cad_import.load(path, cad_import.Mapping(
        pipe_layers=["0"], window=window, title_block=[50, 20]))[1]
    without = cad_import.load(path, cad_import.Mapping(pipe_layers=["0"], window=window))[1]
    # A line alone is "stray": not brought in, but asked about. The ones in the corner are not.
    strays = lambda report: [x for x in report.review if x["kind"] == "stray"]
    assert len(strays(without)) == 4 and len(strays(with_block)) == 1
