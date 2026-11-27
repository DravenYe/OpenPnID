"""隔离边界计算：候选割集、逐源边界分析、编辑后的覆盖重算。

两件事必须分清（项目说明 §2.6）：
  - 候选割集是算法给的建议，工程师可以不采纳；
  - 覆盖性是算法算的事实，工程师说了不算——人工加的盲板也要由这里验证。
"""
from __future__ import annotations

from dataclasses import dataclass, field

import networkx as nx

from .topology import Topology

BIG = 10**6

# 一条边界最多枚举多少条通路。全枚举在大图上会组合爆炸，但只给一条最短路
# 又会让模型看不见旁路——取上限并如实标注被截断（§7.4：不许静默降级）。
MAX_PATHS = 12

# 枚举一条边界的通路时，最多展开多少个节点。没有它，在有环路的大图上，
# 深度优先枚举会先走遍整片图才肯放弃（整套装置的管网一个设备要算几分钟）。
# 超了就标"截断"，同样不许静默降级；被截断时旁路是否存在另有兜底，见 _alternative。
EXPAND_LIMIT = 5_000


@dataclass
class Cut:
    """一次隔离动作在图上切掉了什么。"""

    nodes: set[str] = field(default_factory=set)
    edges: set[tuple[str, str]] = field(default_factory=set)

    def apply(self, graph: nx.Graph) -> nx.Graph:
        g = graph.copy()
        g.remove_nodes_from(self.nodes & set(g.nodes()))
        for a, b in self.edges:
            if g.has_edge(a, b):
                g.remove_edge(a, b)
        return g


@dataclass
class Boundary:
    boundary_id: str
    source_uuid: str
    source_class: str
    source_label: str
    source_type: str
    note: str
    path: list[str]            # 源 -> 范围的一条代表性路径（未隔离时）
    paths: list[list[str]] = field(default_factory=list)
    """源 -> 范围的全部简单通路（至多 MAX_PATHS 条）。旁路就藏在这里面：
    只给最短路，模型无法独立发现"还有另一条路通向检修范围"。"""
    paths_truncated: bool = False
    originally_connected: bool = False
    """未做任何隔离时，该源是否真的通向检修范围。

    为 False 的边界会显示成"已切断"，但那不是隔离的功劳——它本来就不通。
    两者混在一起，"8/8 已切断"会让人以为做了 8 处隔离。"""
    in_graph: bool = True
    """源是否出现在拓扑图里。False 表示本图没有它的任何连接信息（例如
    换热器另一侧的管线端点悬空未被解析），这是盲区，不能当作"无需隔离"。"""
    medium: str | None = None          # 取自图纸管线属性，不是人工填报
    media: list[str] = field(default_factory=list)
    lines: list[str] = field(default_factory=list)   # 通路经过的管线号
    isolatable_by_valves: bool = False  # 是否存在纯阀门割集（按规则集当前策略）
    blocked_by_control_valves: list[str] = field(default_factory=list)
    """按策略被排除的控制阀。非空说明：这条边界本来可隔离，只是可用的阀都是控制阀。"""
    covered: bool = False       # 当前方案下是否已被切断
    handled_by: list[str] = field(default_factory=list)   # 必需点：撤掉它这条边界就重新连通
    cut_by_any: list[str] = field(default_factory=list)   # 单独作用即可切断它的点


def _min_node_cut(topo: Topology, sources: list[str], scope: list[str],
                  allowed: set[str]) -> tuple[float, list[str]]:
    """在 allowed 节点上求最小割。返回 (割值, 割集)；割值 >= BIG 表示不可行。"""
    g = topo.graph
    h = nx.DiGraph()
    # 检修对象或能量源可能一个都不在图里（设备没接管线），这时没有割可求，不是错误。
    h.add_nodes_from(("SRC", "SNK"))
    for n in g.nodes():
        h.add_edge((n, "i"), (n, "o"), capacity=1 if n in allowed else BIG)
    for a, b in g.edges():
        h.add_edge((a, "o"), (b, "i"), capacity=BIG)
        h.add_edge((b, "o"), (a, "i"), capacity=BIG)
    for s in sources:
        h.add_edge("SRC", (s, "i"), capacity=BIG)
    for t in scope:
        h.add_edge((t, "o"), "SNK", capacity=BIG)
    if not nx.has_path(h, "SRC", "SNK"):
        return 0.0, []
    value, (reachable, _) = nx.minimum_cut(h, "SRC", "SNK")
    cut = [n for n in g.nodes()
           if (n, "i") in reachable and (n, "o") not in reachable]
    return value, cut


