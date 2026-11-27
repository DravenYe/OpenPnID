"""The tag report has one job: say whether a permit can be written from the drawing.

It is easy for a check like this to drift into always saying yes. The tests
therefore pin both directions — the things that must block, and the things
that must not.
"""
from pathlib import Path

import pytest

from openpnid.demo import distillation, methanol_transfer, pump_loop
from openpnid.model import Drawing
from openpnid.quality import BLOCKING, MAJOR, assess, tag_report


@pytest.mark.parametrize("build", [pump_loop, methanol_transfer, distillation],
                         ids=["pump", "methanol", "distillation"])
def test_our_own_drawings_could_carry_a_permit(build):
    rep = tag_report(build(), "isolation")
    assert rep.can_support_permit, "\n".join(i.detail for i in rep.blocking)
    assert rep.coverage == 1.0
    assert rep.line_coverage == 1.0


def test_an_untagged_isolation_valve_blocks():
    d = Drawing()
    d.place("Tank", 100, 100, tag="T-1", item_id="T-1")
    d.place("GateValve", 160, 100, item_id="V-nameless")     # 没有位号
    rep = tag_report(d, "isolation")
    assert not rep.can_support_permit
    assert any(i.ref == "V-nameless" and i.kind == "untagged"
               for i in rep.blocking)


def test_an_untagged_fitting_does_not_block():
    """Nobody writes a flange on a permit; only what you operate."""
    d = Drawing()
    d.place("Tank", 100, 100, tag="T-1", item_id="T-1")
    d.place("Flange", 160, 100, item_id="F-nameless")
    rep = tag_report(d, "isolation")
    assert rep.can_support_permit
    assert not any(i.ref == "F-nameless" for i in rep.issues)


def test_a_duplicate_tag_blocks():
    """Two valves with one tag is worse than none — the instruction is ambiguous."""
    d = Drawing()
    d.place("GateValve", 100, 100, tag="V-1", item_id="a")
    d.place("GateValve", 160, 100, tag="V-1", item_id="b")
    rep = tag_report(d, "isolation")
    assert not rep.can_support_permit
    assert rep.duplicates["V-1"] == ["a", "b"]


def test_a_pipe_without_a_line_number_is_major_not_blocking():
    d = Drawing()
    a = d.place("Tank", 100, 100, tag="T-1", item_id="T-1")
    b = d.place("GateValve", 160, 100, tag="V-1", item_id="V-1")
    d.connect(a.id, "out", b.id, "in")
    rep = tag_report(d, "isolation")
    assert rep.can_support_permit
    assert any(i.severity == MAJOR and i.kind == "no_line_number"
               for i in rep.issues)


def test_issues_say_where_to_look():
    d = Drawing(width=841, height=594)
    d.place("GateValve", 420, 300, item_id="V-x")
    issue = tag_report(d, "isolation").blocking[0]
    assert issue.zone and issue.zone[0].isalpha() and issue.zone[1:].isdigit()


HEX = (Path(__file__).resolve().parent.parent / "data/TrainingTestCases-master/dexpi 1.2/"
           "example pids/C01 the complete DEXPI PnID/C01V01-HEX.EX03.xml")


def test_the_vendor_reference_drawing_is_reported_as_short_of_tags():
    """Measured, not assumed: its manual valves carry no TagName at all.

    If this ever starts passing as permit-ready, either the fixture changed or
    the check stopped checking.
    """
    if not HEX.exists():
        pytest.skip("没有 TrainingTestCases")
    from openpnid.importer import load
    from openpnid.shapes import forget_runtime
    forget_runtime()
    try:
        drawing, _ = load(HEX)
        rep = tag_report(drawing, "isolation")
        assert not rep.can_support_permit
        assert rep.coverage < 0.6, f"覆盖率 {rep.coverage:.0%}"
        kinds = {i.kind for i in rep.blocking}
        assert kinds == {"untagged"}
    finally:
        forget_runtime()


# --- the combined verdict ---------------------------------------------------

