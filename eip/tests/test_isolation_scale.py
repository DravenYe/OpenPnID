"""隔离算法在大管网上的表现：通路枚举和"纯阀门无解"的判断。

整套装置一个管网时，原先用 nx.all_simple_paths 枚举全部简单通路，在有环路的大图上
是指数级的，一台设备算几分钟甚至算不完。这里的测试保证新做法：
  - 在小图上和原来的枚举结果一致（通路集合、截断标志）；
  - 第一条通路是最短的；
  - 枚举被截断时，旁路是否存在不会漏报；
  - 不连通的源、很大的图都能很快返回；
  - "纯阀门无解"和原来的最小割判断一致。
"""
import random
import time
from types import SimpleNamespace

import networkx as nx
import pytest

from eip import isolation
from eip.isolation import BIG, MAX_PATHS, _all_paths, _blocked_nodes, _min_node_cut


def topo_of(g: nx.Graph, allowed=()):
    return SimpleNamespace(graph=g, isolatable_nodes=lambda: set(allowed))


def old_paths(g, src, scope):
    targets = set(scope) & set(g.nodes())
    out, truncated = [], False
    for p in nx.all_simple_paths(g, src, targets):
        if len(out) >= MAX_PATHS:
            truncated = True
            break
        out.append(p)
    return out, truncated


def random_graph(rng, n, extra):
    g = nx.path_graph(n)
    for _ in range(extra):
        a, b = rng.sample(range(n), 2)
        g.add_edge(a, b)
    return g


@pytest.mark.parametrize("seed", range(40))
def test_same_paths_as_the_old_enumeration_on_small_graphs(seed):
    rng = random.Random(seed)
    g = random_graph(rng, rng.randint(5, 11), rng.randint(0, 5))
    src, tgt = 0, g.number_of_nodes() - 1
    new, new_trunc = _all_paths(topo_of(g), src, [tgt])
    old, old_trunc = old_paths(g, src, [tgt])
    assert new_trunc == old_trunc
    if not old_trunc:
        assert sorted(new) == sorted(old)
    # 第一条是最短的，每条都是简单通路
    if new:
        assert len(new[0]) == nx.shortest_path_length(g, src, tgt) + 1
    for p in new:
        assert p[0] == src and p[-1] == tgt and len(set(p)) == len(p)
        assert all(g.has_edge(a, b) for a, b in zip(p, p[1:]))


def test_unconnected_source_in_a_dense_graph_returns_at_once():
    g = nx.grid_2d_graph(12, 12)                        # 一片有大量环路的网
    g.add_edge("far", "farther")                        # 另一片，和检修对象不通
    start = time.time()
    paths, truncated = _all_paths(topo_of(g), "far", [(0, 0)])
    assert (paths, truncated) == ([], False)
    paths, truncated = _all_paths(topo_of(g), (11, 11), [(0, 0)])
    assert truncated and len(paths) >= 1
    assert time.time() - start < 5


def test_truncated_enumeration_still_reports_a_bypass():
    # 两条几乎等长的通路，中间夹着一大片环路网：枚举预算耗尽时，旁路也必须被报出来
    g = nx.grid_2d_graph(14, 14)
    paths, truncated = _all_paths(topo_of(g), (13, 13), [(0, 0)])
    assert truncated
    assert len(paths) > 1


def test_bypass_fallback_when_the_budget_is_tiny(monkeypatch):
    monkeypatch.setattr(isolation, "EXPAND_LIMIT", 3)
    g = nx.grid_2d_graph(10, 10)
    paths, truncated = _all_paths(topo_of(g), (9, 9), [(0, 0)])
    assert truncated and len(paths) >= 2
    assert paths[0] != paths[1]
    for p in paths:
        assert p[0] == (9, 9) and p[-1] == (0, 0) and len(set(p)) == len(p)


def test_multiple_scope_members_stop_at_the_first_one():
    g = nx.path_graph(6)                                # 0-1-2-3-4-5
    paths, truncated = _all_paths(topo_of(g), 0, [2, 4])
    assert paths == [[0, 1, 2]] and not truncated       # 不穿过 2 去找 4


def test_source_on_the_scope_or_missing_gives_nothing():
    g = nx.path_graph(4)
    assert _all_paths(topo_of(g), 2, [2]) == ([], False)
    assert _all_paths(topo_of(g), 99, [2]) == ([], False)
    assert _all_paths(topo_of(g), 0, [99]) == ([], False)


@pytest.mark.parametrize("seed", range(30))
def test_blocked_nodes_agree_with_the_min_cut(seed):
    """"纯阀门无解"：原来用最小割值 >= BIG 判断，现在用"去掉能用的阀后还通不通"。两者必须一致。"""
    rng = random.Random(seed)
    g = random_graph(rng, rng.randint(6, 14), rng.randint(0, 6))
    nodes = list(g.nodes())
    scope = [nodes[-1]]
    sources = rng.sample(nodes[:-1], min(3, len(nodes) - 1))
    allowed = set(rng.sample(nodes, rng.randint(0, len(nodes)))) - set(scope) - set(sources)
    topo = topo_of(g, allowed)
    blocked = _blocked_nodes(topo, scope, allowed)
    for s in sources:
        value, _ = _min_node_cut(topo, [s], scope, allowed)
        assert (s in blocked) == (value >= BIG)


def test_a_large_ring_network_is_analysed_in_seconds():
    """上千个节点、很多环路、上百个"能量源"，枚举所有源的通路要在几秒内完成。"""
    g = nx.Graph()
    ring = 60
    for r in range(25):                                  # 25 个环，环与环之间两处相连
        for i in range(ring):
            g.add_edge((r, i), (r, (i + 1) % ring))
        if r:
            g.add_edge((r - 1, 0), (r, 0))
            g.add_edge((r - 1, ring // 2), (r, ring // 2))
    start = time.time()
    index = isolation._PathIndex(topo_of(g), [(0, 5)])
    for r in range(1, 25):
        for i in range(0, ring, 6):
            paths, truncated = _all_paths(topo_of(g), (r, i), [(0, 5)], index)
            assert paths and truncated
    assert time.time() - start < 20
