"""Write the drawing as DXF — CAD-native, and still traceable to DEXPI.

DWG is Autodesk's proprietary binary format; no open library writes it
reliably. DXF is Autodesk's documented interchange format, opens directly in
AutoCAD, GstarCAD (浩辰) and ZWCAD (中望), and saves to .dwg in one step.
`to_dwg()` drives ODA File Converter when it is installed.

The mapping is exact, because Proteus and DXF had the same idea:

    Proteus <ShapeCatalogue> entry   ==   DXF BLOCK
    Proteus ComponentName reference  ==   DXF INSERT
    Proteus mm, Y up                 ==   DXF mm, Y up      (no flipping)

Every INSERT also carries XDATA under the `OPENPNID` appid holding the DEXPI
class, the RDL URI and the tag, so the CAD file is not a dumb picture: the
DEXPI identity survives the trip.
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

import ezdxf
from ezdxf.enums import TextEntityAlignment

from .catalog import is_process, nozzle_spec, spec as class_spec
from .layout import (jump_points, label_spots, lettered_pipes, open_end_lines, pipe_marks,
                     pipe_label_text, pipe_primitives, signal_lines, bubble_number, valve_bubbles,
                     note_rows, function_box, voting_box, trip_box, vote_stem)
from .model import Drawing, Item
from .shapes import Symbol, drawn_as, get as get_symbol, library
from .sheet import primitives as sheet_primitives

APPID = "OPENPNID"

# layer -> (ACI colour, default lineweight in 1/100 mm)
LAYERS = {
    "PID-EQUIPMENT": (7, 35),
    "PID-NOZZLE": (7, 25),
    "PID-PIPING": (7, 50),
    "PID-UTILITY": (5, 35),
    "PID-VALVE": (7, 25),
    "PID-INSTRUMENT": (3, 20),
    "PID-MEASURING": (3, 18),
    "PID-SIGNAL": (3, 18),
    "PID-TEXT": (7, 18),
    "PID-TITLE": (7, 35),
    "PID-DATA": (8, 18),
}

MARK_CLASS = {"flow": "PipeFlowArrow", "insulation": "InsulationSymbol",
              "slope": "PipeSlopeSymbol"}

KIND_LAYER = {
    "equipment": "PID-EQUIPMENT",
    "piping_component": "PID-VALVE",
    "off_page": "PID-PIPING",
    "actuator": "PID-INSTRUMENT",
    "annotation": "PID-TEXT",
}


def _lw(width: float) -> int:
    """Geometry line width in mm -> the nearest DXF lineweight step."""
    steps = (0, 5, 9, 13, 15, 18, 20, 25, 30, 35, 40, 50, 53, 60, 70, 80,
             90, 100, 106, 120, 140, 158, 200, 211)
    target = int(round(width * 100))
    return min(steps, key=lambda s: abs(s - target))


def _define_blocks(doc, symbols: list[Symbol]) -> set[str]:
    """One BLOCK per symbol — the DXF twin of the Proteus ShapeCatalogue."""
    made: set[str] = set()
    for sym in symbols:
        if not sym.shape or not sym.geometry or sym.shape in made:
            continue
        made.add(sym.shape)
        blk = doc.blocks.new(name=sym.shape)
        for prim in sym.geometry:
            attribs = {"lineweight": _lw(prim.get("width", 0.25))}
            if prim["type"] == "polyline":
                pts = [(x, y) for x, y in prim["points"]]
                closed = len(pts) > 2 and pts[0] == pts[-1]
                if prim.get("fill") and closed:
                    hatch = blk.add_hatch(
                        color=7 if prim["fill"] == "stroke" else 255)
                    hatch.paths.add_polyline_path(pts[:-1], is_closed=True)
                blk.add_lwpolyline(pts[:-1] if closed else pts,
                                   close=closed, dxfattribs=attribs)
            elif prim["type"] == "circle":
                cx, cy = prim["center"]
                if prim.get("fill"):
                    hatch = blk.add_hatch(
                        color=7 if prim["fill"] == "stroke" else 255)
                    hatch.paths.add_edge_path().add_arc(
                        (cx, cy), prim["radius"], 0, 360)
                blk.add_circle((cx, cy), prim["radius"], dxfattribs=attribs)
            elif prim["type"] == "text":
                tx, ty = prim["at"]
                h = prim.get("height", 3.5)
                txt = blk.add_text(prim["text"], height=h,
                                   dxfattribs={"style": "Standard"})
                txt.set_placement((tx, ty), align=TextEntityAlignment.MIDDLE_CENTER)
            else:
                cx, cy = prim["center"]
                blk.add_arc((cx, cy), prim["radius"], prim["start"],
                            prim["end"], dxfattribs=attribs)
    return made


def _xdata(entity, item: Item, sym: Symbol) -> None:
    """Keep the DEXPI identity on the CAD entity."""
    rows = [(1000, f"DexpiClass={sym.dexpi_class or ''}"),
            (1000, f"ID={item.id}"),
            (1000, f"Tag={item.tag or ''}")]
    if sym.rdl:
        rows.append((1000, f"ComponentClassURI={sym.rdl}"))
    if sym.iso_symbol:
        rows.append((1000, f"SymbolRegistrationNumber={sym.iso_symbol}"))
    entity.set_xdata(APPID, rows)


def _sheet(msp, drawing: Drawing) -> None:
    """ISO 5457 frame + ISO 7200 title block, shared with the SVG and PDF."""
    align = {"start": TextEntityAlignment.LEFT,
             "middle": TextEntityAlignment.MIDDLE_CENTER,
             "end": TextEntityAlignment.RIGHT}
    for prim in sheet_primitives(drawing.width, drawing.height,
                                 drawing.title_block):
        if prim["type"] == "line":
            msp.add_lwpolyline(prim["points"], dxfattribs={
                "layer": "PID-TITLE", "lineweight": _lw(prim["width"])})
        else:
            msp.add_text(prim["s"], height=prim["size"], dxfattribs={
                "layer": "PID-TITLE"}).set_placement(
                tuple(prim["at"]), align=align[prim["anchor"]])


def to_document(drawing: Drawing):
    """Build the ezdxf document. Millimetres, Y up, R2018."""
    doc = ezdxf.new("R2018", setup=True)
    doc.units = ezdxf.units.MM
    doc.header["$INSUNITS"] = 4       # millimetres
    doc.header["$MEASUREMENT"] = 1    # metric
    doc.appids.add(APPID)
    for name, (color, lineweight) in LAYERS.items():
        doc.layers.add(name, color=color, lineweight=lineweight)
    msp = doc.modelspace()

    symbols = [s for s in library().values() if s.geometry]
    # Letter-bearing symbols placed mirrored are drawn from a pre-mirrored
    # block, so that block has to exist. Only the ones actually used.
    for item in drawing.items:
        if item.mirrored:
            try:
                variant, flip = drawn_as(class_spec(item.dexpi_class), True)
            except KeyError:
                continue
            if not flip and variant.geometry:
                symbols.append(variant)
    _define_blocks(doc, symbols)
    _sheet(msp, drawing)

    jumps = jump_points(drawing)
    lines = lettered_pipes(drawing)
    marks = pipe_marks(drawing)
    for end, prims, _spot, _text in open_end_lines(drawing):
        layer = "PID-PIPING" if is_process(end.fluid_code) else "PID-UTILITY"
        for k, prim in enumerate(prims):
            line = msp.add_lwpolyline(prim["points"], dxfattribs={"layer": layer})
            if k == 0:
                line.set_xdata(APPID, [
                    (1000, f"ID={end.id}"), (1000, "OpenEnd=" + end.side),
                    (1000, f"LineNumber={end.line_number or ''}"),
                    (1000, f"FluidCode={end.fluid_code or ''}"),
                    (1000, f"NominalDiameter={end.dn or ''}")])
    for pipe in drawing.pipes:
        utility = not is_process(pipe.fluid_code)
        layer = "PID-UTILITY" if utility else "PID-PIPING"
        line = None
        for prim in pipe_primitives(drawing.route(pipe),
                                    jumps.get(pipe.id, [])):
            if prim["type"] == "polyline":
                el = msp.add_lwpolyline(prim["points"],
                                        dxfattribs={"layer": layer})
                line = line or el
            else:
                msp.add_arc(tuple(prim["center"]), prim["radius"],
                            prim["start"], prim["end"],
                            dxfattribs={"layer": layer})
        if line is None:
            continue
        line.set_xdata(APPID, [
            (1000, f"ID={pipe.id}"),
            (1000, f"LineNumber={pipe.line_number or ''}"),
            (1000, f"FluidCode={pipe.fluid_code or ''}"),
            (1000, f"NominalDiameter={pipe.dn or ''}"),
        ])
        for mk in marks.get(pipe.id, []):
            sym = get_symbol(mk.symbol)
            ref = msp.add_blockref(sym.shape, (mk.x, mk.y), dxfattribs={
                "layer": layer, "rotation": mk.angle,
                "xscale": sym.scale, "yscale": sym.scale})
            ref.set_xdata(APPID, [
                (1000, f"DexpiClass={MARK_CLASS[mk.kind]}"),
                (1000, f"ID={pipe.id}-{mk.kind}"),
                (1000, f"OnPipe={pipe.id}"),
            ])
        spot = lines.get(pipe.id)
        if spot:
            msp.add_text(pipe_label_text(pipe), height=2.6,
                         dxfattribs={"layer": "PID-TEXT"}).set_placement(
                (spot.x, spot.y), align=_ALIGN[spot.anchor])

    spots = label_spots(drawing)
    for item in drawing.items:
        _place(msp, item, spots.get(item.id))

    for x, y, letters, number, valve in valve_bubbles(drawing):
        mark = msp.add_blockref(get_symbol("instrumentation_bubble_shape_field").shape, (x, y),
                                dxfattribs={"layer": "PID-INSTRUMENT"})
        # The valve's own mark, not an instrument object: it carries the valve's identity.
        mark.set_xdata(APPID, [(1000, "DexpiClass=GlobeValve"), (1000, f"ID={valve}"),
                               (1000, "Role=ControlValveMark")])
        for text, height, dy in ((letters, 2.3, 1.8), (number, 2.8, -2.0)):
            msp.add_text(text, height=height, dxfattribs={"layer": "PID-INSTRUMENT"}
                         ).set_placement((x, y + dy), align=TextEntityAlignment.MIDDLE_CENTER)

    for sig in signal_lines(drawing):
        line = msp.add_lwpolyline(sig.points, dxfattribs={
            "layer": "PID-MEASURING" if sig.kind == "measuring"
            else "PID-SIGNAL",
            "linetype": "CONTINUOUS" if sig.kind == "measuring" else "DASHED"})
        line.set_xdata(APPID, [
            (1000, "DexpiClass=InformationFlow"),
            (1000, f"ID={sig.bubble}-{sig.kind}"),
            (1000, "ComponentClass=" + ("MeasuringLineFunction"
                                        if sig.kind == "measuring"
                                        else "SignalConveyingFunction")),
            (1000, f"From={sig.other}"), (1000, f"To={sig.bubble}"),
        ])

    for b in drawing.bubbles:
        _bubble(msp, b, drawing)
    for t in drawing.trips:
        _boxed(msp, trip_box(t), t.text,
               [(1000, "DexpiClass=ActuatingElectricalFunction"), (1000, f"ID={t.id}")])

    # A note is text on the text layer, one TEXT per line, tagged as the
    # DEXPI note it is so it is not read back as a stray word.
    for note in drawing.notes:
        for k, (text, x, y) in enumerate(note_rows(note)):
            row = msp.add_text(text, height=note.size, dxfattribs={"layer": "PID-TEXT"})
            row.set_placement((x, y), align=TextEntityAlignment.LEFT)
            row.set_xdata(APPID, [(1000, "DexpiClass=Note"), (1000, f"ID={note.id}"),
                                  (1000, f"Line={k + 1}")])
    return doc


# Anchors, the same three the SVG and the PDF use — a line number beside a
# vertical pipe reads outward from it, so it must not be centred.
_ALIGN = {"start": TextEntityAlignment.MIDDLE_LEFT,
          "middle": TextEntityAlignment.MIDDLE_CENTER,
          "end": TextEntityAlignment.MIDDLE_RIGHT}


def _place(msp, item: Item, spot=None) -> None:
    sym, flip = drawn_as(class_spec(item.dexpi_class), item.mirrored)
    layer = KIND_LAYER.get(sym.kind, "PID-EQUIPMENT")
    if sym.shape and sym.geometry:
        # A negative xscale mirrors the block about its own Y axis, and DXF
        # applies scale before rotation — mirror first, then rotate, the same
        # order as shapes.place_point.
        ref = msp.add_blockref(sym.shape, (item.x, item.y), dxfattribs={
            "layer": layer,
            "xscale": -sym.scale if flip else sym.scale,
            "yscale": sym.scale,
            "rotation": item.rotation})
        _xdata(ref, item, sym)
    if sym.kind == "equipment":
        for port in item.ports:
            px, py = item.xy(port)
            nz_cls, _uri, nz_sym = nozzle_spec(port.nozzle_class)
            nz = msp.add_blockref(get_symbol(nz_sym).shape, (px, py), dxfattribs={
                "layer": "PID-NOZZLE", "rotation": item.port_angle(port)})
            # A nozzle is a DEXPI object in its own right, so it keeps its ID.
            nz.set_xdata(APPID, [
                (1000, f"DexpiClass={nz_cls}"),
                (1000, f"ID={port.nozzle_id}"),
                (1000, f"Tag={port.sub_tag or ''}"),
                (1000, f"OnEquipment={item.id}"),
                (1000, f"Port={port.name}"),
            ])
    if not item.tag or sym.kind == "annotation" or spot is None:
        return
    msp.add_text(item.tag, height=3.4 if sym.kind == "equipment" else 2.8,
                 dxfattribs={"layer": "PID-TEXT"}).set_placement(
        (spot.x, spot.y), align=_ALIGN[spot.anchor])


def _bubble(msp, b, drawing=None) -> None:
    sym = get_symbol(b.symbol)
    ins = msp.add_blockref(sym.shape, (b.x, b.y),
                           dxfattribs={"layer": "PID-INSTRUMENT"})
    ins.set_xdata(APPID, [
        (1000, "DexpiClass=" + ("ProcessSafetyFunction" if b.interlock
                                else "ProcessInstrumentationFunction")),
        (1000, f"ID={b.id}"), (1000, f"Tag={b.tag}"),
        (1000, f"Function={b.letters}"), (1000, f"Loop={b.loop or ''}"),
        (1000, f"Location={b.location}"),
    ] + ([(1000, f"Voting={b.voting}")] if b.voting else [])
      + ([(1000, f"SIL={b.sil}")] if b.sil else []))
    box = voting_box(b, drawing)
    if box:
        msp.add_line(*vote_stem(b, box), dxfattribs={"layer": "PID-INSTRUMENT"})
        _boxed(msp, box, b.voting)
    if b.interlock:                          # the diamond carries its number only
        msp.add_text(b.tag, height=2.8 if len(b.tag) <= 4 else 2.3,
                     dxfattribs={"layer": "PID-INSTRUMENT"}).set_placement(
            (b.x, b.y), align=TextEntityAlignment.MIDDLE_CENTER)
        return
    letters = b.letters
    msp.add_text(letters, height=2.8 if len(letters) <= 3 else 2.3,
                 dxfattribs={"layer": "PID-INSTRUMENT"}).set_placement(
        (b.x, b.y + 1.8), align=TextEntityAlignment.MIDDLE_CENTER)
    msp.add_text(bubble_number(b.tag), height=2.8,
                 dxfattribs={"layer": "PID-INSTRUMENT"}).set_placement(
        (b.x, b.y - 2.0), align=TextEntityAlignment.MIDDLE_CENTER)


def _boxed(msp, box, text: str, xdata=None):
    x0, y0, x1, y1 = box
    frame = msp.add_lwpolyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], close=True,
                               dxfattribs={"layer": "PID-INSTRUMENT"})
    if xdata:
        frame.set_xdata(APPID, xdata)
    msp.add_text(text, height=2.6, dxfattribs={"layer": "PID-INSTRUMENT"}).set_placement(
        ((x0 + x1) / 2, (y0 + y1) / 2), align=TextEntityAlignment.MIDDLE_CENTER)


def write(drawing: Drawing, path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    to_document(drawing).saveas(path)
    return path


def oda_converter() -> str | None:
    """ODA File Converter, if it is installed. Free download from the ODA."""
    found = shutil.which("ODAFileConverter")
    if found:
        return found
    mac = Path("/Applications/ODAFileConverter.app/Contents/MacOS/"
               "ODAFileConverter")
    return str(mac) if mac.exists() else None


def to_dwg(drawing: Drawing, path: str | Path,
           version: str = "ACAD2018") -> Path:
    """A real .dwg, via ODA File Converter.

    Raises if the converter is missing — the DXF is always the reliable path,
    and every CAD on the market saves DXF to DWG itself.
    """
    exe = oda_converter()
    if not exe:
        raise RuntimeError(
            "没装 ODA File Converter，写不了 .dwg。"
            "要么装它（https://www.opendesign.com/guestfiles/oda_file_converter），"
            "要么用 dxf.write() 出 DXF，CAD 里另存为 DWG。")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as src, tempfile.TemporaryDirectory() as dst:
        write(drawing, Path(src) / f"{path.stem}.dxf")
        subprocess.run([exe, src, dst, version, "DWG", "0", "1"],
                       check=True, capture_output=True)
        produced = Path(dst) / f"{path.stem}.dwg"
        if not produced.exists():
            raise RuntimeError(f"ODA 没有产出 {produced.name}")
        path.write_bytes(produced.read_bytes())
    return path
