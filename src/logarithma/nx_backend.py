"""
NetworkX backend: run NetworkX's shortest-path and centrality functions on the
Rust core (Dijkstra, unweighted and Bellman-Ford families, johnson, Floyd-Warshall, A*,
betweenness_centrality, closeness_centrality; the list is ``FUNCTIONS``).

    nx.single_source_dijkstra_path_length(G, s, backend="logarithma")
    # or for every call:  NETWORKX_BACKEND_PRIORITY=logarithma
    # or:                 nx.config.backend_priority.algos = ["logarithma"]

Results equal NetworkX's (same values, same path among equal-length paths, same
exceptions and messages).  What the core does not cover is handed back to the
NetworkX implementation of the same function:

* a ``weight`` function                       -> ``can_run`` says no (with a
  priority list NetworkX then runs it; with ``backend="logarithma"`` NetworkX
  raises NotImplementedError, as for any backend);
* negative weights (Dijkstra family and weighted centrality; the Bellman-Ford
  family, johnson and Floyd-Warshall run them natively), NaN / non-numeric weights, weights of other numeric types
  (Fraction, Decimal, numpy scalars), integer weights beyond 2**53 or whose path
  sums could exceed it, graphs mixing int and float weights (a missing weight
  counts as the int 1)                         -> the call runs NetworkX's own
  code on the original graph, so NetworkX's results, types and errors (including
  ``ValueError("Contradictory paths found ...")``) are unchanged.

Unweighted functions (``single_source_shortest_path`` ...) ignore weights and
never fall back for weight reasons.

Distances have NetworkX's types: ints when every weight is an int (missing
weights count as 1), floats when every weight is a float, and a source's
distance is the int 0.
Graphs with fewer than ``SMALL_GRAPH`` nodes (``SMALL_UNWEIGHTED_GRAPH`` for the
unweighted family, ``SMALL_CENTRALITY_GRAPH`` for centrality,
``SMALL_FLOYD_WARSHALL_GRAPH`` for Floyd-Warshall) are left to NetworkX
(the thresholds and their measurements are documented where they are defined), and
so are the ``DEFERRED`` functions on a graph without a conversion that serves them,
until about one conversion's wall-clock time has passed since the first such call on
it (``should_run``, ``_defer``; ``bidirectional_shortest_path`` never converts by
itself).  These policies apply when NetworkX dispatches by
``nx.config.backend_priority``; an explicit ``backend="logarithma"`` always converts.  A first call converts the whole graph, so a
query that touches little of it (an isolated source, small ``cutoff``, nearby target)
is faster in NetworkX on a fresh graph.

Result keys and path nodes are the graph's own node objects.  NetworkX echoes the
object the caller passed for the source (and sometimes the target), so a source
given as an equal object of another type (``np.int64(1)`` for node ``1``) appears
as ``np.int64(1)`` there and as ``1`` here.

Converted graphs are cached by NetworkX in ``G.__networkx_cache__`` and reused
until ``G`` is changed through its methods.  A graph view (``G.subgraph``,
``nx.reverse_view``, ``to_undirected(as_view=True)``, ...) keeps its own cache, which a
change to the underlying graph does not clear, so a view is converted on every call.

Registered through the ``networkx.backends`` entry point (``pyproject.toml``);
backend metadata lives in the import-free package ``_logarithma_nx``.
"""

from __future__ import annotations

import inspect
import os
import time
import weakref
from itertools import islice
from typing import Any, Dict, Iterator, Tuple

import networkx as nx

from logarithma import _core
from logarithma.algorithms.exceptions import InvalidWeightError
from logarithma.algorithms.shortest_path._compiled import as_cutoff
from logarithma.graph import Graph

BACKEND = "logarithma"
DIJKSTRA = (
    "single_source_dijkstra_path_length",
    "single_source_dijkstra_path",
    "single_source_dijkstra",
    "multi_source_dijkstra_path_length",
    "multi_source_dijkstra_path",
    "multi_source_dijkstra",
    "dijkstra_path_length",
    "dijkstra_path",
    "bidirectional_dijkstra",
    "all_pairs_dijkstra_path_length",
    "all_pairs_dijkstra_path",
    "all_pairs_dijkstra",
)
#: NetworkX unweighted.py: weights are ignored, no ``weight`` parameter.
UNWEIGHTED = (
    "single_source_shortest_path_length",
    "single_source_shortest_path",
    "single_target_shortest_path_length",
    "single_target_shortest_path",
    "all_pairs_shortest_path_length",
    "all_pairs_shortest_path",
    "bidirectional_shortest_path",
    "predecessor",
)
#: NetworkX weighted.py, Bellman-Ford family (negative weights allowed).
BELLMAN_FORD = (
    "bellman_ford_predecessor_and_distance",
    "bellman_ford_path",
    "bellman_ford_path_length",
    "single_source_bellman_ford",
    "single_source_bellman_ford_path",
    "single_source_bellman_ford_path_length",
    "all_pairs_bellman_ford_path",
    "all_pairs_bellman_ford_path_length",
    "negative_edge_cycle",
    "find_negative_cycle",
    "johnson",
)
#: NetworkX dense.py: all pairs in O(n^3) (negative weights allowed).
FLOYD_WARSHALL = (
    "floyd_warshall",
    "floyd_warshall_predecessor_and_distance",
)
#: NetworkX astar.py: the heuristic stays a Python function.
ASTAR = (
    "astar_path",
    "astar_path_length",
)
#: Shortest-path centralities (weight=None / distance=None: BFS, weights ignored).
CENTRALITY = (
    "betweenness_centrality",
    "closeness_centrality",
)
FUNCTIONS = DIJKSTRA + UNWEIGHTED + BELLMAN_FORD + FLOYD_WARSHALL + ASTAR + CENTRALITY
#: Parameter that names the edge attribute, when it is not ``weight``.
_ATTR_PARAM = {"closeness_centrality": "distance"}
#: Memory for one parallel batch of betweenness sources (each holds O(nodes reached),
#: ~20 bytes per node measured).
_BATCH_BYTES = 256 << 20
_BYTES_PER_NODE = 20
#: Smallest graph centrality runs on: from 16 nodes the first call (conversion
#: included) measured faster than NetworkX for betweenness and closeness, weighted
#: or not (backend/NetworkX time 0.39-0.84); at 12 nodes betweenness was 1.64x
#: (tests/benchmarks/results/2026-12-09_v0.9_centrality_small_graphs.json).
SMALL_CENTRALITY_GRAPH = 16
#: The unweighted part of DEFERRED (v0.9.0 deferred only these, until another call
#: converted the graph; tests/benchmarks/results/2026-12-08_v0.9_unweighted.json).
CHEAP = frozenset({"bidirectional_shortest_path", "single_source_shortest_path_length",
                   "single_target_shortest_path_length"})
