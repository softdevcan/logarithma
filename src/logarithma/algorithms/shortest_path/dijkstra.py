"""
Dijkstra's Shortest Path Algorithm (Rust core)
==============================================

Runs on the compiled core (``logarithma._core``).  Every function accepts a
NetworkX graph (compiled on the fly) or an :class:`logarithma.Graph` (compiled
once, then reused: the fast path for repeated queries).

Semantics match NetworkX's weighted shortest-path functions: weight is
``data.get(weight, 1)``, parallel edges use their minimum weight, nodes are
settled in the same order and, among equal-length paths, the same path is
chosen.  Distances have NetworkX's types: ints when every weight is an int
(missing weights count as 1), floats otherwise; a source's distance is the int 0.

Time complexity: O((V + E) log V) per source.
"""

from typing import Any, Dict, Hashable, Iterable, List, Optional, Union

import networkx as nx

from logarithma.algorithms.exceptions import validate_source, validate_target
from logarithma.algorithms.shortest_path._compiled import as_cutoff, prepare
from logarithma.graph import Graph

GraphLike = Union[nx.Graph, Graph]

#: Sources per parallel chunk in :func:`dijkstra_batch`. Bounds the core's working
#: memory; the returned dicts are O(len(sources) * reached nodes) regardless.
BATCH_CHUNK = 64


def dijkstra(
    graph: GraphLike,
    source: Hashable,
    weight: str = "weight",
    cutoff: Optional[float] = None,
) -> Dict[Any, float]:
    """Shortest distances from ``source`` to every reachable node.

    Same result as ``nx.single_source_dijkstra_path_length(G, source, cutoff, weight)``:
    a dict ``{node: distance}`` of the nodes reachable from ``source`` (within
    ``cutoff``), in order of increasing distance.

    Args:
        graph:  NetworkX graph (directed or undirected) or ``lg.Graph``.
        source: Start node.
        weight: Edge attribute holding the weight (missing = 1).
        cutoff: Ignore paths longer than this.

    Returns:
        ``{node: distance}`` for reachable nodes; unreachable nodes are absent.

    Raises:
        EmptyGraphError:       If the graph has no nodes.
        NodeNotFoundError:     If ``source`` is not in the graph.
        NegativeWeightError:   If any edge weight is negative.
        InvalidWeightError:    If an edge weight is NaN or not a real number.
        UnsupportedInputError: For unsupported ``graph`` / ``weight`` values.

    Example:
        >>> import networkx as nx
        >>> import logarithma as lg
        >>> G = nx.Graph()
        >>> G.add_edge('A', 'B', weight=4)
        >>> G.add_edge('A', 'C', weight=2)
        >>> G.add_edge('B', 'C', weight=1)
        >>> lg.dijkstra(G, 'A')
        {'A': 0, 'C': 2, 'B': 3}

    .. versionchanged:: 0.8.0
        Unreachable nodes are omitted (previously ``float('inf')``); negative weights
        are rejected anywhere in the graph; graphs mixing int and float weights get
        float distances (NetworkX types each distance by its path).
    """
    g = prepare(graph, weight, "dijkstra")
    validate_source(g, source)
    dist, _ = g._core.dijkstra([source], None, as_cutoff(cutoff), False)
    return dist


def dijkstra_with_path(
    graph: GraphLike,
    source: Hashable,
    target: Optional[Hashable] = None,
    weight: str = "weight",
    cutoff: Optional[float] = None,
) -> Dict[str, Any]:
    """Shortest distances and paths from ``source``.

    Like ``nx.single_source_dijkstra(G, source, target, cutoff, weight)``, returned
    as a dict.

    Args:
        graph:  NetworkX graph or ``lg.Graph``.
        source: Start node.
        target: If given, stop as soon as ``target`` is settled.
        weight: Edge attribute holding the weight (missing = 1).
        cutoff: Ignore paths longer than this.

    Returns:
        ``{'distances': {node: dist}, 'paths': {node: [source, ..., node]}}`` for the
        settled nodes (``distances`` in settle order, ``paths`` in discovery order, as
        NetworkX).  With ``target``, ``paths`` is ``{target: path}`` (``[]`` if
        unreachable) and ``distances`` holds the nodes settled before stopping.

    Raises:
        EmptyGraphError:       If the graph has no nodes.
        NodeNotFoundError:     If ``source`` or ``target`` is not in the graph.
        NegativeWeightError:   If any edge weight is negative.
        InvalidWeightError:    If an edge weight is NaN or not a real number.
        UnsupportedInputError: For unsupported ``graph`` / ``weight`` values.

    Example:
        >>> import networkx as nx
        >>> import logarithma as lg
        >>> G = nx.Graph()
        >>> G.add_edge('A', 'B', weight=4)
        >>> G.add_edge('A', 'C', weight=2)
        >>> G.add_edge('B', 'C', weight=1)
        >>> r = lg.dijkstra_with_path(G, 'A', 'B')
        >>> r['paths']['B'], r['distances']['B']
        (['A', 'C', 'B'], 3)

    .. versionchanged:: 0.8.0
        Only settled nodes are reported (previously every node, ``inf`` / ``[]`` when
        unreachable); ``target=0`` and other falsy nodes work.
    """
    g = prepare(graph, weight, "dijkstra_with_path")
    validate_source(g, source)
    if target is not None:
        validate_target(g, target)
    dist, paths = g._core.dijkstra([source], target, as_cutoff(cutoff), True)
    if target is not None:
        return {"distances": dist, "paths": {target: paths.get(target, [])}}
    return {"distances": dist, "paths": paths}


def dijkstra_batch(
    graph: GraphLike,
    sources: Iterable[Hashable],
    weight: str = "weight",
    cutoff: Optional[float] = None,
) -> Dict[Any, Dict[Any, float]]:
    """Single-source distances for many sources, computed in parallel.

    Equivalent to ``{s: lg.dijkstra(G, s) for s in sources}`` but runs the searches
    on all CPU cores without holding the GIL.  Pass an ``lg.Graph`` to also skip the
    conversion.  Sources are processed in chunks of :data:`BATCH_CHUNK`.

    Returns:
        ``{source: {node: distance}}`` (each inner dict as from :func:`dijkstra`).

    Raises:
        EmptyGraphError, NodeNotFoundError, NegativeWeightError, InvalidWeightError,
        UnsupportedInputError: as :func:`dijkstra` (checked before any search runs).

    Example:
        >>> import networkx as nx
        >>> import logarithma as lg
        >>> g = lg.Graph(nx.path_graph(4))
        >>> lg.dijkstra_batch(g, [0, 3])[3]
        {3: 0, 2: 1, 1: 2, 0: 3}
    """
    g = prepare(graph, weight, "dijkstra_batch")
    sources: List[Hashable] = list(sources)
    for s in sources:
        validate_source(g, s)
    out: Dict[Any, Dict[Any, float]] = {}
    for i in range(0, len(sources), BATCH_CHUNK):
        chunk = sources[i : i + BATCH_CHUNK]
        for s, dist in zip(chunk, g._core.dijkstra_many(chunk, as_cutoff(cutoff))):
            out[s] = dist
    return out
