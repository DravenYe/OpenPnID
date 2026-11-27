"""把读入的图纸转成无向拓扑图，并标出检修范围与能量源。

按无向图处理：流向对倒灌没有意义，止回阀本来也不能作隔离手段（§2.1）。
"""
from __future__ import annotations

from dataclasses import dataclass

import networkx as nx

from .dexpi_io import Drawing, DrawingNotSupported
from .rules import RuleSet

__all__ = ["DrawingNotSupported", "NodeInfo", "Topology", "match_off_page"]


def _dn(value: str | None) -> str | None:
    """图纸里的管径多半只有数字，给人看和给 AI 看都要带上 DN。"""
    return f"DN {value}" if value and value.strip().isdigit() else value


def _connected_pipes(drawing: Drawing) -> list:
    """两端都按 ID 接上的管段。

    导入器能按坐标把悬空的一端配到最近的管嘴，那是推断，图纸数据里没有这条连接。
    它们留在 dangling 里由人确认，不进拓扑（§7.4 不许猜）。
    """
    return [p for p in drawing.plant.pipes if not p.inferred_end]


def off_page_connectors(drawing: Drawing) -> list[dict]:
    """图上的跨页连接符，连同它写明的对方和它所在管线的标识。

    配对先看跨页符自己写明的对方：DEXPI 2.0.1 的
    PipeOffPageConnectorReferenceByNumber 带 ReferencedDrawingNumber（对方所在的图号）
    和 ReferencedConnectorNumber（对方的连接符编号，规范第 355 页），Proteus 也有对应写法；
    没写的再按管线号——管线号唯一标识一条管线，在哪张图上进、哪张图上出，按它对得上。
    """
    line_of: dict[str, dict] = {}
    for pipe in drawing.plant.pipes:
        for end in (pipe.from_item, pipe.to_item):
            line_of.setdefault(end, {"line_number": pipe.line_number,
                                     "fluid_code": pipe.fluid_code,
                                     "dn": pipe.dn})
    for end in drawing.plant.open_ends:
        if end.item:
            line_of.setdefault(end.item, {"line_number": end.line_number,
                                          "fluid_code": end.fluid_code, "dn": end.dn})

    out = []
    for item in drawing.plant.items:
        cls = item.dexpi_class
        if item.kind != "off_page" or "Signal" in cls:
            continue
        line = line_of.get(item.id, {})
        out.append({
            "id": drawing.keys[item.id],
            "drawing_no": drawing.drawing_no,
            "type": cls,
            # FlowIn = 介质从别的图流进本图；FlowOut = 流向别的图
            "direction": "in" if "FlowIn" in cls else
                         "out" if "FlowOut" in cls else "unknown",
            "line_number": line.get("line_number"),
            "fluid_code": line.get("fluid_code"),
            "dn": _dn(line.get("dn")),
            # what the connector itself says (FINDINGS-DEXPI D-10)
            "number": (item.off_page.number if item.off_page and item.off_page.number
                       else item.tag),
            "ref_drawing": item.off_page.ref_drawing if item.off_page else None,
            "ref_connector": item.off_page.ref_connector if item.off_page else None,
        })
    return out


