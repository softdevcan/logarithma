"""
Differential (oracle) testing: every logarithma algorithm vs NetworkX.

Each *check* runs one algorithm on a deterministic random graph from a named
*family* and compares against the NetworkX reference.  A check returns None
on agreement or a short mismatch description.

Library use (pytest):   tests/unit/test_oracle.py
CLI use (debugging):

    python tests/oracle.py                         # summary table, all checks
    python tests/oracle.py breaking_barrier_sssp   # one check, all its families
    python tests/oracle.py dijkstra --family zero --seeds 2000
    python tests/oracle.py breaking_barrier_sssp --family zero --shrink
        -> prints the smallest failing graph as a ready-to-paste regression test

Families (edge cases are the point — add one when a new bug class appears):
    pos         directed, float weights > 0
    zero        directed, many 0-weight edges (+ ties)
    ties        directed, small integer weights (many equal-length paths)
    neg         directed, negative edges but no negative cycle (potential shift)
    undirected  nx.Graph, float weights > 0
    selfloop    directed, positive weights + self loops
    strnodes    directed, string node labels, positive weights
    sparse      directed, very sparse (many unreachable nodes), source 0
    shuffled    directed, nodes and edges inserted in random order (G.pred order != node order)
    multi / multiundirected   MultiDiGraph / MultiGraph, 1-3 parallel edges per pair
    mixednodes  directed, int and str node labels mixed, tied weights
    selfloopundirected  nx.Graph, positive weights + self loops

Deep families (not in FAMILIES: 1500-3000 nodes, run only by the checks that name
them).  A long path forces a recursion depth past Python's default limit of 1000:
    deep            directed path + a few random extra edges (some close cycles)
    deepundirected  the same, undirected
"""

from __future__ import annotations

import argparse
import math
import random
import re
import sys
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

import networkx as nx

import logarithma as lg

INF = float("inf")
TOL = 1e-9

# ---------------------------------------------------------------------------
# Graph families
# ---------------------------------------------------------------------------


def _gnp(rnd: random.Random, seed: int, directed: bool, n_max: int = 40):
    n = rnd.randint(1, n_max)
    p = rnd.choice([0.05, 0.1, 0.2, 0.35])
    return nx.gnp_random_graph(n, p, seed=seed, directed=directed)


