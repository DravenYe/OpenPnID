"""Scoring recognition against what a person said."""
from openpnid import cad_truth
from openpnid.cad_truth import mark, score

VALVE = {"type": "valve", "at": [100.0, 100.0], "tag": None}
OTHER = {"type": "valve", "at": [200.0, 100.0], "tag": None}


def test_nothing_counts_until_somebody_has_looked():
    result = score([VALVE, OTHER], {})
    assert result["unchecked"] == 2 and result["total"]["precision"] is None
    assert not result["done"]


def test_right_false_and_missed_make_the_rates():
    truth = {}
    mark(truth, "right", VALVE["at"], "valve")
    mark(truth, "wrong", OTHER["at"], "valve")
    mark(truth, "add", [300.0, 100.0], "valve")
    total = score([VALVE, OTHER], truth)["total"]
    assert (total["right"], total["false"], total["missed"]) == (1, 1, 1)
    assert (total["precision"], total["recall"]) == (0.5, 0.5)


def test_one_valve_found_twice_is_one_right_and_one_false():
    truth = {}
    mark(truth, "right", VALVE["at"], "valve")
    twice = {"type": "valve", "at": [102.0, 100.0], "tag": None}
    total = score([VALVE, twice], truth)["total"]
    assert (total["right"], total["false"]) == (1, 1)


def test_the_wrong_type_in_the_right_place_is_not_right():
    truth = {}
    mark(truth, "right", VALVE["at"], "check")
    total = score([VALVE], truth)["total"]
    assert (total["right"], total["false"], total["missed"]) == (0, 1, 1)


def test_a_rule_that_finds_something_new_shows_up_as_unchecked():
    truth = {}
    mark(truth, "right", VALVE["at"], "valve")
    mark(truth, "add", [300.0, 100.0], "valve")
    truth["done"] = True
    assert score([VALVE], truth)["total"]["recall"] == 0.5
    result = score([VALVE, OTHER], truth)
    assert result["unchecked"] == 1 and not result["done"]


def test_saying_something_new_replaces_what_was_said():
    truth = {}
    mark(truth, "right", VALVE["at"], "valve")
    mark(truth, "wrong", VALVE["at"], "valve")
    assert not truth["marks"] and len(truth["rejected"]) == 1
    mark(truth, "clear", VALVE["at"])
    assert not truth["rejected"]


def test_loose_ends_and_tees_are_not_scored():
    class Item:
        def __init__(self, cls, tag=None, kind="piping_component"):
            self.dexpi_class, self.tag, self.kind = cls, tag, kind
    assert cad_truth.type_of(Item("PipeTee")) is None
    assert cad_truth.type_of(Item("FlowOutPipeOffPageConnector", "待确认-3")) is None
    assert cad_truth.type_of(Item("FlowOutPipeOffPageConnector", "至E-10010")) == "connector"
    assert cad_truth.type_of(Item("LineBlind")) == "blind"
    assert cad_truth.type_of(Item("StraightwayValve")) == "valve"
    assert cad_truth.type_of(Item("Tank", "T-1", "equipment")) == "equipment"
