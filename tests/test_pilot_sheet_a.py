"""What pilot sheet A (2026-11-24) found, kept fixed.

A real sheet drawn from nothing showed four things the sample drawings never
did: line data vanishing from the DEXPI 2 file without a word, instruments
that could not be put on a line, a table printed over the drawing, and valves
dropped near a corner standing across the pipe.
"""
import pytest

from openpnid import server
from openpnid.dexpi_xml_write import build, dumps, slope_percent
from openpnid.model import Drawing
from openpnid.svg import dumps as svg_dumps


def _line(**fields):
    d = Drawing(drawing_no="G", width=200, height=140)
    d.place("FlowInPipeOffPageConnector", 30, 70, tag="A", item_id="A")
    d.place("FlowOutPipeOffPageConnector", 170, 70, tag="B", item_id="B")
    p = d.connect("A", "out", "B", "in", line_number="P6007", fluid_code="P", dn="300",
                  piping_class="7B3")
    for key, value in fields.items():
        setattr(p, key, value)
    p.route_points = [(30, 70), (170, 70)]
    return d, p


def _back(d, tmp_path):
    """Export to DEXPI 2 XML and read it back."""
    from openpnid.importer import load
    path = tmp_path / "g.dexpi.xml"
    path.write_text(dumps(d), encoding="utf-8")
    return load(path)[0]


# --- 1. a line's data in the DEXPI 2 file -----------------------------------

def test_insulation_and_slope_go_into_the_segment_and_come_back(tmp_path):
    d, _ = _line(insulation="H 80", slope="1:100")
    back = _back(d, tmp_path)
    pipe = next(p for p in back.pipes if p.line_number == "P6007")
    assert (pipe.insulation, pipe.slope) == ("H 80", "1:100")
    assert 'property="InsulationType"' in dumps(d) and 'RatioUnit.Percent' in dumps(d)


def test_what_a_segment_has_no_place_for_is_reported_once_per_line():
    d, p = _line(material="CS", design_p="10.08", design_t="240")
    d.insert_on_pipe(p.id, "GateValve", 100, 70, tag="GV-1")   # now two segments
    dropped = build(d)[1].dropped
    for word in ("材料", "设计压力", "设计温度"):
        assert sum(word in x for x in dropped) == 1, dropped


def test_a_slope_with_a_note_keeps_its_number_and_reports_the_note():
    assert slope_percent("1:100") == (1.0, "")
    assert slope_percent("0.5%") == (0.5, "")
    assert slope_percent("1:100 → STR-201") == (1.0, "→ STR-201")
    assert slope_percent("坡向泵")[0] is None
    d, _ = _line(slope="1:200 → T-1")
    assert any("→ T-1" in x for x in build(d)[1].dropped)


def test_a_valve_size_travels_on_its_ends(tmp_path):
    d, p = _line()
    valve, _ = d.insert_on_pipe(p.id, "GateValve", 100, 70, tag="GV-1")
    assert valve.attrs["Size"] == "300"
    assert not [x for x in build(d)[1].dropped if x.startswith("GV-1.")]
    back = next(i for i in _back(d, tmp_path).items if i.tag == "GV-1")
    assert back.attrs.get("Size") == "300"


def test_the_page_can_ask_what_will_be_left_out(monkeypatch):
    d, _ = _line(design_p="10.08")
    monkeypatch.setattr(server, "_drawing", d)
    out = server.app.test_client().get("/api/export.dexpi.report").get_json()
    assert any("设计压力" in x for x in out["dropped"])


# --- 2. an instrument measured on a line ------------------------------------

def test_the_instrument_card_offers_the_lines_as_measuring_points():
    d, p = _line()
    b = d.add_bubble("TI-6102", "T", "I", 100, 40)
    card = d.bubble_card(b.id)
    assert p.id in {t["id"] for t in card["pipe_targets"]}
    assert any("P6007" in t["label"] for t in card["pipe_targets"])
    d.update_bubble(b.id, attached_to=p.id)
    card = d.bubble_card(b.id)
    assert card["attached_is_pipe"] and card["attached_label"] == "P6007"


# --- 3. nothing printed over the drawing ------------------------------------

def test_the_sheet_carries_no_loop_table_over_the_drawing():
    from openpnid.demo import methanol_transfer
    d = methanol_transfer()
    assert d.bubbles
    for svg in (svg_dumps(d), svg_dumps(d, editor=True)):
        assert "loop-table" not in svg


# --- 4. a valve dropped next to a corner ------------------------------------

