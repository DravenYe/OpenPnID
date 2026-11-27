"""编辑界面后端回归测试：位置编辑的持久化字段同步、图纸上传、跨页接图、导出闸。"""
import json
import pathlib

import pytest

from eip import server
from eip import SAMPLE_C01


@pytest.fixture
def client():
    server.boot()
    server.app.config["TESTING"] = True
    with server.app.test_client() as c:
        yield c


def test_moving_a_point_syncs_proteus_id_not_just_runtime_uuid(client):
    """挪动隔离点位置必须连带更新 proteus_id/tag——否则保存再载入会解析回旧对象
    （node_uuid 每次加载都会变，存盘靠 proteus_id，§2.4）。"""
    topo = server.STATE["topo"]
    nodes = list(topo.isolatable_nodes())
    assert len(nodes) >= 2, "需要至少两个可隔离对象才能测试挪动位置"
    a, b = nodes[0], nodes[1]

    r = client.post("/api/point", json={
        "method": "single_valve", "origin": "manual", "node_uuid": a})
    point_id = r.get_json()["point_id"]

    before = next(p for p in server.STATE["plan"].to_dict()["isolation_points"]
                  if p["point_id"] == point_id)
    assert before["ref"]["proteus_id"] == topo.nodes[a].proteus_id

    client.patch(f"/api/point/{point_id}", json={"node_uuid": b})

    after = next(p for p in server.STATE["plan"].to_dict()["isolation_points"]
                 if p["point_id"] == point_id)
    assert after["ref"]["node_uuid"] == b
    assert after["ref"]["proteus_id"] == topo.nodes[b].proteus_id
    assert after["ref"]["proteus_id"] != before["ref"]["proteus_id"]


def test_plans_are_saved_side_by_side_not_overwritten(client, tmp_path, monkeypatch):
    """一个方案一个文件。过去只有 out/plan.json 单槽位，存第二个方案会把第一个盖掉。"""
    monkeypatch.setattr(server, "OUT", tmp_path)
    topo = server.STATE["topo"]
    node = next(iter(topo.isolatable_nodes()))
    client.post("/api/point", json={"method": "single_valve", "origin": "manual",
                                    "node_uuid": node})

    assert client.post("/api/save", json={"name": "P4712 检修"}).get_json()["ok"]
    assert client.post("/api/save", json={"name": "T4750 检修"}).get_json()["ok"]

    names = [p["name"] for p in client.get("/api/state").get_json()["saved_plans"]]
    assert names == ["P4712 检修", "T4750 检修"]

    r = client.post("/api/load", json={"name": "P4712 检修"})
    assert r.get_json()["ok"]
    assert client.get("/api/state").get_json()["plan_name"] == "P4712 检修"
    assert client.post("/api/load", json={"name": "没存过的"}).status_code == 404


def test_plan_name_cannot_escape_the_plans_directory(client, tmp_path, monkeypatch):
    """方案名是用户输入落到文件名上的地方，不清洗就是路径穿越。"""
    monkeypatch.setattr(server, "OUT", tmp_path)
    r = client.post("/api/save", json={"name": "../../../etc/passwd"})
    assert r.get_json()["ok"]
    written = list(tmp_path.rglob("*.json"))
    assert len(written) == 1
    assert written[0].parent == tmp_path / "plans"       # 没跑出 plans 目录
    assert "etc" not in str(written[0].relative_to(tmp_path)).replace("etcpasswd", "")

    assert client.post("/api/save", json={"name": "///"}).status_code == 400


def test_changing_scope_clears_the_save_slot(client, tmp_path, monkeypatch):
    """换检修范围＝另一台设备的方案，不能还指着上一个存档名，否则一按保存就覆盖。"""
    monkeypatch.setattr(server, "OUT", tmp_path)
    client.post("/api/save", json={"name": "P4712 检修"})
    assert client.get("/api/state").get_json()["plan_name"] == "P4712 检修"

    other = next(c["tag"] for c in client.get("/api/state").get_json()["scope_choices"]
                 if c["tag"] not in client.get("/api/state").get_json()["scope_tags"])
    client.post("/api/scope", json={"tag": other})
    assert client.get("/api/state").get_json()["plan_name"] is None
    assert client.post("/api/save", json={}).status_code == 400   # 得先起名


def test_scope_can_hold_several_devices(client):
    """一次检修常连着几台设备（泵和它的过滤器）。范围是多台时，
    能量源要排除全部范围内对象，通路也要算到任意一台。"""
    r = client.post("/api/scope", json={"tags": ["P4712", "T4750"]})
    assert r.get_json()["scope_tags"] == ["P4712", "T4750"]

    plan = client.get("/api/state").get_json()["plan"]
    assert {o["tag"] for o in plan["scope"]["target_objects"]} == {"P4712", "T4750"}
    # 进了检修范围的设备不该再被当成能量源
    assert all(b["energy_source"]["tag"] not in ("P4712", "T4750")
               for b in plan["boundary_analysis"])


