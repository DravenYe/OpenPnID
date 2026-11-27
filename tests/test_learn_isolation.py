"""Stage three (energy isolation, HSG 253) and the stage-two check unit. Each answer is
re-derived from the original text or from the drawing by a route that does not go
through the rule set or the isolation module that built it."""
import importlib.util
import re
import sys
from pathlib import Path

import pytest

from learn import units
from learn.units.compare import VALVES
from openpnid import demo

ROOT = Path(__file__).resolve().parent.parent


def _tool(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


hsg = _tool("hsg253")
need_hsg = pytest.mark.skipif(hsg.find_pdf() is None, reason="HSG 253 PDF is a local file, not in the repository")


def items(uid):
    return units.unit(uid)["items"]


def _page(n):
    return " ".join(hsg.pages()[n - 1].split())


@need_hsg
def test_categories_follow_the_order_of_figure_4():
    """Figure 4 (page 26) lists category I, then II, then III, each followed by its methods."""
    text = _page(26)
    two, three = re.search(r"\bII Proved isolation", text).start(), re.search(r"\bIII Non- proved", text).start()
    rules = units.unit("categories")
    from learn.units.categories import rules as rule_set
    label = {m["id"]: m["label_en"] for m in rule_set()["methods"] if m.get("label_en")}
    for it in rules["items"]:
        at = text.index(label[it["method"]])
        assert it["answer"] == ("I" if at < two else "II" if at < three else "III"), it["method"]


def _tables():
    d, g = _page(63), _page(64)
    size = re.search(r"≥20cm (\w) (\w) (\w) 5cm< line<20cm (\w) (\w) (\w) ≤5cm (\w) (\w) (\w)", d).groups()
    table_d = {s: dict(zip([">50", "10-50", "<10"], size[i * 3:i * 3 + 3])) for i, s in enumerate(["≥20", "5-20", "≤5"])}
    f = re.search(r"Location factor Release factor H M L H (\w) (\w) (\w) M (\w) (\w) (\w) L (\w) (\w) (\w)", d).groups()
    table_f = {loc: dict(zip("HML", f[i * 3:i * 3 + 3])) for i, loc in enumerate("HML")}
    rows = re.search(r"Substance category 1 (\S+) (\S+) (\S+) 2 (\S+) (\S+) (\S+) 3 (\S+) (\S+) (\S+) "
                     r"4 (\S+) (\S+) (\S+) 5 (\S+) (\S+) (\S+)", g).groups()
    table_g = {str(c + 1): dict(zip("ABC", rows[c * 3:c * 3 + 3])) for c in range(5)}
    return table_d, table_f, table_g


@need_hsg
def test_baseline_answers_follow_tables_d_f_g_read_from_the_original():
    table_d, table_f, table_g = _tables()
    for it in items("baseline"):
        c = it["case"]
        cm = int(c["dn"]) / 10
        size = "≥20" if cm >= 20 else "≤5" if cm <= 5 else "5-20"
        press = ">50" if c["barg"] > 50 else "10-50" if c["barg"] > 10 else "<10"
        release = table_d[size][press]
        outcome = table_f[c["location"]][release]
        assert it["answer"] == table_g[c["category"]][outcome], it["id"]
    assert {it["answer"] for it in items("baseline")} >= {"R", "I", "II", "III"}     # every result appears


def test_baseline_reads_the_line_size_off_the_drawing():
    for it in items("baseline"):
        assert f">{it['case']['line']}-DN{it['case']['dn']}<" in it["svg"]


@need_hsg
def test_keypoint_quotes_are_in_the_paragraph_cited():
    paras = {}
    for p in hsg.paragraphs():
        paras.setdefault(p["n"], []).append(" ".join(p["text"].split()))
    for it in items("keypoints"):
        if it["para"] is None:
            continue
        assert any(it["quote"] in t for t in paras[it["para"]]), (it["id"], it["para"])
        assert f"第 {it['para']} 段" in it["why"]


@need_hsg
def test_keypoint_stage_order_is_the_order_of_the_contents():
    import pymupdf
    toc = [t for _, t, _ in pymupdf.open(hsg.find_pdf()).get_toc()]
    english = ["Hazard identification", "Risk assessment and selection", "Planning and preparation",
               "Installation of the isolation", "Draining, venting", "Testing and monitoring", "Reinstatement"]
    at = [next(i for i, t in enumerate(toc) if t.startswith(e)) for e in english]
    assert at == sorted(at)
    from learn.units.keypoints import STAGES
    right = next(it for it in items("keypoints") if it["kind"] == "stages")
    label = next(o["label"] for o in right["options"] if o["key"] == right["answer"])
    assert label.split("→") == STAGES and len(STAGES) == len(english)


def test_keypoints_never_say_never_where_the_original_says_generally():
    sbb = next(it for it in items("keypoints") if it["kind"] == "sbb")
    assert sbb["answer"] == "general" and "不是「绝对不允许」" in sbb["why"]


def _graph(d, closed):
    """Undirected item graph of the drawing; closed valves and the exchanger block the way
    (the exchanger joins its tube and shell sides in this model, which are not connected)."""
    tag = {i.id: i.tag for i in d.items}
    adj = {}
    for p in d.pipes:
        a, b = p.from_item, p.to_item
        adj.setdefault(a, set()).add(b)
        adj.setdefault(b, set()).add(a)
    block = {i.id for i in d.items if i.tag in closed or i.dexpi_class == "TubularHeatExchanger"}
    return adj, block, tag


def _reach(d, start, closed):
    adj, block, tag = _graph(d, closed)
    seen, todo = {start}, [start]
    while todo:
        n = todo.pop()
        for m in adj.get(n, ()):
            if m not in seen and m not in block:
                seen.add(m)
                todo.append(m)
    return {tag[n] for n in seen}


def test_compare_the_closed_valves_cut_the_pump_off_from_tank_spare_pump_and_drain():
    d = demo.methanol_transfer()
    pump = next(i.id for i in d.items if i.tag == "P-101A")
    closed = {it["tag"] for it in items("compare") if it["answer"] == "close"}
    open_reach = _reach(d, pump, set())
    assert {"T-101", "P-101B", "to-drain-A"} <= open_reach                  # connected before isolation
    shut = _reach(d, pump, closed)
    assert not ({"T-101", "P-101B", "to-drain-A", "to-C-201", "from-N2", "to-vent"} & shut), shut


def test_compare_valves_left_open_are_check_valves_or_already_cut_off():
    d = demo.methanol_transfer()
    pump = next(i.id for i in d.items if i.tag == "P-101A")
    cls = {i.tag: i.dexpi_class for i in d.items}
    closed = {it["tag"] for it in items("compare") if it["answer"] == "close"}
    for it in items("compare"):
        if it["answer"] == "close":
            continue
        if it["kind"] == "not_isolatable":
            assert "CheckValve" in cls[it["tag"]]
        elif it["kind"] == "covered":
            assert it["tag"] in _reach(d, pump, set()) and it["tag"] not in _reach(d, pump, closed)
    assert [it["tag"] for it in items("compare")] == VALVES


def test_compare_says_the_algorithm_is_a_reference_not_the_answer():
    unit = units.unit("compare")
    assert "不是标准答案" in unit["question"] and "参考" in str(unit["concepts"])


def test_wholesheet_answers_agree_with_the_sample_process_description():
    text = (ROOT / "examples" / "PROCESS.md").read_text(encoding="utf-8")
    by = {it["kind"]: it for it in items("wholesheet")}
    assert "P-101A / P-101B | 离心泵，一开一备" in text and by["count"]["answer"] == "2"
    assert "（运行泵）" in text and "（备用泵）" in text and by["pumps"]["answer"] == "parallel"
    assert "物料返回 T-101" in text and by["recycle"]["answer"] == "T-101"
    assert "管程与壳程物理上不连通" in text and by["exchanger"]["answer"] == "cw"
    assert text.count("调节阀 + 执行机构") == 1 and by["loops"]["answer"] == "1"
