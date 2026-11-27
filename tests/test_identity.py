"""An object keeps one identity across revisions, and never shares it.

Isolation plans point at objects through these. A plan that follows a stale
reference to the wrong valve does so silently, which is why the tests here are
about what survives an edit, not about the field being present.
"""
import xml.etree.ElementTree as ET

import pytest

from openpnid import proteus
from openpnid.demo import methanol_transfer
from openpnid.importer import load
from openpnid.model import OPENPNID_CONTEXT, Drawing
from test_import import FILES


def _written(path) -> list[tuple[str, str]]:
    return [(p.get("Identifier"), p.get("Context"))
            for p in ET.parse(path).getroot().iter("PersistentID")]


def _revise(drawing: Drawing, tmp_path, name: str) -> Drawing:
    """Out to a file and back, the way a drawing moves between revisions."""
    return load(proteus.write(drawing, tmp_path / name))[0]


def test_everything_drawn_here_has_an_identity_in_our_namespace(tmp_path):
    d = methanol_transfer()
    assert all(i.persistent_id for i in d.items)
    assert all(p.persistent_id for p in d.pipes)
    assert all(b.persistent_id for b in d.bubbles)

    written = _written(proteus.write(d, tmp_path / "ours.xml"))
    assert written
    assert {c for _, c in written} == {OPENPNID_CONTEXT}


def test_no_two_objects_share_an_identity():
    d = methanol_transfer()
    ids = ([i.persistent_id for i in d.items]
           + [p.persistent_id for p in d.pipes]
           + [b.persistent_id for b in d.bubbles]
           + [p.persistent_id for i in d.items for p in i.ports
              if p.persistent_id])
    assert len(ids) == len(set(ids))


def test_identity_survives_a_revision(tmp_path):
    d = methanol_transfer()
    back = _revise(d, tmp_path, "rev1.xml")

    # Going by what was drawn, not by what came back: a heat exchanger's
    # chambers become objects of their own on import, and those have no
    # identity to compare.
    assert all(back.get(i.id).persistent_id == i.persistent_id for i in d.items)
    assert ({p.persistent_id for p in back.pipes}
            == {p.persistent_id for p in d.pipes})
    assert ({b.persistent_id for b in back.bubbles}
            == {b.persistent_id for b in d.bubbles})
    nozzles = [(i.id, p.nozzle_id, p.persistent_id)
               for i in d.items for p in i.ports if p.persistent_id]
    assert nozzles
    for item_id, nozzle_id, identity in nozzles:
        port = next(p for p in back.get(item_id).ports
                    if p.nozzle_id == nozzle_id)
        assert port.persistent_id == identity


def test_identity_survives_undo_snapshots():
    d = methanol_transfer()
    back = Drawing.from_dict(d.to_dict())
    assert ([(i.persistent_id, i.persistent_context) for i in back.items]
            == [(i.persistent_id, i.persistent_context) for i in d.items])
    assert ([(p.persistent_id, p.persistent_context) for p in back.pipes]
            == [(p.persistent_id, p.persistent_context) for p in d.pipes])


def test_an_edit_does_not_change_who_an_object_is(tmp_path):
    d = Drawing()
    valve = d.place("BallValve", 100, 100, tag="V-1")
    identity = valve.persistent_id

    d.move(valve.id, 150, 120)
    d.update_item(valve.id, tag="V-1A")
    back = _revise(d, tmp_path, "edited.xml")

    assert back.get(valve.id).persistent_id == identity


def test_a_reused_sequence_number_is_a_different_object():
    """Delete the newest valve and reload: the sequence hands its `id` out
    again. The new valve must not inherit the old one's identity."""
    d = Drawing()
    old = d.place("BallValve", 100, 100)
    d.remove(old.id)
    d = Drawing.from_dict(d.to_dict())
    new = d.place("BallValve", 100, 100)

    assert new.id == old.id, "前提不成立：序号没有被复用"
    assert new.persistent_id != old.persistent_id


@pytest.mark.parametrize("name", ["vendor-a-4.0", "vendor-b-4.0"])
def test_adding_to_a_vendor_drawing_stays_out_of_its_namespace(name, tmp_path):
    path = FILES[name][0]
    if not path.exists():
        pytest.skip("缺样本")
    drawing, rep = load(path)
    added = drawing.place("BallValve", 50, 50, tag="V-NEW")

    out = proteus.write(drawing, tmp_path / "added.xml")
    written = dict(_written(out))

    assert written[added.persistent_id] == OPENPNID_CONTEXT
    source = {p.get("Identifier")
              for p in ET.parse(path).getroot().iter("PersistentID")}
    assert all(written[i] == rep.persistent_context
               for i in source if i in written)


@pytest.mark.parametrize("name", ["vendor-a-4.0", "vendor-b-4.0"])
def test_a_mixed_file_keeps_each_namespace_through_a_second_round(name, tmp_path):
    path = FILES[name][0]
    if not path.exists():
        pytest.skip("缺样本")
    drawing, rep = load(path)
    drawing.place("BallValve", 50, 50, tag="V-NEW")

    first = _written(proteus.write(drawing, tmp_path / "one.xml"))
    again, _ = load(tmp_path / "one.xml")
    second = _written(proteus.write(again, tmp_path / "two.xml"))

    assert sorted(first) == sorted(second)
    assert {c for _, c in second} == {rep.persistent_context, OPENPNID_CONTEXT}


def test_an_imported_object_without_an_identity_is_not_given_a_guessed_one(tmp_path):
    """Its `ID` is not stable across the sender's exports, so an identifier
    derived from it would claim a continuity nobody has checked."""
    d = Drawing()
    d.place("BallValve", 100, 100)
    d.items[0].persistent_id = d.items[0].persistent_context = None
    back = _revise(d, tmp_path, "none.xml")
    assert back.items[0].persistent_id is None
