"""A pipe's engineering data: read from DEXPI, edited, written back as DEXPI.

The failure this guards against is quiet. A field that shows on our sheet
and never reaches the file looks filled in and is not, and nothing warns
anybody until the receiving system has none of it.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from openpnid import dexpi_attrs as da
from openpnid.model import Drawing
from openpnid.proteus import dumps


def _line() -> Drawing:
    d = Drawing(width=841, height=594)
    d.place("StorageTank", 120, 400, tag="T-101", item_id="T-1")
    d.place("CentrifugalPump", 400, 400, tag="P-101", item_id="P-1")
    d.connect("T-1", "out", "P-1", "suction", line_number="PL-2007-A",
              fluid_code="N2", dn="50", piping_class="SS316")
    return d


def _named(root, name):
    return [g.get("Value") for g in root.iter("GenericAttribute")
            if g.get("Name") == name]


# --- the mapping is the specification's, not a guess ------------------------

def test_every_mapped_attribute_exists_in_dexpi_2_0():
    for field, attribute in da.LINE_FIELDS.items():
        assert attribute in da.ATTRS, f"{field} 映射到规范里没有的属性 {attribute}"


def test_every_mapped_attribute_is_declared_on_the_class_we_write_it_to():
    """Not merely a real DEXPI attribute — one DEXPI puts on *this* class.

    `MaterialOfConstructionCode` is a real attribute and belongs to a
    Chamber; writing it on a PipingNetworkSegment would validate and be
    wrong, which is why `Pipe.material` is not mapped.
    """
    for attribute in da.LINE_FIELDS.values():
        assert "PipingNetworkSystem" in da.owners(attribute), attribute
    for attribute in da.SEGMENT_FIELDS.values():
        assert "PipingNetworkSegment" in da.owners(attribute), attribute


def test_the_fields_we_kept_to_ourselves_really_have_no_dexpi_home():
    """If DEXPI ever gains one, this fails and the field should be mapped."""
    segment = {a for a, rec in da.ATTRS.items()
               if "PipingNetworkSegment" in rec["owners"]}
    for field, guess in (("material", "MaterialOfConstructionCode"),
                         ("design_p", "UpperLimitDesignPressure"),
                         ("design_t", "UpperLimitDesignTemperature")):
        assert guess not in segment, f"{field} 现在有 DEXPI 归宿了，该映射过去"


def test_the_proteus_name_is_the_uri_not_our_spelling():
    assert (da.proteus_name("PipingClassCode")
            == "PipingClassCodeAssignmentClass")
    # an enumeration-typed property ends differently, and the difference is
    # the specification's, not a convention we invented
    assert da.proteus_name("HeatTracingType") == "HeatTracingTypeSpecialization"


# --- what actually lands in the file ----------------------------------------

def test_a_piping_class_set_on_a_new_line_reaches_the_file():
    root = ET.fromstring(dumps(_line()))
    assert _named(root, "PipingClassCodeAssignmentClass") == ["SS316", "SS316"]
    uri = next(g.get("AttributeURI") for g in root.iter("GenericAttribute")
               if g.get("Name") == "PipingClassCodeAssignmentClass")
    assert uri == da.uri("PipingClassCode")


def test_our_own_pipe_fields_do_not_pose_as_dexpi_attributes():
    d = _line()
    d.update_pipe(d.pipes[0].id, design_p="1.6 MPa", material="304")
    root = ET.fromstring(dumps(d))
    box = next(b for b in root.iter("GenericAttributes")
               if any(g.get("Name") == "design_p" for g in b))
    assert box.get("Set") == "OpenPnID"
    assert not _named(root, "UpperLimitDesignPressure")


def test_insulation_set_by_hand_draws_a_band_and_reaches_the_file():
    from openpnid.layout import pipe_marks

    d = _line()
    assert not any(m.kind == "insulation"
                   for marks in pipe_marks(d).values() for m in marks)
    d.update_pipe(d.pipes[0].id, insulation="Q")
    assert any(m.kind == "insulation"
               for marks in pipe_marks(d).values() for m in marks)
    root = ET.fromstring(dumps(d))
    assert _named(root, "InsulationTypeAssignmentClass") == ["Q", "Q"]


def test_a_field_left_empty_writes_no_dexpi_attribute():
    """A DEXPI attribute written with an empty value asserts that the
    standard attribute was considered and left blank. We have not considered
    it, so it is absent instead.

    OpenPnID's own set is a different matter: the blank datasheet fields are
    the form, and they stay.
    """
    root = ET.fromstring(dumps(_line()))
    assert not _named(root, "InsulationTypeAssignmentClass")
    blank_dexpi = [g.get("Name") for box in root.iter("GenericAttributes")
                   if box.get("Set") == "DexpiAttributes"
                   for g in box if not (g.get("Value") or "")]
    assert not blank_dexpi, blank_dexpi


# --- the card the page draws ------------------------------------------------

def test_the_pipe_card_offers_every_field_and_says_what_is_shared():
    d = _line()
    d.connect("T-1", "in", "P-1", "discharge", line_number="PL-2007-A")
    card = d.pipe_card(d.pipes[0].id)
    assert [f["key"] for f in card["fields"]] == [
        k for k, _ in Drawing.PIPE_FIELDS]
    assert card["fields"][0]["value"] == "PL-2007-A"
    assert card["siblings"] == [d.pipes[1].id], "同线号的另一段没认出来"
    assert card["routed"] == "自动"


def test_the_pipe_card_refuses_an_id_that_is_not_a_pipe():
    d = _line()
    with pytest.raises(KeyError):
        d.pipe_card("T-1")


def test_the_card_and_the_endpoint_agree():
    from openpnid.server import app

    d = _line()
    with app.test_client() as c:
        c.post("/api/demo/methanol")
        pid = c.get("/api/drawing").get_json()["pipes"][0]["id"]
        card = c.get(f"/api/pipe/{pid}").get_json()
        assert card["kind"] == "pipe"
        assert c.post(f"/api/pipe/{pid}", json={"piping_class": "CS150"}
                      ).status_code == 200
        assert [f["value"] for f in c.get(f"/api/pipe/{pid}").get_json()["fields"]
                if f["key"] == "piping_class"] == ["CS150"]
        assert c.get("/api/pipe/nope").status_code == 404


# --- the table itself -------------------------------------------------------

def test_the_cached_attribute_table_matches_the_specification():
    """The cache is committed so nothing needs the 900-page PDF. This is the
    check that it still says what the PDF says."""
    import sys
    from pathlib import Path

    pdf = Path(__file__).resolve().parent.parent / "DEXPI 2.0.1" \
        / "DEXPI_Specification_2.0.1.pdf"
    if not pdf.exists():
        pytest.skip("没有规范 PDF")
    try:
        import fitz  # noqa: F401
    except ImportError:
        pytest.skip("没有 PyMuPDF")
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    import spec_attrs

    fresh = spec_attrs.extract()
    for attribute in set(da.LINE_FIELDS.values()):
        assert fresh[attribute]["uri"] == da.uri(attribute), attribute
        assert set(da.owners(attribute)) == set(fresh[attribute]["owners"])


def test_the_hand_written_rdl_constants_agree_with_the_specification():
    """`catalog.RDL` predates the extraction. Where the two overlap they must
    say the same thing, or the file says one URI in one place and another
    somewhere else."""
    from openpnid.catalog import RDL

    for key, attribute in (("LineNumber", "LineNumber"),
                           ("FluidCode", "FluidCode"),
                           ("TagName", "TagName"),
                           ("NominalDiameter",
                            "NominalDiameterNumericalValueRepresentation")):
        assert RDL[key] == da.uri(attribute), key


def test_no_attribute_we_map_needs_a_name_we_cannot_derive():
    """DEXPI maps 93 of its attributes onto POSC Caesar `RDS…` ids, whose
    Proteus name is not derivable and which writers spell differently. None
    of ours may be one of those."""
    for attribute in set(da.LINE_FIELDS.values()):
        assert da.uri(attribute).startswith(da.SANDBOX), attribute
