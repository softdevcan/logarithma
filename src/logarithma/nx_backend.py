"""
NetworkX backend: run NetworkX's shortest-path functions on the Rust core.

    nx.single_source_dijkstra_path_length(G, s, backend="logarithma")
    # or for every call:  NETWORKX_BACKEND_PRIORITY=logarithma
    # or:                 nx.config.backend_priority.algos = ["logarithma"]

Results equal NetworkX's (same values, same path among equal-length paths, same
exceptions and messages).  What the core does not cover is handed back to the
NetworkX implementation of the same function:

* a ``weight`` function                       -> ``can_run`` says no (with a
  priority list NetworkX then runs it; with ``backend="logarithma"`` NetworkX
  raises NotImplementedError, as for any backend);
* negative weights, NaN / non-numeric weights, weights of other numeric types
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
Graphs with fewer than ``SMALL_GRAPH`` nodes are left to NetworkX, which is
faster there, and so are the ``CHEAP`` functions until the graph is converted
(``should_run``).  A first call converts the whole graph, so a query that touches
little of it (small ``cutoff``, nearby target) is faster in NetworkX on a fresh graph.

Result keys and path nodes are the graph's own node objects.  NetworkX echoes the
object the caller passed for the source (and sometimes the target), so a source
given as an equal object of another type (``np.int64(1)`` for node ``1``) appears
as ``np.int64(1)`` there and as ``1`` here.

Converted graphs are cached by NetworkX in ``G.__networkx_cache__`` and reused
until ``G`` is changed through its methods.

Registered through the ``networkx.backends`` entry point (``pyproject.toml``);
backend metadata lives in the import-free package ``_logarithma_nx``.
"""

from __future__ import annotations

import inspect
import os
import weakref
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
#: Shortest-path centralities (weight=None / distance=None: BFS, weights ignored).
CENTRALITY = (
    "betweenness_centrality",
    "closeness_centrality",
)
FUNCTIONS = DIJKSTRA + UNWEIGHTED + CENTRALITY
#: Parameter that names the edge attribute, when it is not ``weight``.
_ATTR_PARAM = {"closeness_centrality": "distance"}
#: Memory for one parallel batch of betweenness sources (each holds O(nodes reached)).
_BATCH_BYTES = 256 << 20
#: Functions NetworkX answers faster than a graph conversion costs: run them only
#: on a graph that is already converted (an lg.Graph or a cached conversion).
#: Measured: tests/benchmarks/results/2026-12-08_v0.9_unweighted.json (first call
#: 1.07x, 2.0x and ~400x slower than NetworkX; predecessor is 3x faster, so not here).
CHEAP = frozenset({"bidirectional_shortest_path", "single_source_shortest_path_length",
                   "single_target_shortest_path_length"})
#: Sources per parallel chunk in all_pairs_dijkstra_path_length.
ALL_PAIRS_CHUNK = 64
#: Below this many nodes NetworkX's own Dijkstra is faster than converting.
SMALL_GRAPH = 64
#: Weight attribute name used when NetworkX asks for unit weights (``weight=None``).
_UNIT = "\x00logarithma-unit-weight"

_NOT_SET = object()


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
    try:
        g = Graph._compile(G, attr)
    except InvalidWeightError:
        # NaN / non-numeric / inexact weights: every call on this graph is delegated to
        # NetworkX (works for backend="logarithma" too, where NetworkX itself would not
        # fall back after a NotImplementedError).
        return _Delegate(G)
    g._source = weakref.ref(G)
    return g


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
        if len(G) < SMALL_GRAPH:
            return f"graph has fewer than {SMALL_GRAPH} nodes: NetworkX is faster without conversion"
        if name in CHEAP and not _converted(G):
            return f"NetworkX's {name} is faster than converting the graph"
    return True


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
    if name in DIJKSTRA and isinstance(G, Graph) and G.weight == _UNIT:
        kwargs["weight"] = None
    return getattr(nx, name)(_source_graph(G), *args, backend="networkx", **kwargs)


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
    return G._core.dijkstra(sources, target, as_cutoff(cutoff), paths)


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
    found = G._core.bidirectional(source, target)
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
    if isinstance(G, _Delegate) or not _plain(cutoff):
        return _networkx("single_source_shortest_path_length", G, source, cutoff=cutoff)
    if source not in G:
        raise nx.NodeNotFound(f"Source {source} is not in G")
    return _bfs(G, source, cutoff)[0]


