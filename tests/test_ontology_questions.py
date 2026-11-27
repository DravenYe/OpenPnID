"""The question set stays in step with the program that computes its answers,
and the HSG 253 lookup tool does what the review skill relies on."""
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_the_committed_answers_are_what_the_program_computes_today():
    """An answer written into the file by hand, or left behind by a change to the
    isolation algorithm, would be graded against as if it were true."""
    mod = _load("ontology_questions")
    fresh = mod.build(mod.facts())
    kept = yaml.safe_load((ROOT / "ontology" / "questions.yaml").read_text(encoding="utf-8"))["questions"]
    assert fresh == kept, "ontology/questions.yaml 过期了：重跑 tools/ontology_questions.py"


def test_every_question_says_what_the_ontology_needs_and_how_far_it_was_checked():
    kept = yaml.safe_load((ROOT / "ontology" / "questions.yaml").read_text(encoding="utf-8"))["questions"]
    assert len({q["id"] for q in kept}) == len(kept)
    for q in kept:
        assert q["ontology_needs"], q["id"]
        assert q["review"] in ("computed", "unreviewed", "ai_reviewed", "confirmed"), q["id"]
        if q["kind"] == "judgement":                     # process judgement is never program-checked
            assert q["review"] != "computed", q["id"]


hsg = _load("hsg253")


@pytest.mark.skipif(hsg.find_pdf() is None, reason="HSG 253 PDF is a local file, not in the repository")
def test_the_lookup_finds_a_paragraph_and_a_table_only_word():
    paras = {p["n"] for p in hsg.paragraphs()}
    assert {146, 165, 172, 179} <= paras
    done = subprocess.run([sys.executable, "-W", "ignore", str(ROOT / "tools" / "hsg253.py"), "find", "throttl"],
                          capture_output=True, text=True, cwd=ROOT)
    assert "第 51 页" in done.stdout          # in a table: no paragraph hit, but the page is listed


def test_an_ai_reviewed_answer_says_where_the_review_is_and_is_never_called_confirmed():
    kept = yaml.safe_load((ROOT / "ontology" / "questions.yaml").read_text(encoding="utf-8"))["questions"]
    for q in kept:
        if q["review"] == "ai_reviewed":
            assert "hsg253-" in q["review_note"] and (ROOT / "ontology" / "review").exists(), q["id"]
            assert "未经有资质的人确认" in q["review_note"], q["id"]
        assert q["review"] != "confirmed", "只有有资质的人能把题标成 confirmed，这条要手工改并留记录"
