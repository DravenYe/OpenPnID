"""方案跨图纸改版时靠什么认对象。

`proteus_id` 只在单个文件内唯一。这里的用例都在回答同一件事：图改了一版之后，
方案是认对了对象，还是报失效——不能是静默地认错。
"""
import xml.etree.ElementTree as ET

import pytest

from eip.dexpi_io import load_drawing
from eip.plan import Plan, Point
from eip.rules import load_rules
from eip.topology import Topology
from eip import SAMPLE_C01

XML = str(SAMPLE_C01)


@pytest.fixture(scope="module")
def rules():
    return load_rules("eip/rules/hsg253.json")


def stamp(dst, identities: dict[str, str]):
    """写一份 C01，给指定 Proteus ID 的元素盖上 PersistentID。"""
    tree = ET.parse(XML)
    for el in tree.getroot().iter():
        ident = identities.get(el.get("ID"))
        if ident:
            ET.SubElement(el, "PersistentID", Identifier=ident, Context="test")
    tree.write(dst, encoding="utf-8", xml_declaration=True)
    return dst


def topo_of(path, rules):
    return Topology(load_drawing(path, "C01"), rules)


def everything(path=XML) -> dict[str, str]:
    """C01 里所有带坐标的对象，各发一个标识。"""
    return {el.get("ID"): f"id-{el.get('ID')}"
            for el in ET.parse(path).getroot().iter()
            if el.get("ID") and el.find("Position") is not None}


@pytest.fixture
def saved(tmp_path, rules):
    """在带标识的 C01 上做一份方案：一台泵，一个落在阀上的隔离点。"""
    ids = everything()
    topo = topo_of(stamp(tmp_path / "rev1.xml", ids), rules)
    pump = next(u for u, n in topo.nodes.items() if "Pump" in n.dexpi_class)
    valve = topo.nodes[min(topo.isolatable_nodes())]
    method = next(m["id"] for m in rules.methods
                  if m.get("cuts") == "node")

    plan = Plan(topo, rules, [pump])
    plan.add_point(Point(
        point_id="T-01", method=method, origin="manual",
        component_type=valve.dexpi_class, node_uuid=valve.uuid,
        proteus_id=valve.proteus_id, stable_id=valve.stable_id,
        tag=valve.tag, drawing_no=valve.drawing_no))
    return ids, plan.save(tmp_path / "plan.json"), valve.proteus_id


def point_of(plan):
    return next(p for p in plan.points if p.point_id == "T-01")


def blocking(plan, kind):
    return [w for w in plan.load_warnings
            if w["kind"] == kind and w["severity"] == "blocking"]


def test_the_plan_file_records_the_stable_id(saved):
    import json
    ids, path, pid = saved
    data = json.loads(path.read_text(encoding="utf-8"))
    refs = [p["ref"] for p in data["isolation_points"]]
    assert any(r["stable_id"] == f"test:{ids[pid]}" for r in refs)
    assert all(o["stable_id"] for o in data["scope"]["target_objects"])


def test_same_identity_under_a_different_local_id_is_still_found(saved, tmp_path, rules):
    """本地 ID 换了、标识没换：方案要跟着标识走。"""
    ids, path, pid = saved
    other = next(k for k in ids if k != pid and "Valve" in k)
    swapped = dict(ids)
    swapped[pid], swapped[other] = ids[other], ids[pid]
    topo = topo_of(stamp(tmp_path / "rev2.xml", swapped), rules)

    point = point_of(Plan.load(path, topo, rules))
    assert topo.nodes[point.node_uuid].proteus_id == other


def test_a_local_id_taken_over_by_another_object_is_not_followed(saved, tmp_path, rules):
    """这是最危险的情况：同一个 ID 还在，但已经是另一个对象了。"""
    ids, path, pid = saved
    replaced = dict(ids)
    replaced[pid] = "someone-else"
    topo = topo_of(stamp(tmp_path / "rev2.xml", replaced), rules)

    plan = Plan.load(path, topo, rules)
    point = point_of(plan)
    assert point.node_uuid is None
    assert point.ref_unresolved
    assert blocking(plan, "reference_unresolved")


def test_a_plan_from_before_stable_ids_still_loads_by_local_id(saved, tmp_path, rules):
    import json
    ids, path, pid = saved
    data = json.loads(path.read_text(encoding="utf-8"))
    for obj in data["scope"]["target_objects"]:
        obj.pop("stable_id")
    for item in data["isolation_points"]:
        for key in ("stable_id", "extra_stable_ids", "edge_stable"):
            item["ref"].pop(key)
    old = tmp_path / "old-plan.json"
    old.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    plan = Plan.load(old, topo_of(stamp(tmp_path / "same.xml", ids), rules), rules)
    assert not blocking(plan, "reference_unresolved")
    assert point_of(plan).node_uuid


def test_an_identifier_on_two_objects_settles_nothing(saved, tmp_path, rules):
    """同一个标识盖在两个元素上，它就不能确定是哪一个。"""
    ids, path, pid = saved
    other = next(k for k in ids if k != pid)
    shared = dict(ids)
    shared[other] = ids[pid]
    topo = topo_of(stamp(tmp_path / "rev2.xml", shared), rules)

    plan = Plan.load(path, topo, rules)
    assert point_of(plan).node_uuid is None


def test_part_of_the_scope_going_missing_is_reported(saved, tmp_path, rules):
    import json
    ids, path, pid = saved
    data = json.loads(path.read_text(encoding="utf-8"))
    data["scope"]["target_objects"].append(
        {"stable_id": "test:gone", "proteus_id": "gone", "tag": "P-GONE"})
    wider = tmp_path / "wider.json"
    wider.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    plan = Plan.load(wider, topo_of(stamp(tmp_path / "same.xml", ids), rules), rules)
    lost = blocking(plan, "scope_unresolved")
    assert lost and "P-GONE" in lost[0]["detail"]


