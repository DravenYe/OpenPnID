"""The isolation page and the overview must count blockers the same way.

They each carry their own copy of the rule (the overview is a different page
and cannot call into the isolation module's script), so a change to one that
forgets the other shows up as two different numbers for the same plan: the
overview once said 12 while the isolation page's badge said 27.
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


def _function(path: str, name: str) -> str:
    text = (ROOT / path).read_text(encoding="utf-8")
    m = re.search(rf"^function {name}\(.*?^}}", text, re.S | re.M)
    assert m, f"{name} not found in {path}"
    return m.group(0)


PLANS = [
    {"validation": [], "unresolved_issues": [], "completeness": {}},
    {"validation": [
        {"severity": "blocking", "detail": "缺少必填项「阀位号」", "point_id": "SV-01"},
        {"severity": "blocking", "detail": "缺少必填项「阀门状态」", "point_id": "SV-01"},
        {"severity": "blocking", "detail": "缺少必填项「阀位号」", "point_id": "SV-02"},
        {"severity": "blocking", "detail": "缺少必填项「判据」", "point_id": None},
        {"severity": "blocking", "detail": "别的阻断", "point_id": "SV-03"},
        {"severity": "warning", "detail": "只是警告", "point_id": "SV-03"},
        {"severity": "info", "detail": "缺少必填项「执行阶段」", "point_id": "SV-01"},
    ], "unresolved_issues": [{"issue_id": "U-B1"}, {"issue_id": "U-B2"}],
        "completeness": {"topology_issues": [{"detail": "x"}]}},
    {"validation": [{"severity": "blocking", "detail": "缺少必填项「a」", "point_id": "P"}],
     "unresolved_issues": [], "completeness": {"topology_issues": []}},
]


def test_overview_and_isolation_page_count_blockers_alike():
    script = (
        _function("suite/web/index.html", "isolationBlockers") + "\n"
        + _function("eip/web/index.html", "countBlockers") + "\n"
        + f"const plans = {json.dumps(PLANS)};\n"
        + "console.log(JSON.stringify(plans.map(p => [isolationBlockers(p), countBlockers(p)])));"
    )
    done = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    pairs = json.loads(done.stdout)
    assert all(a == b for a, b in pairs), pairs
    # 2 unresolved + 3 places missing fields (SV-01, SV-02, one with no point) + 1 other + 1 topology
    assert pairs[1] == [7, 7]
    assert pairs[0] == [0, 0] and pairs[2] == [1, 1]


def test_the_overview_lists_exactly_as_many_blockers_as_it_counts():
    script = (
        _function("suite/web/index.html", "isolationBlockers") + "\n"
        + "const navigate = () => {};\n"
        + _function("suite/web/index.html", "blockerItems") + "\n"
        + f"const plans = {json.dumps(PLANS)};\n"
        + "console.log(JSON.stringify(plans.map(p => [isolationBlockers(p), blockerItems(p).length])));"
    )
    done = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    assert all(a == b for a, b in json.loads(done.stdout)), done.stdout