#: Functions whose first call on a fresh graph (conversion included) measured about as
#: slow as NetworkX's or slower at all three sizes: CHEAP, plus bidirectional_dijkstra (median 3.1x, 18x and
#: 147x at 1k, 10k and 100k nodes) and single_target_shortest_path (1.6x, 1.9x, 1.8x).
#: On an unconverted graph they run in NetworkX until about one conversion's time
#: (wall clock) has passed since the first such call on this version of the graph, then
#: convert (ski rental; not WAITS_FOR_CONVERSION): in one run, loops of 2-1000 queries
#: (at 100k nodes up to 20-100 for the single_source/single_target ones) took at most
#: 2.7x the better of "always NetworkX" and "convert first".
#: Measured: tests/benchmarks/results/2026-12-12_v0.9.1_first_call_final.json (raw =
#: conversion included) and 2026-12-28_v0.9.1_query_loop_final.json.
#: A*: with a heuristic, a conversion plus the heuristic's own calls already exceed NetworkX's
#: time on a first call (2026-12-29_v0.10_astar_ceiling.json, ceiling_first).
DEFERRED = CHEAP | {"bidirectional_dijkstra", "single_target_shortest_path", *ASTAR}
#: Deferred functions that never convert a graph themselves: converted, the backend
#: answers bidirectional_shortest_path only 0.32-1.40x NetworkX's time (cached column,
#: slower at 1k nodes) while a conversion costs 37-1877 of its queries (raw column of
#: 2026-12-12_v0.9.1_first_call_final.json): it runs on a conversion another call made.
WAITS_FOR_CONVERSION = frozenset({"bidirectional_shortest_path"})
#: Deferred functions that walk a directed graph backwards: they also need the reverse
#: arcs in NetworkX's ``G._pred`` order, built on first use at about a conversion's cost,
#: so a conversion made by another call does not make them cheap yet.
_NEEDS_PRED = frozenset({"bidirectional_dijkstra", "bidirectional_shortest_path",
                         "single_target_shortest_path", "single_target_shortest_path_length"})
#: Estimated conversion seconds per node and per arc, the reverse CSR included.  For the
#: deferred functions, first call minus a later call measured 0.08-0.50 us per
#: (nodes + arcs) in the median, growing with n (2026-12-12_v0.9.1_first_call_final.json,
#: raw and cached columns); 0.2 us is low by up to 2.5x at 100k nodes, which converts
#: early, and high by up to 2.5x at 1k (single_source_shortest_path_length), which converts late.  Seconds of the
#: machine measured; _slowness() scales them to the machine and process that run.
CONVERT_SECONDS_PER_ITEM = 0.2e-6
#: Seconds the probe conversion of _slowness() takes on the machine
#: CONVERT_SECONDS_PER_ITEM was measured on (2026-12-29_v0.10_conversion_probe.json).
PROBE_SECONDS = 50e-6
#: Bounds of _slowness(): a disturbed probe must not switch the deferral off or make it endless.
SLOWNESS_RANGE = (0.25, 8.0)
#: ``G.__networkx_cache__`` key of the deferral clock; NetworkX clears the cache, and so
#: the clock, whenever G changes through its methods.
_DEFER_KEY = "logarithma.deferred"
#: Sources per parallel chunk in all_pairs_dijkstra_path_length.
ALL_PAIRS_CHUNK = 64
#: Smallest graph the weighted shortest-path functions run on. Dijkstra's first
#: call (conversion included) measured faster than NetworkX from 48 nodes (0.70x
#: time; 64 nodes 0.64x); the Bellman-Ford family shares it, not benchmarked
#: (tests/benchmarks/results/2026-12-09_v0.9_small_graph_threshold.json).
SMALL_GRAPH = 64
#: Same for the unweighted family: single_source_shortest_path's first call
#: measured 1.11x NetworkX's time at 64 nodes and 0.92x at 96 (same file).
SMALL_UNWEIGHTED_GRAPH = 96
#: Same for Floyd-Warshall, whose work grows with n^3: the first call measured 0.49-0.58x
#: NetworkX's time at 8 nodes, the smallest size measured (tests/benchmarks/results/2026-12-28_v0.10_floyd_warshall.json).
SMALL_FLOYD_WARSHALL_GRAPH = 8
#: Weight attribute name used when NetworkX asks for unit weights (``weight=None``).
_UNIT = "\x00logarithma-unit-weight"

_NOT_SET = object()


def _nx_version() -> Tuple[int, int]:
    import re

    m = re.match(r"(\d+)\.(\d+)", nx.__version__)
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


#: NetworkX >= 3.6 builds Dijkstra paths after the search: ``paths`` is keyed in
#: settle order, and bidirectional_dijkstra joins the meeting node's current
#: parents. Earlier versions key by discovery and freeze the meeting path.
_NX36 = _nx_version() >= (3, 6)
#: NetworkX < 3.5: single_target_shortest_path_length returns an iterator of pairs.
_NX35 = _nx_version() >= (3, 5)
#: NetworkX < 3.7: Floyd-Warshall does not detect negative cycles, reads a missing
#: weight as the float 1.0 and inserts dict keys in ``G.edges`` order.
_NX37 = _nx_version() >= (3, 7)


# ---------------------------------------------------------------------------
# Graph conversion
# ---------------------------------------------------------------------------


def convert_from_nx(
    G: nx.Graph,
    edge_attrs: Any = None,
    node_attrs: Any = None,
    preserve_edge_attrs: bool = False,
    preserve_node_attrs: bool = False,
    preserve_graph_attrs: bool = False,
    name: Any = None,
    graph_name: Any = None,
) -> Graph:
    if isinstance(edge_attrs, dict) and len(edge_attrs) == 1:
        (attr,) = edge_attrs
    elif edge_attrs is None and not preserve_edge_attrs:
        attr = _UNIT
    else:
        raise NotImplementedError(f"logarithma backend: unsupported edge_attrs={edge_attrs!r}")
    if attr is None:
        attr = _UNIT
    if not isinstance(attr, str):
        raise NotImplementedError("logarithma backend: weight must be an attribute name")
    if preserve_node_attrs:
        # A* with a heuristic: NetworkX asks for the node attributes too and does not take
        # a conversion made without them; this backend keeps none, so any will do
        g = _cached_conversion(G, attr)
        if g is not None:
            return g
    try:
        g = Graph._compile(G, attr)
    except InvalidWeightError:
        # NaN / non-numeric / inexact weights: every call on this graph is delegated to
        # NetworkX (works for backend="logarithma" too, where NetworkX itself would not
        # fall back after a NotImplementedError).
        return _Delegate(G)
    g._source = weakref.ref(G)
    return g


