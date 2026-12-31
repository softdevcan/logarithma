"""
Floyd-Warshall All-Pairs Shortest Path Algorithm
=================================================

Dynamic programming algorithm that computes shortest paths between *all pairs*
of vertices in a weighted graph. Works with both positive and negative edge
weights, and detects negative-weight cycles.

Algorithm sketch
----------------
Let dist[i][j][k] = shortest path from i to j using only vertices {1..k}
as intermediate nodes.

Base case (k=0):
    dist[i][j][0] = weight(i,j) if edge exists, 0 if i==j, ∞ otherwise

Recurrence:
    dist[i][j][k] = min(dist[i][j][k-1],
                        dist[i][k][k-1] + dist[k][j][k-1])

In-place update (standard implementation uses a single 2-D matrix):
    dist[i][j] = min(dist[i][j], dist[i][k] + dist[k][j])

Negative-cycle detection
------------------------
After running the algorithm, if dist[v][v] < 0 for any vertex v, a
negative-weight cycle exists. No meaningful all-pairs distances can be
returned in that case.

Time Complexity:  O(V³)
Space Complexity: O(V²)

The main loop runs in the Rust core (``rust/src/fw.rs``).

Suitable for
------------
- Dense graphs where O(V²) storage is acceptable
- Graphs with negative edge weights (no negative cycles)
- Computing graph diameter, transitive closure, eccentricity

Not suitable for
----------------
- Very large sparse graphs (prefer Johnson's O(V(V + E) log V))
- Graphs with negative-weight cycles

References
----------
Floyd, R. W. (1962). "Algorithm 97: Shortest path."
    Communications of the ACM, 5(6), 345.
Warshall, S. (1962). "A theorem on Boolean matrices."
    Journal of the ACM, 9(1), 11–12.
"""

from typing import Any, Dict, List, Optional, Tuple, Union

import networkx as nx

from logarithma import _core
from logarithma.algorithms.exceptions import (
    NegativeCycleError,
    validate_graph,
)


def floyd_warshall(
    graph: Union[nx.Graph, nx.DiGraph],
) -> Dict[str, Any]:
    """
    Compute all-pairs shortest paths using the Floyd-Warshall algorithm.

    Works with directed and undirected graphs. Supports negative edge weights
    but raises :class:`NegativeCycleError` if a negative-weight cycle exists.

    Args:
        graph: NetworkX Graph or DiGraph. Edge weights are read from the
               'weight' attribute (defaults to 1 if missing).

    Returns:
        Dictionary with two keys:

        ``'distances'``
            Dict[node, Dict[node, float]] — dist[u][v] is the shortest
            distance from u to v. Unreachable pairs have distance
            ``float('inf')``.

        ``'predecessors'``
            Dict[node, Dict[node, node | None]] — pred[u][v] is the
            predecessor of v on the shortest path from u to v. Used for
            path reconstruction. ``None`` means no path or u == v.

    Raises:
        UnsupportedInputError: If graph is not a NetworkX graph.
        EmptyGraphError:    If the graph has no nodes.
        NegativeCycleError: If a negative-weight cycle is detected
                            (dist[v][v] < 0 for some vertex v).

    Time Complexity:
        O(V³) where V = number of vertices.

    Space Complexity:
        O(V²)

    Example:
        >>> import networkx as nx
        >>> from logarithma.algorithms.shortest_path.floyd_warshall import floyd_warshall
        >>>
        >>> G = nx.DiGraph()
        >>> G.add_edge('A', 'B', weight=3)
        >>> G.add_edge('A', 'C', weight=8)
        >>> G.add_edge('B', 'C', weight=2)
        >>> G.add_edge('C', 'D', weight=1)
        >>> G.add_edge('B', 'D', weight=7)
        >>>
        >>> result = floyd_warshall(G)
        >>> print(result['distances']['A']['D'])   # 6  (A→B→C→D)
        >>> path = floyd_warshall_path(G, 'A', 'D')
        >>> print(path)  # ['A', 'B', 'C', 'D']
    """
    nodes, _, solved = _solve(graph)
    distances, predecessors = solved.rows(nodes)
    return {'distances': distances, 'predecessors': predecessors}


def _solve(
    graph: Union[nx.Graph, nx.DiGraph],
) -> Tuple[List[Any], Dict[Any, int], "_core.FloydWarshall"]:
    """Validate, read the edges and run the Rust kernel: ``(nodes, node -> position, solved)``."""
    validate_graph(graph, "floyd_warshall")

    nodes = list(graph.nodes())
    idx = {node: i for i, node in enumerate(nodes)}
    # Read here, not with lg.Graph: that rejects weights float() accepts (NaN, "3", ints
    # beyond 2**53). The kernel keeps the shortest of parallel edges.
    arcs = [(idx[u], idx[v], float(data.get('weight', 1)))
            for u, v, data in graph.edges(data=True)]
    if not isinstance(graph, nx.DiGraph):
        arcs += [(v, u, w) for u, v, w in arcs]

    solved = _core.FloydWarshall(len(nodes), arcs)
    if solved.negative is not None:
        raise NegativeCycleError(source=nodes[solved.negative], cycle=None)
    return nodes, idx, solved


def floyd_warshall_path(
    graph: Union[nx.Graph, nx.DiGraph],
    source: Any,
    target: Any,
) -> List[Any]:
    """
    Return the shortest path from *source* to *target* using Floyd-Warshall.

    Runs the full all-pairs computation internally. If you need paths for
    many pairs, call :func:`floyd_warshall` once and use
    :func:`reconstruct_path` directly.

    Args:
        graph:  NetworkX Graph or DiGraph.
        source: Starting vertex.
        target: Destination vertex.

    Returns:
        List of nodes forming the shortest path from source to target,
        or an empty list if target is unreachable from source.

    Raises:
        UnsupportedInputError: If graph is not a NetworkX graph.
        EmptyGraphError:    If the graph has no nodes.
        NegativeCycleError: If a negative-weight cycle is detected.

    Example:
        >>> path = floyd_warshall_path(G, 'A', 'D')
        >>> print(path)   # ['A', 'B', 'C', 'D']
    """
    nodes, idx, solved = _solve(graph)
    if source not in idx or target not in idx:
        return []
    distances, predecessors = solved.row(nodes, idx[source])
    if distances[target] == float('inf'):
        return []

    return reconstruct_path({source: predecessors}, source, target)


def reconstruct_path(
    predecessors: Dict[Any, Dict[Any, Optional[Any]]],
    source: Any,
    target: Any,
) -> List[Any]:
    """
    Reconstruct the shortest path from *source* to *target* using the
    predecessor matrix returned by :func:`floyd_warshall`.

    Args:
        predecessors: The ``'predecessors'`` dict from :func:`floyd_warshall`.
        source:       Starting vertex.
        target:       Destination vertex.

    Returns:
        List of nodes on the shortest path, or ``[]`` if unreachable.

    Raises:
        NegativeCycleError: If the predecessors form a cycle: rounding of weights of very
                            different size made going round it shorten a distance.

    Example:
        >>> result = floyd_warshall(G)
        >>> path = reconstruct_path(result['predecessors'], 'A', 'D')
    """
    if predecessors[source][target] is None:
        return [] if source != target else [source]

    path = []
    current = target
    while current != source:
        path.append(current)
        if len(path) > len(predecessors[source]):
            # float64 rounding closed a cycle of predecessors (1 + 1e17 - 1e17 is 0, less
            # than 1): in these sums, going round the cycle shortened a distance
            raise NegativeCycleError(source)
        current = predecessors[source][current]
        if current is None:
            return []
    path.append(source)
    path.reverse()
    return path
