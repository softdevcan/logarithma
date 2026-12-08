"""
Bidirectional Dijkstra (Rust core)
==================================

Two Dijkstra searches, forward from the source and backward from the target
(over reversed arcs for directed graphs), alternating until they meet.  Mirrors
``networkx.bidirectional_dijkstra`` step for step, including which path is
returned among equal-length paths when given a NetworkX graph (the backward
search follows ``G.pred`` order).  For a directed ``lg.Graph`` built with
``lg.Graph(G)`` the backward order is derived from the forward arcs instead:
when ``G.pred`` order differs from node order (edges added out of node order),
another shortest path may be chosen among ties.  The distance is the forward
part plus the backward part, so with float weights it can differ from a
one-directional search in the last bit.

Time complexity: O((V + E) log V) worst case; usually explores far fewer nodes
than one-directional Dijkstra on long point-to-point queries.
"""

from typing import Any, Dict, Hashable, Union

import networkx as nx

from logarithma.algorithms.exceptions import validate_source, validate_target
from logarithma.algorithms.shortest_path._compiled import prepare
from logarithma.graph import Graph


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
        ``{'distance': d, 'path': [source, ..., target]}`` (``d`` typed as in NetworkX);
        ``{'distance': inf, 'path': []}`` if there is no path (a path over an
        infinite-weight edge is returned with distance ``inf``).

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
        >>> lg.bidirectional_dijkstra(G, 'A', 'B')
        {'distance': 3, 'path': ['A', 'C', 'B']}
    """
    g = prepare(graph, weight, "bidirectional_dijkstra", with_pred=True)
    validate_source(g, source)
    validate_target(g, target)
    found = g._core.bidirectional(source, target)
    if found is None:
        return {"distance": float("inf"), "path": []}
    return {"distance": found[0], "path": found[1]}
