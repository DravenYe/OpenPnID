"""Where the help pages are read from and where work is written.

Run from a checkout, everything stays where it always was: the pages in
`docs/`, autosaves and isolation plans in `out/`. Installed with pip or as
the desktop app, there is no repository around the code: the pages come with
the package (`openpnid_docs`, built from `docs/`) and work goes to a folder in
the user's home, `~/OpenPnID`, or wherever `OPENPNID_HOME` says.
"""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# The official DEXPI example drawings that come with the tool (CC BY 4.0,
# DEXPI e.V.; samples/README.md): the editor's samples, the isolation
# module's default drawing, and what the tests run on.
SAMPLES = Path(__file__).resolve().parent / "samples"
DEXPI_REFERENCE = SAMPLES / "reference_pid.xml"        # DEXPI 2.0.1 reference P&ID, DEXPI XML
C01 = SAMPLES / "C01V04-VER.EX01.xml"                   # the same plant, DEXPI 1.3 Proteus XML


def _checkout() -> bool:
    return (ROOT / "pyproject.toml").is_file() and (ROOT / "docs").is_dir()


def docs_dir() -> Path:
    """The folder holding 使用说明.html, its pictures and the HSG 253 page."""
    if (ROOT / "docs").is_dir():
        return ROOT / "docs"
    if (ROOT / "openpnid_docs").is_dir():          # the desktop app's bundle
        return ROOT / "openpnid_docs"
    spec = importlib.util.find_spec("openpnid_docs")
    if spec and spec.submodule_search_locations:
        return Path(next(iter(spec.submodule_search_locations)))
    return ROOT / "docs"


def work_dir() -> Path:
    """Where autosaves, exports and isolation plans go."""
    if os.environ.get("OPENPNID_HOME"):
        return Path(os.environ["OPENPNID_HOME"]).expanduser()
    if _checkout():
        return ROOT / "out"
    return Path.home() / "OpenPnID"