def _jogged():
    """A vertical run that starts with a 10 mm jog, as the router draws a
    pump nozzle a little off the line below it."""
    d = Drawing(drawing_no="J", width=200, height=200)
    d.place("FlowInPipeOffPageConnector", 50, 20, tag="A", item_id="A")
    d.place("FlowOutPipeOffPageConnector", 40, 120, tag="B", item_id="B")
    p = d.connect("A", "out", "B", "in", line_number="L", fluid_code="P", dn="50")
    p.route_points = [(50, 20), (50, 28), (40, 28), (40, 120)]
    return d, p


def test_a_valve_dropped_by_a_short_jog_goes_on_the_long_run():
    d, p = _jogged()
    valve, _ = d.insert_on_pipe(p.id, "GateValve", 44, 30)   # nearest is the jog
    assert valve.x == pytest.approx(40) and valve.rotation in (90.0, 270.0)
    assert valve.y >= 28 + 5 + 2.5 - 1e-6, "symbol sits clear of the bend"


def test_a_line_too_short_for_the_symbol_still_takes_it():
    d = Drawing(drawing_no="S", width=200, height=200)
    d.place("FlowInPipeOffPageConnector", 30, 50, tag="A", item_id="A")
    d.place("FlowOutPipeOffPageConnector", 42, 50, tag="B", item_id="B")
    p = d.connect("A", "out", "B", "in", line_number="L", fluid_code="P", dn="50")
    p.route_points = [(30, 50), (42, 50)]
    valve, _ = d.insert_on_pipe(p.id, "GateValve", 36, 51)
    assert (valve.x, valve.y) == (36, 50)


def test_a_drop_in_the_middle_of_a_run_stays_where_it_was_dropped():
    d, p = _jogged()
    valve, _ = d.insert_on_pipe(p.id, "GateValve", 41, 80)
    assert (valve.x, valve.y) == (40, 80)


# --- 5. a control valve station ---------------------------------------------

def _station():
    """The pilot's FE-6103 / XCV-6103 / FV-6103 run: an orifice, a shut-off
    valve and a control valve with block valves, 14 mm apart."""
    d = Drawing(drawing_no="CV", width=240, height=160)
    d.place("FlowInPipeOffPageConnector", 20, 80, tag="A", item_id="A")
    d.place("FlowOutPipeOffPageConnector", 220, 80, tag="B", item_id="B")
    p = d.connect("A", "out", "B", "in", line_number="P6006", fluid_code="P", dn="250")
    p.route_points = [(20, 80), (220, 80)]
    run = [("FlowMeasuringElement", "FE-6103"), ("GlobeValve", "XCV-6103"),
           ("GateValve", "GV-6103-1"), ("GlobeValve", "FV-6103"), ("GateValve", "GV-6103-2")]
    x = 90.0
    for cls, tag in run:
        rest = next(q for q in d.pipes if q.to_item == "B")
        item, _ = d.insert_on_pipe(rest.id, cls, x, 80, tag=tag)
        if cls == "GlobeValve":
            d.actuate(item.id, tag=f"{tag}-YC")
        x += 14.0
    # …and the branch to TV-6119 leaves right where FV-6103's bubble used to go
    fv = next(i for i in d.items if i.tag == "FV-6103")
    d.place("GateValve", fv.x + 18, fv.y + 16, tag="GV-6119-1", rotation=90)
    return d


def test_a_control_valve_s_bubble_moves_off_its_neighbours():
    from openpnid.layout import BUBBLE_R, _overlap, valve_bubble_spots
    from openpnid.catalog import spec
    d = _station()
    spots = valve_bubble_spots(d)
    boxes = {v: (x - BUBBLE_R, y - BUBBLE_R, x + BUBBLE_R, y + BUBBLE_R)
             for v, (x, y) in spots.items()}
    for it in d.items:
        mnx, mny, mxx, mxy = spec(it.dexpi_class).bbox()
        own = (it.x + mnx, it.y + mny, it.x + mxx, it.y + mxy)
        for v, box in boxes.items():
            assert not _overlap(own, box), f"{d.get(v).tag} 的圆圈压在 {it.tag or it.id} 上"
    a, b = boxes.values()
    assert not _overlap(a, b)


def test_a_valve_standing_alone_keeps_its_bubble_where_it_always_was():
    from openpnid.demo import distillation, methanol_transfer
    from openpnid.layout import VALVE_BUBBLE_AT, valve_bubble_spots
    for build in (methanol_transfer, distillation):
        d = build()
        for v, (x, y) in valve_bubble_spots(d).items():
            assert (x - d.get(v).x, y - d.get(v).y) == VALVE_BUBBLE_AT


def test_a_control_valve_s_actuator_carries_no_tag_on_the_sheet():
    from openpnid.layout import label_spots
    d = _station()
    spots = label_spots(d)
    for it in d.items:
        if it.kind == "actuator":
            assert it.id not in spots
            assert it.tag not in svg_dumps(d)
    assert "FV-6103" in svg_dumps(d)


