"""改名为 OpenPnID 之后，旧名字 openPID 写的文件照样读。

自己的字段以前写在 Set="openPID" 里，读回仍是自己的字段，再写出时用新名字；
旧文件里已有的 PersistentID 命名空间原样保留，改写它等于声称是别的系统发的号。
"""
import xml.etree.ElementTree as ET

from openpnid import importer, proteus
from openpnid.demo import methanol_transfer
from openpnid.model import OPENPNID_CONTEXT


def test_new_objects_and_own_fields_use_the_new_name():
    xml = proteus.dumps(methanol_transfer())
    assert OPENPNID_CONTEXT == "OpenPnID"
    assert 'Set="OpenPnID"' in xml and 'Set="openPID"' not in xml
    assert 'Context="OpenPnID"' in xml


def test_a_file_written_under_the_old_name_still_reads(tmp_path):
    old = proteus.dumps(methanol_transfer()).replace('Set="OpenPnID"', 'Set="openPID"') \
                                            .replace('Context="OpenPnID"', 'Context="openPID"')
    path = tmp_path / "old.xml"
    path.write_text(old, encoding="utf-8")
    d, _ = importer.load(path)
    tank = next(i for i in d.items if i.tag == "T-101")
    assert tank.attrs.get("Service") and "Service" not in tank.attr_meta   # ours again
    again = proteus.dumps(d)
    sets = {b.get("Set") for b in ET.fromstring(again).iter("GenericAttributes")}
    assert "OpenPnID" in sets and "openPID" not in sets
    assert 'Context="openPID"' in again or d.persistent_context == "openPID"   # old ids kept