def _blocked_nodes(topo: Topology, scope: list[str], allowed: set[str]) -> set[str]:
    """不经过 allowed 里的任何节点就能走到检修范围的全部节点。

    一个能量源"纯阀门无解"，当且仅当它在这个集合里：去掉所有能用的阀之后它仍然通着。
    这和"最小割值 >= BIG"是同一件事，但只要对检修范围做一次广度优先，
    不用对每个源各跑一次网络流——整套装置有上百个能量源时，后者要算几分钟。
    """
    g = topo.graph
    live = [s for s in scope if s in g]
    seen = set(live)
    queue = list(live)
    for u in queue:
        for v in g[u]:
            if v not in seen and v not in allowed:
                seen.add(v)
                queue.append(v)
    return seen


def candidate_cut(topo: Topology, scope: list[str], sources: list[str],
                  banned: frozenset[str] = frozenset(),
                  ) -> tuple[list[str], list[str]]:
    """算法建议的候选隔离点。

    对纯阀门无解的能量源不做静默降级（§7.4）：把它们摘出来单独返回，
    由调用方写进 unresolved_issues 并阻断审批。对剩下可解的部分照常给出最小割。

    banned 用于枚举备选方案：禁掉某些阀后重算，得到结构不同的另一个割集。
    """
    allowed = topo.isolatable_nodes() - set(scope) - set(sources) - banned
    blocked_nodes = _blocked_nodes(topo, scope, allowed)
    unresolvable = [s for s in sources if s in blocked_nodes]
    solvable = [s for s in sources if s not in unresolvable]
    if not solvable:
        return [], unresolvable
    _, cut = _min_node_cut(topo, solvable, scope, allowed)
    return cut, unresolvable


def candidate_plans(topo: Topology, scope: list[str], sources: list[str],
                    k: int = 3) -> list[tuple[list[str], list[str]]]:
    """枚举 k 个结构不同的候选割集（§2.1：给 2–3 个候选，由工程师选）。

    做法是逐个禁掉已出现过的隔离点再重算。最少上锁数往往不是现场最优解——
    阀门可达性、是否完好、是否在受限空间，工具都不知道，所以必须给出选择余地。
    每个候选覆盖的能量源可能不同，调用方要把差异一并呈现，不能只比较点数。
    """
    base_cut, base_unresolvable = candidate_cut(topo, scope, sources)
    if not base_cut:
        return []
    baseline = frozenset(base_unresolvable)

    plans: list[tuple[list[str], list[str]]] = [(base_cut, base_unresolvable)]
    seen: set[frozenset[str]] = {frozenset(base_cut)}
    frontier: list[frozenset[str]] = [frozenset({n}) for n in base_cut]

    while frontier and len(plans) < k:
        banned = frontier.pop(0)
        cut, unresolvable = candidate_cut(topo, scope, sources, banned)
        key = frozenset(cut)
        if not cut or key in seen:
            continue
        # 禁掉某个阀后若有更多能量源变成无解，那不是备选方案，是降级方案，丢弃。
        # 真正的备选必须覆盖同一组能量源，只是用了不同的阀。
        if frozenset(unresolvable) != baseline:
            continue
        seen.add(key)
        plans.append((cut, unresolvable))
        for node in cut:
            frontier.append(banned | {node})
    return plans


class _PathIndex:
    """给"源到检修范围的通路"枚举用的索引，对一次分析只建一次。

    两点之间的简单通路只可能经过块割点树上这两点之间那条链上的双连通块，
    其余节点永远不会出现在任何简单通路里。把深度优先限制在这些块里，枚举就是精确的，
    而且管网大多是树状加少量环，这些块都很小。
    """

    SINK = ("__sink__",)

    def __init__(self, topo: Topology, scope: list[str]):
        g = topo.graph
        self.g = g
        self.targets = set(scope) & set(g.nodes())
        # 到最近检修对象的距离（多源广度优先）。不在里面的节点就是不连通
        self.dist = {t: 0 for t in self.targets}
        queue = list(self.targets)
        for u in queue:
            for v in g[u]:
                if v not in self.dist:
                    self.dist[v] = self.dist[u] + 1
                    queue.append(v)
        # 每个节点的邻居按离检修对象的距离排好，深度优先时离得近的先走
        self.adj = {n: sorted((m for m in g[n] if m in self.dist), key=self.dist.__getitem__)
                    for n in self.dist}
        # 块割点树：所有检修对象接到一个虚拟汇点上，这样多台设备同时检修也是一对点
        h = nx.Graph(g)
        for t in self.targets:
            h.add_edge(t, self.SINK)
        self.blocks = [frozenset(b) for b in nx.biconnected_components(h)]
        self.owner: dict = {}
        for i, blk in enumerate(self.blocks):
            for n in blk:
                self.owner.setdefault(n, []).append(i)
        self.tree = nx.Graph()
        for n, ids in self.owner.items():
            if len(ids) > 1:                      # 割点
                for i in ids:
                    self.tree.add_edge(("C", n), ("B", i))
            else:
                self.tree.add_node(("B", ids[0]))

    def _tree_node(self, n):
        ids = self.owner.get(n)
        if not ids:
            return None
        return ("C", n) if len(ids) > 1 else ("B", ids[0])

    def relevant(self, src: str) -> set | None:
        """源到检修范围的简单通路可能经过的全部节点；不连通返回 None。"""
        a, b = self._tree_node(src), self._tree_node(self.SINK)
        if a is None or b is None:
            return None
        try:
            chain = nx.shortest_path(self.tree, a, b)
        except (nx.NetworkXNoPath, nx.NodeNotFound):
            return None
        nodes: set = set()
        for kind, x in chain:
            if kind == "B":
                nodes |= self.blocks[x]
        return nodes