def test_nothing_in_the_station_sits_on_anything_else():
    from openpnid.layout import label_collisions
    assert label_collisions(_station()) == 0


# --- 9. clicking a small symbol selects it ----------------------------------

def test_a_joined_valve_end_draws_no_port_circle_on_the_canvas():
    d, p = _line()
    valve, _ = d.insert_on_pipe(p.id, "RestrictionOrifice", 100, 70, tag="RO-1")
    svg = svg_dumps(d, editor=True)
    assert f'data-item="{valve.id}" data-port' not in svg, "两端都接了，不该再有小圆圈"
    loose = d.place("GateValve", 60, 110, tag="GV-9")
    svg = svg_dumps(d, editor=True)
    assert svg.count(f'circle class="port" data-item="{loose.id}"') == 2, "没接的阀两端照旧"


def test_equipment_nozzles_keep_their_circles_when_piped():
    from openpnid.demo import methanol_transfer
    d = methanol_transfer()
    svg = svg_dumps(d, editor=True)
    tank = next(i for i in d.items if i.tag == "T-101")
    assert svg.count(f'circle class="port" data-item="{tank.id}"') == len(tank.ports)


def test_the_selected_sheet_tab_has_ink_on_its_white():
    from pathlib import Path
    css = Path(server.__file__).with_name("web").joinpath("index.html").read_text(encoding="utf-8")
    rule = css[css.index("#sheetBar .sheetTab.on"):].split("}", 1)[0]
    assert "background: #fff" in rule and "color: var(--ink)" in rule


# --- found again on rev1: fail positions, property breaks -------------------

def _station_with_break():
    d = Drawing(drawing_no="B", width=240, height=160)
    d.place("FlowInPipeOffPageConnector", 20, 80, tag="A", item_id="A")
    d.place("FlowOutPipeOffPageConnector", 220, 80, tag="B", item_id="B")
    p = d.connect("A", "out", "B", "in", line_number="P6024/1", fluid_code="P", dn="100")
    p.route_points = [(20, 80), (220, 80)]
    tv, _ = d.insert_on_pipe(p.id, "GlobeValve", 80, 80, tag="TV-6330")
    d.actuate(tv.id, tag="TV-6330-YC")
    tv.attrs["FailPosition"] = "F.O(L)"
    rest = next(q for q in d.pipes if q.from_item == tv.id)
    sb, _ = d.insert_on_pipe(rest.id, "PropertyBreak", 140, 80, tag="SB-6024")
    for q in d.pipes:
        upstream = q.to_item in (tv.id, sb.id)
        q.piping_class, q.insulation = ("2B5", "H.60") if upstream else ("3B4", "H.70")
    sb.attrs.update(PipingClassBreak="2B5 / 3B4", InsulationBreak="H.60 / H.70")
    return d


def test_a_fail_position_goes_on_the_actuator_and_comes_back(tmp_path):
    d = _station_with_break()
    text = dumps(d)
    assert "FailActionClassification.FailOpen" in text
    dropped = build(d)[1].dropped
    assert any("(L)" in x for x in dropped), "DEXPI 2 记不下的“锁定”要说出来"
    assert not any(x == "TV-6330.FailPosition" for x in dropped)
    back = next(i for i in _back(d, tmp_path).items if i.tag == "TV-6330")
    assert back.attrs["FailPosition"] == "F.O"


def test_a_property_break_says_what_breaks_and_its_sides_come_back(tmp_path):
    d = _station_with_break()
    text = dumps(d)
    assert "PipingClassBreakClassification.PipingClassBreak" in text
    assert "InsulationBreakClassification.InsulationBreak" in text
    dropped = build(d)[1].dropped
    assert not any("PipingClassBreak" in x or "InsulationBreak" in x for x in dropped)
    assert any(x.startswith("SB-6024 的位号") for x in dropped), "位号放不进去要说出来"
    back = next(i for i in _back(d, tmp_path).items if i.dexpi_class == "PropertyBreak")
    assert back.attrs["PipingClassBreak"] == "2B5 / 3B4"
    assert back.attrs["InsulationBreak"] == "H.60 / H.70"


def test_a_repeated_fail_position_is_not_reported_as_lost():
    from openpnid.dexpi_xml_write import fail_action
    assert fail_action("FC（故障关）") == ("FailClose", "")
    assert fail_action("F.O(L)") == ("FailOpen", "(L)")
    assert fail_action("故障保位")[0] == "FailRetainPosition"
    assert fail_action("看情况") == (None, "看情况")


