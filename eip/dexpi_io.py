"""载入 DEXPI/Proteus XML，并取回每个对象在图纸上的坐标与稳定标识。

对象和连接由 OpenPnID 的导入器读出；这里再从原始 XML 取两样它不管的东西：
Proteus 坐标系下的位置（标注图要叠在原图上），和 `命名空间:PersistentID`。
"""
from __future__ import annotations

import hashlib
import uuid
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from openpnid.importer import Report, load as read_proteus
from openpnid.model import Drawing as Plant


class DrawingNotSupported(RuntimeError):
    """这份文件读不成一张图。"""


@dataclass
class Drawing:
    """一张已解析的 P&ID。"""

    path: Path
    drawing_no: str
    plant: Plant                       # 导入器读出的对象与连接
    report: Report                     # 读取过程中的缺口，见 open_ends / skipped
    keys: dict[str, str]               # Proteus 本地 ID -> 运行时 UUID
    coords: dict[str, tuple[float, float]]  # Proteus ID -> (x, y)，Proteus 坐标系
    extent: tuple[float, float]        # (宽, 高)，单位 mm
    sha256: str
    svg_path: Path | None = None
    stable_ids: dict[str, str] = field(default_factory=dict)  # Proteus ID -> 稳定标识
    unparsed: list[str] = field(default_factory=list)

    def xy_svg(self, proteus_id: str) -> tuple[float, float] | None:
        """取 SVG 坐标系下的位置。Proteus 的 Y 轴下为零，SVG 上为零。"""
        xy = self.coords.get(proteus_id)
        if xy is None:
            return None
        return xy[0], self.extent[1] - xy[1]


def stable_id_of(el: ET.Element) -> str | None:
    """元素的跨改版稳定标识：`命名空间:PersistentID`。

    Proteus 的 `ID` 只保证文件内唯一，改一版就可能指向别的对象；`PersistentID`
    才是发行系统承诺跨导出不变的那个。带上命名空间，是因为一张图里可以同时有
    多个系统发的标识。没有就是没有，不从 `ID` 推导。
    """
    node = el.find("PersistentID")
    ident = node.get("Identifier") if node is not None else None
    if not ident:
        return None
    context = node.get("Context")
    return f"{context}:{ident}" if context else ident


def _proteus_positions(root: ET.Element) -> tuple[dict, dict, tuple[float, float]]:
    """坐标和稳定标识，都按原始 Proteus XML 里写的取。"""
    max_node = root.find(".//Extent/Max")
    extent = (
        (float(max_node.get("X")), float(max_node.get("Y")))
        if max_node is not None
        else (420.0, 297.0)
    )
    coords: dict[str, tuple[float, float]] = {}
    stable_ids: dict[str, str] = {}
    for el in root.iter():
        pid = el.get("ID")
        loc = el.find("Position/Location")
        if pid and loc is not None:
            coords[pid] = (float(loc.get("X")), float(loc.get("Y")))
        stable = stable_id_of(el) if pid else None
        if stable:
            stable_ids[pid] = stable
    return coords, stable_ids, extent


def load_drawing(xml_path: str | Path, drawing_no: str | None = None) -> Drawing:
    path = Path(xml_path)
    try:
        plant, report = read_proteus(path)
    except ValueError as exc:
        raise DrawingNotSupported(f"{path.name} 读不成图纸：{exc}") from exc

    # 节点键每次加载都新发：Proteus ID 在多图之间会撞，而方案文件本来就不该
    # 存它。跨加载要靠 stable_id / proteus_id，见 plan._Resolver。
    keys = {pid: str(uuid.uuid4()) for pid in (
        *(i.id for i in plant.items), *(b.id for b in plant.bubbles))}

    root = ET.parse(path).getroot()
    if root.tag == "Model":
        # DEXPI XML：图形层和标识都已经由导入器读好了，没有 Proteus 坐标系要对齐。
        extent = (plant.width, plant.height)
        objects = [*plant.items, *plant.bubbles]
        coords = {o.id: (o.x, o.y) for o in objects}
        stable_ids = {
            o.id: (f"{o.persistent_context}:{o.persistent_id}"
                   if o.persistent_context else o.persistent_id)
            for o in objects if o.persistent_id}
    else:
        coords, stable_ids, extent = _proteus_positions(root)

    svg = path.with_suffix(".svg")
    return Drawing(
        path=path,
        drawing_no=drawing_no or path.stem,
        plant=plant,
        report=report,
        keys=keys,
        coords=coords,
        extent=extent,
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        svg_path=svg if svg.exists() else None,
        stable_ids=stable_ids,
    )
