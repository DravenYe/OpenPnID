"""第二个校验方：pyDEXPI 能不能读我们写出的文件。

我们自己的 XSD 校验和语义校验是同一批人写的，会有共同的盲区；pyDEXPI 是另一个团队
按同一版规范（2.0.1）做的实现。它要求 Python >= 3.12，所以在单独的环境里跑，见
requirements-pydexpi.txt。没建环境时跳过；用 PYDEXPI_PYTHON 可以指到别处的解释器。

KNOWN_MANDATORY 是已知、还没修的“必须”级问题。清单只许变短：新增一条测试就红，
修掉一条后它还留在清单里也红，逼着把清单同步。
"""
import json
import os
import subprocess
from pathlib import Path

import pytest

from openpnid import dexpi_xml_write, proteus
from openpnid.demo import distillation, methanol_transfer

ROOT = Path(__file__).resolve().parent.parent
PYTHON = Path(os.environ.get("PYDEXPI_PYTHON") or ROOT / ".venv-pydexpi/bin/python")
REFERENCE = ROOT / "openpnid/samples/reference_pid.xml"

# pyDEXPI 读我们的文件时报的 level=error，按开头匹配。同样只许变短。
# LG-101 的传感位置指向 T-101（储罐）。DEXPI 2.0.1 的 SensingLocation 是管嘴、Mount、
#   管道元件或管段，设备不是（D-01）。选了测点管嘴时两种格式都指管嘴，原生 XML 没选时写 Mount；
#   Proteus 4.1 没有 Mount，没选只能仍指设备。2026-11-24 样例图给液位、压力测点加了仪表管嘴，这条清掉了。
# 图框文字原来的 ID 是 DrawingBorderLabel-n，它按 ID 前缀找类、找不到报错；改成 Label-Border-n 后没了（D-02）。
# （图纸层 Presentation 原来带线型、被它读成描边，整张图的图形都被丢掉，已改。）
KNOWN_LOAD_ERRORS: tuple[str, ...] = ()   # D-01 done: the samples' gauges have nozzles of their own

# 已清空：段内元件顺序改成“起点端、管子、终点端”之后，V-109 那类问题没有了。
KNOWN_MANDATORY: set[str] = set()

pytestmark = pytest.mark.skipif(
    not PYTHON.exists(), reason="没有 pyDEXPI 环境（见 requirements-pydexpi.txt）")


def run(*files: Path) -> list[dict]:
    done = subprocess.run([str(PYTHON), str(ROOT / "tools/pydexpi_check.py"), *map(str, files)],
                          capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


def test_pydexpi_reads_the_reference_drawing():
    """校准：官方参考图它读得进，说明下面的失败不是检查脚本自己的问题。"""
    (result,) = run(REFERENCE)
    assert result["loaded"], result.get("error")


def test_pydexpi_reads_what_we_write(tmp_path):
    xml = tmp_path / "methanol.xml"
    xml.write_text(proteus.dumps(methanol_transfer()), encoding="utf-8")
    (result,) = run(xml)
    assert result["loaded"], result.get("error")
    lost = [e["message"] for e in result["loading_errors"] if e["level"] in ("error", "critical")]
    new = [m for m in lost if not m.startswith(KNOWN_LOAD_ERRORS)]
    assert not new, new
    gone = [k for k in KNOWN_LOAD_ERRORS if not any(m.startswith(k) for m in lost)]
    assert not gone, f"已修好、请从 KNOWN_LOAD_ERRORS 删掉：{gone}"
    mandatory = {i["rule"] for i in result["issues"] if i["level"] == "Mandatory"}
    assert mandatory == KNOWN_MANDATORY, (
        f"新增：{sorted(mandatory - KNOWN_MANDATORY)}；已修好、请从清单删掉："
        f"{sorted(KNOWN_MANDATORY - mandatory)}")


@pytest.mark.parametrize("drawing", [methanol_transfer, distillation])
def test_pydexpi_finds_nothing_mandatory_in_our_dexpi_2_file(tmp_path, drawing):
    """The native 2.0.1 file, not only the Proteus one. Its segments once named no
    start or end at all, and every one of them came back as a segment_connectivity
    issue."""
    xml = dexpi_xml_write.write(drawing(), tmp_path / "out.dexpi.xml")
    (result,) = run(xml)
    assert result["loaded"], result.get("error")
    mandatory = [i for i in result["issues"] if i["level"] == "Mandatory"]
    assert not mandatory, mandatory[:5]


def test_pydexpi_finds_nothing_in_the_unit_templates(tmp_path):
    """Goal 4: every unit template, with and without its control loop, in both
    formats: no load error and nothing mandatory."""
    from openpnid import unit_templates
    from openpnid.model import Drawing
    files = []
    for t in unit_templates.catalog():
        for choice in ("yes", "no"):
            d = Drawing(drawing_no=f"{t['name']}-{choice}", width=841, height=594)
            unit_templates.build(d, t["name"], {"control": choice, "nitrogen": choice}, 200, 300)
            native = dexpi_xml_write.write(d, tmp_path / f"{t['name']}-{choice}.dexpi.xml")
            pro = tmp_path / f"{t['name']}-{choice}.xml"
            pro.write_text(proteus.dumps(d), encoding="utf-8")
            files += [native, pro]
    for path, result in zip(files, run(*files)):
        assert result["loaded"], (path.name, result.get("error"))
        lost = [e["message"] for e in result["loading_errors"] if e["level"] in ("error", "critical")]
        assert not lost, (path.name, lost[:3])
        assert not [i for i in result["issues"] if i["level"] == "Mandatory"], path.name