def single_source_shortest_path(G, source, cutoff=None):
    if isinstance(G, _Delegate) or not _plain(cutoff):
        return _networkx("single_source_shortest_path", G, source, cutoff=cutoff)
    if source not in G:
        raise nx.NodeNotFound(f"Source {source} not in G")
    return _bfs(G, source, cutoff, lengths=False, paths=True)[1]


def single_target_shortest_path_length(G, target, cutoff=None):
    if isinstance(G, _Delegate) or not _plain(cutoff):
        return _networkx("single_target_shortest_path_length", G, target, cutoff=cutoff)
    if target not in G:
        raise nx.NodeNotFound(f"Target {target} is not in G")
    return _bfs(G, target, cutoff, reverse=True)[0]


def single_target_shortest_path(G, target, cutoff=None):
    if isinstance(G, _Delegate) or not _plain(cutoff):
        return _networkx("single_target_shortest_path", G, target, cutoff=cutoff)
    if target not in G:
        raise nx.NodeNotFound(f"Target {target} not in G")
    return _bfs(G, target, cutoff, lengths=False, paths=True, reverse=True)[1]


def all_pairs_shortest_path_length(G, cutoff=None):
    if isinstance(G, _Delegate) or not _plain(cutoff):
        yield from _networkx("all_pairs_shortest_path_length", G, cutoff=cutoff)
        return
    nodes = list(G)
    for i in range(0, len(nodes), ALL_PAIRS_CHUNK):
        chunk = nodes[i : i + ALL_PAIRS_CHUNK]
        yield from zip(chunk, G._core.bfs_many(chunk, as_cutoff(cutoff)))


def all_pairs_shortest_path(G, cutoff=None):
    if isinstance(G, _Delegate) or not _plain(cutoff):
        yield from _networkx("all_pairs_shortest_path", G, cutoff=cutoff)
        return
    for n in G:
        yield (n, _bfs(G, n, cutoff, lengths=False, paths=True)[1])


def bidirectional_shortest_path(G, source, target):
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
# Centrality (NetworkX: centrality/betweenness.py, centrality/closeness.py)
# ---------------------------------------------------------------------------


def _rescale(betweenness, n, *, normalized, directed, k, endpoints, sampled_nodes):
    """NetworkX's own ``_rescale`` (its signature changed in 3.5)."""
    from networkx.algorithms.centrality import betweenness as nx_betweenness

    rescale = nx_betweenness._rescale
    extra = {"sampled_nodes": sampled_nodes} if "sampled_nodes" in inspect.signature(rescale).parameters else {}
    return rescale(betweenness, n, normalized=normalized, directed=directed, k=k, endpoints=endpoints, **extra)


def betweenness_centrality(G, k=None, normalized=True, weight=None, endpoints=False, seed=None):
    weighted = weight is not None
    if isinstance(G, _Delegate) or (weighted and _delegated(G)):
        return _networkx("betweenness_centrality", G, k=k, normalized=normalized, weight=weight,
                         endpoints=endpoints, seed=seed)
    nodes = list(G)
    if k == len(nodes):
        k = None  # NetworkX: same result, no sampling
    if k is None:
        sources = nodes
    else:
        sources = nx.utils.create_py_random_state(seed).sample(nodes, k)
    chunk = max(os.cpu_count() or 1, min(1024, _BATCH_BYTES // (12 * max(len(nodes), 1))))
    raw = G._core.betweenness(sources, weighted, bool(endpoints), chunk)
    return _rescale(dict(zip(nodes, raw)), len(nodes), normalized=normalized, directed=G.is_directed(),
                    k=k, endpoints=endpoints, sampled_nodes=sources)


def closeness_centrality(G, u=None, distance=None, wf_improved=True):
    weighted = distance is not None
    try:
        missing = u is not None and u not in G
    except TypeError:
        missing = True
    if isinstance(G, _Delegate) or (weighted and _delegated(G)) or missing:
        return _networkx("closeness_centrality", G, u=u, distance=distance, wf_improved=wf_improved)
    if G.is_directed():
        original = G._source() if G._source is not None else None
        if original is not None:  # NetworkX searches G.reverse(): G._pred order
            G._core.ensure_pred(original)
    nodes = list(G) if u is None else [u]
    values = G._core.closeness(nodes, weighted, bool(wf_improved))
    if u is not None:
        return values[0]
    return dict(zip(nodes, values))


class _Interface:
    """The object registered under the ``networkx.backends`` entry point."""

    convert_from_nx = staticmethod(convert_from_nx)
    convert_to_nx = staticmethod(convert_to_nx)
    can_run = staticmethod(can_run)
    should_run = staticmethod(should_run)


for _name in FUNCTIONS:
    setattr(_Interface, _name, staticmethod(globals()[_name]))

backend_interface = _Interface()
