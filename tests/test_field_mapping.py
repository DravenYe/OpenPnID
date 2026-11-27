"""D-14 收尾：数据表字段落到 DEXPI 标准属性（2026-11-24 定的口径）。

容积 → NominalCapacityVolume；转速 → DesignRotationalSpeed；功率 → 转动设备
DesignShaftPower、电机 NominalPower、加热器 / 燃烧器 / 透平 DesignPower（按类在模型里
声明的属性自动选）；能力 → DesignVolumeFlowRate（只收体积流量单位）；扬程 →
DesignPressureHead；整定压力 → SetPressureHigh，真空整定 → SetPressureLow。
类上没有、或者单位不对的值不硬塞，留通用属性并在导出报告里列出。
"""
import xml.etree.ElementTree as ET

import pytest

from openpnid import dexpi_model, dexpi_xml_write, importer, proteus
from openpnid.dexpi_attrs import field_property
from openpnid.model import Drawing


@pytest.mark.parametrize("field, cls, prop", [
    ("Volume", "Tank", "NominalCapacityVolume"),
    ("Volume", "PressureVessel", "NominalCapacityVolume"),
    ("Speed", "CentrifugalPump", "DesignRotationalSpeed"),
    ("Power", "CentrifugalPump", "DesignShaftPower"),
    ("Power", "CentrifugalCompressor", "DesignShaftPower"),
    ("Power", "AlternatingCurrentMotor", "NominalPower"),
    ("Power", "ElectricHeater", "DesignPower"),
    ("Power", "SteamTurbine", "DesignPower"),
    ("Capacity", "CentrifugalPump", "DesignVolumeFlowRate"),
    ("Head", "CentrifugalPump", "DesignPressureHead"),
    ("SetPressure", "SpringLoadedGlobeSafetyValve", "SetPressureHigh"),
    ("SetVacuum", "BreatherValve", "SetPressureLow"),
])
def test_each_field_goes_to_the_property_its_class_declares(field, cls, prop):
    assert field_property(field, cls) == prop


def test_a_class_without_the_property_keeps_the_field():
    assert field_property("Speed", "AlternatingCurrentMotor") is None      # DEXPI gives motors no speed
    assert field_property("Power", "AlternatingCurrentGenerator") is None


def sheet():
    d = Drawing()
    tank = d.place("Tank", 50, 50, "T-1")
    pump = d.place("CentrifugalPump", 150, 50, "P-1")
    psv = d.place("SpringLoadedGlobeSafetyValve", 100, 120, "PSV-1")
    motor = d.place("AlternatingCurrentMotor", 200, 50, "M-1")
    tank.attrs["Volume"] = "50 m3"
    pump.attrs.update(Capacity="30 m3/h", Head="45 m", Speed="2950 rpm", Power="15 kW")
    psv.attrs["SetPressure"] = "1.6 MPa"
    motor.attrs.update(Power="18.5 kW", Speed="2950 rpm")
    return d


def quantities(obj):
    out = {}
    for data in obj.findall("Data"):
        q = data.find("AggregatedDataValue")
        if q is not None and q.get("type", "").endswith("PhysicalQuantity"):
            out[data.get("property")] = (q.findtext("Data[@property='Value']/Double"),
                                         q.find("Data[@property='Unit']/DataReference").get("data").rsplit(".", 1)[-1])
    return out


def test_the_native_file_writes_standard_quantities(tmp_path):
    root, report = dexpi_xml_write.build(sheet())
    by_tag = {o.findtext("Data[@property='TagName']/String") or
              o.findtext("Data[@property='PipingComponentNumber']/String") or
              o.findtext("Data[@property='PositionNumber']/String"): o for o in root.iter("Object")}
    assert quantities(by_tag["T-1"])["NominalCapacityVolume"] == ("50.0", "MetreCubed")
    assert quantities(by_tag["P-1"]) == {
        "DesignVolumeFlowRate": ("30.0", "MetreCubedPerHour"), "DesignPressureHead": ("45.0", "Metre"),
        "DesignRotationalSpeed": ("2950.0", "ReciprocalMinute"), "DesignShaftPower": ("15.0", "Kilowatt")}
    assert quantities(by_tag["PSV-1"])["SetPressureHigh"] == ("1.6", "Megapascal")
    assert quantities(by_tag["M-1"])["NominalPower"] == ("18.5", "Kilowatt")
    assert "M-1.Speed（2950 rpm）" in report.dropped               # no speed on a motor in DEXPI
    path = dexpi_xml_write.write(sheet(), tmp_path / "x.xml")
    assert dexpi_model.errors(path) == []


def test_a_mass_flow_is_not_a_volume_flow():
    d = Drawing()
    d.place("CentrifugalPump", 0, 0, "P-1").attrs["Capacity"] = "20 t/h"
    _, report = dexpi_xml_write.build(d)
    assert "P-1.Capacity（20 t/h）" in report.dropped


def test_proteus_writes_them_like_the_vendor_files_and_both_read_back(tmp_path):
    xml = proteus.dumps(sheet())
    pump = next(e for e in ET.fromstring(xml).iter("Equipment") if e.get("ID") and
                any(g.get("Value") == "P-1" for g in e.iter("GenericAttribute")))
    typed = {g.get("Name"): (g.get("Value"), g.get("Units"), g.get("Format"))
             for g in pump.findall("GenericAttributes/GenericAttribute")}
    assert typed["DesignVolumeFlowRate"] == ("30", "MetreCubedPerHour", "double")
    assert "Capacity" not in typed                                  # not also as our own
    for path, text in ((tmp_path / "p.xml", xml), (tmp_path / "n.xml", dexpi_xml_write.dumps(sheet()))):
        path.write_text(text, encoding="utf-8")
        back = {i.tag: i for i in importer.load(path)[0].items}
        assert back["P-1"].attrs["Capacity"].startswith("30") and "MetreCubedPerHour" in back["P-1"].attrs["Capacity"]
        assert back["T-1"].attrs["Volume"].startswith("50")
        assert back["PSV-1"].attrs["SetPressure"].startswith("1.6")
        # and they go out again as the standard property
        again, _ = dexpi_xml_write.build(importer.load(path)[0])
        pumps = [o for o in again.iter("Object") if o.findtext("Data[@property='TagName']/String") == "P-1"]
        assert "DesignVolumeFlowRate" in quantities(pumps[0])


def test_a_new_pump_offers_the_fields():
    d = Drawing()
    assert {"Capacity", "Head", "Speed", "Power"} <= set(d.place("CentrifugalPump", 0, 0).attrs)