def test_a_property_break_flag_stands_off_a_vertical_line():
    d = Drawing(drawing_no="V", width=200, height=200)
    d.place("FlowInPipeOffPageConnector", 50, 20, tag="A", item_id="A")
    d.place("FlowOutPipeOffPageConnector", 50, 150, tag="B", item_id="B")
    p = d.connect("A", "out", "B", "in", line_number="L", fluid_code="P", dn="50")
    p.route_points = [(50, 20), (50, 150)]
    sb, _ = d.insert_on_pipe(p.id, "PropertyBreak", 50, 80)
    assert sb.rotation == 270.0, "旗子要横到竖管一侧，不能压在管子上"


def _vertical_station():
    """pilot sheet A rev1's TV-6330 run: a vertical line with a block valve, the
    control valve 13.5 mm on, a class break 7 mm after it and the second
    block valve — the tag has nowhere to go above, below or right beside."""
    d = Drawing(drawing_no="V", width=240, height=200)
    d.place("FlowInPipeOffPageConnector", 100, 20, tag="A", item_id="A", rotation=90)
    d.place("FlowOutPipeOffPageConnector", 100, 180, tag="B", item_id="B", rotation=90)
    p = d.connect("A", "out", "B", "in", line_number="P6024/1", fluid_code="P", dn="100")
    p.route_points = [(100, 20), (100, 180)]
    for cls, tag, y in (("GateValve", "GV-6330-1", 86.5), ("GlobeValve", "TV-6330", 100.0),
                        ("PropertyBreak", "SB-6024", 106.8), ("GateValve", "GV-6330-2", 113.5)):
        rest = next(q for q in d.pipes if q.to_item == "B")
        item, _ = d.insert_on_pipe(rest.id, cls, 100, y, tag=tag)
        if cls == "GlobeValve":
            d.actuate(item.id)
    # where rev1 has it: insert_on_pipe keeps 0.7 mm more, which was enough room
    next(i for i in d.items if i.tag == "SB-6024").y = 106.8
    return d


def test_a_crowded_control_valve_on_a_vertical_line_keeps_its_tag_clear():
    from openpnid.catalog import spec
    from openpnid.layout import (LABEL_GAP, _box, _overlap, label_collisions, label_spots,
                                 text_width, turned_bbox)
    d = _vertical_station()
    assert label_collisions(d) == 0
    tv = next(i for i in d.items if i.tag == "TV-6330")
    spot = label_spots(d)[tv.id]
    # the tag with the margin it is placed with, not just the ink
    tag = _box(spot.x, spot.y, text_width(tv.tag, 2.8) + LABEL_GAP, 2.8 + LABEL_GAP)
    for it in d.items:
        mnx, mny, mxx, mxy = turned_bbox(spec(it.dexpi_class), it)
        own = (it.x + mnx, it.y + mny, it.x + mxx, it.y + mxy)
        assert it is tv or not _overlap(tag, own), f"TV-6330 的位号压在 {it.tag or it.id} 上"
    assert abs(spot.y - tv.y) < 1e-6, "挤不下时放到旁边同一行，不往上下挤"


# --- a drain stub left uninsulated stays so in both formats ------------------

def _line_with_a_bare_stub():
    d = Drawing(drawing_no="S", width=240, height=160)
    d.place("FlowInPipeOffPageConnector", 20, 80, tag="A", item_id="A")
    d.place("FlowOutPipeOffPageConnector", 220, 80, tag="B", item_id="B")
    p = d.connect("A", "out", "B", "in", line_number="P6009", fluid_code="P", dn="100",
                  piping_class="7B3", insulation="ST.30")
    tee, free = d.branch_from_pipe(p.id, 120, 80)
    v = d.place("GateValve", 120, 60, tag="GV-1", rotation=90)
    end = d.place("BlindFlange", 120, 50)
    d.connect(tee.id, free[0], v.id, "out", line_number="P6009", fluid_code="P", dn="20",
              piping_class="7B3")
    d.connect(v.id, "in", end.id, "in", line_number="P6009", fluid_code="P", dn="20",
              piping_class="7B3")
    return d


@pytest.mark.parametrize("fmt", ["dexpi", "proteus"])
def test_a_drain_stub_left_bare_does_not_come_back_insulated(fmt, tmp_path):
    from openpnid import proteus
    from openpnid.importer import load
    d = _line_with_a_bare_stub()
    path = tmp_path / f"s.{fmt}.xml"
    path.write_text(dumps(d) if fmt == "dexpi" else proteus.dumps(d), encoding="utf-8")
    back = load(path)[0]
    by_size = sorted((p.dn, p.insulation or "") for p in back.pipes)
    assert by_size == sorted((p.dn, p.insulation or "") for p in d.pipes)
    assert ("20", "") in by_size and ("100", "ST.30") in by_size
