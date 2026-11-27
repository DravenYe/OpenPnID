# OpenPnID

**An open-source P&ID editor whose native model is DEXPI 2.0.1.**
You draw in the browser; what you draw is a DEXPI plant model, not a drawing
exported to DEXPI afterwards. It writes DEXPI XML and Proteus 4.1 XML that pass
the official schemas, and PDF, DXF, SVG and Excel lists from the same model.

[中文说明 → README.zh-CN.md](README.zh-CN.md) · [User guide](docs/user-guide.html) · [Roadmap](docs/ROADMAP.md) · [DEXPI implementation findings](learn/FINDINGS-DEXPI.md)

Status: **alpha (0.1.0)**. The interface is bilingual (English / 中文), and so is the [user guide](docs/user-guide.html) ([中文](docs/使用说明.html)); the *User guide* link in the app opens the one in your interface language.

![The editor with the DEXPI 2.0.1 reference P&ID](docs/img/editor.png)

| | |
|---|---|
| ![Equipment attributes, nozzles and connected segments of pump P4712](docs/img/properties.png) | ![The health check on the DEXPI 2.0.1 reference P&ID](docs/img/check.png) |
| DEXPI attributes, nozzles and segments of the selected pump | Health check, "is this valid DEXPI": usable, with what is worth fixing |
| ![The isolation module on DEXPI reference P&ID C01](docs/img/isolation.png) | |
| Isolation module (demonstration) on reference P&ID C01 | |

The sample drawings are DEXPI's own reference P&ID (DEXPI 2.0.1 XML, and C01 in
Proteus XML), © DEXPI e.V., CC BY 4.0. See [`openpnid/samples/`](openpnid/samples/README.md).

## Install and run

```bash
git clone https://github.com/DravenYe/OpenPnID && cd OpenPnID
pip install -e .            # Python 3.11 or later
openpnid                    # opens http://127.0.0.1:5170 in your browser
```

