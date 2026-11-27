"""Read a CAD drawing: lines and blocks, into a drawing with a topology.

A plant's drawings are CAD files. Nothing in them says what anything is: a
block is a name somebody typed, a tag is text that happens to be nearby, a pipe
is lines whose ends more or less meet. So this is reconstruction, not reading,
and it works in three steps:

* `scan()` lists the blocks and layers, for somebody to fill in a mapping.
* `load()` rebuilds the drawing from that mapping. What it had to infer it
  says, item by item, in `CadReport.review`.
* A person goes through the list and answers in a corrections file, which goes
  back into `load()`. Anything keyed by `ref` stays valid across runs, because
  refs come from positions on the sheet.

Two choices follow from what the result is used for. A symbol nobody could
name stays on its line as an unknown component, so the line is not broken and
nothing downstream takes it for a valve. And a pipe that goes nowhere ends in
an off-page connector, because for isolation a line of unknown destination is
an energy path of unknown origin, and that is what those mean there.

The code is split by step into `openpnid/cad/` (sheet and legend, reading the
file, symbols, lines, equipment outlines, tags and line numbers, building the
drawing). This module puts the steps back together and is what the rest of the
code imports.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import ezdxf
from ezdxf import bbox as dxf_bbox

from . import expected
from .catalog import spec as class_spec
from .model import Drawing, Item, OffPageRef, Port, _minted
from .cad.base import (  # noqa: F401  (re-exported)
    UNKNOWN,
    OFF_PAGE,
    TAG,
    LINE,
    CHAMBERED,
    EQUIPMENT_TAG,
    EQUIPMENT_TAG_CODES,
    OUTLINE_NEAR,
    OUTLINE_COLUMN,
    OUTLINE_BODY,
    OUTLINE_BODY_THIN,
    OUTLINE_SMALL,
    OUTLINE_LOOKS,
    LEGEND_CLASSES,
    LEGEND_ACTUATED,
    EQUIPMENT_NAMES,
    Mapping,
    CadReport,
    _cache,
    _read,
    _in_window,
    _Symbol,
    class_spec_kind,
    _names_a_group,
    _joined,
    _boxes_touch,
    _dist,
    _project,
    _clip,
    _at,
    _ref,
)
from .cad.sheet import (  # noqa: F401  (re-exported)
    _code_table,
    read_legend,
    legend_doc,
    equipment_code,
    _block_entities,
    scan,
    _linetypes,
    find_sheets,
)
from .cad.drawing import (  # noqa: F401  (re-exported)
    _landed,
    _heading,
    _tip,
    _conditions,
)
from .cad.reading import _Reading
from .cad.symbols import _Symbols
from .cad.lines import _Lines
from .cad.equipment import _Equipment
from .cad.naming import _Naming
from .cad.drawing import _Building
from .cad.tables import _Tables, read_equipment_table, read_pipe_table  # noqa: F401  (re-exported)


class _Rebuild(_Reading, _Symbols, _Lines, _Equipment, _Naming, _Building, _Tables):
    """One sheet being rebuilt; each step's methods live in its own module."""


def load(path: str | Path, mapping: Mapping,
         corrections: dict | None = None) -> tuple[Drawing, CadReport]:
    """Rebuild a drawing from a DXF file. See the module docstring."""
    rebuild = _Rebuild(Path(path), mapping, corrections or {})
    rebuild.read()
    rebuild.cut_at_symbols()
    rebuild.split_tees()
    rebuild.vertices()
    runs = rebuild.runs()
    rebuild.assign_tags()
    rebuild.assign_lines(runs)
    drawing = rebuild.build(runs)
    rebuild.settle()
    if mapping.flow_sheets:
        _conditions(drawing, rebuild.doc, mapping.flow_sheets)
    return drawing, rebuild.report