def test_unknown_scope_tag_errors_instead_of_silently_switching_device(client):
    """位号找不到时必须报错。

    以前是 `find_by_tag(tag) or find_by_class("ReciprocatingPump")`——静默落到
    图上所有往复泵，工程师以为在给 P4712 编方案，实际算的是别的设备。
    """
    before = client.get("/api/state").get_json()["scope_tags"]
    r = client.post("/api/scope", json={"tag": "根本没有这个位号"})
    assert r.status_code == 400
    assert "没有位号" in r.get_json()["error"]
    assert client.get("/api/state").get_json()["scope_tags"] == before


def test_multi_chamber_equipment_appears_once_in_scope_choices(client):
    """换热器被按腔室拆成了两个图节点，但它在图纸上是一台设备，
    检修范围的候选里只能出现一次；选中时两侧都要进范围。"""
    choices = client.get("/api/state").get_json()["scope_choices"]
    tags = [c["tag"] for c in choices]
    assert len(tags) == len(set(tags)), f"候选里有重复位号：{tags}"

    client.post("/api/scope", json={"tags": ["H1008"]})
    targets = client.get("/api/state").get_json()["plan"]["scope"]["target_objects"]
    assert len(targets) == 2, "选中换热器应把两个腔室都纳入检修范围"
    assert {t["tag"] for t in targets} == {"H1008"}


def _upload(client, path, mode="replace"):
    import io
    p = pathlib.Path(path)
    data = {"file": (io.BytesIO(p.read_bytes()), p.name), "mode": mode}
    svg = p.with_suffix(".svg")
    if svg.exists():
        data["svg"] = (io.BytesIO(svg.read_bytes()), svg.name)
    return client.post("/api/drawing", content_type="multipart/form-data", data=data)


EXAMPLES = pathlib.Path("data/TrainingTestCases-master/dexpi 1.3/example pids")
# The other DEXPI training drawings are not kept in the repository (C01 is,
# in openpnid/samples); with a copy at data/TrainingTestCases-master these run too.
needs_examples = pytest.mark.skipif(not EXAMPLES.exists(),
                                    reason="需要 data/TrainingTestCases-master（DEXPI 官方示例，不在仓库里）")


def test_boot_clears_stale_linked_drawings(tmp_path):
    """STATE 是模块级全局字典，boot() 必须把上一次的邻图清干净——
    否则第二次 boot()（下一个用户/下一个测试）会带着上一轮的邻图重复接入，
    pages_with_content 里同一张图纸出现两次。"""
    server.boot()
    server.app.config["TESTING"] = True
    c = server.app.test_client()
    src = SAMPLE_C01
    neighbour = tmp_path / "C01B-VER.EX01.xml"
    neighbour.write_text(src.read_text(encoding="utf-8")
                         .replace('Value="47121"', 'Value="47126"'), encoding="utf-8")
    _upload(c, neighbour, mode="link")
    assert server.STATE["extra_drawings"]

    server.boot()
    assert server.STATE["extra_drawings"] == []
    assert [d.drawing_no for d in server.STATE["topo"].drawings] == \
        [server.STATE["drawing"].drawing_no]


@needs_examples
def test_drawing_can_be_replaced_by_upload(client, tmp_path, monkeypatch):
    """图纸不再写死 C01。"""
    monkeypatch.setattr(server, "OUT", tmp_path)
    r = _upload(client, EXAMPLES / "C02 Process Column (BASF)/C02V03-VER.EX02.xml")
    assert r.get_json()["ok"], r.get_json()
    state = client.get("/api/state").get_json()
    assert state["plan"]["source_drawings"][0]["drawing_no"] == "C02V03"
    assert state["scope_tags"], "换图后应自动选出一个检修范围"


@needs_examples
def test_drawing_without_svg_reports_so_but_still_computes(client, tmp_path, monkeypatch):
    """只传 XML 也能算隔离（拓扑不靠 SVG），但出不了标注图——两者要分清楚，
    不能让人上传完图纸却在导出那一步才发现没有底图。"""
    monkeypatch.setattr(server, "OUT", tmp_path)
    import io
    xml = EXAMPLES / "C02 Process Column (BASF)/C02V03-VER.EX02.xml"
    r = client.post("/api/drawing", content_type="multipart/form-data",
                    data={"file": (io.BytesIO(xml.read_bytes()), xml.name),
                          "mode": "replace"})
    data = r.get_json()
    assert data["ok"] and data["has_svg"] is False
    assert server.STATE["topo"].graph.number_of_nodes() > 0   # 拓扑仍然建起来了
    assert server.STATE["drawing"].svg_path is None


def test_uploading_matching_svg_enables_the_annotated_drawing(client, tmp_path, monkeypatch):
    """XML + 同名 SVG 一起传，才有底图可以出标注图/PDF。"""
    monkeypatch.setattr(server, "OUT", tmp_path)
    import io
    xml = SAMPLE_C01
    svg = xml.with_suffix(".svg")
    r = client.post("/api/drawing", content_type="multipart/form-data",
                    data={"file": (io.BytesIO(xml.read_bytes()), xml.name),
                          "svg": (io.BytesIO(svg.read_bytes()), svg.name),
                          "mode": "replace"})
    assert r.get_json()["has_svg"] is True
    assert server.STATE["drawing"].svg_path is not None
    assert client.get("/api/svg").status_code == 200