def test_verdict_separates_what_blocks_from_what_merely_annoys():
    """A symbol we cannot draw spoils the sheet, not the analysis."""
    from openpnid.quality import assess

    class FakeImport:          # stands in for importer.Report
        items, logical, connections, pipes, dangling = 10, 0, 8, 8, 0
        understood, topology_fair = 0.5, 1.0
        placeholders, skipped = {"WeirdThing"}, []

    d = distillation()
    a = assess(d, FakeImport())
    marks = {dim.name: dim for dim in a.dimensions}
    assert not marks["符号"].ok and not marks["符号"].blocks
    assert a.verdict == "可用（有保留）", a.text()


def test_a_topology_gap_blocks():
    from openpnid.quality import assess

    class Broken:
        items, logical, connections, pipes, dangling = 10, 0, 8, 5, 0
        understood, topology_fair = 1.0, 0.63
        placeholders, skipped = set(), ["连接 A→B 端点 ID 对不上"]

    a = assess(distillation(), Broken())
    assert a.verdict == "不可用"
    assert [d.name for d in a.blocked] == ["拓扑"]


def test_an_unconnected_drain_is_a_caveat_not_a_blocker():
    """Our own drawings have unpiped drains and vents; they still analyse."""
    from openpnid.quality import assess
    a = assess(pump_loop())
    assert a.verdict == "可用（有保留）", a.text()
    assert all(d.name != "拓扑" for d in a.blocked)


def test_a_floating_object_blocks():
    """An energy source nothing connects to will never be found."""
    from openpnid.quality import assess
    d = pump_loop()
    d.place("StorageTank", 350, 60, tag="T-999", item_id="T-999")
    a = assess(d)
    assert a.verdict == "不可用"
    assert any(x.name == "拓扑" for x in a.blocked)


def test_verdict_lists_what_to_fix_first():
    from openpnid.quality import assess
    d = pump_loop()
    d.place("GateValve", 250, 60, item_id="V-nameless")
    a = assess(d, profile="isolation")
    assert a.actions and a.actions[0].severity == "blocking"
    assert a.actions[0].ref == "V-nameless"
    assert a.actions[0].zone, "待办要说清在图上哪个区"
    assert a.to_dict()["actions"][0]["ref"] == "V-nameless"


# --- the web endpoints ------------------------------------------------------

def test_check_endpoint_returns_the_verdict():
    from openpnid.server import app
    with app.test_client() as c:
        data = c.get("/api/check").get_json()
    assert data["verdict"] in ("可用", "可用（有保留）", "不可用")
    assert [d["name"] for d in data["dimensions"]][:2] == ["符号", "拓扑"]
    for action in data["actions"]:
        assert set(action) >= {"severity", "detail", "ref", "zone"}


def test_import_endpoint_judges_the_file_it_just_read():
    """This drawing is sound DEXPI and still unfit for a permit.

    It used to block on 拓扑 as well, because the two off-page connectors
    were not read and the connections pointing at them fell through. Once
    they come in, the DEXPI profile has nothing left to object to — so the
    guard here is no longer the one-word verdict but the two profiles
    disagreeing, which is the check actually earning its keep.
    """
    if not HEX.exists():
        pytest.skip("没有 TrainingTestCases")
    from openpnid.server import app
    from openpnid.shapes import forget_runtime
    forget_runtime()
    try:
        with app.test_client() as c:
            with HEX.open("rb") as fh:
                res = c.post("/api/import", data={"file": (fh, HEX.name)},
                             content_type="multipart/form-data")
            assert res.status_code == 200

            dexpi = c.get("/api/check").get_json()
            assert dexpi["verdict"] == "可用"
            assert all(d["ok"] for d in dexpi["dimensions"]), dexpi["dimensions"]

            permit = c.get("/api/check?profile=isolation").get_json()
            assert permit["verdict"] == "不可用"
            assert [d["name"] for d in permit["dimensions"] if not d["ok"]] \
                == ["位号"]

            # every blocking finding must say which object, or it is unclickable
            assert all(a["ref"] for a in permit["actions"]
                       if a["severity"] == "blocking" and "连接" not in a["detail"])
            palette = c.get("/api/catalog").get_json()
            assert not any(p["key"] == "Chamber" for p in palette), \
                "导入的外来符号不该出现在可放置面板里"
            c.post("/api/demo/methanol")
    finally:
        forget_runtime()


