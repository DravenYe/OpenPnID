"""Stage one and two units beyond the first four: fittings, line numbers, title block,
following the flow, protection, off-page connectors. Each answer is re-derived here by a
route other than the one that built it."""
import math
import re

import pytest

from learn import units
from openpnid import demo
from openpnid.layout import pipe_marks
from openpnid.svg import dumps

D = demo.distillation()
TAG = {i.id: i.tag or i.id for i in D.items}
BY_TAG = {i.tag: i for i in D.items if i.tag}
DESCRIPTION = demo.distillation.__doc__
NEW = ("fittings", "linenumbers", "titleblock", "flow", "protect", "offpage")


def items(uid):
    return units.unit(uid)["items"]


@pytest.mark.parametrize("uid", NEW)
def test_reading_units_options_hold_the_answer_once_and_concepts_are_registered(uid):
    for it in items(uid):
        keys = [o["key"] for o in it["options"]]
        assert keys.count(it["answer"]) == 1 and units.UNSURE in keys and len(set(keys)) == len(keys), it["id"]
        assert it["concepts"] and set(it["concepts"]) <= set(units.CONCEPTS), it["id"]
        assert 'stroke="#d81e2c"' in it["svg"]
    page = units.public(uid)
    assert page["review"] == "unreviewed"
    for it in page["items"]:
        assert set(it) <= {"id", "options"}


@pytest.mark.parametrize("uid", NEW)
def test_reading_units_do_not_always_put_the_answer_first(uid):
    spots = {[o["key"] for o in it["options"]].index(it["answer"]) for it in items(uid)}
    assert len(spots) > 1


def test_fittings_shape_answers_follow_the_class_and_shape_pictures_hide_the_tag():
    cls = {"strainer": "Strainer", "trap": "SteamTrap", "orifice": "FlowMeasuringElement"}
    for it in items("fittings"):
        if it["kind"] == "order":
            continue
        assert BY_TAG[it["tag"]].dexpi_class == cls[it["answer"]]
        assert "<style>text{display:none}</style>" in it["svg"]


def test_fittings_order_answer_is_the_end_the_arrow_points_at():
    """By geometry: the route end lying in the arrow's direction from the mark."""
    for it in items("fittings"):
        if it["kind"] != "order":
            continue
        pipe = next(p for p in D.pipes if p.line_number == it["tag"])
        mark = next(m for m in pipe_marks(D)[pipe.id] if m.kind == "flow")
        assert (mark.x, mark.y) == tuple(it["at"])
        ux, uy = math.cos(math.radians(mark.angle)), math.sin(math.radians(mark.angle))
        route = D.route(pipe)
        ahead = max((route[0], route[-1]), key=lambda p: (p[0] - mark.x) * ux + (p[1] - mark.y) * uy)
        owner = pipe.to_item if ahead == route[-1] else pipe.from_item
        assert TAG[owner] == it["answer"]


def test_linenumber_answers_are_read_off_the_printed_label():
    svg = dumps(D)
    printed = re.findall(r">([A-Z]{2})-(\d{4})-DN(\d+)<", svg)
    for it in items("linenumbers"):
        x, y = it["at"]
        if it["kind"] in ("fluid", "dn", "part"):
            near = [m for m in re.finditer(r'<text x="([\d.]+)" y="([\d.]+)"[^>]*>([A-Z]{2})-(\d{4})-DN(\d+)<', svg)
                    if abs(float(m.group(2)) - (D.height - y)) < 2 and abs(float(m.group(1)) - x) < 20]
            assert len(near) == 1, it["id"]
            fluid, dn = near[0].group(3), near[0].group(5)
            assert it["answer"] == {"fluid": fluid, "dn": dn, "part": "dn"}[it["kind"]], it["id"]
        else:                                  # the unlabelled stretch: its line is printed once, upstream
            assert sum(1 for f, n, _ in printed if f"{f}-{n}" == it["answer"]) == 1


def test_titleblock_answers_are_the_text_under_the_ring():
    svg = dumps(D)
    tb = D.title_block
    for it in items("titleblock"):
        want = {"drawing_no": tb.drawing_no, "revision": tb.revision, "title": tb.title, "sheet": tb.sheet}[it["kind"]]
        assert f">{want}<" in svg
        if it["kind"] != "sheet":
            assert it["answer"] == want
        else:
            n, total = want.split("/")
            assert it["answer"] == "one" and n == total == "1"


def test_flow_answers_agree_with_the_sample_process_description():
    """The description (the sample's docstring) names the equipment in the order the material meets it."""
    for it in items("flow"):
        for found in it["found"]:
            if found.startswith(("to-", "from-")):
                assert "界区" in DESCRIPTION and found.startswith("to-PROD")
            else:
                named = found if found in DESCRIPTION else found[:-1] + "A/B"     # 描述里写作 P-201A/B
                assert named in DESCRIPTION, found
                if it["start"] in DESCRIPTION:
                    assert DESCRIPTION.index(it["start"]) < DESCRIPTION.index(named), (it["start"], found)


def test_protect_answers_agree_with_the_description_and_the_classes():
    by_kind = {it["kind"]: it for it in items("protect")}
    assert "塔顶设弹簧式安全阀 PSV-201，泄放至火炬总管" in DESCRIPTION
    assert BY_TAG[by_kind["relief_up"]["answer"]].dexpi_class == "ProcessColumn"
    assert "FLARE" in by_kind["relief_down"]["answer"]
    assert BY_TAG["CV-201A"].dexpi_class.endswith("CheckValve") and by_kind["check"]["answer"] == "backflow"
    assert BY_TAG["SB-201"].dexpi_class == "LineBlind" and by_kind["blind"]["answer"] == "isolate"


def test_offpage_direction_follows_which_end_of_the_pipe_the_connector_is():
    for it in items("offpage"):
        if it["kind"] != "direction":
            continue
        obj = next(i for i in D.items if (i.x, i.y) == tuple(it["at"]) and i.kind == "off_page")
        starts = any(p.from_item == obj.id for p in D.pipes)
        assert it["answer"] == ("in" if starts else "out")


def test_offpage_pairing_by_name_without_the_package_matcher():
    sheets = demo.two_sheet_unit().sheets
    tags = {(s.drawing_no, i.tag) for s in sheets for i in s.items if i.kind == "off_page"}
    for it in items("offpage"):
        if it["kind"] != "pairing":
            continue
        no, tag = next((s.drawing_no, i.tag) for s in sheets for i in s.items
                       if i.kind == "off_page" and (i.x, i.y) == tuple(it["at"]) and
                       f">{i.tag}<" in it["svg"])
        name = tag.split("-", 1)[1]
        mate = ("from-" if tag.startswith("to-") else "to-") + name
        across = [(n, t) for n, t in tags if t == mate and n != no]
        assert it["answer"] == (f"{across[0][0]}:{across[0][1]}" if across else "limit")