# -- 改版核对：只点名真正变了的 ---------------------------------------------

def rewrite(src, dst, change):
    """照着 src 写一份新版，对每个元素调一次 change(el)。"""
    tree = ET.parse(src)
    for el in tree.getroot().iter():
        change(el)
    tree.write(dst, encoding="utf-8", xml_declaration=True)
    return dst


def drawing_warnings(plan):
    return [w for w in plan.load_warnings if w["kind"] == "drawing_changed"]


def test_the_plan_file_records_what_it_rests_on(saved):
    import json
    ids, path, pid = saved
    basis = json.loads(path.read_text(encoding="utf-8"))["drawing_basis"]
    assert basis["complete"], basis["incomplete_because"]
    assert f"test:{ids[pid]}" in basis["objects"]


def test_a_change_elsewhere_is_a_warning_not_a_block(saved, tmp_path, rules):
    """只挪了位置：哈希变了，方案依据的对象和连接都没变。"""
    ids, path, pid = saved
    rev1 = stamp(tmp_path / "rev1.xml", ids)

    def shift(el):
        loc = el.find("Position/Location")
        if loc is not None:
            loc.set("X", str(float(loc.get("X")) + 5))
    plan = Plan.load(path, topo_of(rewrite(rev1, tmp_path / "rev2.xml", shift),
                                   rules), rules)
    [warning] = drawing_warnings(plan)
    assert warning["severity"] == "warning"
    assert "都没变" in warning["detail"]
    assert not [w for w in plan.load_warnings if w["severity"] == "blocking"]


def test_a_changed_valve_names_itself_and_its_point(saved, tmp_path, rules):
    ids, path, pid = saved
    rev1 = stamp(tmp_path / "rev1.xml", ids)

    def regrade(el):
        if el.get("ID") == pid:
            el.set("ComponentClass", "GlobeValve")
    plan = Plan.load(path, topo_of(rewrite(rev1, tmp_path / "rev2.xml", regrade),
                                   rules), rules)
    [warning] = blocking(plan, "drawing_changed")
    assert [c["stable_id"] for c in warning["changes"]] == [f"test:{ids[pid]}"]
    assert "GlobeValve" in warning["detail"]
    [affected] = blocking(plan, "point_affected")
    assert affected["point_id"] == "T-01"


def test_a_cut_connection_is_found_on_both_sides(tmp_path, rules):
    """隔离点所在的阀和泵断开了：阀和泵都要点名，隔离点也要。"""
    import json
    ids = everything()
    rev1 = stamp(tmp_path / "rev1.xml", ids)
    topo = topo_of(rev1, rules)
    valve = next(n for n in topo.nodes.values() if n.proteus_id == "BallValve-1")
    pump = next(u for u in topo.graph.neighbors(valve.uuid)
                if "Pump" in topo.nodes[u].dexpi_class)
    plan = Plan(topo, rules, [pump])
    plan.add_point(Point(
        point_id="T-01", method=next(m["id"] for m in rules.methods
                                     if m.get("cuts") == "node"),
        origin="manual", component_type=valve.dexpi_class, node_uuid=valve.uuid,
        proteus_id=valve.proteus_id, stable_id=valve.stable_id, tag=valve.tag))
    path = plan.save(tmp_path / "plan.json")
    recorded = json.loads(path.read_text(encoding="utf-8"))["drawing_basis"]["objects"]

    tree = ET.parse(rev1)
    root = tree.getroot()
    parent = {child: el for el in root.iter() for child in el}
    segment = parent[next(el for el in root.iter() if el.get("ID") == "BallValve-1")]
    for conn in segment.findall("Connection"):      # 阀所在管段和两头断开
        segment.remove(conn)
    tree.write(tmp_path / "rev2.xml", encoding="utf-8", xml_declaration=True)

    plan = Plan.load(path, topo_of(tmp_path / "rev2.xml", rules), rules)
    [warning] = blocking(plan, "drawing_changed")
    changed = {c["stable_id"] for c in warning["changes"]}
    pump_id = topo.nodes[pump].stable_id
    assert {valve.stable_id, pump_id} <= changed <= recorded.keys()
    assert "不再直接连着" in warning["detail"]
    [affected] = blocking(plan, "point_affected")
    assert affected["point_id"] == "T-01"


def test_an_old_plan_without_a_basis_still_blocks_and_says_why(saved, tmp_path, rules):
    import json
    ids, path, pid = saved
    data = json.loads(path.read_text(encoding="utf-8"))
    data.pop("drawing_basis")
    old = tmp_path / "old-plan.json"
    old.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    rev1 = stamp(tmp_path / "rev1.xml", ids)

    def shift(el):
        loc = el.find("Position/Location")
        if loc is not None:
            loc.set("X", str(float(loc.get("X")) + 5))
    plan = Plan.load(old, topo_of(rewrite(rev1, tmp_path / "rev2.xml", shift),
                                  rules), rules)
    [warning] = blocking(plan, "drawing_changed")
    assert "旧版方案" in warning["detail"]


def test_without_persistent_ids_the_basis_is_incomplete(rules, tmp_path):
    """C01 原样没有 PersistentID：底稿记不全，改版后照旧整体阻断。"""
    topo = topo_of(XML, rules)
    pump = next(u for u, n in topo.nodes.items() if "Pump" in n.dexpi_class)
    basis = Plan(topo, rules, [pump]).drawing_basis()
    assert not basis["complete"]
    assert any("PersistentID" in why for why in basis["incomplete_because"])