def _cached_conversion(G: nx.Graph, attr: str) -> Any:
    """The conversion of G for weight ``attr`` that NetworkX's cache holds, or None."""
    if _is_view(G) or not getattr(nx.config, "cache_converted_graphs", True):
        return None
    cache = getattr(G, "__networkx_cache__", None) or {}
    for g in cache.get("backends", {}).get(BACKEND, {}).values():
        if isinstance(g, Graph):
            for c in (g, *_OTHER_WEIGHTS.get(g, {}).values()):
                if c.weight == attr:
                    return c
    return None


class _Delegate:
    """Stand-in backend graph for inputs the core cannot represent exactly.

    Holds the source graph strongly (it lives in that graph's own conversion
    cache, so the cycle is collectable) and pickles as that graph.
    """

    __networkx_backend__ = BACKEND

    def __init__(self, G: nx.Graph):
        self.graph = G
        self._directed = G.is_directed()
        self._multigraph = G.is_multigraph()
        #: G's structure (unit weights) for the calls that ignore weights: None until
        #: the first such call compiles it, False when the core cannot (NetworkX runs).
        #: A snapshot, like any conversion: NetworkX drops the _Delegate from G's cache
        #: when G changes through its methods (views are never reused, see _is_view).
        self.structure: Any = None

    def __reduce__(self):
        return (_Delegate, (self.graph,))

    def is_directed(self) -> bool:
        return self._directed

    def is_multigraph(self) -> bool:
        return self._multigraph


def convert_to_nx(obj: Any, *, name: Any = None) -> Any:
    if isinstance(obj, _Delegate):
        return obj.graph
    if isinstance(obj, Graph):
        return obj.to_networkx()
    return obj


_SIGS: Dict[str, inspect.Signature] = {}


def _weight_arg(name: str, args: tuple, kwargs: dict) -> Any:
    sig = _SIGS.get(name)
    if sig is None:
        sig = _SIGS[name] = inspect.signature(getattr(nx, name).orig_func)
    try:
        bound = sig.bind(*args, **kwargs)
    except TypeError:
        return _NOT_SET
    bound.apply_defaults()
    return bound.arguments.get(_ATTR_PARAM.get(name, "weight"), "weight")


def can_run(name: str, args: tuple, kwargs: dict) -> Any:
    if name not in FUNCTIONS:
        return f"logarithma does not implement {name}"
    G = args[0] if args else kwargs.get("G")
    if _is_view(G):
        _forget_conversion(G)
    w = _weight_arg(name, args, kwargs)
    if w is _NOT_SET:
        return "arguments do not match the NetworkX signature"
    if name in UNWEIGHTED or (name in CENTRALITY and w is None):
        return True  # weights are not read: any compiled graph will do
    if not (w is None or isinstance(w, str)):
        return "weight functions are not supported by the logarithma backend"
    G = args[0] if args else kwargs.get("G")
    if isinstance(G, Graph):
        wanted = _UNIT if w is None else w
        if wanted != G.weight:
            shown = "None" if G.weight == _UNIT else repr(G.weight)
            return (f"this logarithma.Graph was compiled with weight={shown}, the call asks for "
                    f"weight={w!r}; compile it again with logarithma.Graph(G, weight=...)")
    return True


def should_run(name: str, args: tuple, kwargs: dict) -> Any:
    G = args[0] if args else kwargs.get("G")
    if isinstance(G, nx.Graph):
        small = (SMALL_CENTRALITY_GRAPH if name in CENTRALITY
                 else SMALL_UNWEIGHTED_GRAPH if name in UNWEIGHTED
                 else SMALL_FLOYD_WARSHALL_GRAPH if name in FLOYD_WARSHALL else SMALL_GRAPH)
        if len(G) < small:
            return f"graph has fewer than {small} nodes: NetworkX is faster without conversion"
        if name in DEFERRED:
            weight = None if name in UNWEIGHTED else _weight_arg(name, args, kwargs)  # unweighted: any
            if not _ready(G, name, weight):
                if name in WAITS_FOR_CONVERSION:
                    return f"NetworkX's {name} is faster than converting the graph"
                if _defer(G):
                    return f"NetworkX's {name} is faster than converting the graph (so far)"
    return True


#: Clock of the deferral (a module name, so tests can replace it alone).
_clock = time.perf_counter


def _ready(G: nx.Graph, name: str, weight: Any) -> bool:
    """Whether a conversion of G cached by NetworkX serves this call without building
    more: compiled for the call's weight (unweighted calls take any), and with the
    reverse arcs when the call walks backwards."""
    cache = getattr(G, "__networkx_cache__", None) or {}
    wanted = _UNIT if weight is None else weight
    for g in cache.get("backends", {}).get(BACKEND, {}).values():
        if isinstance(g, _Delegate):
            if name not in UNWEIGHTED:
                return True  # NetworkX's own code runs: nothing to build
            g = g.structure  # an unweighted call runs on the structure, once compiled
        if not isinstance(g, Graph):
            continue
        # a weighted call on g runs on g or on g's conversion for its own weight
        for c in [g] if name in UNWEIGHTED else [g, *_OTHER_WEIGHTS.get(g, {}).values()]:
            if ((name in UNWEIGHTED or c.weight == wanted)
                    and (name not in _NEEDS_PRED or c._core.has_pred_order)):
                return True
    return False


def _defer(G: nx.Graph) -> bool:
    """Whether a deferred function should still run in NetworkX on this G."""
    cache = getattr(G, "__networkx_cache__", None)
    if cache is None or not getattr(nx.config, "cache_converted_graphs", True) or _is_view(G):
        return True  # a conversion would not be kept: every call would pay it again
    now = _clock()
    owner = (os.getpid(), id(G))
    started = cache.get(_DEFER_KEY)
    # first call; or a clock copied with the cache (deepcopy, pickle) or from another process
    if started is None or len(started) != 3 or started[2] != owner or now < started[0]:
        cache[_DEFER_KEY] = (now, _conversion_estimate(G), owner)
        return True
    waited, estimate = now - started[0], started[1]
    low, high = SLOWNESS_RANGE
    if waited < low * estimate:
        return True
    if waited >= high * estimate:
        return False
    return waited < _slowness() * estimate  # probes only when the answer depends on it


