"""目标 4：典型单元模板一键起草。

每个模板、带不带调节回路，起草出来都要：待办清单是空的（没有悬空管嘴、没接上的阀），
两种格式过 XSD、原生 DEXPI 过语义校验，出得了 PDF / DXF / 清单；放到图上的东西
和手画的一样能改、能撤销；单元号重复时一处都不放。
"""
import pytest

from openpnid import dexpi_model, dexpi_xml_write, dxf, pdf, proteus, reports, server, unit_templates, validate
from openpnid.model import Drawing

NAMES = [t["name"] for t in unit_templates.catalog()]
VARIANTS = [(n, v) for n in NAMES for v in ("yes", "no")]


def test_the_four_units_are_there():
    assert set(NAMES) == {"pump_set", "shell_tube_exchanger", "tank_in_out", "column_overhead_reflux"}
    for t in unit_templates.catalog():
        assert t["label"] and t["params"] and all(p["label"] for p in t["params"])


def drafted(name, choice) -> Drawing:
    d = Drawing(drawing_no=f"{name}-{choice}", width=841, height=594)
    unit_templates.build(d, name, {"control": choice, "nitrogen": choice}, 200, 300)
    return d


@pytest.mark.parametrize("name, choice", VARIANTS)
def test_a_drafted_unit_has_nothing_left_open(name, choice):
    d = drafted(name, choice)
    assert d.items and d.pipes and d.bubbles
    assert d.issues() == []


@pytest.mark.parametrize("name, choice", VARIANTS)
def test_a_drafted_unit_exports_cleanly(name, choice, tmp_path):
    d = drafted(name, choice)
    native = dexpi_xml_write.write(d, tmp_path / "n.xml")
    assert dexpi_model.schema_errors(native) == [] and dexpi_model.errors(native) == []
    if validate.available():
        path = tmp_path / "p.xml"
        path.write_text(proteus.dumps(d), encoding="utf-8")
        assert validate.errors(path) == []
    pdf.write(d, tmp_path / "d.pdf")
    dxf.write(d, tmp_path / "d.dxf")
    assert reports.equipment_list(d).rows and reports.line_list(d).rows


def test_a_control_loop_is_wired_when_asked_and_absent_when_not():
    with_loop, without = drafted("pump_set", "yes"), drafted("pump_set", "no")
    fic = next(b for b in with_loop.bubbles if b.tag == "FIC-101")
    assert fic.signal_to and with_loop.actuator_of(fic.signal_to) and fic.panel
    assert any(p.id == fic.attached_to for p in with_loop.pipes)        # measured on the line
    assert not any(b.tag.startswith("FIC") for b in without.bubbles)
    assert not any(i.dexpi_class == "GlobeValve" for i in without.items)


def test_a_level_is_measured_at_its_own_nozzle():
    d = drafted("tank_in_out", "yes")
    lic = next(b for b in d.bubbles if b.tag == "LIC-301")
    tank = d.get(lic.attached_to)
    assert lic.attached_port == "lt"
    assert tank.port("lt").nozzle_class == "InstrumentNozzle"


def test_parameters_fill_tags_lines_and_sizes():
    d = Drawing()
    unit_templates.build(d, "pump_set", {"unit": "205", "dn_suction": "150", "fluid": "BW"}, 0, 0)
    tags = {i.tag for i in d.items}
    assert {"P-205A", "P-205B", "FV-205"} <= tags
    assert {p.line_number for p in d.pipes} >= {"P-205-01", "P-205-02"}
    assert any(p.dn == "150" for p in d.pipes) and all(p.fluid_code == "BW" for p in d.pipes)


@pytest.fixture
def client():
    server._undo.clear(); server._redo.clear()
    server._review = server._imported = None
    c = server.app.test_client()
    c.post("/api/new", json={"size": "A1"})
    server._undo.clear(); server._redo.clear()
    return c


def test_placing_a_unit_is_one_step_and_a_clash_places_nothing(client):
    assert {t["name"] for t in client.get("/api/units").get_json()} == set(NAMES)
    out = client.post("/api/unit", json={"name": "pump_set", "params": {}, "x": 100, "y": 400})
    assert out.status_code == 200 and out.get_json()["placed"]
    n = len(server._drawing.items)
    again = client.post("/api/unit", json={"name": "pump_set", "params": {}, "x": 100, "y": 200})
    assert again.status_code == 400 and "P-101A" in again.get_json()["error"]
    assert len(server._drawing.items) == n and len(server._undo) == 1
    client.post("/api/undo")
    assert server._drawing.items == []


def test_two_units_join_up_through_their_connectors(client):
    client.post("/api/unit", json={"name": "tank_in_out", "params": {"dest": "P-101"}, "x": 100, "y": 450})
    client.post("/api/unit", json={"name": "pump_set", "params": {"source": "T-301"}, "x": 100, "y": 250})
    tags = {i.tag for i in server._drawing.items}
    assert {"to-P-101", "from-T-301"} <= tags


def test_a_sheet_of_all_four_units_passes_the_health_check():
    """Two units both said from-CWS once, and the health check stopped the sheet."""
    from openpnid import quality
    d = Drawing(drawing_no="ALL", width=841, height=594)
    for name, x, y in [("tank_in_out", 60, 480), ("pump_set", 330, 480),
                       ("shell_tube_exchanger", 60, 300), ("column_overhead_reflux", 420, 250)]:
        unit_templates.build(d, name, {}, x, y)
    for profile in ("dexpi", "isolation"):
        assert quality.assess(d, profile=profile).verdict == "可用", profile
    tags = [i.tag for i in d.items if i.tag]
    assert len(tags) == len(set(tags))


def test_the_same_connector_twice_gets_its_own_number():
    d = Drawing()
    unit_templates.build(d, "pump_set", {"unit": "1"}, 0, 0)
    unit_templates.build(d, "pump_set", {"unit": "2"}, 0, -200)      # both from-V-100
    assert {"from-V-100", "from-V-100-2"} <= {i.tag for i in d.items}


def test_valve_tags_take_the_project_prefix_and_equipment_keeps_its_own():
    d = Drawing()
    unit_templates.build(d, "column_overhead_reflux", {"valve_prefix": "HV-5"}, 0, 0)
    tags = {i.tag for i in d.items if i.tag}
    assert {"V-501", "P-501A", "P-501B", "HV-502", "HV-507"} <= tags      # drum, both pumps, valves
    assert not any(t.startswith("V-501") and t != "V-501" for t in tags)


def test_the_reflux_pumps_are_duty_and_standby():
    d = drafted("column_overhead_reflux", "yes")
    b = next(i for i in d.items if i.tag == "P-501B")
    assert b.attrs.get("Spare") == "P-501A"
    assert {p.from_port for p in d.pipes if p.from_item == b.id} >= {"discharge", "drain"}