def _alternative(g, rel: set, src: str, targets: set, base: list[str]) -> list[str] | None:
    """枚举被截断、却只找到一条通路时，补一条不同的：逐条去掉最短通路上的边，看 src 还通不通。

    两条不同的简单通路，后者一定绕开了前者的某一条边，所以这个检查是完备的：
    它能保证"存在旁路"不会因为枚举被截断而漏报。
    """
    for a, b in zip(base, base[1:]):
        parent = {src: None}
        queue, hit = [src], None
        for u in queue:
            for v in g[u]:
                if v in parent or v not in rel or {u, v} == {a, b}:
                    continue
                parent[v] = u
                if v in targets:
                    hit = v
                    break
                queue.append(v)
            if hit is not None:
                break
        if hit is not None:
            path = [hit]
            while parent[path[-1]] is not None:
                path.append(parent[path[-1]])
            path.reverse()
            if path != base:
                return path
    return None


def _with_bypass(g, rel: set, src: str, targets: set, dist: dict, paths: list[list[str]]) -> list[list[str]]:
    """枚举被截断时，保证至少有最短通路，并且旁路存在就至少有两条。"""
    if not paths:                              # 一条都没找到：顺着距离往下走，必然走到检修对象
        node, path = src, [src]
        while node not in targets:
            node = min((m for m in g[node] if m in dist and m not in path), key=dist.__getitem__, default=None)
            if node is None:
                return paths
            path.append(node)
        paths = [path]
    if len(paths) == 1:
        alt = _alternative(g, rel, src, targets, paths[0])
        if alt:
            paths = paths + [alt]
    return paths


def _all_paths(topo: Topology, src: str, scope: list[str],
               index: _PathIndex | None = None) -> tuple[list[list[str]], bool]:
    """源到检修范围的简单通路（至多 MAX_PATHS 条），以及是否被截断。

    target 用整个 scope 而不是 scope[0]——多台设备同时检修时，通向任何一台
    的通路都是要隔离的通路。通路到第一个检修对象就停，不穿过它去找另一个。

    不连通的源直接返回。连通的源只在块割点树上相关的块里做深度优先，
    "离检修对象近的邻居先走"，所以第一条就是最短通路；找够 MAX_PATHS+1 条就停——
    多出来的那条只用来判断是不是被截断。展开节点数超过 EXPAND_LIMIT 也算截断。
    index 可以由调用方建一次传进来，不然这里临时建。
    """
    g = topo.graph
    if src not in g:
        return [], False
    index = index or _PathIndex(topo, scope)
    targets, dist = index.targets, index.dist
    if not targets or src in targets or src not in dist:
        return [], False
    rel = index.relevant(src)
    if rel is None:
        return [], False

    adj = index.adj

    def neighbours(node, onpath):
        return (m for m in adj[node] if m in rel and m not in onpath)

    paths: list[list[str]] = []
    current, onpath = [src], {src}
    stack = [neighbours(src, onpath)]
    expanded = 0
    while stack:
        nxt = next(stack[-1], None)
        if nxt is None:
            stack.pop()
            onpath.discard(current.pop())
            continue
        if nxt in onpath:
            continue
        if nxt in targets:
            if len(paths) >= MAX_PATHS:
                return paths, True
            paths.append(current + [nxt])
            continue
        expanded += 1
        if expanded > EXPAND_LIMIT:
            return _with_bypass(g, rel, src, targets, dist, paths), True
        current.append(nxt)
        onpath.add(nxt)
        stack.append(neighbours(nxt, onpath))
    return paths, False