_slowness_seen: Any = None


def _probe_seconds() -> float:
    """Best of 10 conversions of a fixed graph (100 nodes, 400 arcs)."""
    G = nx.DiGraph()
    G.add_nodes_from(range(100))
    G.add_edges_from((u, (u * 7 + k * 13 + 1) % 100, {"weight": k + 1.0})
                     for u in range(100) for k in range(4))
    times = []
    for _ in range(10):
        t = time.perf_counter()
        Graph._compile(G, "weight", True)
        times.append(time.perf_counter() - t)
    return min(times)


def _slowness() -> float:
    """How much slower than the machine behind CONVERT_SECONDS_PER_ITEM this process
    converts (below 1: faster).  Probed once per process, about 1 ms there: a slowdown
    that starts later (Windows throttles background processes) is not seen, and a probe on
    a CPU that was idle until then can read high, which converts later."""
    global _slowness_seen
    if _slowness_seen is None:
        low, high = SLOWNESS_RANGE
        _slowness_seen = min(high, max(low, _probe_seconds() / PROBE_SECONDS))
    return _slowness_seen


def _conversion_estimate(G: nx.Graph) -> float:
    """Seconds a conversion of G is expected to take on the machine CONVERT_SECONDS_PER_ITEM
    was measured on (degree sampled: O(1) nodes).

    The sample is the first 32 nodes in G's order: a graph whose first nodes are much
    sparser or denser than the rest is estimated low or high, which only moves the
    conversion earlier (towards converting at once) or later (towards NetworkX)."""
    if G.is_multigraph():  # parallel edges are arcs of the conversion too
        sample = [sum(map(len, nbrs.values())) for nbrs in islice(G._adj.values(), 32)]
    else:
        sample = [len(nbrs) for nbrs in islice(G._adj.values(), 32)]
    degree = sum(sample) / len(sample) if sample else 0.0
    return CONVERT_SECONDS_PER_ITEM * len(G) * (1.0 + degree)


def _is_view(G: Any) -> bool:
    """Whether G is a NetworkX graph view (reverse_view, G.subgraph, to_undirected(as_view=True),
    ...).  NetworkX caches a conversion in the view's own cache, which a change to the
    underlying graph does not clear, so a view's conversion must not be reused."""
    return isinstance(G, nx.Graph) and getattr(G, "_graph", None) is not None


def _forget_conversion(G: nx.Graph) -> None:
    """Drop this backend's cached conversions of G (NetworkX converts again)."""
    cache = getattr(G, "__networkx_cache__", None)
    if cache:
        cache.get("backends", {}).pop(BACKEND, None)


def _converted(G: nx.Graph) -> bool:
    """Whether NetworkX holds a logarithma conversion of G (reused, so no cost)."""
    cache = getattr(G, "__networkx_cache__", None) or {}
    return bool(cache.get("backends", {}).get(BACKEND))


# ---------------------------------------------------------------------------
# Fallback to NetworkX for inputs the core does not cover
# ---------------------------------------------------------------------------


def _delegated(G: Any) -> bool:
    """Whether this call must run NetworkX's own code (it then also does NetworkX's checks)."""
    if isinstance(G, _Delegate):
        return True
    core = G._core
    if not (core.int_distances or core.float_weights):
        # other numeric types, int sums that could exceed 2**53, or a mix of int and
        # float weights (NetworkX types each distance by its own path's arithmetic)
        return True
    return G.negative_arc() is not None


def _source_graph(G: Any) -> nx.Graph:
    """The NetworkX graph behind G: the original when still alive, else rebuilt
    from the snapshot (structure + weights; enough for shortest paths)."""
    if isinstance(G, _Delegate):
        return G.graph
    source = G._source() if G._source is not None else None
    return source if source is not None else G.to_networkx()


def _networkx(name: str, G: Any, *args: Any, **kwargs: Any) -> Any:
    if name in DIJKSTRA + BELLMAN_FORD + FLOYD_WARSHALL + ASTAR and isinstance(G, Graph) and G.weight == _UNIT:
        kwargs["weight"] = None
    return getattr(nx, name)(_source_graph(G), *args, backend="networkx", **kwargs)


def _unweighted(G: Any) -> Any:
    """G for a call that ignores weights. A ``_Delegate`` exists only because some
    weight is unusable (NetworkX's cache can hand one to a weightless call): compile
    the structure alone instead of running NetworkX, once per _Delegate."""
    if isinstance(G, _Delegate):
        if G.structure is None:
            try:
                g = Graph._compile(G.graph, _UNIT)
            except InvalidWeightError:  # e.g. an emptied multigraph key dict: NetworkX decides
                G.structure = False
            else:
                g._source = weakref.ref(G.graph)
                G.structure = g
        return G if G.structure is False else G.structure
    return G


def _plain(cutoff: Any) -> bool:
    """A cutoff whose comparisons with int levels the core reproduces exactly."""
    return cutoff is None or type(cutoff) in (int, float, bool)


def _check_sources(G: Graph, sources: Any) -> list:
    if not sources:
        raise ValueError("sources must not be empty")
    for s in sources:
        if s not in G:
            raise nx.NodeNotFound(f"Node {s} not found in graph")
    return list(sources)


def _run(G: Graph, sources: list, target: Any = None, cutoff: Any = None, paths: bool = False):
    if target is not None and target not in G:
        target = None  # never settled: NetworkX searches everything and reports no path
    return G._core.dijkstra(sources, target, as_cutoff(cutoff), paths, _NX36)


# ---------------------------------------------------------------------------
# Multi-source family (NetworkX: weighted.py)
# ---------------------------------------------------------------------------


def multi_source_dijkstra_path_length(G, sources, cutoff=None, weight="weight"):
    if _delegated(G):
        return _networkx("multi_source_dijkstra_path_length", G, sources, cutoff=cutoff, weight=weight)
    srcs = _check_sources(G, sources)
    return _run(G, srcs, cutoff=cutoff)[0]


def multi_source_dijkstra(G, sources, target=None, cutoff=None, weight="weight"):
    if _delegated(G):
        return _networkx("multi_source_dijkstra", G, sources, target=target, cutoff=cutoff, weight=weight)
    srcs = _check_sources(G, sources)
    if target in sources:
        return (0, [target])
    dist, paths = _run(G, srcs, target, cutoff, paths=True)
    if target is None:
        return (dist, paths)
    try:
        return (dist[target], paths[target])
    except KeyError as err:
        raise nx.NetworkXNoPath(f"No path to {target}.") from err


