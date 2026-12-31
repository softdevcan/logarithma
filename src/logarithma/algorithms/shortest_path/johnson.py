"""
Johnson's All-Pairs Shortest Path Algorithm
============================================

Johnson's algorithm computes all-pairs shortest paths efficiently for
*sparse* graphs. It combines Bellman-Ford and Dijkstra:

1. Add a virtual source vertex *q* connected to every node with weight 0.
2. Run Bellman-Ford from *q* to compute potentials h[v].
   If a negative cycle exists, abort.
3. Reweight every edge (u, v, w) → w' = w + h[u] - h[v].
   The reweighted graph has non-negative edge weights, so Dijkstra applies.
4. Run Dijkstra from every vertex in the reweighted graph.
5. Convert back: dist[u][v] = dijkstra_dist[u][v] - h[u] + h[v].

Why does reweighting work?
--------------------------
For any path u → ... → v the telescoping sum of (h[u_i] - h[u_{i+1}]) terms
reduces to h[u] - h[v]. So all paths between the same (u, v) pair shift by the
same constant, and the *relative* ordering (hence the shortest path) is preserved.

Time Complexity:  O(V(V + E) log V)
                  (V Dijkstra runs, each O((V + E) log V) with a binary heap; Bellman-Ford adds O(VE))
Space Complexity: O(V²)  for the output distance matrix

Both stages run in the Rust core (``rust/src/johnson.rs``), the Dijkstra runs in parallel.

Comparison with Floyd-Warshall
-------------------------------
- Floyd-Warshall: O(V³) — better when graph is dense (E ≈ V²)
- Johnson's:      O(V(V + E) log V) — better for sparse graphs (E ≪ V² / log V)

References
----------
Johnson, D. B. (1977). "Efficient algorithms for shortest paths in sparse
    networks." Journal of the ACM, 24(1), 1–13.
"""

from typing import Any, Dict, List, Optional, Tuple, Union

import networkx as nx

from logarithma import _core
from logarithma.algorithms._weights import weighted_neighbors
from logarithma.algorithms.exceptions import (
    NegativeCycleError,
    validate_graph,
)


def johnson(
    graph: Union[nx.Graph, nx.DiGraph],
) -> Dict[str, Any]:
    """
    Compute all-pairs shortest paths using Johnson's algorithm.

    Handles graphs with negative edge weights (no negative cycles). For
    undirected graphs with any negative edge, a 2-cycle always forms a negative
    cycle, so :class:`NegativeCycleError` will be raised.

    Args:
        graph: NetworkX Graph or DiGraph. Edge weights are read from the
               'weight' attribute (defaults to 1 if missing).

    Returns:
        Dictionary with two keys:

        ``'distances'``
            Dict[node, Dict[node, float]] — dist[u][v] is the shortest
            distance from u to v. Unreachable pairs have distance
            ``float('inf')``. A distance beyond the range of a float is
            ``inf`` or ``-inf``, with its predecessor.

        ``'predecessors'``
            Dict[node, Dict[node, node | None]] — pred[u][v] is the
            predecessor of v on the shortest path from u to v.

    Raises:
        UnsupportedInputError: If graph is not a NetworkX graph.
        EmptyGraphError:    If the graph has no nodes.
        NegativeCycleError: If a negative-weight cycle is detected during
                            the Bellman-Ford potential computation.

    Time Complexity:
        O(V(V + E) log V) where V = vertices, E = edges.

    Example:
        >>> import networkx as nx
        >>> from logarithma.algorithms.shortest_path.johnson import johnson
        >>>
        >>> G = nx.DiGraph()
        >>> G.add_edge('A', 'B', weight=3)
        >>> G.add_edge('A', 'C', weight=8)
        >>> G.add_edge('B', 'C', weight=2)
        >>> G.add_edge('C', 'D', weight=1)
        >>>
        >>> result = johnson(G)
        >>> print(result['distances']['A']['D'])   # 6  (A→B→C→D)
    """
    nodes, _, solved = _solve(graph)
    distances, predecessors = solved.rows(nodes)
    return {'distances': distances, 'predecessors': predecessors}


def _solve(
    graph: Union[nx.Graph, nx.DiGraph],
) -> Tuple[List[Any], Dict[Any, int], "_core.Johnson"]:
    """Validate, read the edges, compute the potentials: ``(nodes, node -> position, solved)``."""
    validate_graph(graph, "johnson")

    nodes = list(graph.nodes())
    idx = {node: i for i, node in enumerate(nodes)}
    # Read here, not with lg.Graph: that rejects weights float() accepts (NaN, "3", ints
    # beyond 2**53). Undirected edges appear in both rows; parallel edges as their minimum.
    arcs = [(i, idx[v], float(w))
            for i, u in enumerate(nodes) for v, w in weighted_neighbors(graph, u)]

    solved = _core.Johnson(len(nodes), arcs)
    if solved.negative is not None:
        node, cycle = solved.negative
        raise NegativeCycleError(source=nodes[node], cycle=[nodes[i] for i in cycle])
    return nodes, idx, solved


def johnson_path(
    graph: Union[nx.Graph, nx.DiGraph],
    source: Any,
    target: Any,
) -> List[Any]:
    """
    Return the shortest path from *source* to *target* using Johnson's algorithm.

    Computes the potentials and runs one Dijkstra, from *source*. For many pair
    queries on the same graph, call :func:`johnson` once and use
    :func:`reconstruct_path` directly.

    Args:
        graph:  NetworkX Graph or DiGraph.
        source: Starting vertex.
        target: Destination vertex.

    Returns:
        List of nodes forming the shortest path, or ``[]`` if unreachable.

    Raises:
        UnsupportedInputError: If graph is not a NetworkX graph.
        EmptyGraphError:    If the graph has no nodes.
        NegativeCycleError: If a negative-weight cycle is detected.

    Example:
        >>> path = johnson_path(G, 'A', 'D')
        >>> print(path)   # ['A', 'B', 'C', 'D']
    """
    nodes, idx, solved = _solve(graph)
    if source not in idx or target not in idx:
        return []
    # not reached is a missing predecessor: a distance of inf can also be an overflow
    _, predecessors = solved.row(nodes, idx[source])
    return reconstruct_path({source: predecessors}, source, target)


def reconstruct_path(
    predecessors: Dict[Any, Dict[Any, Optional[Any]]],
    source: Any,
    target: Any,
) -> List[Any]:
    """
    Reconstruct the shortest path from *source* to *target* using the
    predecessor matrix returned by :func:`johnson`.

    Args:
        predecessors: The ``'predecessors'`` dict from :func:`johnson`.
        source:       Starting vertex.
        target:       Destination vertex.

    Returns:
        List of nodes on the shortest path, or ``[]`` if unreachable.
    """
    if source == target:
        return [source]
    if predecessors[source][target] is None:
        return []

    path = []
    current = target
    while current != source:
        path.append(current)
        current = predecessors[source][current]
        if current is None:
            return []
    path.append(source)
    path.reverse()
    return path