def match_off_page(connectors: list[dict]) -> tuple[list[dict], list[dict]]:
    """把跨页符两两配对。返回 (已配对, 未配对)。

    先按跨页符写明的对方：一头写着另一头所在的图号（和连接符编号，写了就要对上），
    分属不同图纸、方向一头进一头出，记 `by: reference`。剩下的按管线号：
    管线号相同、分属不同图纸、方向一头进一头出，记 `by: line_number`。
    两样都没有、或找不到对家的，一律进未配对——**不允许猜**。
    未配对的跨页符仍然是能量通路的断点，必须保持 blocking（§7.4）。
    """
    matched: list[dict] = []
    used: set[str] = set()

    def names(a: dict, b: dict) -> bool:
        """`a` says it continues at `b`."""
        return (bool(a.get("ref_drawing")) and a["ref_drawing"] == b["drawing_no"]
                and (not a.get("ref_connector") or a["ref_connector"] == b.get("number")))

    for a in connectors:
        if a["id"] in used or not a.get("ref_drawing"):
            continue
        for b in connectors:
            if (b["id"] in used or b["id"] == a["id"] or b["drawing_no"] == a["drawing_no"]
                    or {a["direction"], b["direction"]} != {"in", "out"}):
                continue
            if names(a, b) and (not b.get("ref_drawing") or names(b, a)):
                matched.append({"line_number": a["line_number"] or b["line_number"],
                                "fluid_code": a["fluid_code"] or b["fluid_code"],
                                "dn": a["dn"] or b["dn"], "ends": [a, b], "by": "reference"})
                used |= {a["id"], b["id"]}
                break
    for a in connectors:
        if a["id"] in used or not a["line_number"]:
            continue
        for b in connectors:
            if b["id"] in used or b["id"] == a["id"]:
                continue
            if (b["line_number"] == a["line_number"]
                    and b["drawing_no"] != a["drawing_no"]
                    and {a["direction"], b["direction"]} == {"in", "out"}):
                matched.append({"line_number": a["line_number"],
                                "fluid_code": a["fluid_code"] or b["fluid_code"],
                                "dn": a["dn"] or b["dn"], "ends": [a, b], "by": "line_number"})
                used |= {a["id"], b["id"]}
                break
    unmatched = [c for c in connectors if c["id"] not in used]
    return matched, unmatched


def dangling_connections(drawing: Drawing) -> list[dict]:
    """一端悬空的管线。

    图上没有这条边，隔离计算自然也算不到它。但这些管线在图纸上真实存在，
    悬空的那一端可能通向本图之外的设备——那就是一条工具看不见的能量通路，
    必须报出来由人确认（§7.4 不许静默降级）。
    """
    plant = drawing.plant

    def where(item_id, port_name):
        if not item_id:
            return None
        item = plant.get(item_id)
        port = next((p for p in item.ports if p.name == port_name), None)
        return (f"{item.tag or item.dexpi_class}.{(port.sub_tag if port else None) or '?'}"
                if item.kind == "equipment" else item.dexpi_class)

    out = [{"line_number": e.line_number, "fluid_code": e.fluid_code, "dn": _dn(e.dn),
            "connected_end": where(e.item, e.port), "dangling_end": e.side,
            "probable_end": None} for e in plant.open_ends]
    for p in plant.pipes:
        if p.inferred_end:
            near, near_port, guess = ((p.from_item, p.from_port, p.to_item)
                                      if p.inferred_end == "target"
                                      else (p.to_item, p.to_port, p.from_item))
            out.append({"line_number": p.line_number, "fluid_code": p.fluid_code,
                        "dn": _dn(p.dn), "connected_end": where(near, near_port),
                        "dangling_end": p.inferred_end, "probable_end": guess})
    return out


def chamber_map(drawing: Drawing) -> tuple[dict[str, dict], dict[frozenset, dict]]:
    """多腔设备的腔室划分，以及每条管线接在设备的哪个腔室上。

    换热器有壳程和管程两侧，**物理上并不连通**（除非内漏）。整台设备是一个图
    节点时，两侧的接管都挂在它上面，于是"壳程→设备→管程"在图上成了一条通路——
    这是幻影，会让边界分析凭空多出不存在的能量通路，也可能让最小割选错阀。

    DEXPI 的 Nozzle 带 chamber 引用，可以精确分辨，不必靠猜。

    返回 (多腔设备 -> {腔室 id: [接管名]}, 边 -> {设备 uuid: 腔室 id})。
    """
    chambers: dict[str, dict] = {}
    for item in drawing.plant.items:
        for port in item.ports:
            if port.chamber_id:
                chambers.setdefault(drawing.keys[item.id], {}).setdefault(
                    port.chamber_id, []).append(port.sub_tag or port.name)
    # 只有真正分腔的设备才需要拆；单腔设备照原样当一个节点
    multi = {uuid: chs for uuid, chs in chambers.items() if len(chs) > 1}

    ends: dict[frozenset, dict] = {}
    for pipe in _connected_pipes(drawing):
        mapping = {}
        for item_id, port_name in ((pipe.from_item, pipe.from_port),
                                   (pipe.to_item, pipe.to_port)):
            key = drawing.keys[item_id]
            if key in multi:
                mapping[key] = drawing.plant.get(item_id).port(port_name).chamber_id
        if mapping:
            ends[frozenset((drawing.keys[pipe.from_item],
                            drawing.keys[pipe.to_item]))] = mapping
    return multi, ends


