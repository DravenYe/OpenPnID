"""From a plant's CAD drawing to an isolation plan."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "examples"))

import cad_sample  # noqa: E402

from eip.dexpi_io import load_drawing  # noqa: E402
from eip.plan import Plan  # noqa: E402
from eip.rules import load_rules  # noqa: E402
from eip.topology import Topology  # noqa: E402
from openpnid import cad_import, proteus  # noqa: E402
from openpnid.backfill import apply, read_rows  # noqa: E402

MAPPING = cad_import.Mapping(**cad_sample.MAPPING)


def _plan(tmp_path, corrections, listed=True):
    dxf, xlsx = cad_sample.write(tmp_path)
    drawing, _ = cad_import.load(dxf, MAPPING, corrections)
    if listed:
        apply(drawing, read_rows(xlsx))
    xml = proteus.write(drawing, tmp_path / "u100.xml")
    rules = load_rules()
    topo = Topology(load_drawing(xml, "U100"), rules)
    plan = Plan(topo, rules, topo.find_by_tag("P-101A"))
    plan.seed_from_algorithm()
    return topo, plan


def _connected(plan):
    return {b.source_label for b in plan.boundaries if b.originally_connected}


def test_the_plan_finds_the_valves_round_the_pump(tmp_path):
    _, plan = _plan(tmp_path, cad_sample.CORRECTIONS)
    assert {p.tag for p in plan.points} == {"V-102", "V-103", "V-REC", "V-DA"}
    assert all(b.covered for b in plan.boundaries if b.originally_connected)


def test_cooling_water_stays_behind_the_tube_wall(tmp_path):
    _, plan = _plan(tmp_path, cad_sample.CORRECTIONS)
    assert {"CW 来", "CW 回"} <= {b.source_label for b in plan.boundaries}
    assert not {"CW 来", "CW 回"} & _connected(plan)


def test_without_the_split_the_exchanger_is_a_path_that_is_not_there(tmp_path):
    answers = {k: v for k, v in cad_sample.CORRECTIONS.items() if k != "chambers"}
    _, plan = _plan(tmp_path, answers)
    assert {"CW 来", "CW 回"} <= _connected(plan)


def test_an_unknown_symbol_is_never_offered_as_an_isolation_point(tmp_path):
    topo, plan = _plan(tmp_path, cad_sample.CORRECTIONS, listed=False)
    assert "CustomPipingComponent" in topo.unclassified_nodes()
    known = {topo.nodes[u].tag for u in topo.isolatable_nodes()}
    assert not {"V-105", "CV-102"} & known


def test_an_open_end_left_unanswered_blocks_the_plan(tmp_path):
    _, plan = _plan(tmp_path, {})
    gaps = {g["reason"] for g in plan.known_gaps()}
    assert "unmatched_connector" in gaps
    assert plan.completeness()["design_complete"] is False


def test_a_control_valve_is_not_offered_as_an_isolation_point(tmp_path):
    topo, _ = _plan(tmp_path, cad_sample.CORRECTIONS)
    assert "FV-101" in {topo.nodes[u].tag for u in topo.control_valve_nodes()}
    assert "FV-101" not in {topo.nodes[u].tag for u in topo.isolatable_nodes()}


def test_equipment_with_no_pipe_says_so_instead_of_failing(tmp_path):
    """Nothing to cut is an answer. It must not crash, and it must not read as safe."""
    from openpnid.model import Drawing
    drawing = Drawing(drawing_no="X")
    drawing.place("Tank", 100, 100, tag="T-1")
    drawing.place("Tank", 200, 100, tag="T-2")
    xml = proteus.write(drawing, tmp_path / "x.xml")
    rules = load_rules()
    topo = Topology(load_drawing(xml, "X"), rules)
    plan = Plan(topo, rules, topo.find_by_tag("T-1"))
    plan.seed_from_algorithm()
    assert not plan.points
