"""图上点选的交互回归测试。

界面是这个工具的主要交付物之一，点图加点又是它的核心交互，所以不能只靠"看着对"。
这里用真实后端产出的 state/svg 喂给真实的 eip/web/index.html，在 jsdom 里真的点一下，
断言点击最终发出的请求。

需要 node + jsdom（`npm i jsdom`）；没装就跳过，不影响其余测试。
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from eip import server

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "eip/tests/ui/interaction.test.js"


def _node_with_jsdom() -> str | None:
    node = shutil.which("node")
    if not node:
        return None
    probe = subprocess.run([node, "-e", "require('jsdom')"], cwd=ROOT,
                           capture_output=True)
    return node if probe.returncode == 0 else None


@pytest.fixture
def fixture_dir(tmp_path):
    """用真实后端生成一份带隔离点的 state + 带热区的 SVG。"""
    server.boot()
    server.app.config["TESTING"] = True
    client = server.app.test_client()

    svg = client.get("/api/svg").get_data(as_text=True)
    isolatable = re.findall(
        r'data-kind="node" data-uuid="([^"]+)" data-isolatable="1"', svg)
    assert len(isolatable) >= 2, "图上至少要有两个可隔离对象才能测挪动位置"
    edge = re.search(r'data-kind="edge" data-edge="([^"]+)"', svg).group(1)

    state = client.get("/api/state").get_json()
    client.post("/api/point", json={"method": state["defaults"]["node"],
                                    "origin": "manual", "method_detail": {},
                                    "node_uuid": isolatable[0]})
    state = client.get("/api/state").get_json()
    assert [p["point_id"] for p in state["plan"]["isolation_points"]] == ["SV-01"]

    (tmp_path / "state.json").write_text(json.dumps(state, ensure_ascii=False),
                                         encoding="utf-8")
    (tmp_path / "drawing.svg").write_text(
        client.get("/api/svg").get_data(as_text=True), encoding="utf-8")
    other = next(c["tag"] for c in state["scope_choices"]
                 if c["tag"] not in state["scope_tags"])
    (tmp_path / "fixture.json").write_text(json.dumps({
        "occupied": isolatable[0], "free": isolatable[1], "edge": edge,
        "default_node": state["defaults"]["node"],
        "default_edge": state["defaults"]["edge"],
        "scope_current": state["scope_tags"][0], "other_scope": other,
    }), encoding="utf-8")
    return tmp_path


def test_clicking_the_drawing_places_isolation_points(fixture_dir):
    node = _node_with_jsdom()
    if not node:
        pytest.skip("未安装 node + jsdom（npm i jsdom），跳过界面交互测试")
    r = subprocess.run([node, str(SCRIPT), str(fixture_dir)],
                       cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