def test_import_endpoint_rejects_rubbish():
    from openpnid.server import app
    import io
    with app.test_client() as c:
        res = c.post("/api/import",
                     data={"file": (io.BytesIO(b"not xml"), "x.xml")},
                     content_type="multipart/form-data")
        assert res.status_code == 400
        assert "读不了" in res.get_json()["error"]
        c.post("/api/demo/methanol")


# --- profiles ---------------------------------------------------------------

def test_the_two_profiles_disagree_on_the_same_drawing():
    """An untagged manual valve is valid DEXPI and useless for a permit.

    If both profiles ever agree on everything, one of them is not doing its
    job.
    """
    if not HEX.exists():
        pytest.skip("没有 TrainingTestCases")
    from openpnid.importer import load
    from openpnid.shapes import forget_runtime
    forget_runtime()
    try:
        d, rep = load(HEX)
        general = assess(d, rep, profile="dexpi")
        permit = assess(d, rep, profile="isolation")
        # Nothing wrong with it as a DEXPI file: every object is understood,
        # every connection resolves, and the one class DEXPI insists on
        # naming — equipment, and the off-page connectors, which carry a
        # connector number rather than a tag — is named.
        assert {x.name for x in general.blocked} == set()
        # And it still cannot support a permit: seven manual valves have no
        # tag, so no isolation list can name them.
        assert {x.name for x in permit.blocked} == {"位号"}
    finally:
        forget_runtime()


def test_the_default_profile_does_not_assume_a_use():
    """Whatever the file is for is the caller's business, not the tool's."""
    from openpnid.quality import DEFAULT_PROFILE
    assert DEFAULT_PROFILE == "dexpi"
    a = assess(pump_loop())
    assert "DEXPI" in a.question and "作业票" not in a.question


def test_the_verdict_says_which_profile_it_judged_by():
    a = assess(distillation(), profile="isolation")
    assert a.profile == "isolation"
    assert a.to_dict()["profile"] == "isolation"
    assert "isolation" in a.text()


# --- names DEXPI gives locally (dexpi profile warns, isolation blocks) ----------

def _shared_component_number():
    d = Drawing()
    d.place("GateValve", 100, 100, tag="C1", item_id="a")
    d.place("PipeTee", 160, 100, tag="C1", item_id="b")
    return d


def test_a_component_number_shared_across_segments_is_a_warning_as_dexpi():
    """The DEXPI 2.0.1 reference P&ID numbers components per segment: five C1s."""
    rep = tag_report(_shared_component_number(), "dexpi")
    assert rep.can_support_permit and rep.duplicates["C1"] == ["a", "b"]
    assert [i.severity for i in rep.issues if i.kind == "duplicate"] == ["major"]


def test_the_same_shared_number_still_blocks_an_isolation_plan():
    assert not tag_report(_shared_component_number(), "isolation").can_support_permit


def test_two_pieces_of_equipment_with_one_tag_block_even_as_dexpi():
    d = Drawing()
    d.place("Tank", 100, 100, tag="T-1", item_id="a")
    d.place("Tank", 200, 100, tag="T-1", item_id="b")
    assert not tag_report(d, "dexpi").can_support_permit


def test_an_unnumbered_off_page_connector_is_a_warning_as_dexpi_only():
    d = Drawing()
    d.place("Tank", 100, 100, tag="T-1", item_id="T-1")
    d.place("FlowInPipeOffPageConnector", 20, 100, item_id="in")
    rep = tag_report(d, "dexpi")
    assert rep.can_support_permit
    assert [(i.severity, i.kind) for i in rep.issues] == [("major", "unnumbered_connector")]
    assert not tag_report(d, "isolation").can_support_permit


def test_both_dexpi_reference_drawings_pass_as_dexpi():
    from openpnid.importer import load
    from openpnid.paths import C01, DEXPI_REFERENCE
    from openpnid.quality import assess
    for path in (DEXPI_REFERENCE, C01):
        d, report = load(path)
        assert assess(d, imported=report, profile="dexpi").verdict == "可用", path.name
        assert assess(d, imported=report, profile="isolation").verdict == "不可用", path.name
