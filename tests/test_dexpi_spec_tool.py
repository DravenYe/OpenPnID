"""The DEXPI specification lookup, which the DEXPI learning unit quotes from.

The specification is a local reference file, not in the repository, so these
tests skip where it is missing."""
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("dexpi_spec", ROOT / "tools" / "dexpi_spec.py")
tool = importlib.util.module_from_spec(spec)
sys.modules["dexpi_spec"] = tool
spec.loader.exec_module(tool)

pytestmark = pytest.mark.skipif(tool.find_pdf() is None, reason="the DEXPI specification PDF is a local file")


@pytest.fixture(scope="module")
def table():
    return tool.entries(tool.pages())


def test_a_class_is_not_run_together_with_the_next_one(table):
    """A page break between a heading and its "Overview" once merged GateValve with
    GlobeCheckValve, and the tool printed the next class's supertype and XML spelling."""
    text = tool.summarise(table["GateValve"])
    assert "）：OperatedValve" in text and "上级类（规范 Supertypes 一栏原文" in text
    assert 'Plant/Piping.GateValve"' in text and "GlobeCheckValve" not in text
    assert tool.summarise(table["GlobeCheckValve"]).count("CheckValve") >= 2


def test_headings_with_a_section_number_are_found(table):
    assert table["PersistentIdentifier"]["full"] == "Core::PersistentIdentifier"
    assert "persistent context-dependent identifier" in tool.summarise(table["PersistentIdentifier"])


def test_a_class_the_specification_gives_no_definition_says_so(table):
    assert "规范没有给文字定义" in tool.summarise(table["PipingNetworkSegment"])


def test_page_footers_do_not_leak_into_a_definition(table):
    assert "3.2. Plant" not in tool.summarise(table["SignalConveyingFunction"])
    assert "circular plate" in tool.summarise(table["PipeFlangeSpade"])


def test_every_class_our_symbols_use_is_in_the_specification(table):
    """The learning unit names these classes; the specification must know them all."""
    import json
    classes = {json.loads(p.read_text(encoding="utf-8")).get("dexpi_class")
               for p in (ROOT / "openpnid" / "symbols").glob("*.json") if not p.name.startswith("_")}
    missing = sorted(c for c in classes if c and c not in table)
    assert not missing, f"规范里切不出这些类：{missing}"


def test_the_whole_chain_is_given_apart_from_the_supertypes_column(table):
    """D-09: the Supertypes column lists the direct parent and the roles a class
    plays, which read like a chain and are not one; the chain comes from the model."""
    text = tool.summarise(table["GateValve"])
    assert "完整继承链" in text and "GateValve → OperatedValve → PipingComponent" in text
    assert "Core/" not in text


def test_a_property_can_be_looked_up(table):
    """D-08: `class TagName` found nothing, because TagName is a property."""
    texts = tool.pages()
    text = tool.summarise_attribute(texts, "TagName")
    assert "The tag number of the TaggedPlantItem" in text and "TaggedPlantItem" in text
    many = tool.summarise_attribute(texts, "PipingComponentNumber")
    assert "An identifier of the OperatedValve" in many and "第 340 页" in many
    assert "没有这个属性" in tool.summarise_attribute(texts, "NoSuchProperty")


def test_both_tools_read_the_same_pdf():
    """D-08: tools/spec_attrs.py looked for the PDF somewhere else."""
    import subprocess
    out = subprocess.run([sys.executable, str(ROOT / "tools" / "spec_attrs.py"), "--of", "LineBlind"],
                         capture_output=True, text=True, cwd=ROOT).stdout
    assert "PipingComponentNumber" in out and "继承自 PipeFitting" in out
