"""
NetworkX backend: run NetworkX's Dijkstra functions on the Rust core.

    nx.single_source_dijkstra_path_length(G, s, backend="logarithma")
    # or for every call:  NETWORKX_BACKEND_PRIORITY=logarithma
    # or:                 nx.config.backend_priority.algos = ["logarithma"]

Results equal NetworkX's (same values, same path among equal-length paths, same
exceptions and messages).  What the core does not cover is handed back to the
NetworkX implementation of the same function:

* ``weight`` that is a function or ``None``   -> ``can_run`` says no;
* negative weights, NaN / non-numeric weights, integer weights beyond 2**53
  (not exact as float64)                       -> the call runs NetworkX's own
  code on the original graph (kept by weak reference), so NetworkX's behaviour,
  including its ``ValueError("Contradictory paths found ...")``, is unchanged.

Converted graphs are cached by NetworkX in ``G.__networkx_cache__`` and reused
until ``G`` is changed through its methods.

Registered through the ``networkx.backends`` entry point (``pyproject.toml``);
backend metadata lives in the import-free package ``_logarithma_nx``.
"""

from __future__ import annotations

import inspect
import weakref
from typing import Any, Dict, Iterator, Tuple

import networkx as nx

from logarithma import _core
from logarithma.algorithms.exceptions import InvalidWeightError
from logarithma.algorithms.shortest_path._compiled import as_cutoff
from logarithma.graph import Graph

BACKEND = "logarithma"
FUNCTIONS = (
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
#: Sources per parallel chunk in all_pairs_dijkstra_path_length.
ALL_PAIRS_CHUNK = 64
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
        g = Graph._compile(G, attr, with_pred=True)
    except InvalidWeightError:
        # NaN / non-numeric / inexact weights: every call on this graph is delegated to
        # NetworkX (works for backend="logarithma" too, where NetworkX itself would not
        # fall back after a NotImplementedError).
        return _Delegate(G)
    g._source = weakref.ref(G)
    return g


class _Delegate:
    """Stand-in backend graph for inputs the core cannot represent exactly."""

    __networkx_backend__ = BACKEND

    def __init__(self, G: nx.Graph):
        self._source = weakref.ref(G)
        self._directed = G.is_directed()
        self._multigraph = G.is_multigraph()

    def is_directed(self) -> bool:
        return self._directed

    def is_multigraph(self) -> bool:
        return self._multigraph


def convert_to_nx(obj: Any, *, name: Any = None) -> Any:
    if isinstance(obj, _Delegate):
        source = obj._source()
        if source is not None:
            return source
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
    return bound.arguments.get("weight", "weight")


def can_run(name: str, args: tuple, kwargs: dict) -> Any:
    if name not in FUNCTIONS:
        return f"logarithma does not implement {name}"
    w = _weight_arg(name, args, kwargs)
    if w is _NOT_SET:
        return "arguments do not match the NetworkX signature"
    if not (w is None or isinstance(w, str)):
        return "weight functions are not supported by the logarithma backend"
    return True


def should_run(name: str, args: tuple, kwargs: dict) -> Any:
    return True


# ---------------------------------------------------------------------------
# Fallback to NetworkX for inputs the core does not cover
# ---------------------------------------------------------------------------


def _delegated(G: Any) -> bool:
    """Whether this call must run NetworkX's own code (it then also does NetworkX's checks)."""
    if isinstance(G, _Delegate):
        return True
    return G.negative_arc() is not None


def _networkx(name: str, G: Graph, *args: Any, **kwargs: Any) -> Any:
    source = G._source() if G._source is not None else None
    if source is None:
        raise NotImplementedError(
            f"logarithma backend cannot run {name} with negative weights "
            "and the original NetworkX graph is not available"
        )
    return getattr(nx, name)(source, *args, backend="networkx", **kwargs)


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


class _Interface:
    """The object registered under the ``networkx.backends`` entry point."""

    convert_from_nx = staticmethod(convert_from_nx)
    convert_to_nx = staticmethod(convert_to_nx)
    can_run = staticmethod(can_run)
    should_run = staticmethod(should_run)


for _name in FUNCTIONS:
    setattr(_Interface, _name, staticmethod(globals()[_name]))

backend_interface = _Interface()