def piping_attributes(drawing: Drawing) -> dict[frozenset, dict]:
    """(两端 uuid) -> 该段管线的属性：管线号、介质代码、DN、管道等级。

    没有管线号和介质，AI 拿到的边就只是一对匿名 UUID，无法自己重算旁路，
    也无法判断措施配不配得上介质（§2.5 证据层）。

    键用 frozenset：隔离计算按无向图做，流向对倒灌没有意义。
    """
    return {
        frozenset((drawing.keys[p.from_item], drawing.keys[p.to_item])): {
            "line_number": p.line_number, "fluid_code": p.fluid_code,
            "dn": _dn(p.dn), "piping_class": p.piping_class,
            "segment": p.attrs.get("SegmentNumberAssignmentClass"),
            "connection_type": "PipingConnection"}
        for p in _connected_pipes(drawing)
    }


def plant_graph(drawing: Drawing) -> nx.Graph:
    """图上的对象和它们之间的边。

    节点：带接管的设备、管线上的元件、跨页符、执行机构、仪表。
    边：工艺管段，以及仪表和执行机构的关联。后两种不是流体通路，由各自的
    dexpi_class 区分，分类归规则集管。

    简单图一对节点只有一条边，同一对节点上的几种关系（比如仪表对一台阀既有测量线
    又有信号线）都记在 dexpi_classes 里；dexpi_class 是最先加上的那种。
    """
    plant, keys = drawing.plant, drawing.keys
    graph = nx.Graph()

    def relate(a: str, b: str, dexpi_class: str) -> None:
        if graph.has_edge(a, b):
            classes = graph[a][b]["dexpi_classes"]
            if dexpi_class not in classes:
                classes.append(dexpi_class)
        else:
            graph.add_edge(a, b, dexpi_class=dexpi_class, dexpi_classes=[dexpi_class])

    def add(item_id: str, dexpi_class: str, tag: str | None, kind: str = "") -> None:
        graph.add_node(keys[item_id], dexpi_class=dexpi_class, tagName=tag, kind=kind)

    actuators = {actuator for actuator, _ in plant.actuations}
    for item in plant.items:
        if ((item.kind == "equipment" and item.ports)
                or item.kind in ("piping_component", "off_page")
                or item.id in actuators):
            number = item.off_page.number if item.off_page else None
            add(item.id, item.dexpi_class, item.tag or number, item.kind)
    for pipe in _connected_pipes(drawing):
        relate(keys[pipe.from_item], keys[pipe.to_item], "PipingConnection")
    for actuator, valve in plant.actuations:
        relate(keys[actuator], keys[valve], "OperatedValveReference")
    for bubble in plant.bubbles:
        add(bubble.id, "ProcessInstrumentationFunction", bubble.tag)
        for other, kind in ((bubble.attached_to, "MeasuringLineFunction"),
                            (bubble.signal_to, "SignalConveyingFunction")):
            if other in keys and keys[other] in graph:
                relate(keys[bubble.id], keys[other], kind)
    return graph


@dataclass
class NodeInfo:
    uuid: str
    proteus_id: str | None
    dexpi_class: str
    tag: str | None
    xy_svg: tuple[float, float] | None
    drawing_no: str
    chamber: str | None = None          # 多腔设备的腔室，按接管名标识，如 "N1+N2"
    base_proteus_id: str | None = None  # 拆分前的设备（图纸上的那一个符号）
    stable_id: str | None = None        # 跨改版稳定标识，见 dexpi_io.stable_id_of
    kind: str = ""                      # equipment | piping_component | off_page …

    def label(self) -> str:
        base = self.tag or self.base_proteus_id or self.proteus_id or self.dexpi_class
        return f"{base}[{self.chamber}]" if self.chamber else base


