"""Unit three of the learning module: instrument lines and control loops.
The answers are re-derived here by a different route from the one that built them
(line geometry and actuator positions, not the bubbles' own links)."""
import importlib.util
import math
import subprocess
import sys
from pathlib import Path

import pytest

from learn import units
from openpnid.demo import distillation
from openpnid.layout import ACTUATOR_R, signal_lines

ROOT = Path(__file__).resolve().parent.parent


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


hsg = _load("hsg253")
ITEMS = {i["id"]: i for i in units.unit("loops")["items"]}
D = distillation()
BY_TAG = {i.tag: i for i in D.items if i.tag}
ACTUATOR = {v: a for a, v in D.actuations}                 # valve id -> actuator id


def _on(seg, p, tol=0.6):
    (x1, y1), (x2, y2) = seg
    dx, dy = x2 - x1, y2 - y1
    t = max(0, min(1, ((p[0] - x1) * dx + (p[1] - y1) * dy) / (dx * dx + dy * dy)))
    return math.hypot(p[0] - (x1 + t * dx), p[1] - (y1 + t * dy)) < tol


def _kind_at(p):
    for s in signal_lines(D):
        if any(_on(seg, p) for seg in zip(s.points, s.points[1:])):
            return s.kind
    for pipe in D.pipes:
        r = D.route(pipe)
        if any(_on(seg, p) for seg in zip(r, r[1:])):
            return "pipe"
    return None


def test_loops_unit_has_seven_questions():
    assert [i["kind"] for i in ITEMS.values()] == ["measuring", "signal", "pipe", "trace", "remove",
                                                   "control", "manual"]


def test_loops_every_line_question_answer_is_the_kind_of_line_under_the_ring():
    for iid in ("l1", "l2", "l3"):
        it = ITEMS[iid]
        assert _kind_at(it["at"]) == it["answer"], iid


def test_loops_trace_answer_is_where_the_signal_line_ends():
    """The signal line leaving the controller lands on one valve's actuator; that valve is the answer."""
    it = ITEMS["l4"]
    lines = [s for s in signal_lines(D) if s.kind == "signal" and s.bubble == "LC-201"]
    assert len(lines) == 1
    end = lines[0].points[-1]
    landed = [v for v, a in ACTUATOR.items()
              if math.hypot(D.get(a).x - end[0], D.get(a).y - end[1]) <= ACTUATOR_R + 1.0]
    assert [next(i.tag for i in D.items if i.id == v) for v in landed] == [it["answer"]]


def test_loops_remove_answer_follows_the_measuring_line_then_the_signal_line():
    it = ITEMS["l5"]
    element = BY_TAG["FE-201"]
    assert (element.x, element.y) == tuple(it["at"])
    lines = signal_lines(D)
    bubble = next(s.bubble for s in lines if s.kind == "measuring" and s.other == element.id)
    valve = next(s.other for s in lines if s.kind == "signal" and s.bubble == bubble)
    assert BY_TAG[it["answer"]].id == valve


def test_loops_isolation_answers_follow_the_actuator_not_the_tag():
    fv, ga = BY_TAG["FV-201"], BY_TAG["V-201A"]
    assert fv.id in ACTUATOR and ga.id not in ACTUATOR
    assert ITEMS["l6"]["answer"] == "not_generally" and ITEMS["l7"]["answer"] == "usable"
    assert (fv.x, fv.y) == tuple(ITEMS["l6"]["at"]) and (ga.x, ga.y) == tuple(ITEMS["l7"]["at"])
    # the picture says "a manual gate valve on each side": check it in the model's piping
    ends = {(p.from_item, p.to_item) for p in D.pipes}
    assert (BY_TAG["V-201A"].id, BY_TAG["FE-201"].id) in ends
    assert (BY_TAG["FE-201"].id, fv.id) in ends and (fv.id, BY_TAG["V-201B"].id) in ends


def test_loops_options_hold_the_answer_once_and_it_does_not_always_sit_first():
    spots = []
    for it in ITEMS.values():
        keys = [o["key"] for o in it["options"]]
        assert keys.count(it["answer"]) == 1 and units.UNSURE in keys and len(set(keys)) == len(keys)
        spots.append(keys.index(it["answer"]))
    assert len(set(spots)) >= 3


def test_loops_a_shape_question_hides_the_text_and_a_reading_question_keeps_it():
    for iid in ("l1", "l2", "l3", "l6", "l7"):
        assert "<style>text{display:none}</style>" in ITEMS[iid]["svg"], iid
    for iid in ("l4", "l5"):
        assert "display:none" not in ITEMS[iid]["svg"], iid


def test_loops_the_same_answer_key_reads_right_in_each_question():
    """FV-201 is the answer of both l5 and (as a tag) a distractor in l4; the label comes from the question itself."""
    got = units.check("loops", "l5", ITEMS["l5"]["answer"])
    assert got["correct"] and got["answer_label"].startswith("会牵动") and "FC-201" in got["answer_label"]
    got = units.check("loops", "l4", ITEMS["l4"]["answer"])
    assert got["answer_label"].startswith("它的输出送到")


def test_loops_page_gets_no_answers_and_the_unit_says_it_is_unreviewed():
    page = units.public("loops")
    assert page["review"] == "unreviewed"
    for it in page["items"]:
        assert set(it) <= {"id", "options"}
    assert "concepts" not in str(page["items"]) and "why" not in str(page["items"])


def test_loops_concepts_are_registered_and_the_new_ones_are_named():
    for it in ITEMS.values():
        assert it["concepts"] and set(it["concepts"]) <= set(units.CONCEPTS)
    assert {"line.measuring", "loop.control", "isolation.instrument"} <= set(units.CONCEPTS)


def test_loops_does_not_say_a_control_valve_can_never_isolate():
    """HSG 253 says "not generally suitable" and gives conditions in paragraph 153 (ontology/review/hsg253-2026-11-07.md)."""
    why = ITEMS["l6"]["why"]
    assert "一般" in why and "第 153 段" in why and "不是「绝对不能」" in why
    assert "规定" not in why                      # the line types are this tool's drawing, never "the standard says"
    assert "本工具的画法" in str(units.unit("loops")["concepts"])


@pytest.mark.skipif(hsg.find_pdf() is None, reason="HSG 253 PDF is a local file, not in the repository")
def test_loops_every_hsg_253_statement_is_in_the_original_on_the_page_we_cite():
    pages = [" ".join(t.split()) for t in hsg.pages()]
    assert "not generally suitable for isolation" in pages[49]                  # 附录 4 第 2 段，第 50 页
    assert "should not be used unless" in pages[49]                             # 安全阀那条仍在同一段
    assert "unwanted control system actions" in pages[74]                       # 附录 9 第 2 段，第 75 页
    assert "mechanically constrained from opening" in pages[32]                 # 第 153 段，第 33 页
    assert "Gate" in pages[50] or "gate" in pages[50]                           # 表 A，第 51 页
    assert "loss of safety functionality" in pages[74]


def test_loops_dexpi_classes_named_in_the_explanation_exist_on_the_pages_we_cite():
    tool = _load("dexpi_spec")
    if tool.find_pdf() is None:
        pytest.skip("the DEXPI specification PDF is a local file")
    for name, page in (("MeasuringLineFunction", "260"), ("SignalLineFunction", "294")):
        out = subprocess.run([sys.executable, "-W", "ignore", str(ROOT / "tools" / "dexpi_spec.py"), "class", name],
                             capture_output=True, text=True, cwd=ROOT).stdout
        assert f"第 {page} 页" in out and "SignalConveyingFunction" in out, name