def make_graph(family: str, seed: int) -> Tuple[nx.Graph, object]:
    """Return (graph, source) for a family and seed. Deterministic."""
    rnd = random.Random(f"{family}:{seed}")
    if family == "pos":
        g = _gnp(rnd, seed, True)
        for u, v in g.edges():
            g[u][v]["weight"] = rnd.uniform(0.01, 10)
    elif family == "zero":
        g = _gnp(rnd, seed, True)
        for u, v in g.edges():
            g[u][v]["weight"] = rnd.choice([0, 0, 0, 1, 2, rnd.uniform(0, 5)])
    elif family == "ties":
        g = _gnp(rnd, seed, True)
        for u, v in g.edges():
            g[u][v]["weight"] = rnd.randint(1, 3)
    elif family == "neg":
        g = _gnp(rnd, seed, True)
        pot = {v: rnd.uniform(-5, 5) for v in g}
        for u, v in g.edges():  # w' = w + p(u) - p(v): cycles keep weight >= 0
            g[u][v]["weight"] = rnd.uniform(0, 5) + pot[u] - pot[v]
    elif family == "undirected":
        g = _gnp(rnd, seed, False)
        for u, v in g.edges():
            g[u][v]["weight"] = rnd.uniform(0.01, 10)
    elif family == "selfloop":
        g = _gnp(rnd, seed, True)
        for v in list(g)[: max(1, len(g) // 3)]:
            g.add_edge(v, v)
        for u, v in g.edges():
            g[u][v]["weight"] = rnd.uniform(0.01, 10)
    elif family == "selfloopundirected":
        g = _gnp(rnd, seed, False)
        for v in list(g)[: max(1, len(g) // 3)]:
            g.add_edge(v, v)
        for u, v in g.edges():
            g[u][v]["weight"] = rnd.uniform(0.01, 10)
    elif family == "strnodes":
        g = _gnp(rnd, seed, True)
        for u, v in g.edges():
            g[u][v]["weight"] = rnd.uniform(0.01, 10)
        g = nx.relabel_nodes(g, {v: f"v{v}" for v in g})
    elif family == "shuffled":
        base = _gnp(rnd, seed, True)
        edges = list(base.edges())
        rnd.shuffle(edges)
        g = nx.DiGraph()
        g.add_nodes_from(rnd.sample(list(base), len(base)))
        for u, v in edges:
            g.add_edge(u, v, weight=rnd.choice([1, 1, 2, rnd.uniform(0.5, 3)]))
    elif family in ("multi", "multiundirected"):
        base = _gnp(rnd, seed, family == "multi")
        g = nx.MultiDiGraph() if family == "multi" else nx.MultiGraph()
        g.add_nodes_from(base)
        for u, v in base.edges():  # one to three parallel edges, minimum counts
            for _ in range(rnd.randint(1, 3)):
                g.add_edge(u, v, weight=rnd.choice([1, 2, 3, rnd.uniform(0.01, 10)]))
    elif family == "mixednodes":
        g = _gnp(rnd, seed, True)
        for u, v in g.edges():  # equal weights: heaps meet ties between int and str nodes
            g[u][v]["weight"] = rnd.randint(1, 2)
        g = nx.relabel_nodes(g, {v: (v if v % 2 else f"v{v}") for v in g})
    elif family in ("deep", "deepundirected"):
        n = rnd.randint(1500, 3000)
        g = nx.DiGraph() if family == "deep" else nx.Graph()
        order = rnd.sample(range(n), n)  # path in random label order
        nx.add_path(g, order)
        for _ in range(rnd.randint(0, 5)):
            g.add_edge(rnd.randrange(n), rnd.randrange(n))
        for u, v in g.edges():
            g[u][v]["weight"] = rnd.uniform(0.01, 10)
        return g, order[0]
    elif family == "sparse":
        n = rnd.randint(1, 40)
        g = nx.gnm_random_graph(n, rnd.randint(0, n), seed=seed, directed=True)
        for u, v in g.edges():
            g[u][v]["weight"] = rnd.uniform(0.01, 10)
        return g, 0
    else:
        raise KeyError(f"unknown family {family!r}")
    return g, rnd.choice(list(g))


FAMILIES = ["pos", "zero", "ties", "neg", "undirected", "selfloop", "strnodes", "sparse", "shuffled",
            "multi", "multiundirected", "mixednodes", "selfloopundirected"]
NONNEG = [f for f in FAMILIES if f != "neg"]
DIRECTED_NONNEG = [f for f in NONNEG if not f.endswith("undirected")]
DEEP = ["deep", "deepundirected"]

# ---------------------------------------------------------------------------
# Comparison helpers
# ---------------------------------------------------------------------------


def _finite(d: Dict) -> Dict:
    return {k: v for k, v in d.items() if v != INF}


def _cmp_dist(ref: Dict, got: Dict) -> Optional[str]:
    ref, got = _finite(ref), _finite(got)
    if set(ref) != set(got):
        miss = sorted(map(repr, set(ref) - set(got)))[:3]
        extra = sorted(map(repr, set(got) - set(ref)))[:3]
        return f"reachable set differs: missing={miss} extra={extra}"
    for k in ref:
        if not math.isclose(ref[k], got[k], rel_tol=TOL, abs_tol=TOL):
            return f"dist[{k!r}]: expected {ref[k]} got {got[k]}"
    return None


def _path_cost(g: nx.Graph, path: List) -> float:
    from logarithma.algorithms._weights import edge_weight  # minimum over parallel edges

    return sum(edge_weight(g, u, v) for u, v in zip(path, path[1:]))


def _check_path(g, s, t, ref_dist: Dict, path: List, dist: Optional[float]) -> Optional[str]:
    if t not in ref_dist:
        return None if not path else f"path to unreachable {t!r}: {path}"
    if not path or path[0] != s or path[-1] != t:
        return f"bad path endpoints {s!r}->{t!r}: {path}"
    if any(not g.has_edge(u, v) for u, v in zip(path, path[1:])):
        return f"path uses missing edge: {path}"
    cost = _path_cost(g, path)
    if not math.isclose(cost, ref_dist[t], rel_tol=TOL, abs_tol=TOL):
        return f"path cost {cost} != shortest {ref_dist[t]}"
    if dist is not None and not math.isclose(dist, ref_dist[t], rel_tol=TOL, abs_tol=TOL):
        return f"reported distance {dist} != shortest {ref_dist[t]}"
    return None


def _ref_sssp(g, s) -> Dict:
    return dict(nx.single_source_bellman_ford_path_length(g, s))


def _targets(g, s, rnd_seed: int) -> List:
    nodes = list(g)
    rnd = random.Random(rnd_seed)
    return [s] + rnd.sample(nodes, min(3, len(nodes)))


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------


@dataclass
class Check:
    name: str
    run: Callable[[nx.Graph, object, int], Optional[str]]
    families: List[str] = field(default_factory=lambda: list(FAMILIES))


def _sssp(fn):
    return lambda g, s, seed: _cmp_dist(_ref_sssp(g, s), fn(g, s))


def _p2p(fn):
    """fn(g, s, t) -> (path, distance_or_None)."""

    def run(g, s, seed):
        ref = _ref_sssp(g, s)
        for t in _targets(g, s, seed):
            path, dist = fn(g, s, t)
            err = _check_path(g, s, t, ref, path, dist)
            if err:
                return f"target {t!r}: {err}"
        return None

    return run


def _dwp_paths(g, s, seed):
    r = lg.dijkstra_with_path(g, s)
    ref = _ref_sssp(g, s)
    err = _cmp_dist(ref, r["distances"])
    if err:
        return err
    for t in _targets(g, s, seed):
        err = _check_path(g, s, t, ref, r["paths"].get(t, []), None)
        if err:
            return f"target {t!r}: {err}"
    return None


def _apsp(fn):
    def run(g, s, seed):
        got = fn(g)
        for u in list(g)[:5]:
            err = _cmp_dist(_ref_sssp(g, u), got[u])
            if err:
                return f"source {u!r}: {err}"
        return None

    return run


def _bfs(g, s, seed):
    return _cmp_dist(dict(nx.single_source_shortest_path_length(g, s)), lg.bfs(g, s))


def _dfs(mode):
    def run(g, s, seed):
        ref = list(nx.dfs_preorder_nodes(g, s))
        got = lg.dfs(g, s, mode=mode)
        if got == ref:
            return None
        i = next((i for i, (a, b) in enumerate(zip(got, ref)) if a != b), min(len(got), len(ref)))
        return f"visit order differs at {i} ({len(got)} vs ref {len(ref)} nodes)"

    return run


def _dfs_path(g, s, seed):
    # reference: the path to t in NetworkX's DFS tree from s (a recursive DFS stops at t
    # with exactly this path on its stack)
    parent = nx.dfs_predecessors(g, s)
    for t in _targets(g, s, seed):
        path = lg.dfs_path(g, s, t)
        if t != s and t not in parent:
            ref = None
        else:
            ref = [t]
            while ref[-1] != s:
                ref.append(parent[ref[-1]])
            ref.reverse()
        if path != ref:
            return f"dfs_path {s!r}->{t!r}: {(path or [])[:10]} != ref {(ref or [])[:10]}"
    return None


def _has_cycle_ref(g) -> bool:
    if g.is_directed():
        return not nx.is_directed_acyclic_graph(g)
    try:
        nx.find_cycle(g)  # undirected: parallel edges and self-loops are cycles
        return True
    except nx.NetworkXNoCycle:
        return False


def _detect_cycle(g, s, seed):
    ref = _has_cycle_ref(g)
    has, cyc = lg.detect_cycle(g)
    if has != ref:
        return f"has_cycle {has} != ref {ref}"
    if not has:
        return None if cyc is None else f"cycle without has_cycle: {cyc}"
    if not cyc or len(cyc) < 2 or cyc[0] != cyc[-1]:
        return f"not a closed walk: {cyc[:10]}"
    body = cyc[:-1]
    if len(set(body)) != len(body):
        return "cycle repeats a node"
    if any(not g.has_edge(u, v) for u, v in zip(cyc, cyc[1:])):
        return "cycle uses a missing edge"
    if not g.is_directed() and len(body) == 2:  # u-v-u needs two distinct edges
        if not (g.is_multigraph() and g.number_of_edges(*body) > 1):
            return f"u-v-u over a single undirected edge: {cyc}"
    return None


def _mst(fn):
    def run(g, s, seed):
        ref = nx.minimum_spanning_tree(g).size(weight="weight")
        got = fn(g)["total_weight"]
        if not math.isclose(ref, got, rel_tol=TOL, abs_tol=TOL):
            return f"total_weight {got} != {ref}"
        return None

    return run


def _kruskal_edges(g, s, seed):
    for i, (u, v, d) in enumerate(g.edges(data=True)):  # many ties
        d["weight"] = [1, 2, 2.0][(i * 7 + seed) % 3]
    ref = [(u, v, d["weight"]) for u, v, d in nx.minimum_spanning_edges(g, keys=False, data=True)]
    got = lg.kruskal_mst(g)["mst_edges"]
    return None if repr(ref) == repr(got) else f"edges {got[:5]} != {ref[:5]}"


def _flow(g, s, seed):
    if len(g) < 2:
        return None
    rnd = random.Random(seed)
    t = rnd.choice([v for v in g if v != s])
    for u, v in g.edges():
        g[u][v].pop("capacity", None)
        if seed % 2 or rnd.random() < 0.8:  # without one: unlimited
            g[u][v]["capacity"] = rnd.randint(0, 10)
    r = lg.max_flow(g, s, t)
    got, flow = r["flow_value"], r["flow_dict"]
    try:
        ref = nx.maximum_flow_value(g, s, t)
    except nx.NetworkXUnbounded:
        return None if got == math.inf else f"flow {s!r}->{t!r}: {got}, NetworkX: unbounded"
    if not math.isclose(ref, got):
        return f"flow {s!r}->{t!r}: {got} != {ref}"
    net = dict.fromkeys(g, 0)
    for u, row in flow.items():
        if set(row) != set(g[u]):
            return f"flow_dict[{u!r}] has keys {list(row)}, neighbours are {list(g[u])}"
        for v, x in row.items():
            if not 0 <= x <= g[u][v].get("capacity", math.inf):
                return f"flow {x} on {u!r}->{v!r} outside the capacity"
            net[u] += x
            net[v] -= x
    bad = {v: x for v, x in net.items() if x != {s: got, t: -got}.get(v, 0)}  # integer capacities
    return f"flow not conserved: {bad}" if bad else None


def _scc(g, s, seed):
    ref = {frozenset(c) for c in nx.strongly_connected_components(g)}
    got = {frozenset(c) for c in lg.tarjan_scc(g)}
    return None if ref == got else f"SCCs differ: {len(got)} vs ref {len(ref)}"


def _topo(method):
    def run(g, s, seed):
        dag = nx.DiGraph((u, v) for u, v in g.edges() if repr(u) < repr(v))
        dag.add_nodes_from(g)
        if g.is_multigraph() and seed % 2:  # parallel edges must not count as a cycle
            dag = nx.MultiDiGraph([*dag.edges(), *dag.edges()])
            dag.add_nodes_from(g)
        order = lg.topological_sort(dag, method=method)
        if sorted(map(repr, order)) != sorted(map(repr, dag)):
            return "order is not a permutation of the nodes"
        pos = {v: i for i, v in enumerate(order)}
        bad = [(u, v) for u, v in dag.edges() if pos[u] > pos[v]]
        return f"edges out of order: {bad[:3]}" if bad else None

    return run


def result_repr(r) -> str:
    """repr of a NetworkX result: iterators drained, addresses of default factories removed."""
    return re.sub(r"<function .*? at 0x[0-9A-Fa-f]+>", "<function>", repr(list(r) if hasattr(r, "__next__") else r))


def _backend(name, kwargs_of):
    """NetworkX backend vs NetworkX itself: same repr (values, types, order) or same error."""
    def run(g, s, seed):
        kwargs = kwargs_of(g, s, seed)
        out = []
        for backend in ("networkx", "logarithma"):
            try:
                r = getattr(nx, name)(g, backend=backend, **kwargs)
                out.append(result_repr(r))
            except Exception as e:  # noqa: BLE001 - compare the error itself
                out.append(f"{type(e).__name__}: {e}")
        return None if out[0] == out[1] else f"backend {out[1][:200]} != networkx {out[0][:200]}"
    return run


def _astar_admissible(g, s, t):
    """lg.astar with a heuristic that never overestimates but is mostly inconsistent."""
    rnd = random.Random(len(g))
    left = nx.single_source_dijkstra_path_length(g.reverse() if g.is_directed() else g, t)
    h = {v: rnd.choice([0, 0.5, 0.9]) * left.get(v, 100) for v in g}
    r = lg.astar(g, s, t, lambda u, _: h[u])
    return r["path"], r["distance"]


def _astar_kwargs(g, s, seed):
    """Random target, heuristic (mostly inadmissible: reopened nodes, ties) and cutoff."""
    from fractions import Fraction

    rnd = random.Random(seed)
    kind = seed % 7
    pick = [None, lambda: rnd.randint(0, 3), lambda: rnd.uniform(0, 12), lambda: rnd.choice([0, 1.5, INF, True]),
            lambda: rnd.randint(-4, 4), lambda: rnd.choice([0, 1, 2, 1.0] * 10 + [Fraction(1, 2)]),
            lambda: rnd.choice([0.0, 2.0] * 20 + [float("nan")])][kind]
    values = pick and {v: pick() for v in g}
    return {"source": s, "target": rnd.choice(list(g)), "heuristic": values and (lambda u, v: values[u]),
            "cutoff": rnd.choice([None, None, 0, 3, 7.5])}


#: (k, t) pairs the forced breaking_barrier_sssp checks run with.
BB_FORCED_KT = [(1, 1), (2, 1), (2, 2), (3, 2), (4, 3)]


def _bb_forced(k: int, t: int):
    from logarithma.algorithms.shortest_path.breaking_barrier import _run as bb_core

    return lambda g, s: bb_core(g, s, kt=(k, t))[0]


CHECKS: Dict[str, Check] = {
    c.name: c
    for c in [
        Check("dijkstra", _sssp(lg.dijkstra), NONNEG),
        Check("dijkstra_with_path", _dwp_paths, NONNEG),
        Check("bellman_ford", _sssp(lambda g, s: lg.bellman_ford(g, s)["distances"]),
              [f for f in FAMILIES if f != "undirected"]),
        Check("breaking_barrier_sssp", _sssp(lg.breaking_barrier_sssp), DIRECTED_NONNEG),
        # forced (k, t): oracle graphs (<= 40 nodes) only reach k = 1 with the paper's
        # parameters; these reach k >= 2 and deep recursion (l = ceil(log2 n' / t))
        *[Check(f"breaking_barrier_sssp[k={k},t={t}]", _sssp(_bb_forced(k, t)), DIRECTED_NONNEG)
          for k, t in BB_FORCED_KT],
        Check("floyd_warshall", _apsp(lambda g: lg.floyd_warshall(g)["distances"]),
              [f for f in FAMILIES if f != "undirected"]),
        Check("johnson", _apsp(lambda g: lg.johnson(g)["distances"])),
        Check("astar", _p2p(lambda g, s, t: (lambda r: (r["path"], r["distance"]))(lg.astar(g, s, t))),
              NONNEG),
        Check("astar[admissible]", _p2p(_astar_admissible), NONNEG),
        Check("bidirectional_dijkstra",
              _p2p(lambda g, s, t: (lambda r: (r["path"], r["distance"]))(lg.bidirectional_dijkstra(g, s, t))),
              NONNEG),
        Check("bellman_ford_path",
              _p2p(lambda g, s, t: (lambda r: (r["path"], r["distance"]))(lg.bellman_ford_path(g, s, t))),
              [f for f in FAMILIES if f != "undirected"]),
        Check("johnson_path", _p2p(lambda g, s, t: (lg.johnson_path(g, s, t), None))),
        Check("floyd_warshall_path", _p2p(lambda g, s, t: (lg.floyd_warshall_path(g, s, t), None)),
              [f for f in FAMILIES if f != "undirected"]),
        Check("bfs", _bfs, FAMILIES + DEEP),
        Check("dfs[recursive]", _dfs("recursive"), FAMILIES + DEEP),
        Check("dfs[iterative]", _dfs("iterative"), FAMILIES + DEEP),
        Check("dfs_path", _dfs_path, FAMILIES + DEEP),
        Check("detect_cycle", _detect_cycle, FAMILIES + DEEP),
        Check("kruskal_mst", _mst(lg.kruskal_mst), ["undirected", "multiundirected"]),
        Check("kruskal_mst[edges]", _kruskal_edges, ["undirected", "multiundirected", "selfloopundirected"]),
        Check("prim_mst", _mst(lg.prim_mst), ["undirected", "multiundirected"]),
        Check("max_flow", _flow, ["pos", "sparse", "strnodes", "mixednodes", "selfloop", "undirected", "selfloopundirected"]),
        Check("tarjan_scc", _scc, ["pos", "sparse", "selfloop", "strnodes", "multi", "mixednodes", "deep"]),
        Check("topological_sort[dfs]", _topo("dfs"), ["pos", "sparse", "strnodes", "multi", "mixednodes", "deep"]),
        Check("topological_sort[kahn]", _topo("kahn"), ["pos", "sparse", "strnodes", "multi", "mixednodes", "deep"]),
        # NetworkX backend (exact: repr equality with NetworkX's own result)
        Check("nx:betweenness_centrality", _backend("betweenness_centrality", lambda g, s, seed: {})),
        Check("nx:betweenness_centrality[weight]",
              _backend("betweenness_centrality", lambda g, s, seed: {"weight": "weight", "endpoints": seed % 2 == 1})),
        Check("nx:betweenness_centrality[k]",
              _backend("betweenness_centrality", lambda g, s, seed: {"k": max(1, len(g) // 2), "seed": seed,
                                                                      "weight": "weight"})),
        Check("nx:closeness_centrality", _backend("closeness_centrality", lambda g, s, seed: {})),
        Check("nx:closeness_centrality[distance]",
              _backend("closeness_centrality", lambda g, s, seed: {"distance": "weight"})),
        Check("nx:single_source_shortest_path", _backend("single_source_shortest_path", lambda g, s, seed: {"source": s})),
        Check("nx:predecessor", _backend("predecessor", lambda g, s, seed: {"source": s, "return_seen": True})),
        Check("nx:single_source_bellman_ford", _backend("single_source_bellman_ford", lambda g, s, seed: {"source": s})),
        Check("nx:johnson", _backend("johnson", lambda g, s, seed: {})),
        Check("nx:floyd_warshall", _backend("floyd_warshall", lambda g, s, seed: {})),
        Check("nx:floyd_warshall_predecessor_and_distance",
              _backend("floyd_warshall_predecessor_and_distance",
                       lambda g, s, seed: {"weight": None} if seed % 5 == 0 else {})),
        Check("nx:astar_path", _backend("astar_path", _astar_kwargs)),
        Check("nx:astar_path_length", _backend("astar_path_length", _astar_kwargs)),
        Check("nx:negative_edge_cycle", _backend("negative_edge_cycle", lambda g, s, seed: {})),
    ]
}

# Checks with a tracked, not-yet-fixed bug.  test_oracle.py marks their
# sweeps xfail(strict=False) (a sweep may pass by luck); the deterministic,
# strict repro lives in tests/unit/test_known_bugs.py.  When the bug is fixed,
# delete the entry here AND the xfail marker there.
KNOWN_BUGS: Dict[str, str] = {}


def run_check(name: str, family: str, seed: int) -> Optional[str]:
    g, s = make_graph(family, seed)
    try:
        return CHECKS[name].run(g, s, seed)
    except Exception as e:  # an exception is a failure, not a crash of the harness
        return f"raised {type(e).__name__}: {e}"


def sweep(name: str, family: str, seeds: int) -> List[Tuple[int, str]]:
    fails = []
    for seed in range(seeds):
        err = run_check(name, family, seed)
        if err:
            fails.append((seed, err))
    return fails


# ---------------------------------------------------------------------------
# Shrinking: greedy edge/node deletion while the check still fails
# ---------------------------------------------------------------------------


def shrink(name: str, family: str, seed: int) -> Tuple[nx.Graph, object, str]:
    g, s = make_graph(family, seed)
    check = CHECKS[name].run

    def fails(h):
        try:
            return check(h.copy(), s, seed)
        except Exception as e:
            return f"raised {type(e).__name__}: {e}"

    err = fails(g)
    assert err, "seed does not fail"
    changed = True
    while changed:
        changed = False
        for v in [v for v in list(g) if v != s]:
            h = g.copy()
            h.remove_node(v)
            e = fails(h)
            if e:
                g, err, changed = h, e, True
        for u, v in list(g.edges()):
            h = g.copy()
            h.remove_edge(u, v)
            e = fails(h)
            if e:
                g, err, changed = h, e, True
    return g, s, err


def as_regression_test(name: str, g: nx.Graph, s, err: str) -> str:
    cls = "nx.DiGraph" if g.is_directed() else "nx.Graph"
    lines = [
        f"def test_{name.replace('[', '_').replace(']', '')}_regression():",
        f"    # shrunk by tests/oracle.py — was: {err}",
        f"    G = {cls}()",
        f"    G.add_nodes_from({list(g)!r})",
    ]
    for u, v, d in g.edges(data=True):
        lines.append(f"    G.add_edge({u!r}, {v!r}, **{dict(d)!r})")
    lines.append(f"    assert run_oracle_graph({name!r}, G, {s!r}) is None")
    return "\n".join(lines)


def run_oracle_graph(name: str, g: nx.Graph, s, seed: int = 0) -> Optional[str]:
    """Run one check on a hand-built graph (for regression tests)."""
    return CHECKS[name].run(g, s, seed)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("check", nargs="?", help=f"one of: {', '.join(CHECKS)}")
    ap.add_argument("--family", choices=FAMILIES)
    ap.add_argument("--seeds", type=int, default=200)
    ap.add_argument("--shrink", action="store_true", help="shrink first failure to a minimal graph")
    a = ap.parse_args(argv)

    names = [a.check] if a.check else list(CHECKS)
    for n in names:
        if n not in CHECKS:
            ap.error(f"unknown check {n!r}")
    total_fail = 0
    for n in names:
        fams = [a.family] if a.family else CHECKS[n].families
        for fam in fams:
            if fam not in CHECKS[n].families:
                print(f"{n:28s} {fam:11s} n/a (family not supported)")
                continue
            fails = sweep(n, fam, a.seeds)
            known = " [KNOWN_BUG]" if n in KNOWN_BUGS else ""
            if not fails:
                print(f"{n:28s} {fam:11s} ok  {a.seeds}/{a.seeds}{known}")
                continue
            total_fail += 1
            seed, err = fails[0]
            print(f"{n:28s} {fam:11s} FAIL {len(fails)}/{a.seeds}{known}  first seed={seed}: {err}")
            if a.shrink:
                g, s, e = shrink(n, fam, seed)
                print(f"\n# minimal: {g.number_of_nodes()} nodes, {g.number_of_edges()} edges\n")
                print(as_regression_test(n, g, s, e))
                print()
    return 1 if total_fail else 0


if __name__ == "__main__":
    sys.exit(main())
