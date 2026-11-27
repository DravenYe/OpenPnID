"""D-14：Proteus 导出里，换热器每个腔室的设计条件写在那个腔室上。

写法照官方测试用例里厂商文件的 Chamber：属性自己的名字和 URI，压力、温度是带单位的
double，材料是 MaterialOfConstructionCodeAssignmentClass。不是“数 + 单位”的值
（如“常压”）放不进标准属性，留在 OpenPnID 自己的属性集里。
"""
import xml.etree.ElementTree as ET

import pytest

from openpnid import importer, proteus, validate
from openpnid.demo import methanol_transfer


@pytest.fixture
def exported(tmp_path):
    d = methanol_transfer()
    d.update_item("E-101", attrs={"DesignP@tube": "1.6 MPa", "DesignT@tube": "80 ℃",
                                  "DesignP@shell": "常压", "Material@shell": "16MnR"})
    path = tmp_path / "x.xml"
    path.write_text(proteus.dumps(d), encoding="utf-8")
    return path


def chamber_attrs(path):
    out = {}
    for ch in ET.parse(path).getroot().iter("Equipment"):
        if ch.get("ComponentClass") == "Chamber":
            attrs = {g.get("Name"): g for g in ch.iter("GenericAttribute")}
            out[attrs["SubTagNameAssignmentClass"].get("Value")] = attrs
    return out


def test_each_chamber_carries_its_own_values(exported):
    chambers = chamber_attrs(exported)
    tube, shell = chambers["tube"], chambers["shell"]
    p = tube["UpperLimitDesignPressure"]
    assert (p.get("Value"), p.get("Units"), p.get("Format")) == ("1.6", "Megapascal", "double")
    assert tube["UpperLimitDesignTemperature"].get("Units") == "DegreeCelsius"
    assert shell["MaterialOfConstructionCodeAssignmentClass"].get("Value") == "16MnR"
    assert "UpperLimitDesignPressure" not in shell          # "常压" is not a quantity
    assert shell["DesignP@shell"].get("Value") == "常压"     # kept, in OpenPnID's set
    root = ET.parse(exported).getroot()
    e101 = next(e for e in root.iter("Equipment") if e.get("ID") == "E-101")
    own = [g.get("Name") for g in e101.findall("GenericAttributes/GenericAttribute")]
    assert not [n for n in own if "@" in n]                 # not also on the exchanger


@pytest.mark.skipif(not validate.available(), reason="没有 XSD 校验器")
def test_it_satisfies_the_schema(exported):
    assert validate.errors(exported) == []


def test_the_values_survive_reading_back(exported):
    """They come back on the chamber objects, as attributes of the file."""
    d, _ = importer.load(exported)
    chambers = [i for i in d.items if i.dexpi_class == "Chamber"]
    found = {k: v for c in chambers for k, v in c.attrs.items()}
    assert found["UpperLimitDesignPressure"] == "1.6"
    assert found["MaterialOfConstructionCodeAssignmentClass"] == "16MnR"
