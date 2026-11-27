"""What every learning unit must do, whoever wrote it. Runs over the whole catalogue,
so a new unit is checked without editing this file."""
import re

import pytest

from learn import units

ALL = [u["id"] for u in units.catalog()]


@pytest.mark.parametrize("uid", ALL)
def test_every_unit_offers_the_answer_once_with_an_unsure_choice(uid):
    unit = units.unit(uid)
    for it in unit["items"]:
        keys = [o["key"] for o in (it.get("options") or unit["options"])]
        assert keys.count(it["answer"]) == 1 and units.UNSURE in keys and len(set(keys)) == len(keys), it["id"]


@pytest.mark.parametrize("uid", ALL)
def test_every_unit_names_registered_knowledge_points_and_is_marked_unreviewed(uid):
    unit = units.unit(uid)
    assert unit["review"] == "unreviewed"
    assert len(unit["concepts"]) == 3
    for it in unit["items"]:
        assert it["concepts"] and set(it["concepts"]) <= set(units.CONCEPTS), it["id"]
        assert it["why"] and it["kind"] in unit["kinds"], it["id"]


@pytest.mark.parametrize("uid", ALL)
def test_every_unit_hands_the_page_no_answers(uid):
    page = units.public(uid)
    for it in page["items"]:
        assert set(it) <= {"id", "options", "question", "given"}      # question: 本题自己的题干，不含答案
        for o in it.get("options", []):
            assert set(o) == {"key", "label"}


@pytest.mark.parametrize("uid", ALL)
def test_every_picture_has_a_ring_and_is_big_enough_to_read(uid):
    """The page shows a picture in a box about 760 x 330 pixels. Below about 1.4 px per mm
    the labels on the drawing come out under 4 px and cannot be read."""
    for it in units.unit(uid)["items"]:
        assert 'stroke="#d81e2c"' in it["svg"], it["id"]
        w, h = map(float, re.search(r'viewBox="[\d.\-]+ [\d.\-]+ ([\d.]+) ([\d.]+)"', it["svg"]).groups())
        assert min(760 / w, 330 / h) >= 1.4, (it["id"], w, h)
        # the ring's centre lies inside the window: a ring cut off at the edge points at nothing
        x0, y0 = map(float, re.search(r'viewBox="([\d.\-]+) ([\d.\-]+)', it["svg"]).groups())
        ring = re.findall(r'<(?:circle|ellipse) cx="([\d.\-]+)" cy="([\d.\-]+)"[^>]*stroke="#d81e2c"', it["svg"])[-1]
        cx, cy = map(float, ring)
        assert x0 < cx < x0 + w and y0 < cy < y0 + h, (it["id"], cx, cy, x0, y0, w, h)


def test_the_catalogue_follows_the_three_stages_in_order():
    order = [u["id"] for u in units.catalog() if u["track"] == "pid"]
    stage_one = ["connect", "symbols", "equipment", "fittings", "linenumbers"]
    stage_two = ["titleblock", "flow", "loops", "protect", "offpage", "wholesheet"]
    stage_three = ["categories", "baseline", "keypoints", "compare"]
    assert order == stage_one + stage_two + stage_three


@pytest.mark.parametrize("uid", [u for u in ALL if units.unit(u).get("track", "pid") == "pid"])
def test_every_paragraph_the_page_shows_is_one_dictionary_entry(uid):
    """The page shows each line of an explanation as one node and looks it up whole in the
    dictionary (openpnid/web/i18n.js). A paragraph glued together from pieces is not in the
    dictionary and comes out in Chinese, or as broken English, so it fails here."""
    import learn_phrase
    exact, patterns = learn_phrase.load()
    unit = units.unit(uid)
    texts = [unit["question"], unit["takeaway"], unit["allright"]] + [c["body"] for c in unit["concepts"]]
    for it in unit["items"]:
        texts.append(it["why"])
        texts += [o["label"] for o in (it.get("options") or unit["options"])]
    for text in texts:
        for para in text.split("\n"):
            assert not para.strip() or learn_phrase.found(para, exact, patterns), (uid, para[:60])