def multi_source_dijkstra_path(G, sources, cutoff=None, weight="weight"):
    if _delegated(G):
        return _networkx("multi_source_dijkstra_path", G, sources, cutoff=cutoff, weight=weight)
    return multi_source_dijkstra(G, sources, cutoff=cutoff, weight=weight)[1]


def single_source_dijkstra_path_length(G, source, cutoff=None, weight="weight"):
    if _delegated(G):
        return _networkx("single_source_dijkstra_path_length", G, source, cutoff=cutoff, weight=weight)
    return multi_source_dijkstra_path_length(G, {source}, cutoff=cutoff, weight=weight)


def single_source_dijkstra_path(G, source, cutoff=None, weight="weight"):
    if _delegated(G):
        return _networkx("single_source_dijkstra_path", G, source, cutoff=cutoff, weight=weight)
    return multi_source_dijkstra_path(G, {source}, cutoff=cutoff, weight=weight)


def single_source_dijkstra(G, source, target=None, cutoff=None, weight="weight"):
    if _delegated(G):
        return _networkx("single_source_dijkstra", G, source, target=target, cutoff=cutoff, weight=weight)
    return multi_source_dijkstra(G, {source}, target=target, cutoff=cutoff, weight=weight)


def dijkstra_path_length(G, source, target, weight="weight"):
    if _delegated(G):
        return _networkx("dijkstra_path_length", G, source, target, weight=weight)
    if source not in G:
        raise nx.NodeNotFound(f"Node {source} not found in graph")
    if source == target:
        return 0
    dist = _run(G, [source], target)[0]
    try:
        return dist[target]
    except KeyError as err:
        raise nx.NetworkXNoPath(f"Node {target} not reachable from {source}") from err


def dijkstra_path(G, source, target, weight="weight"):
    if _delegated(G):
        return _networkx("dijkstra_path", G, source, target, weight=weight)
    return single_source_dijkstra(G, source, target=target, weight=weight)[1]


def bidirectional_dijkstra(G, source, target, weight="weight"):
    if _delegated(G):
        return _networkx("bidirectional_dijkstra", G, source, target, weight=weight)
    if source not in G:
        raise nx.NodeNotFound(f"Source {source} is not in G")
    if target not in G:
        raise nx.NodeNotFound(f"Target {target} is not in G")
    if source == target:
        return (0, [source])
    original = G._source() if G._source is not None else None
    if original is not None:  # backward search in NetworkX's G.pred order
        G._core.ensure_pred(original)
    found = G._core.bidirectional(source, target, _NX36)
    if found is None:
        raise nx.NetworkXNoPath(f"No path between {source} and {target}.")
    return found


# ---------------------------------------------------------------------------
# All pairs (generators, node order of G)
# ---------------------------------------------------------------------------


def all_pairs_dijkstra_path_length(G, cutoff=None, weight="weight") -> Iterator[Tuple[Any, dict]]:
    if _delegated(G):
        yield from _networkx("all_pairs_dijkstra_path_length", G, cutoff=cutoff, weight=weight)
        return
    nodes = list(G)
    for i in range(0, len(nodes), ALL_PAIRS_CHUNK):
        chunk = nodes[i : i + ALL_PAIRS_CHUNK]
        yield from zip(chunk, G._core.dijkstra_many(chunk, as_cutoff(cutoff)))


def all_pairs_dijkstra_path(G, cutoff=None, weight="weight"):
    if _delegated(G):
        yield from _networkx("all_pairs_dijkstra_path", G, cutoff=cutoff, weight=weight)
        return
    for n in G:
        yield (n, _run(G, [n], cutoff=cutoff, paths=True)[1])


def all_pairs_dijkstra(G, cutoff=None, weight="weight"):
    if _delegated(G):
        yield from _networkx("all_pairs_dijkstra", G, cutoff=cutoff, weight=weight)
        return
    for n in G:
        yield (n, _run(G, [n], cutoff=cutoff, paths=True))


# ---------------------------------------------------------------------------
# Unweighted (NetworkX: unweighted.py); weights are ignored
# ---------------------------------------------------------------------------


def _bfs(G, source, cutoff, *, lengths=True, paths=False, reverse=False):
    if reverse:
        original = G._source() if G._source is not None else None
        if original is not None:  # walk predecessors in NetworkX's G._pred order
            G._core.ensure_pred(original)
    return G._core.bfs(source, as_cutoff(cutoff), lengths, paths, reverse)


def single_source_shortest_path_length(G, source, cutoff=None):
    G = _unweighted(G)
    if isinstance(G, _Delegate) or not _plain(cutoff):
        return _networkx("single_source_shortest_path_length", G, source, cutoff=cutoff)
    if source not in G:
        raise nx.NodeNotFound(f"Source {source} is not in G")
    return _bfs(G, source, cutoff)[0]


def single_source_shortest_path(G, source, cutoff=None):
    G = _unweighted(G)
    if isinstance(G, _Delegate) or not _plain(cutoff):
        return _networkx("single_source_shortest_path", G, source, cutoff=cutoff)
    if source not in G:
        raise nx.NodeNotFound(f"Source {source} not in G")
    return _bfs(G, source, cutoff, lengths=False, paths=True)[1]


def single_target_shortest_path_length(G, target, cutoff=None):
    G = _unweighted(G)
    if isinstance(G, _Delegate) or not _plain(cutoff):
        return _networkx("single_target_shortest_path_length", G, target, cutoff=cutoff)
    if target not in G:
        raise nx.NodeNotFound(f"Target {target} is not in G")
    lengths = _bfs(G, target, cutoff, reverse=True)[0]
    if not _NX35:  # NetworkX 3.4: an iterator of (node, length), with its FutureWarning
        import warnings

        warnings.warn(
            "\n\nsingle_target_shortest_path_length will return a dict instead of"
            "\nan iterator in version 3.5",
            FutureWarning,
            stacklevel=3,
        )
        return iter(lengths.items())
    return lengths


def single_target_shortest_path(G, target, cutoff=None):
    G = _unweighted(G)
    if isinstance(G, _Delegate) or not _plain(cutoff):
        return _networkx("single_target_shortest_path", G, target, cutoff=cutoff)
    if target not in G:
        raise nx.NodeNotFound(f"Target {target} not in G")
    return _bfs(G, target, cutoff, lengths=False, paths=True, reverse=True)[1]