_MISSING = NodeInfo(uuid="", proteus_id=None, dexpi_class="", tag=None,
                    xy_svg=None, drawing_no="")


class Topology:
    def __init__(self, drawing: Drawing, rules: RuleSet,
                 extra_drawings: list[Drawing] | None = None):
        """drawing 是主图（标注图渲染在它上面）；extra_drawings 参与隔离计算。

        多张图时按管线号配对跨页连接符，配上的接成一条边——能量通路不再
        在图纸边界上断掉。配不上的保持 blocking，不许猜。
        """
        self.drawing = drawing
        self.rules = rules
        self.drawings = [drawing] + list(extra_drawings or [])

        self.full_graph = nx.Graph()
        self.graph = nx.Graph()
        self.nodes: dict[str, NodeInfo] = {}
        self.piping: dict[frozenset, dict] = {}
        self.excluded_edges: list[tuple[str, str, str]] = []
        self.unclassified_edges: list[tuple[str, str, str]] = []
        self.chambers: dict[str, dict] = {}
        self.split_nodes: dict[str, list[str]] = {}
        self.dangling: list[dict] = []

        connectors: list[dict] = []
        for item in self.drawings:
            self._absorb(item)
            connectors += off_page_connectors(item)

        self.off_page_matched, self.off_page_unmatched = match_off_page(connectors)
        self._link_off_page()

    def _absorb(self, drawing: Drawing) -> None:
        """把一张图的拓扑并进来。多图时各图的节点 uuid 不会撞（都是 uuid4）。"""
        full = plant_graph(drawing)

        # 只有工艺管道边参与隔离计算。仪表信号关联若混进来，会让
        # "液位计 → 执行机构 → 调节阀" 这类信号通路被当成流体通路。
        # 被排除的边不丢弃，留在 excluded_edges 里由 Plan 写进 known_gaps。
        # full_graph 保留全部边（含仪表关联）——控制阀识别要靠执行机构那条边；
        # graph 只含工艺管道边，是隔离计算唯一使用的图。
        self.full_graph.add_nodes_from(full.nodes(data=True))
        self.full_graph.add_edges_from(full.edges(data=True))
        self.graph.add_nodes_from(full.nodes(data=True))
        for a, b, data in full.edges(data=True):
            classes = data.get("dexpi_classes") or [data.get("dexpi_class") or "Unknown"]
            for cls_ in classes:
                if cls_ in self.rules.process_edges:
                    self.graph.add_edge(a, b, **data)
                elif cls_ in self.rules.non_process_edges:
                    self.excluded_edges.append((a, b, cls_))
                else:
                    # 没表过态的边类：按工艺边处理（保守——宁可多算一条通路），但要报出来
                    self.graph.add_edge(a, b, **data)
                    self.unclassified_edges.append((a, b, cls_))

        self.piping.update(piping_attributes(drawing))
        pid_of = {key: pid for pid, key in drawing.keys.items()}
        for uuid, data in full.nodes(data=True):
            pid = pid_of[uuid]
            self.nodes[uuid] = NodeInfo(
                uuid=uuid,
                proteus_id=pid,
                dexpi_class=data.get("dexpi_class") or "Unknown",
                tag=data.get("tagName"),
                xy_svg=drawing.xy_svg(pid),
                drawing_no=drawing.drawing_no,
                stable_id=drawing.stable_ids.get(pid),
                kind=data.get("kind", ""),
            )

        chambers, chamber_ends = chamber_map(drawing)
        self.chambers.update(chambers)
        self._split_chambers(chamber_ends, chambers)
        self.dangling += dangling_connections(drawing)

    def _link_off_page(self) -> None:
        """把配对上的跨页符接成一条边，让能量通路跨过图纸边界。"""
        for match in self.off_page_matched:
            a, b = (end["id"] for end in match["ends"])
            if a not in self.graph or b not in self.graph:
                continue
            self.graph.add_edge(a, b, dexpi_class="OffPageLink", cross_page=True)
            self.piping[frozenset((a, b))] = {
                "line_number": match["line_number"],
                "fluid_code": match["fluid_code"], "dn": match["dn"],
                "piping_class": None, "segment": None,
                "connection_type": "CrossPageLink",
            }

    def _split_chambers(self, chamber_ends: dict[frozenset, dict],
                        chambers: dict[str, dict]) -> None:
        """把多腔设备按腔室拆成互不相连的节点，消除穿设备的幻影通路。

        拆完之后，"壳程→设备→管程"在图上不再连通，最小割和通路枚举都会
        自动得到正确结果——不必在算法里到处打补丁。

        接不上腔室的边（图纸没给 chamber）保守起见留在第一个腔室上，
        并登记到 unclassified_edges 由 Plan 报进 known_gaps：宁可多算一条通路，
        也不能悄悄断开一条真实存在的。
        """
        for uuid, groups in chambers.items():
            if uuid not in self.graph:
                continue
            base = self.nodes[uuid]
            order = sorted(groups)                         # 腔室 id 排序，保证可重现
            new_ids = {}
            for ch in order:
                nozzles = "+".join(sorted(groups[ch]))
                new_uuid = f"{uuid}::{ch}"
                new_ids[ch] = new_uuid
                self.nodes[new_uuid] = NodeInfo(
                    uuid=new_uuid,
                    proteus_id=f"{base.proteus_id}::{nozzles}" if base.proteus_id else None,
                    dexpi_class=base.dexpi_class, tag=base.tag,
                    xy_svg=base.xy_svg, drawing_no=base.drawing_no,
                    chamber=nozzles, base_proteus_id=base.proteus_id,
                    stable_id=f"{base.stable_id}::{nozzles}" if base.stable_id else None,
                    kind=base.kind,
                )
            self.split_nodes[uuid] = [new_ids[ch] for ch in order]

            for neighbour in list(self.graph.neighbors(uuid)):
                data = self.graph.get_edge_data(uuid, neighbour) or {}
                ch = (chamber_ends.get(frozenset((uuid, neighbour))) or {}).get(uuid)
                if ch not in new_ids:
                    ch = order[0]
                    self.unclassified_edges.append(
                        (uuid, neighbour, f"{base.label()} 接管未标腔室"))
                self.graph.add_edge(new_ids[ch], neighbour, **data)
                # 管线属性跟着搬到拆分后的那条边上，否则管线号/介质会丢
                attrs = self.piping.get(frozenset((uuid, neighbour)))
                if attrs:
                    self.piping[frozenset((new_ids[ch], neighbour))] = attrs
            self.graph.remove_node(uuid)
            del self.nodes[uuid]

    # -- 分类 ---------------------------------------------------------------

    def isolatable_nodes(self) -> set[str]:
        """可作隔离点的阀。按规则集策略排除控制阀。"""
        candidates = {
            u for u, n in self.nodes.items()
            if n.dexpi_class in self.rules.isolatable
        }
        if self.rules.control_valve_policy == "exclude":
            candidates -= self.control_valve_nodes()
        return candidates

    def control_valve_nodes(self) -> set[str]:
        """与执行机构相邻的阀即控制阀。

        控制阀内漏、不具备可靠上锁条件、故障位不是隔离保证，
        多数 LOTO 规程不允许其作为主隔离手段（策略见规则集）。
        """
        actuators = self.rules.actuators
        return {
            u for u, n in self.nodes.items()
            if n.dexpi_class in self.rules.isolatable
            and u in self.full_graph
            # full_graph 未做腔室拆分（仪表关联不分腔），邻居里可能有已被拆掉的
            # 设备本体，查不到就跳过——设备本体本来也不会是执行机构
            and any((self.nodes.get(v) or _MISSING).dexpi_class in actuators
                    for v in self.full_graph.neighbors(u))
        }

    def unclassified_node_uuids(self) -> set[str]:
        """同 unclassified_nodes()，但给 uuid 集合，供路径判断用。"""
        known = self.rules.known_classes()
        return {u for u, n in self.nodes.items() if n.dexpi_class not in known}

    def unclassified_nodes(self) -> dict[str, list[str]]:
        """规则集没有表过态的对象类 -> 这些对象的标识。

        这类对象既没被认定为能量源，也没被认定为可隔离，
        默认沉默处理等于静默漏项——必须报出来并降低方案置信度。
        """
        known = self.rules.known_classes()
        out: dict[str, list[str]] = {}
        for n in self.nodes.values():
            if n.dexpi_class not in known:
                out.setdefault(n.dexpi_class, []).append(n.label())
        return out

    def energy_sources(self, exclude: set[str] = frozenset()) -> list[str]:
        """规则集点名的能量源，加上它没表过态的设备。

        一台没归类的设备可能是压缩机。不把它当能量源，它那一侧就不算边界，
        方案会在漏掉一条通路的情况下报完备。多算一个不会出事。
        """
        src_classes = self.rules.energy_sources
        known = self.rules.known_classes()
        return [
            u for u, n in self.nodes.items()
            if u not in exclude and (
                n.dexpi_class in src_classes
                or (n.kind == "equipment" and n.dexpi_class not in known))
        ]

    def find_by_tag(self, tag: str) -> list[str]:
        return [u for u, n in self.nodes.items() if n.tag == tag]

    def find_by_label(self, text: str) -> list[str]:
        """按位号或 Proteus ID 找对象——工程师在措施里填的可能是任一种写法。"""
        text = (text or "").strip()
        if not text:
            return []
        return [u for u, n in self.nodes.items()
                if text in (n.tag, n.proteus_id, n.base_proteus_id)]

    def find_by_class(self, dexpi_class: str) -> list[str]:
        return [u for u, n in self.nodes.items() if n.dexpi_class == dexpi_class]

    # -- 序列化 -------------------------------------------------------------

    def edge_info(self, a: str, b: str) -> dict:
        """一段管线的图纸属性。不在表里（如仪表边）返回空字典。"""
        return self.piping.get(frozenset((a, b)), {})

    def as_dict(self, hops: int | None = None, around: list[str] | None = None) -> dict:
        """导出局部拓扑，供 AI 独立重算（§2.5 证据层）。

        节点带稳定的 proteus_id 和分类标记，边带管线号、介质、DN——
        这样模型不必相信本文件的结论，可以自己在这张图上重算一遍覆盖。
        """
        keep = set(self.graph.nodes())
        if hops is not None and around:
            keep = set()
            for seed in around:
                keep |= set(nx.single_source_shortest_path_length(
                    self.graph, seed, cutoff=hops))
        isolatable = self.isolatable_nodes()
        control_valves = self.control_valve_nodes()
        sources = set(self.energy_sources())
        unclassified = self.unclassified_node_uuids()
        return {
            "hops": hops,
            "scope_note": "第一版为单图子图；跨图时 nodes 的 drawing_no 会出现多值",
            "id_note": "proteus_id 跨加载稳定，uuid 每次加载都会变——"
                       "引用一律用 proteus_id，uuid 仅供本文件内部对照",
            "nodes": [
                {"proteus_id": self.nodes[u].proteus_id, "uuid": u,
                 "tag": self.nodes[u].tag, "type": self.nodes[u].dexpi_class,
                 "drawing_no": self.nodes[u].drawing_no,
                 "xy_svg": self.nodes[u].xy_svg,
                 # 以下四项让模型不必猜规则集怎么分类，可自行重算割集
                 "isolatable": u in isolatable,
                 "control_valve": u in control_valves,
                 "energy_source": u in sources,
                 "unclassified": u in unclassified}
                for u in sorted(keep)
            ],
            "edges": [
                {"from": self.nodes[a].proteus_id, "to": self.nodes[b].proteus_id,
                 "from_uuid": a, "to_uuid": b, **self.edge_info(a, b)}
                for a, b in self.graph.edges() if a in keep and b in keep
            ],
            "edge_attribute_note": (
                "line_number/fluid_code/dn/piping_class 取自 DEXPI 图纸属性，不是人工填报。"
                "属性为空说明图纸本身没填，不代表该管线不存在这些属性"),
        }
