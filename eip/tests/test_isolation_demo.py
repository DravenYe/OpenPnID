"""The demo is what people see first, so it has to keep working."""
import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_the_demo_runs_from_drawing_to_plan_to_revision(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["isolation_demo.py"])
    runpy.run_path(str(ROOT / "examples/isolation_demo.py"), run_name="__main__")
    out = capsys.readouterr().out

    assert "候选点： V-102、V-103、V-REC、V-DA" in out
    assert "边界 8/8 已切断" in out
    assert "设计完备：True" in out
    assert "基线 I（可靠隔离）" in out
    assert "reference_unresolved" in out, "换掉的阀要被拦下"
    for name in ("方案.json", "方案.pdf", "隔离清单.xlsx"):
        assert (tmp_path / "out/isolation-demo" / name).stat().st_size > 0


def test_the_cad_demo_reaches_the_same_valves(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(ROOT / "examples"))
    runpy.run_path(str(ROOT / "examples/cad_demo.py"), run_name="__main__")
    out = capsys.readouterr().out

    assert "候选点： V-102、V-103、V-REC、V-DA" in out
    assert "表里有图上没有   V-112" in out
    assert (tmp_path / "out/cad-demo/方案.pdf").stat().st_size > 0