def all_pairs_shortest_path_length(G, cutoff=None):
    G = _unweighted(G)
    if isinstance(G, _Delegate) or not _plain(cutoff):
        yield from _networkx("all_pairs_shortest_path_length", G, cutoff=cutoff)
        return
    nodes = list(G)
    for i in range(0, len(nodes), ALL_PAIRS_CHUNK):
        chunk = nodes[i : i + ALL_PAIRS_CHUNK]
        yield from zip(chunk, G._core.bfs_many(chunk, as_cutoff(cutoff)))


def all_pairs_shortest_path(G, cutoff=None):
    G = _unweighted(G)
    if isinstance(G, _Delegate) or not _plain(cutoff):
        yield from _networkx("all_pairs_shortest_path", G, cutoff=cutoff)
        return
    for n in G:
        yield (n, _bfs(G, n, cutoff, lengths=False, paths=True)[1])


def bidirectional_shortest_path(G, source, target):
    G = _unweighted(G)
    if isinstance(G, _Delegate):
        return _networkx("bidirectional_shortest_path", G, source, target)
    if source not in G:
        raise nx.NodeNotFound(f"Source {source} is not in G")
    if target not in G:
        raise nx.NodeNotFound(f"Target {target} is not in G")
    original = G._source() if G._source is not None else None
    if original is not None:  # backward search in NetworkX's G.pred order
        G._core.ensure_pred(original)
    path = G._core.bfs_bidirectional(source, target)
    if path is None:
        raise nx.NetworkXNoPath(f"No path between {source} and {target}.")
    return path


def predecessor(G, source, target=None, cutoff=None, return_seen=None):
    G = _unweighted(G)
    if isinstance(G, _Delegate) or not _plain(cutoff):
        return _networkx("predecessor", G, source, target=target, cutoff=cutoff, return_seen=return_seen)
    if source not in G:
        raise nx.NodeNotFound(f"Source {source} not in G")
    # NetworkX stops after a level when ``cutoff and cutoff <= level``: a falsy cutoff is no limit
    pred, seen = G._core.bfs_predecessor(source, as_cutoff(cutoff) if cutoff else None)
    if target is not None:
        if return_seen:
            if target not in pred:
                return ([], -1)
            return (pred[target], seen[target])
        if target not in pred:
            return []
        return pred[target]
    if return_seen:
        return (pred, seen)
    return pred


# ---------------------------------------------------------------------------
# Bellman-Ford family (NetworkX: weighted.py); negative weights are fine
# ---------------------------------------------------------------------------


def _inexact(G: Any) -> bool:
    """Whether the core would not reproduce NetworkX's arithmetic (see ``_delegated``)."""
    if isinstance(G, _Delegate):
        return True
    core = G._core
    return not (core.int_distances or core.float_weights)


_UNBOUNDED = "Negative cycle detected."


def _bellman_ford(G, source, *, heuristic=True, paths=False, target=None):
    """NetworkX ``_bellman_ford(G, [source], ...)``: ``(dist, pred, paths)``."""
    if source not in G:
        raise nx.NodeNotFound(f"Source {source} not in G")
    cycle, dist, pred, found = G._core.bellman_ford(
        [source], bool(heuristic), paths, target if target is not None and target in G else None)
    if cycle is not None:
        raise nx.NetworkXUnbounded(_UNBOUNDED)
    if paths:
        if target is not None and target not in found:
            raise nx.NetworkXNoPath(f"Target {target} cannot be reached from given sources")
        if any(p is None for p in found.values()):
            raise StopIteration  # NetworkX's next() on an exhausted path generator
    return dist, pred, found


def bellman_ford_predecessor_and_distance(G, source, target=None, weight="weight", heuristic=False):
    if _inexact(G):
        return _networkx("bellman_ford_predecessor_and_distance", G, source, target=target, weight=weight,
                         heuristic=heuristic)
    if source not in G:
        raise nx.NodeNotFound(f"Node {source} is not found in the graph")
    if G._core.negative_selfloop():
        raise nx.NetworkXUnbounded(_UNBOUNDED)
    if len(G) == 1:
        return ({source: []}, {source: 0})
    dist, pred, _ = _bellman_ford(G, source, heuristic=heuristic)
    return (pred, dist)


def single_source_bellman_ford(G, source, target=None, weight="weight"):
    if _inexact(G):
        return _networkx("single_source_bellman_ford", G, source, target=target, weight=weight)
    if source == target:
        if source not in G:
            raise nx.NodeNotFound(f"Node {source} is not found in the graph")
        return (0, [source])
    dist, _, found = _bellman_ford(G, source, paths=True, target=target)
    paths = {source: [source]}
    paths.update(found)
    if target is None:
        return (dist, paths)
    return (dist[target], paths[target])


def single_source_bellman_ford_path(G, source, weight="weight"):
    if _inexact(G):
        return _networkx("single_source_bellman_ford_path", G, source, weight=weight)
    return single_source_bellman_ford(G, source, weight=weight)[1]


def single_source_bellman_ford_path_length(G, source, weight="weight"):
    if _inexact(G):
        return _networkx("single_source_bellman_ford_path_length", G, source, weight=weight)
    return _bellman_ford(G, source)[0]


def bellman_ford_path(G, source, target, weight="weight"):
    if _inexact(G):
        return _networkx("bellman_ford_path", G, source, target, weight=weight)
    return single_source_bellman_ford(G, source, target=target, weight=weight)[1]


def bellman_ford_path_length(G, source, target, weight="weight"):
    if _inexact(G):
        return _networkx("bellman_ford_path_length", G, source, target, weight=weight)
    if source == target:
        if source not in G:
            raise nx.NodeNotFound(f"Node {source} not found in graph")
        return 0
    dist = _bellman_ford(G, source)[0]
    try:
        return dist[target]
    except KeyError as err:
        raise nx.NetworkXNoPath(f"node {target} not reachable from {source}") from err


def all_pairs_bellman_ford_path_length(G, weight="weight"):
    if _inexact(G):
        yield from _networkx("all_pairs_bellman_ford_path_length", G, weight=weight)
        return
    for n in G:
        yield (n, dict(_bellman_ford(G, n)[0]))


def all_pairs_bellman_ford_path(G, weight="weight"):
    if _inexact(G):
        yield from _networkx("all_pairs_bellman_ford_path", G, weight=weight)
        return
    for n in G:
        yield (n, single_source_bellman_ford(G, n, weight=weight)[1])