def _piping_on(topo: Topology, paths: list[list[str]]) -> tuple[list[str], list[str]]:
    """这些通路上出现的介质代码与管线号，按首次出现排序。

    介质取自 DEXPI 的管线属性，不依赖工程师在 method_detail 里手抄——
    抄错了没人发现，图纸属性错了至少能追到图纸。
    """
    media, lines = [], []
    for path in paths:
        for a, b in zip(path, path[1:]):
            info = topo.edge_info(a, b)
            code, line = info.get("fluid_code"), info.get("line_number")
            if code and code not in media:
                media.append(code)
            if line and line not in lines:
                lines.append(line)
    return media, lines


def analyze_boundaries(topo: Topology, scope: list[str],
                       sources: list[str]) -> list[Boundary]:
    """逐个能量源做边界分析——§2.5 的证据层，AI 判断漏项的唯一依据，必须穷举。"""
    allowed = topo.isolatable_nodes() - set(scope) - set(sources)
    src_meta = topo.rules.energy_sources
    out: list[Boundary] = []
    blocked_nodes = _blocked_nodes(topo, scope, allowed)
    path_index = _PathIndex(topo, scope)
    cv = topo.control_valve_nodes() - set(scope) - set(sources)
    relaxed_nodes = _blocked_nodes(topo, scope, allowed | cv) if cv else None
    for i, src in enumerate(sources, 1):
        info = topo.nodes[src]
        meta = src_meta.get(info.dexpi_class, {
            "source_type": "unclassified",
            "note": "规则集没有表态的设备，按能量源处理，须工程师确认"})
        paths, truncated = _all_paths(topo, src, scope, path_index)
        path = min(paths, key=len) if paths else []
        media, lines = _piping_on(topo, paths)
        unsolvable = src in blocked_nodes

        # 若按当前策略无解，再试一次"允许控制阀"，区分两种无解：
        # 真的没有阀 vs 有阀但按规程不能用。给出的建议完全不同。
        # 只有"允许控制阀就有解"的才需要真的求一次割，其余用连通性就能判断。
        blocked: list[str] = []
        if unsolvable and cv and src not in relaxed_nodes:
            _, relaxed_cut = _min_node_cut(topo, [src], scope, allowed | cv)
            blocked = sorted(topo.nodes[n].label()
                             for n in relaxed_cut if n in cv)

        out.append(Boundary(
            boundary_id=f"B{i}",
            blocked_by_control_valves=blocked,
            source_uuid=src,
            source_class=info.dexpi_class,
            source_label=info.label(),
            source_type=meta.get("source_type", "unknown"),
            note=meta.get("note", ""),
            path=path,
            paths=paths,
            paths_truncated=truncated,
            originally_connected=bool(paths),
            in_graph=src in topo.graph,
            medium=media[0] if media else None,
            media=media,
            lines=lines,
            isolatable_by_valves=not unsolvable,
        ))
    return out


def recompute_coverage(topo: Topology, scope: list[str],
                       boundaries: list[Boundary], cuts: dict[str, Cut]) -> None:
    """按当前方案重算每条边界是否已被切断，就地更新 boundaries。

    这是 §2.6 的硬要求：每次编辑后重算。工程师声明某措施切断了某边界，
    由这里核实，不采信声明。
    """
    combined = Cut()
    for cut in cuts.values():
        combined.nodes |= cut.nodes
        combined.edges |= cut.edges
    g = combined.apply(topo.graph)

    live_scope = [s for s in scope if s in g]
    for b in boundaries:
        b.handled_by = []
        if b.source_uuid not in g or not live_scope:
            b.covered = True
        else:
            b.covered = not any(
                nx.has_path(g, b.source_uuid, s) for s in live_scope)

    # 归因分两种，都要给出：
    #   handled_by  — 撤掉这一点，该边界就重新连通（这一点是必需的）
    #   cut_by_any  — 只用这一点也能切断该边界（可能与别的点重复覆盖）
    # 两者都为空而 covered 为真，说明该边界被一组点共同、且冗余地覆盖着。
    for b in boundaries:
        b.cut_by_any = []
    for point_id, cut in cuts.items():
        if not cut.nodes and not cut.edges:
            continue

        rest = Cut()
        for other_id, other in cuts.items():
            if other_id == point_id:
                continue
            rest.nodes |= other.nodes
            rest.edges |= other.edges
        g_without = rest.apply(topo.graph)
        scope_wo = [s for s in scope if s in g_without]

        g_alone = cut.apply(topo.graph)
        scope_alone = [s for s in scope if s in g_alone]

        for b in boundaries:
            if not b.covered:
                continue
            if (b.source_uuid in g_without and scope_wo
                    and any(nx.has_path(g_without, b.source_uuid, s) for s in scope_wo)):
                b.handled_by.append(point_id)
            if (b.source_uuid not in g_alone or not scope_alone
                    or not any(nx.has_path(g_alone, b.source_uuid, s) for s in scope_alone)):
                b.cut_by_any.append(point_id)
