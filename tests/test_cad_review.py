"""The review list: answers kept, applied, taken back, and never lost quietly."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

from openpyxl import load_workbook

from openpnid import cad_package, cad_truth, proteus, server
from openpnid.cad_review import AnswerError, Review
from openpnid.model import Drawing
from openpnid.shapes import forget_runtime

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("cad_sample", ROOT / "examples" / "cad_sample.py")
cad_sample = importlib.util.module_from_spec(spec)
sys.modules["cad_sample"] = cad_sample
spec.loader.exec_module(cad_sample)


@pytest.fixture(scope="module")
def dxf(tmp_path_factory):
    return cad_sample.write(tmp_path_factory.mktemp("cad"))[0]


@pytest.fixture
def review(dxf, tmp_path):
    r = Review.open(dxf, dxf.name, root=tmp_path)
    r.start(cad_sample.MAPPING)
    return r


def kinds(r):
    return [i["kind"] for i in r.report.review]


def test_answers_clear_the_list_and_survive_reopening(review, dxf, tmp_path):
    first = len(review.report.review)
    ref = next(i["ref"] for i in review.report.review if i["kind"] == "no_tag")
    review.answer("tag", ref, "V-104")
    assert len(review.report.review) < first
    assert any(i.tag == "V-104" for i in review.drawing.items)

    again = Review.open(dxf, dxf.name, root=tmp_path)
    again.start(again.saved_mapping)
    assert again.answers["tags"][ref] == "V-104"


def test_the_list_reaches_the_same_answers_as_the_hand_written_file(review):
    for key in ("join", "drop"):
        for ref in cad_sample.CORRECTIONS[key]:
            review.answer(key, ref)
    for ref, tag in cad_sample.CORRECTIONS["tags"].items():
        review.answer("tag", ref, tag)
    for ref, end in cad_sample.CORRECTIONS["ends"].items():
        review.answer("end", ref, end)
    for tag, sides in cad_sample.CORRECTIONS["chambers"].items():
        review.answer("chambers", tag, sides)
    assert review.answers == cad_sample.CORRECTIONS


def test_taking_an_answer_back_brings_the_question_back(review):
    before = sorted(kinds(review))
    ref = next(i["ref"] for i in review.report.review if i["kind"] == "no_tag")
    review.answer("tag", ref, "V-104")
    review.withdraw("tags", ref)
    assert sorted(kinds(review)) == before


def test_keep_sets_a_question_aside_without_changing_the_drawing(review):
    pipes = len(review.drawing.pipes)
    item = review.report.review[0]
    review.answer("keep", f"{item['kind']}|{item['ref']}")
    assert item["ref"] not in [i["ref"] for i in review.report.review
                               if i["kind"] == item["kind"]]
    assert len(review.report.kept) == 1 and len(review.drawing.pipes) == pipes


def test_an_answer_that_hits_nothing_is_reported(review):
    review.answer("drop", "open@1,1")
    assert {"key": "drop", "ref": "open@1,1"} in review.report.stale


def test_a_line_number_in_the_wrong_form_is_refused(review):
    with pytest.raises(AnswerError):
        review.answer("line", "pipe@1,1", "不是管线号")
    assert "lines" not in review.answers


def test_drawing_round_equipment_ends_the_pipes_at_its_edge(review):
    before = len(review.drawing.items)
    review.answer("equipment", None, {"box": [400, 400, 430, 430],
                                      "class": "Tank", "tag": "T-999"})
    tank = next(i for i in review.drawing.items if i.tag == "T-999")
    assert tank.dexpi_class == "Tank" and len(review.drawing.items) > before - 1


def test_underlay_shares_the_drawings_coordinates(review):
    svg = review.underlay()
    assert svg.startswith('<g id="cadUnderlay"') and "<polyline" in svg


def test_a_drawing_edited_by_hand_is_not_overwritten_without_asking(review, monkeypatch):
    monkeypatch.setattr(server, "_review", review)
    monkeypatch.setattr(server, "_drawing", review.drawing)     # put back afterwards
    monkeypatch.setattr(server, "_undo", [{"label": "移动", "state": {}}])
    client = server.app.test_client()
    body = {"op": "drop", "ref": "open@1,1"}
    assert client.post("/api/cad/answer", json=body).status_code == 409
    assert client.post("/api/cad/answer", json=body | {"force": True}).status_code == 200


def test_state_says_where_each_question_is(review):
    state = review.state()
    assert all(i["at"] for i in state["items"])
    assert json.dumps(state, ensure_ascii=False)


def test_an_unknown_component_still_exports_after_the_session_forgets(review):
    """A saved drawing reopened in a new process has no session symbols left."""
    forget_runtime()
    assert "CustomPipingComponent" in {i.dexpi_class for i in review.drawing.items}
    again = Drawing.from_dict(review.drawing.to_dict())
    assert "PlantModel" in proteus.dumps(again)


def test_a_stretch_stops_at_what_is_scored_and_runs_through_tees(review):
    groups = cad_truth.pipe_groups(review.drawing)
    tees = {i.id for i in review.drawing.items if i.dexpi_class == "PipeTee"}
    assert all(m["id"] not in tees for g in groups for m in g["members"])
    assert len({g["no"] for g in groups}) == len(groups)
    assert sum(len(g["pipes"]) for g in groups) == len(review.drawing.pipes)


def test_connections_score_only_what_a_person_said(review):
    groups = cad_truth.pipe_groups(review.drawing)
    judged = [g for g in groups if len(g["members"]) >= 2]
    assert cad_truth.score_links(groups, {})["precision"] is None
    truth = {"groups": {judged[0]["key"]: "right", judged[1]["key"]: "wrong"}}
    score = cad_truth.score_links(groups, truth)
    assert score["precision"] == 0.5 and score["unchecked"] == len(judged) - 2
    truth["missing"] = [["N1", "N2"]]
    assert cad_truth.score_links(groups, truth)["recall"] < 1


def test_the_answer_on_a_stretch_outlives_a_rerun(review):
    key = next(g["key"] for g in cad_truth.pipe_groups(review.drawing) if len(g["members"]) >= 2)
    review.truth_mark("group", key, "right")
    review.run()
    assert review.truth_state()["links"]["right"] == 1


def test_the_package_has_what_an_engineer_needs_and_comes_back(review, tmp_path):
    out = tmp_path / "pk"
    archive = cad_package.build(review, out, "样本", ["N1 是什么？"])
    names = {f.name for f in out.iterdir()}
    assert {"样本-先看这个.pdf", "样本-标注图.pdf", "样本-原图.pdf", "样本-核对表.xlsx",
            "样本-原图.dxf"} <= names
    assert archive.exists()
    book = load_workbook(out / "样本-核对表.xlsx")
    ws = book["管线连接"]
    ws["F2"], ws["F3"] = "对", "错"
    book["符号"]["F2"] = "对"
    book["漏掉的连接"].append(["N1", "N3", "这两个是连着的"])
    book.save(out / "filled.xlsx")
    state = cad_package.read_back(out / "filled.xlsx", review)
    assert (state["links"]["right"], state["links"]["wrong"], state["links"]["missing"]) == (1, 1, 1)
    assert state["total"]["right"] == 1


def test_one_sheet_comes_out_with_its_writing_intact(tmp_path):
    import ezdxf
    doc = ezdxf.new()
    doc.modelspace().add_text("中变气", height=3).set_placement((100, 100))
    doc.modelspace().add_line((900, 100), (950, 100))
    source = tmp_path / "set.dxf"
    doc.saveas(source)
    target, _ = cad_package.sheet_only(source, [0, 0, 400, 300], tmp_path / "one.dxf")
    again = ezdxf.readfile(target)
    assert [e.dxf.text for e in again.modelspace().query("TEXT")] == ["中变气"]
    assert len(again.modelspace().query("LINE")) == 0


def test_many_answers_are_one_rebuild_and_all_or_none(review, monkeypatch):
    runs = []
    real = review.run
    monkeypatch.setattr(review, "run", lambda: runs.append(1) or real())
    refs = [i["ref"] for i in review.report.review if i["kind"] == "no_tag"][:2]
    review.answer_many([{"op": "keep", "ref": f"no_tag|{r}"} for r in refs])
    assert len(runs) == 1 and len(review.answers["keep"]) == len(refs)
    with pytest.raises(AnswerError):
        review.answer_many([{"op": "drop", "ref": "open@1,1"},
                            {"op": "line", "ref": "pipe@1,1", "value": "不是管线号"}])
    assert "drop" not in review.answers or "open@1,1" not in review.answers["drop"]


def test_taking_many_back_brings_the_questions_back(review):
    before = len(review.report.review)
    keys = [f"{i['kind']}|{i['ref']}" for i in review.report.review if i["kind"] == "no_tag"]
    review.answer_many([{"op": "keep", "ref": k} for k in keys])
    assert len(review.report.review) < before
    review.withdraw_many([{"key": "keep", "ref": k} for k in keys])
    assert len(review.report.review) == before


def test_nothing_that_decides_a_connection_can_be_done_in_bulk(review):
    state = review.state()
    assert not [i for i in state["items"] if i["bulk"] and i["kind"] in
                ("open_end", "crossing", "extra_branch", "unconnected", "chambers", "mixed_fluid")]


def test_a_long_stray_line_is_not_for_bulk():
    assert not Review._bulk({"kind": "stray", "length": 262.0})
    assert Review._bulk({"kind": "stray", "length": 3.0})


def test_naming_a_loose_symbol_takes_the_question_off_the_list(review):
    ref = next(i["ref"] for i in review.report.review if i["kind"] == "loose_symbol")
    review.answer("class", ref, "BallValve")
    assert ref not in [i["ref"] for i in review.report.review if i["kind"] == "loose_symbol"]


def _saved(review):
    return json.loads((review.folder / "mapping.json").read_text(encoding="utf-8"))


def test_a_new_file_starts_from_how_the_last_one_was_read(review, dxf, tmp_path):
    """One plant's drawings share block names, layers and formats, so the second
    file should not need the dialog filled in again. Where a sheet sits and which
    page is the legend are about one file only, and are not carried over."""
    other = tmp_path / "next.dxf"
    other.write_bytes(dxf.read_bytes() + b"\n")          # different content, same plant
    fresh = Review.open(other, "next.dxf", root=tmp_path)
    fresh.scan()
    assert fresh.reused_from == dxf.name and fresh.fit == 1.0
    assert fresh.saved_mapping["pipe_layers"] == _saved(review)["pipe_layers"]
    for key in Review.FILE_SPECIFIC:
        assert key not in fresh.saved_mapping
    assert fresh.report is None                           # offered, not applied


def test_another_plants_file_is_not_filled_in_with_this_plants_answers(review, dxf, tmp_path):
    note = tmp_path / "last-mapping.json"
    kept = json.loads(note.read_text(encoding="utf-8"))
    kept["mapping"]["blocks"] = {"别家的块": "GateValve"}      # none of this file's blocks
    kept["mapping"]["ignore_blocks"] = []
    note.write_text(json.dumps(kept, ensure_ascii=False), encoding="utf-8")
    other = tmp_path / "elsewhere.dxf"
    other.write_bytes(dxf.read_bytes() + b"\n")
    fresh = Review.open(other, "elsewhere.dxf", root=tmp_path)
    assert fresh.reused_from == dxf.name                  # before looking at the file
    found = fresh.scan()
    assert fresh.saved_mapping is None and fresh.reused_from is None and fresh.fit < Review.SAME_PLANT
    assert found["blocks"]                                # and the scan itself is untouched


def test_reopening_the_same_file_uses_its_own_mapping_not_the_last_one(review, dxf, tmp_path):
    again = Review.open(dxf, dxf.name, root=tmp_path)
    assert again.reused_from is None
    assert again.saved_mapping == _saved(review)


def test_a_damaged_note_does_not_stop_a_file_opening(dxf, tmp_path):
    (tmp_path / "last-mapping.json").write_text("{not json", encoding="utf-8")
    assert Review.open(dxf, dxf.name, root=tmp_path).saved_mapping is None


def test_a_job_puts_its_own_questions_first_and_says_how_many(review):
    assert review.state()["scope"] is None and "P-101A" in review.state()["equipment"]
    review.set_focus("P-101A", 0)
    state = review.state()
    sc, items = state["scope"], state["items"]
    assert sc["found"] and sc["job"] == sum(i["job"] for i in items) > 0
    assert sc["job"] < sc["in_scope"] <= len(items)
    # Open connections counted within the chosen rings only, like the job.
    links = {i["ref"] for i in items if i["job"] and state["kinds"][i["kind"]]["group"] == "link"}
    assert sc["open"] == len(links)
    # Within each kind, what the job needs comes before what it does not.
    for kind in {i["kind"] for i in items}:
        flags = [i["job"] for i in items if i["kind"] == kind]
        assert flags == sorted(flags, reverse=True)
    review.set_focus(None)
    assert review.state()["scope"] is None


def test_a_job_for_equipment_not_on_the_sheet_is_refused(review):
    with pytest.raises(AnswerError):
        review.set_focus("P-999")
    with pytest.raises(AnswerError):
        review.set_focus("P-101A", 5)


def test_the_job_survives_an_answer(review, monkeypatch):
    monkeypatch.setattr(server, "_review", review)
    monkeypatch.setattr(server, "_drawing", review.drawing)
    monkeypatch.setattr(server, "_undo", [])
    client = server.app.test_client()
    state = client.post("/api/cad/focus", json={"tag": "P-101A", "depth": 1}).get_json()
    assert state["scope"]["depth"] == 1
    first = next(i for i in state["items"] if i["job"])
    after = client.post("/api/cad/answer", json={"op": "keep", "ref": f"{first['kind']}|{first['ref']}"}).get_json()
    assert after["scope"]["tag"] == "P-101A"
    assert after["scope"]["job"] == state["scope"]["job"] - 1
    assert client.post("/api/cad/focus", json={"tag": "P-999"}).status_code == 400
