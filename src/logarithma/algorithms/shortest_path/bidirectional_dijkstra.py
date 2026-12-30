"""
Bidirectional Dijkstra (Rust core)
==================================

Two Dijkstra searches, forward from the source and backward from the target
(over reversed arcs for directed graphs), alternating until they meet.  Mirrors
``networkx.bidirectional_dijkstra`` step for step, including which path is
returned among equal-length paths (the backward search follows ``G.pred``
order); only among paths of infinite length can the choice differ.  The distance is the forward
part plus the backward part, so with float weights it can differ from a
one-directional search in the last bit.

On a NetworkX graph the searches read the neighbour lists they expand straight from the
graph, so a query does not cost a conversion.  An ``lg.Graph`` is still faster when the
same graph is queried many times.

Time complexity: O((V + E) log V) worst case; usually explores far fewer nodes
than one-directional Dijkstra on long point-to-point queries.
"""

from typing import Any, Dict, Hashable, Union

import networkx as nx

from logarithma import _core
from logarithma.algorithms.exceptions import validate_graph, validate_source, validate_target
from logarithma.algorithms.shortest_path._compiled import prepare
from logarithma.graph import Graph, check_inputs


def bidirectional_dijkstra(
    graph: Union[nx.Graph, Graph],
    source: Hashable,
    target: Hashable,
    weight: str = "weight",
) -> Dict[str, Any]:
    """Shortest path between ``source`` and ``target`` by bidirectional search.

    Args:
        graph:  NetworkX graph (directed or undirected) or ``lg.Graph``.
        source: Start node.
        target: End node.
        weight: Edge attribute holding the weight (missing = 1).

    Returns:
        ``{'distance': d, 'path': [source, ..., target]}`` (``d`` typed as in NetworkX: an int if
        every weight on the path is one and the sum is below 2**53; on an ``lg.Graph``, if every weight in the graph is);
        ``{'distance': inf, 'path': []}`` if there is no path (a path over an
        infinite-weight edge is returned with distance ``inf``).

    Raises:
        EmptyGraphError:       If the graph has no nodes.
        NodeNotFoundError:     If ``source`` or ``target`` is not in the graph.
        NegativeWeightError:   If an edge weight is negative.
        InvalidWeightError:    If an edge weight is NaN, not a real number, or an int beyond 2**53.
        UnsupportedInputError: For unsupported ``graph`` / ``weight`` values.

    Weights are checked where the search reads them: a NetworkX graph with a bad weight
    elsewhere still gives a result. An ``lg.Graph`` is checked as a whole.

    Example:
        >>> import networkx as nx
        >>> import logarithma as lg
        >>> G = nx.Graph()
        >>> G.add_edge('A', 'B', weight=4)
        >>> G.add_edge('A', 'C', weight=2)
        >>> G.add_edge('B', 'C', weight=1)
        >>> lg.bidirectional_dijkstra(G, 'A', 'B')
        {'distance': 3, 'path': ['A', 'C', 'B']}
    """
    if isinstance(graph, Graph):
        g = prepare(graph, weight, "bidirectional_dijkstra")
        validate_source(g, source)
        validate_target(g, target)
        found = g._core.bidirectional(source, target)
    else:
        check_inputs(graph, weight)
        validate_graph(graph, "bidirectional_dijkstra")
        validate_source(graph, source)
        validate_target(graph, target)
        if source is target or source == target:  # `is`: a NaN node
            return {"distance": 0, "path": [source]}
        found = _core.lazy_bidirectional(graph, source, target, weight)
    if found is None:
        return {"distance": float("inf"), "path": []}
    return {"distance": found[0], "path": found[1]}
