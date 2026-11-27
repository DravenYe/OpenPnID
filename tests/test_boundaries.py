"""Which module may lean on which.

`openpnid` reads and writes DEXPI and has no opinion on what a drawing is for.
Everything downstream depends on it, never the other way round, and nothing
that ships imports pyDEXPI, which is AGPL.
"""
import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _imports(package: str) -> set[str]:
    found = set()
    for path in (ROOT / package).rglob("*.py"):
        if "tests" in path.relative_to(ROOT).parts:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                found |= {alias.name.split(".")[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                found.add(node.module.split(".")[0])
    return found


def _modules() -> list[str]:
    return sorted(p.parent.name for p in ROOT.glob("*/__init__.py"))


def test_the_core_knows_no_module_built_on_it():
    assert not _imports("openpnid") & (set(_modules()) - {"openpnid"})


@pytest.mark.parametrize("package", _modules())
def test_nothing_that_ships_imports_pydexpi(package):
    assert "pydexpi" not in _imports(package)


def test_internal_files_stay_out_of_version_control():
    import subprocess

    tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, text=True,
                             capture_output=True, check=True).stdout.lower()
    for word in ("basf", "osa-040", "internal", "data/"):
        assert word not in tracked, word