Desktop builds for Windows and macOS (Apple silicon and Intel) are attached to each
[release](https://github.com/DravenYe/OpenPnID/releases). They are not code-signed yet:
on Windows choose *More info → Run anyway*; on macOS right-click the app and choose *Open*
the first time. Work is saved under `~/OpenPnID` (or `OPENPNID_HOME`).

Command line (export, import, check, lists): `openpnid-cli --help`. Tests: `pip install -e ".[test]" && pytest`
— a plain clone runs green; tests that need optional data or the pyDEXPI environment skip.

## What it does

- **Draw**: equipment with nozzles, pipes that are `PipingNetworkSegment`s from the first click,
  in-line valves and fittings dropped onto a line, instrument loops (sensing → signal → actuating),
  interlocks with voting, off-page connectors across sheets, notes. Undo for every edit.
- **Export**: DEXPI XML (2.0.1 native) and Proteus 4.1.1 XML, both carrying the symbol geometry,
  both checked against the official XSD and against the DEXPI `Core.xml` / `Plant.xml` model;
  PDF, DXF and SVG with an ISO 5457 frame and ISO 7200 title block; equipment, line, valve and
  instrument lists in Excel or CSV.
- **Import**: Proteus and DEXPI XML from other tools, with a fidelity report. Anything that cannot be
  read is listed, never dropped silently. Objects keep their `PersistentID`, so re-export updates
  instead of duplicating.
- **Check**: one verdict from three measurements — symbols, topology, tags — judged by a *profile*.
  `dexpi` asks only whether this is a valid DEXPI drawing: component numbers repeated across segments
  and unnumbered off-page connectors are warnings, as DEXPI allows them (both official reference
  drawings pass). `isolation` asks whether an isolation plan and a work permit can be written from it,
  and blocks on the same things. It also finds one-way components (check valves, safety valves,
  flow elements) installed against the flow.
- **Symbols**: all 138 DEXPI 2.0.1 classes that are drawn on a P&ID (100%), as data, one JSON file per
  symbol, each with its source: DEXPI reference drawings, ISO 10628-2 redrawn, or drawn here.
  No commercial symbol library or table structure is copied.

Not in scope: spec-driven piping class selection, multi-user editing, the DEXPI `Process`
package (PFD/BFD — reported as a gap, not hidden).

## Cross-checks

**pyDEXPI 2.1.0** is used as a second, independent reader (`tests/test_pydexpi_crosscheck.py`,
separate Python 3.12 environment, see `requirements-pydexpi.txt`; skipped when absent):

- DEXPI XML written by OpenPnID loads in pyDEXPI with no loading errors; what remains are
  pyDEXPI's *recommended* checks on the order of items inside a segment.
- Proteus XML loads too. The one known disagreement is D-19 below: pyDEXPI's Proteus reader
  expects `InformationFlowOffPageConnector`, where the Proteus 4.1.1 XSD names the element
  `SignalOffPageConnector`. We follow the XSD.
- The connection graph read by OpenPnID was compared edge by edge with pyDEXPI's and agrees.
- Using pyDEXPI as a reviewer fixed, among others: duplicate system IDs after a revision, segment
  item order, `FromNode`/`ToNode` always 1, missing `SourceItem`/`TargetItem` on segments, lost
  tee back-connections on Proteus import, cross-sheet references written as Proteus 4.1 elements.

**ChemE-as-Code** ([process-library](https://github.com/ChemE-as-Code/process-library), DEXPI files
written by pyDEXPI): the methanol, ammonia and LNG packages all import. For methanol and ammonia
the per-class object counts equal the files'; for methanol 100% of connections land on segments.

**DEXPI TrainingTestCases**: vendor exports of reference P&ID C01 import with 98–100% of symbols
and 73–100% of topology; what is missing is open ends left in the files themselves, each reported.
Of 220 official files, 135 have piping connections; 71 of those have connections that do not
resolve (mostly older exports) — all reported as open or skipped, none dropped.

## DEXPI 2.0.1 implementation findings

Implementing the specification literally turned up points where it is easy to go wrong, or where
DEXPI has no place for something a P&ID shows. Full list with page references:
[`learn/FINDINGS-DEXPI.md`](learn/FINDINGS-DEXPI.md) (in Chinese). In short:

| | Finding | How OpenPnID handles it |
|---|---|---|
| D-01 | A sensing location may be a nozzle, a `Mount`, a piping component or a segment — **not equipment** (p. 286). Proteus 4.1 has no `Mount`. | The editor lets you pick the nozzle; DEXPI XML falls back to a `Mount` on the equipment. |
| D-05 | A valve's tag belongs in `PipingComponentNumber`; `PipingComponentName` is a classification string (p. 340). | Written as Number; old files read from Name. |
| D-10 | `PipeOffPageConnectorReferenceByNumber` carries `ReferencedDrawingNumber` and `ReferencedConnectorNumber` (p. 355). | Off-page pairing uses them first, the line number only as a fallback. |
| D-11, D-17, D-18 | Measuring and signal lines, ISA succeeding letters and signal off-page connectors each have a specific home in the instrumentation model (pp. 276–280). | Written there in both formats and read back. |
| D-14 | Design pressure, temperature and material sit on the equipment's `Chamber`, not on the equipment. | Exchanger shell and tube sides carry their own values. |
| D-15 | A four-way junction is not a `PipeTee`. | Written as two tees joined by a zero-length pipe; merged on import. |
| D-06, D-16 | No open/closed state for a `LineBlind`; no representation of line jumps at crossings. | Recorded as gaps; jumps are computed from geometry when drawing. |
| D-03 | Fields with no standard home. | Proteus `GenericAttribute`s; listed in the export report for DEXPI XML. |
| D-19 | pyDEXPI 2.1.0 Proteus reader vs. the Proteus 4.1.1 XSD element name (see above). | Follow the XSD. |

## Repository layout and scope

| Path | What it is | Status |
|---|---|---|
| `openpnid/` | The core: model, DEXPI / Proteus read and write, symbols, rendering, lists, checks, the editor | **Main line** |
| `openpnid/cad/` (and `cad_*.py`) | Drafting a P&ID from DXF/DWG: reads blocks and lines, asks a human to confirm | **Experimental / frozen.** Bug fixes only. CAD-to-DEXPI is reconstruction, not conversion; see [`docs/CAD-导入-封版记录.md`](docs/CAD-导入-封版记录.md) |
| `eip/` | Energy isolation per HSG 253 on a DEXPI drawing: boundaries, isolation points, release checks, plan and lists | **Demonstration** of a downstream application. Not a validated isolation tool — see the disclaimer below and [`eip/README.md`](eip/README.md) |
| `learn/` | Self-study units on reading P&IDs, DEXPI and isolation, on generated teaching drawings | **Learning aid**, not training or certification; frozen |
| `suite/` | The shell that serves all modules on one port | |
| `packaging/` | Desktop app (PyInstaller, Inno Setup) | |

The core depends on no module; modules depend only on the core (`tests/test_boundaries.py`).

> **Engineering disclaimer.** OpenPnID and in particular the isolation module are provided for
> demonstration and as an aid. Nothing they produce is a validated engineering deliverable. Any
> isolation plan, and any drawing used for work on a plant, must be reviewed and approved by a
> competent, qualified engineer under the site's own procedures before it is used.

## Licence

**AGPL-3.0** for all code in this repository ([`LICENSE`](LICENSE)), the same as pyDEXPI and
ChemE-as-Code. If the AGPL does not suit your use, a **commercial licence** can be discussed —
contact the maintainer through [GitHub](https://github.com/DravenYe).

Third-party material, kept under its own terms:

- DEXPI specification material and the sample drawings in `openpnid/samples/`: © DEXPI e.V., CC BY 4.0.
- 29 symbol geometries in `openpnid/symbols/` come from the DEXPI reference drawings (CC BY 4.0);
  the others are redrawn after ISO 10628-2:2012 table 2 or drawn here. Each file names its source.
- pyDEXPI (AGPL-3.0) is used only by two optional tests.
