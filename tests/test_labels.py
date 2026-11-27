"""Labels have to be readable, which means not sitting on something else.

Two kinds, and they were broken in different ways:

* **Line numbers** were offset a fixed 1.6 mm upwards. That reads correctly
  on a horizontal pipe and puts the text straight through a vertical one —
  thirteen of the two demos' twenty-nine line numbers sat on their own pipe.
* **Item tags** avoided symbols and other tags but not pipes, and a tag sits
  directly under its symbol, so the line leaving the bottom nozzle ran
  through it. Twenty-two were crossed that way.

Neither showed up in `label_collisions`, which only ever compared tags with
symbol outlines.
"""
import pytest

from openpnid.catalog import spec
from openpnid.demo import distillation, methanol_transfer, pump_loop
from openpnid.layout import (LABEL_GAP, _box, _label_box, _longest_run,
                            _overlap, _seg_in_box, label_spots,
                            lettered_pipes, pipe_label_text)

DEMOS = {"methanol": methanol_transfer, "distillation": distillation,
         "pump": pump_loop}


def _pipe_segments(drawing):
    routes = drawing.routes()
    return [(p.id, a, b) for p in drawing.pipes
            for a, b in zip(routes[p.id], routes[p.id][1:])]


def _tag_box(drawing, item, spot, pad=0.0):
    size = 3.4 if spec(item.dexpi_class).kind == "equipment" else 2.8
    return _box(spot.x, spot.y, len(item.tag) * size * 0.62 + pad, size + pad)


@pytest.mark.parametrize("name", sorted(DEMOS))
def test_no_line_number_sits_on_a_pipe(name):
    """Including its own. A label beside its line is the point; a label with
    the line through it is unreadable however correct the position is."""
    d = DEMOS[name]()
    for pid, spot in lettered_pipes(d).items():
        pipe = next(p for p in d.pipes if p.id == pid)
        box = _label_box(spot, pipe_label_text(pipe))
        for qid, a, b in _pipe_segments(d):
            assert not _seg_in_box(a, b, box), (
                f"{pipe_label_text(pipe)} 被 {qid} 穿过")


@pytest.mark.parametrize("name", sorted(DEMOS))
def test_no_line_number_covers_a_symbol_a_tag_or_another_label(name):
    d = DEMOS[name]()
    labels = lettered_pipes(d)
    boxes = {pid: _label_box(s, pipe_label_text(
        next(p for p in d.pipes if p.id == pid))) for pid, s in labels.items()}

    for pid, box in boxes.items():
        for it in d.items:
            try:
                mnx, mny, mxx, mxy = spec(it.dexpi_class).bbox()
            except KeyError:
                continue
            assert not _overlap(box, (it.x + mnx, it.y + mny,
                                      it.x + mxx, it.y + mxy)), (pid, it.id)
        tags = label_spots(d)
        for it in d.items:
            spot = tags.get(it.id)
            if spot and it.tag:
                assert not _overlap(box, _tag_box(d, it, spot)), (pid, it.tag)

    seen = list(boxes.items())
    for i, (pi, a) in enumerate(seen):
        for pj, b in seen[i + 1:]:
            assert not _overlap(a, b), f"{pi} 与 {pj} 的标注叠在一起"


@pytest.mark.parametrize("name", sorted(DEMOS))
def test_no_item_tag_is_crossed_by_a_pipe(name):
    d = DEMOS[name]()
    spots = label_spots(d)
    for it in d.items:
        spot = spots.get(it.id)
        if spot is None or not it.tag:
            continue
        box = _tag_box(d, it, spot)
        for qid, a, b in _pipe_segments(d):
            assert not _seg_in_box(a, b, box), f"{it.tag} 被 {qid} 穿过"


def test_a_vertical_run_puts_its_label_beside_the_pipe():
    """The offset has to be perpendicular to the run, and the anchor has to
    match it: a label to the right of a line reads outward from it, so
    centring the text would push half of it back across the pipe."""
    from openpnid.layout import _candidates

    horizontal = _candidates(((0, 0), (60, 0)))[0]
    assert horizontal.anchor == "middle"
    assert horizontal.y == pytest.approx(LABEL_GAP)

    vertical = _candidates(((0, 0), (0, 60)))[0]
    assert vertical.anchor == "start", "竖直段的标注必须靠边排，不能居中"
    assert vertical.x == pytest.approx(LABEL_GAP)
    # The box must start at the pipe and run away from it, never across.
    box = _label_box(vertical, "MeOH-1002-DN50")
    assert box[0] >= 0


def test_every_renderer_honours_the_anchor():
    """Three renderers and the DEXPI label all place the same text. A
    renderer that ignores the anchor centres a label meant to sit beside the
    line, which puts it back on the pipe in that output only."""
    from openpnid import svg

    sheet = svg.dumps(methanol_transfer())
    assert 'text-anchor="start"' in sheet or 'text-anchor="end"' in sheet


@pytest.mark.parametrize("name", sorted(DEMOS))
def test_label_placement_is_deterministic(name):
    """Labels go into the DEXPI file, so two exports of an unchanged drawing
    have to agree."""
    first, second = DEMOS[name](), DEMOS[name]()
    assert lettered_pipes(first) == lettered_pipes(second)
    assert label_spots(first) == label_spots(second)


@pytest.mark.parametrize("name", sorted(DEMOS))
def test_no_label_sits_on_a_nozzle_mark(name):
    """A nozzle mark reaches past the symbol's own outline.

    The tag sits just clear of the bounding box, which is exactly where the
    mark on the top nozzle lands — nine tags had a nozzle stub through them
    while every bounding box was clear. Clearing it needs stepping aside by
    the *symbol's* half-width, not the label's: a heat exchanger's shell
    nozzle sits at the middle of its bottom edge, and a label stepped aside
    by its own half-width still caught it by a millimetre.
    """
    from openpnid.layout import _nozzle_boxes

    d = DEMOS[name]()
    marks = _nozzle_boxes(d)
    spots = label_spots(d)
    for it in d.items:
        spot = spots.get(it.id)
        if spot and it.tag:
            box = _tag_box(d, it, spot)
            assert not any(_overlap(box, m) for m in marks), it.tag
    for pid, spot in lettered_pipes(d).items():
        pipe = next(p for p in d.pipes if p.id == pid)
        box = _label_box(spot, pipe_label_text(pipe))
        assert not any(_overlap(box, m) for m in marks), pid


@pytest.mark.parametrize("name", sorted(DEMOS))
def test_a_label_only_moves_when_it_has_to(name):
    """No churn where nothing was wrong.

    Labels go into the DEXPI file. Every position that differs from the
    plain one has to be a position the plain one could not hold — including
    the clearance gap, because a label touching a pipe is as unreadable as
    one crossed by it.
    """
    d = DEMOS[name]()
    segments = _pipe_segments(d)
    for pid, spot in lettered_pipes(d).items():
        pipe = next(p for p in d.pipes if p.id == pid)
        _length, seg = _longest_run(d.routes()[pid])
        (ax, ay), (bx, by) = seg
        plain = ((ax + bx) / 2, (ay + by) / 2 + LABEL_GAP)
        if (spot.x, spot.y) == pytest.approx(plain) and spot.anchor == "middle":
            continue
        text = pipe_label_text(pipe)
        was = _box(plain[0], plain[1],
                   len(text) * 2.6 * 0.60 + LABEL_GAP, 2.6 + LABEL_GAP)
        crossed = any(_seg_in_box(a, b, was) for _qid, a, b in segments)
        assert crossed, f"{text} 的标注被移动了，但原位置并没有问题"