@needs_examples
def test_unusable_drawing_is_refused_and_state_rolls_back(client, tmp_path, monkeypatch):
    """用不了的图要明确拒绝，并退回原来那张——不能留下半个状态。"""
    monkeypatch.setattr(server, "OUT", tmp_path)
    before = client.get("/api/state").get_json()["plan"]["source_drawings"][0]["drawing_no"]

    r = _upload(client, EXAMPLES / "I10 Measurement/I10V01-VER.EX01.xml")
    assert r.status_code == 400
    assert "无法编制隔离方案" in r.get_json()["error"]

    after = client.get("/api/state").get_json()["plan"]["source_drawings"][0]["drawing_no"]
    assert after == before

    import io
    bad = client.post("/api/drawing", content_type="multipart/form-data",
                      data={"file": (io.BytesIO(b"not xml"), "x.txt")})
    assert bad.status_code == 400


def test_linking_a_neighbour_drawing_connects_across_pages(client, tmp_path, monkeypatch):
    """载入邻图后按管线号配对跨页符，邻图上的能量源才看得见。"""
    monkeypatch.setattr(server, "OUT", tmp_path)
    src = SAMPLE_C01
    neighbour = tmp_path / "C01B-VER.EX01.xml"
    neighbour.write_text(src.read_text(encoding="utf-8")
                         .replace('Value="47121"', 'Value="47126"'), encoding="utf-8")

    before = client.get("/api/state").get_json()
    assert before["cross_page"] == {"matched": 0, "unmatched": 2}
    n_before = len(before["plan"]["boundary_analysis"])

    r = _upload(client, neighbour, mode="link").get_json()
    assert r["ok"] and r["linked"] and r["cross_page_matched"] == 1

    after = client.get("/api/state").get_json()
    assert after["linked_drawings"] == ["C01B"]
    assert after["scope_tags"] == before["scope_tags"], "接邻图不该改掉检修范围"
    assert len(after["plan"]["boundary_analysis"]) > n_before
    assert after["cross_page"]["unmatched"] == 2      # 配不上的仍然配不上，不许猜


def test_export_refuses_incomplete_plan_unless_forced(client):
    """存在阻断项时，导出的 zip 里不该有 xlsx/pdf；确认后（force）才给完整包。"""
    import zipfile
    import io as _io

    plan = server.STATE["plan"]
    plan.add_point(server.Point(point_id="IP-BAD", method="single_valve",
                                origin="manual", node_uuid=None, method_detail={}))
    assert plan.completeness()["design_blocking_count"] > 0

    r = client.get("/api/export.zip")
    assert r.status_code == 409
    assert r.get_json()["ok"] is False

    r2 = client.get("/api/export.zip?force=1")
    assert r2.status_code == 200
    assert r2.headers["Content-Type"] == "application/zip"
    names = zipfile.ZipFile(_io.BytesIO(r2.data)).namelist()
    assert "方案.json" in names and "隔离清单.xlsx" in names
    assert any(n.startswith("标注图") and n.endswith(".pdf") for n in names)
    assert any(n.startswith("标注图") and n.endswith(".svg") for n in names)


def test_export_zip_has_one_page_per_drawing_with_points(client, tmp_path):
    """载了邻图后，落在邻图上的点画不到主图上——每张有点的图纸该单独出一页。"""
    import zipfile
    import io as _io

    import shutil
    src = SAMPLE_C01
    neighbour = tmp_path / "C01B-VER.EX01.xml"
    neighbour.write_text(src.read_text(encoding="utf-8")
                         .replace('Value="47121"', 'Value="47126"'), encoding="utf-8")
    if src.with_suffix(".svg").exists():
        shutil.copy(src.with_suffix(".svg"), neighbour.with_suffix(".svg"))
    _upload(client, neighbour, mode="link")

    topo = server.STATE["topo"]
    b_node = next(u for u, n in topo.nodes.items() if n.drawing_no == "C01B"
                 and u in topo.isolatable_nodes())
    client.post("/api/point", json={"method": "single_valve", "origin": "manual",
                                    "node_uuid": b_node})
    a_node = next(u for u, n in topo.nodes.items() if n.drawing_no == "C01V04"
                 and u in topo.isolatable_nodes() and u != b_node)
    client.post("/api/point", json={"method": "single_valve", "origin": "manual",
                                    "node_uuid": a_node})

    r = client.get("/api/export.zip?force=1")
    names = zipfile.ZipFile(_io.BytesIO(r.data)).namelist()
    assert "标注图-C01V04.pdf" in names
    assert "标注图-C01B.pdf" in names
    assert "标注图-C01V04.svg" in names and "标注图-C01B.svg" in names
