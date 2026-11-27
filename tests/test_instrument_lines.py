"""Instrument lines as a drawing office draws them: square to the sheet,
off the bubble's centre, clear of tags."""
import pytest

from openpnid.demo import distillation, methanol_transfer, pump_loop
from openpnid.layout import BUBBLE_R, bubble_number, label_collisions, signal_lines


@pytest.fixture(scope="module", params=[distillation, methanol_transfer, pump_loop])
def drawing(request):
    return request.param()


def test_every_instrument_line_is_square_to_the_sheet(drawing):
    for sig in signal_lines(drawing):
        for a, b in zip(sig.points, sig.points[1:]):
            assert abs(a[0] - b[0]) < 1e-6 or abs(a[1] - b[1]) < 1e-6, (sig.bubble, sig.points)


def test_lines_stop_on_the_bubble_outline_not_at_its_centre(drawing):
    bubbles = {b.id: b for b in drawing.bubbles}
    for sig in signal_lines(drawing):
        b = bubbles[sig.bubble]
        end = sig.points[0] if sig.kind == "signal" else sig.points[-1]
        assert abs(((end[0] - b.x) ** 2 + (end[1] - b.y) ** 2) ** 0.5 - BUBBLE_R) < 1e-6, (sig.bubble, end)


def test_the_loop_number_is_what_follows_the_letters():
    assert bubble_number("FC-201") == "201"
    assert bubble_number("TIC 6150") == "6150"
    assert bubble_number("LT-101A") == "101A"
    assert bubble_number("6150") == "6150"


def test_a_signal_lands_on_the_actuator_not_the_valve_body():
    d = distillation()
    actuator = {v: a for a, v in d.actuations}
    for sig in signal_lines(d):
        if sig.kind != "signal":
            continue
        act = d.get(actuator[sig.other])
        end = sig.points[-1]
        assert abs(end[0] - act.x) <= 4.5 + 1e-6 and abs(end[1] - act.y) <= 4.5 + 1e-6, sig.points


def test_tags_still_clear_of_lines_and_each_other(drawing):
    assert label_collisions(drawing) == 0


def test_valve_bubbles_reach_pdf_and_dxf(tmp_path):
    """A control valve's own FCV bubble used to be drawn on screen only."""
    import ezdxf
    import fitz

    from openpnid import dxf, pdf
    from openpnid.layout import valve_bubbles

    d = distillation()
    letters = sorted(b[2] for b in valve_bubbles(d))
    # Each says what its valve controls (changed 2026-11-24: it was FCV on all).
    assert letters == ["FCV", "LCV", "LCV", "TCV"]
    doc = ezdxf.readfile(dxf.write(d, tmp_path / "d.dxf"))
    texts = [t.dxf.text for t in doc.modelspace().query("TEXT")]
    assert sorted(t for t in texts if t in {"FCV", "LCV", "TCV"}) == letters
    page = fitz.open(pdf.write(d, tmp_path / "d.pdf"))[0].get_text()
    assert all(page.count(x) == letters.count(x) for x in set(letters))


def test_a_hand_globe_valve_carries_no_control_balloon():
    from openpnid.layout import valve_bubbles
    from openpnid.model import Drawing
    d = Drawing()
    d.place("GlobeValve", 50, 50, "HV-1")
    assert valve_bubbles(d) == []