def negative_edge_cycle(G, weight="weight", heuristic=True):
    if _inexact(G):
        return _networkx("negative_edge_cycle", G, weight=weight, heuristic=heuristic)
    if G.number_of_edges() == 0:
        return False
    if G._core.negative_selfloop():
        # NetworkX checks self-loops before Bellman-Ford: a loop of -1e-20 (lost in
        # 1 + w) or -inf (-inf < -inf is false) still counts as a negative cycle
        return True
    return G._core.has_negative_cycle(bool(heuristic))


def find_negative_cycle(G, source, weight="weight"):
    if _inexact(G):
        return _networkx("find_negative_cycle", G, source, weight=weight)
    if source not in G:
        raise nx.NodeNotFound(f"Source {source} not in G")
    v, _, pred, _ = G._core.bellman_ford([source], True)
    if v is None:
        raise nx.NetworkXError("No negative cycles detected.")
    # NetworkX's search for the cycle through v, on the same predecessor lists
    neg_cycle = []
    stack = [(v, list(pred[v]))]
    seen = {v}
    while stack:
        node, preds = stack[-1]
        if v in preds:
            neg_cycle.extend([node, v])
            return list(reversed(neg_cycle))
        if preds:
            nbr = preds.pop()
            if nbr not in seen:
                stack.append((nbr, list(pred[nbr])))
                neg_cycle.append(node)
                seen.add(nbr)
        else:
            stack.pop()
            if neg_cycle:
                neg_cycle.pop()
            else:
                # NetworkX's own last-resort branch: let it decide (and raise) itself
                return _networkx("find_negative_cycle", G, source, weight=weight)
    raise nx.NetworkXUnbounded("negative cycle detected but not identified")


def johnson(G, weight="weight"):
    if _inexact(G):
        return _networkx("johnson", G, weight=weight)
    status, paths = G._core.johnson(_NX36)
    if status == "cycle":
        raise nx.NetworkXUnbounded(_UNBOUNDED)
    if status == "negative":  # a reweighted arc rounds below 0: NetworkX's Dijkstra decides
        return _networkx("johnson", G, weight=weight)
    return paths


# ---------------------------------------------------------------------------
# Floyd-Warshall (NetworkX: dense.py)
# ---------------------------------------------------------------------------


def _inf() -> float:
    """Default of the rows of ``dist``, which NetworkX returns as defaultdicts."""
    return float("inf")


def _floyd_warshall(name, G, weight, want_pred):
    if _inexact(G):
        return _networkx(name, G, weight=weight)
    status, dist, pred = G._core.floyd_warshall(_inf, want_pred, not _NX37)
    if status == "cycle":
        raise nx.NetworkXUnbounded(_UNBOUNDED)
    if status == "networkx":
        return _networkx(name, G, weight=weight)
    return (pred, dist) if want_pred else dist


def floyd_warshall_predecessor_and_distance(G, weight="weight"):
    return _floyd_warshall("floyd_warshall_predecessor_and_distance", G, weight, True)


def floyd_warshall(G, weight="weight"):
    return _floyd_warshall("floyd_warshall", G, weight, False)


# ---------------------------------------------------------------------------
# A* (NetworkX: astar.py)
# ---------------------------------------------------------------------------


def _replay(calls: list, heuristic: Any) -> Any:
    """``heuristic``, answering its first calls from ``calls``: NetworkX makes the same
    calls in the same order, so the user's function runs once for each."""
    known = iter(calls)

    def h(u, v):
        for value in known:
            return value
        return heuristic(u, v)

    return h


def _astar(name, G, source, target, heuristic, weight, cutoff):
    """``(path, weights of its arcs)``, or None and the result of NetworkX's own code."""
    calls: list = []
    if not _delegated(G) and _plain(cutoff) and not (type(cutoff) is int and abs(cutoff) > 2**53):
        if name == "astar_path_length" and (source not in G or target not in G):
            raise nx.NodeNotFound(f"Either source {source} or target {target} is not in G")
        for role, node in (("Source", source), ("Target", target)):
            if node not in G:
                raise nx.NodeNotFound(f"{role} {node} is not in G")
        limit = float(cutoff) if cutoff else None  # NetworkX: `if cutoff and ...`
        status, found, calls = G._core.astar(source, target, heuristic, limit)
        if status == "ok":
            return found, None
        if status == "nopath":
            raise nx.NetworkXNoPath(f"Node {target} not reachable from {source}")
    if calls:
        heuristic = _replay(calls, heuristic)
    return None, _networkx(name, G, source, target, heuristic, weight=weight, cutoff=cutoff)


def astar_path(G, source, target, heuristic=None, weight="weight", *, cutoff=None):
    found, result = _astar("astar_path", G, source, target, heuristic, weight, cutoff)
    return result if found is None else found[0]


def astar_path_length(G, source, target, heuristic=None, weight="weight", *, cutoff=None):
    found, result = _astar("astar_path_length", G, source, target, heuristic, weight, cutoff)
    return result if found is None else sum(found[1])


# ---------------------------------------------------------------------------
# Centrality (NetworkX: centrality/betweenness.py, centrality/closeness.py)
# ---------------------------------------------------------------------------


def _rescale_params() -> Any:
    from networkx.algorithms.centrality import betweenness as nx_betweenness

    return inspect.signature(nx_betweenness._rescale).parameters


#: ``_rescale`` parameter sets this module knows (NetworkX 3.4, 3.5, 3.6+).
_KNOWN_RESCALE = (
    frozenset({"betweenness", "n", "normalized", "directed", "k", "endpoints"}),
    frozenset({"betweenness", "n", "normalized", "directed", "k", "endpoints", "sampled_nodes"}),
    frozenset({"betweenness", "n", "normalized", "directed", "endpoints", "sampled_nodes"}),
)


def _rescale_known() -> bool:
    """Whether the installed NetworkX's private ``_rescale`` is one we can call; a
    future signature sends betweenness to NetworkX's own code instead of failing."""
    try:
        return frozenset(_rescale_params()) in _KNOWN_RESCALE
    except (ImportError, AttributeError, TypeError, ValueError):
        return False


def _nx35_betweenness() -> bool:
    """NetworkX >= 3.5 betweenness: ``k == len(G)`` means no sampling and ``_rescale``
    takes ``sampled_nodes`` (both arrived together in 3.5)."""
    return "sampled_nodes" in _rescale_params()


def _rescale(betweenness, n, *, normalized, directed, k, endpoints, sampled_nodes):
    """NetworkX's own ``_rescale`` with the installed version's signature:
    3.4 ``(.., k, endpoints)``, 3.5 ``(.., k, endpoints, sampled_nodes)``,
    3.6+ ``(.., endpoints, sampled_nodes)`` (k = len(sampled_nodes), None = all)."""
    from networkx.algorithms.centrality import betweenness as nx_betweenness

    params = _rescale_params()
    kwargs = {"normalized": normalized, "directed": directed, "endpoints": endpoints}
    if "k" in params:
        kwargs["k"] = k
    if "sampled_nodes" in params:
        kwargs["sampled_nodes"] = None if k is None else sampled_nodes
    return nx_betweenness._rescale(betweenness, n, **kwargs)


def _chunk(n: int) -> int:
    """Sources per parallel batch: every core busy, memory near ``_BATCH_BYTES``."""
    return max(os.cpu_count() or 1, min(1024, _BATCH_BYTES // (_BYTES_PER_NODE * max(n, 1))))


def betweenness_centrality(G, k=None, normalized=True, weight=None, endpoints=False, seed=None):
    weighted = weight is not None
    if (weighted and _delegated(G)) or not _rescale_known():
        return _networkx("betweenness_centrality", G, k=k, normalized=normalized, weight=weight,
                         endpoints=endpoints, seed=seed)
    if not weighted:
        G = _unweighted(G)
    if isinstance(G, _Delegate):
        return _networkx("betweenness_centrality", G, k=k, normalized=normalized, weight=weight,
                         endpoints=endpoints, seed=seed)
    nodes = list(G)
    if k == len(nodes) and _nx35_betweenness():
        k = None  # NetworkX >= 3.5: same result, no sampling (3.4 samples all n)
    if k is None:
        sources = nodes
    else:
        sources = nx.utils.create_py_random_state(seed).sample(nodes, k)
    raw = G._core.betweenness(sources, weighted, bool(endpoints), _chunk(len(nodes)))
    return _rescale(dict(zip(nodes, raw)), len(nodes), normalized=normalized, directed=G.is_directed(),
                    k=k, endpoints=endpoints, sampled_nodes=sources)


def closeness_centrality(G, u=None, distance=None, wf_improved=True):
    weighted = distance is not None
    if not weighted:
        G = _unweighted(G)
    try:
        missing = u is not None and u not in G
    except TypeError:
        missing = True
    if isinstance(G, _Delegate) or (weighted and _delegated(G)) or missing:
        return _networkx("closeness_centrality", G, u=u, distance=distance, wf_improved=wf_improved)
    # directed: the core searches the reverse graph, like NetworkX's G.reverse();
    # equal distances in another order leave every sum unchanged
    nodes = list(G) if u is None else [u]
    values = G._core.closeness(nodes, weighted, bool(wf_improved))
    if u is not None:
        return values[0]
    return dict(zip(nodes, values))


def _tolerant(name: str, fn: Any) -> Any:
    """``fn`` accepting parameters a newer NetworkX added to ``name`` (the dispatcher
    passes them, e.g. ``closeness_centrality(..., sp=None)`` in 3.7): ignored at their
    default, otherwise the call runs NetworkX's own code."""
    ours = set(inspect.signature(fn).parameters)

    def call(*args, **kwargs):
        extra = [k for k in kwargs if k not in ours]
        if extra:
            theirs = inspect.signature(getattr(nx, name).orig_func).parameters
            if any(k not in theirs or kwargs[k] is not theirs[k].default for k in extra):
                G, rest = (args[0], args[1:]) if args else (kwargs.pop("G"), ())
                return _networkx(name, G, *rest, **kwargs)
            for k in extra:
                del kwargs[k]
        return fn(*args, **kwargs)

    call.__name__ = call.__qualname__ = name
    call.__doc__ = fn.__doc__
    call.__wrapped__ = fn
    return call


#: Conversions made for another weight, keyed by the cached conversion they
#: replace: they live as long as NetworkX keeps that one (it drops it when the
#: graph changes), so repeated ``weight=None`` calls compile once.
_OTHER_WEIGHTS: "weakref.WeakKeyDictionary[Graph, Dict[str, Any]]" = weakref.WeakKeyDictionary()


def _for_weight(G: Graph, w: Any) -> Any:
    """G compiled for weight ``w`` (None = unit weights), reusing an earlier one."""
    wanted = _UNIT if w is None else w
    others = _OTHER_WEIGHTS.setdefault(G, {})
    g = others.get(wanted)
    if g is None:
        g = convert_from_nx(_source_graph(G), edge_attrs=None if w is None else {w: 1})
        if isinstance(g, Graph):  # a _Delegate holds the source graph strongly: not kept
            others[wanted] = g
    return g


def _honour_weight(name: str, fn: Any) -> Any:
    """Make ``fn`` run on a graph compiled for the weight the call asks for.

    NetworkX reuses a cached conversion whose edge attributes are a superset of
    the requested ones, so a ``weight=None`` call can receive the graph compiled
    for ``weight="weight"`` by an earlier call; reading it would silently answer
    the weighted question. Such a call is compiled again for its own weight.
    """
    sig = inspect.signature(fn)
    param = _ATTR_PARAM.get(name, "weight")
    unit_ok = name in CENTRALITY  # weight=None centrality ignores the compiled weights

    def call(*args: Any, **kwargs: Any) -> Any:
        G = args[0] if args else kwargs.get("G")
        if isinstance(G, Graph):
            bound = sig.bind(*args, **kwargs)
            bound.apply_defaults()
            w = bound.arguments.get(param, "weight")
            if isinstance(w, str) or (w is None and not unit_ok):
                wanted = _UNIT if w is None else w
                if wanted != G.weight:
                    bound.arguments["G"] = _for_weight(G, w)
                    return fn(*bound.args, **bound.kwargs)
        return fn(*args, **kwargs)

    call.__name__ = call.__qualname__ = name
    call.__doc__ = fn.__doc__
    call.__wrapped__ = fn
    return call


class _Interface:
    """The object registered under the ``networkx.backends`` entry point."""

    convert_from_nx = staticmethod(convert_from_nx)
    convert_to_nx = staticmethod(convert_to_nx)
    can_run = staticmethod(can_run)
    should_run = staticmethod(should_run)


for _name in FUNCTIONS:
    _fn = globals()[_name]
    if _name not in UNWEIGHTED:
        _fn = _honour_weight(_name, _fn)
    setattr(_Interface, _name, staticmethod(_tolerant(_name, _fn)))

backend_interface = _Interface()
