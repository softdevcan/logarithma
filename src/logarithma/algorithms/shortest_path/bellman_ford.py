"""
Bellman-Ford Shortest Path Algorithm
=====================================

Bellman-Ford computes single-source shortest paths in a weighted directed graph
that may contain *negative-weight edges*. It also detects negative-weight cycles
that are reachable from the source — a situation in which no finite shortest-path
solution exists.

Algorithm sketch
----------------
1. Initialise dist[source] = 0, dist[v] = ∞ for all other vertices.
2. Repeat (|V| - 1) times:
       for every edge (u, v, w) in E:
           if dist[u] + w < dist[v]:
               dist[v] = dist[u] + w
               prev[v] = u
3. Negative-cycle check: perform one more relaxation pass.
   If any distance still improves, a negative cycle is reachable from source.

Why |V| - 1 iterations?
   The longest simple path (no repeated vertices) has at most |V| - 1 edges.
   After k passes, dist[v] holds the optimal distance using at most k edges.
   Therefore |V| - 1 passes are sufficient for all simple shortest paths.

Time Complexity:  O(V · E)
Space Complexity: O(V)

The passes run in the Rust core (``rust/src/bf_passes.rs``).

Use cases
---------
- Directed graphs with negative edge weights (e.g. financial arbitrage detection)
- Negative-cycle detection (e.g. currency exchange loops, deadlock analysis)
- Distributed routing protocols (e.g. RIP — Routing Information Protocol)
- Preprocessing step in Johnson's all-pairs shortest path algorithm

Important constraint — undirected graphs
-----------------------------------------
Bellman-Ford treats each undirected edge (u, v, w) as two directed edges
u→v and v→u. If w < 0, the pair forms a 2-cycle u→v→u of total weight 2w < 0,
which is by definition a negative cycle. Therefore, Bellman-Ford on an
**undirected** graph with **any** negative-weight edge will always raise
NegativeCycleError. Use directed graphs when negative weights are needed.

References
----------
Bellman, R. (1958). "On a routing problem."
    Quarterly of Applied Mathematics, 16(1), 87–90.
Ford, L. R. (1956). "Network flow theory."
    RAND Corporation Report P-923.
"""

from typing import Any, Dict, List, Tuple, Union

import networkx as nx

from logarithma import _core
from logarithma.algorithms.exceptions import (
    NegativeCycleError,
    validate_graph,
    validate_source,
    validate_target,
)


# ---------------------------------------------------------------------------
# Core algorithm
# ---------------------------------------------------------------------------

def bellman_ford(
    graph: Union[nx.Graph, nx.DiGraph],
    source: Any,
) -> Dict[str, Any]:
    """
    Compute shortest paths from *source* using the Bellman-Ford algorithm.

    Supports graphs with negative edge weights. Raises :class:`NegativeCycleError`
    if a negative-weight cycle reachable from the source is detected.

    Args:
        graph:  NetworkX Graph or DiGraph. Undirected edges are treated as two
                directed edges (both directions) with the same weight.
                If an edge lacks a 'weight' attribute, weight defaults to 1.
        source: Starting vertex.

    Returns:
        Dictionary with two keys:
            'distances':    Dict[node, float] — shortest distance from source.
                            Unreachable nodes have distance float('inf'). So
                            does a distance beyond the range of a float (-inf
                            below it), but that node has a predecessor.
            'predecessors': Dict[node, node|None] — predecessor on the shortest
                            path (for path reconstruction). Source has None.

    Raises:
        UnsupportedInputError: If graph is not a NetworkX graph.
        EmptyGraphError:    If the graph has no nodes.
        NodeNotFoundError:  If source is not in the graph.
        NegativeCycleError: If a negative-weight cycle reachable from source is
                            detected. The exception carries a `cycle` attribute
                            with the reconstructed cycle nodes. Not detected
                            when a weight of -inf reaches the cycle.

    Time Complexity:
        O(V · E) where V = |vertices|, E = |edges|.

    Example — graph with negative edge:
        >>> import networkx as nx
        >>> from logarithma.algorithms.shortest_path.bellman_ford import bellman_ford
        >>>
        >>> G = nx.DiGraph()
        >>> G.add_edge('A', 'B', weight=4)
        >>> G.add_edge('A', 'C', weight=2)
        >>> G.add_edge('B', 'C', weight=-3)   # negative, but no negative cycle
        >>> G.add_edge('C', 'D', weight=1)
        >>>
        >>> result = bellman_ford(G, 'A')
        >>> print(result['distances'])
        # {'A': 0, 'B': 4, 'C': 1, 'D': 2}   (A→B=4, B→C=4-3=1, C→D=1+1=2)

    Example — negative cycle detection:
        >>> G = nx.DiGraph()
        >>> G.add_edge('A', 'B', weight=1)
        >>> G.add_edge('B', 'C', weight=-3)
        >>> G.add_edge('C', 'A', weight=1)   # cycle A→B→C→A with total weight -1
        >>> bellman_ford(G, 'A')             # raises NegativeCycleError
    """
    # --- Validation ---
    validate_graph(graph, "bellman_ford")
    validate_source(graph, source)

    nodes, _, solved = _solve(graph, source)
    distances, predecessors = solved.row(nodes)
    return {'distances': distances, 'predecessors': predecessors}


def bellman_ford_path(
    graph: Union[nx.Graph, nx.DiGraph],
    source: Any,
    target: Any,
) -> Dict[str, Any]:
    """
    Convenience wrapper: compute the shortest path from *source* to *target*.

    Args:
        graph:  NetworkX Graph or DiGraph (may have negative weights).
        source: Starting vertex.
        target: Destination vertex.

    Returns:
        Dictionary with keys:
            'distance': float — shortest distance (float('inf') if unreachable).
            'path':     List[node] — shortest path, or [] if unreachable. A
                        distance beyond the range of a float is inf or -inf
                        with its path.

    Raises:
        UnsupportedInputError: If graph is not a NetworkX graph.
        EmptyGraphError:    If the graph has no nodes.
        NodeNotFoundError:  If source or target is not in the graph.
        NegativeCycleError: If a negative-weight cycle reachable from source
                            is detected.

    Example:
        >>> result = bellman_ford_path(G, 'A', 'D')
        >>> print(result['distance'])
        >>> print(result['path'])
    """
    validate_graph(graph, "bellman_ford_path")
    validate_source(graph, source)
    validate_target(graph, target)

    nodes, idx, solved = _solve(graph, source)
    distance = solved.distance(idx[target])
    if not solved.reached(idx[target]):
        return {'distance': distance, 'path': []}

    path = solved.path(idx[target])
    if path is None:
        # float64 rounding closed a cycle of predecessors (1 + 1e17 - 1e17 is 0, less
        # than 1): in these sums, going round the cycle shortened a distance
        raise NegativeCycleError(source)
    return {'distance': distance, 'path': [nodes[i] for i in path]}


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _solve(
    graph: Union[nx.Graph, nx.DiGraph],
    source: Any,
) -> Tuple[List[Any], Dict[Any, int], "_core.BellmanFord"]:
    """Read the edges and run the Rust kernel: ``(nodes, node -> position, solved)``."""
    nodes = list(graph.nodes())
    idx = {node: i for i, node in enumerate(nodes)}
    both_ways = not isinstance(graph, nx.DiGraph)
    unusable: List[Tuple[int, Exception]] = []
    # Read here, not with lg.Graph: that rejects NaN weights and ints beyond 2**53, and
    # drops the edge order that decides between equal-length paths.
    # 0.0 + w: a weight is what can be added to a float distance (so not the string "3").
    try:
        edges = [(idx[u], idx[v], float(0.0 + w))
                 for u, v, w in graph.edges(data='weight', default=1)]
    except Exception:
        edges = []
        for u, v, w in graph.edges(data='weight', default=1):
            try:
                w = float(0.0 + w)
            except Exception as error:
                unusable += [(idx[u], error), (idx[v], error)] if both_ways else [(idx[u], error)]
                w = float('nan')  # never shortens a distance
            edges.append((idx[u], idx[v], w))

    solved = _core.BellmanFord(len(nodes), idx[source], edges, both_ways)
    for u, error in unusable:  # an error only where the search reads the weight
        if solved.reached(u):
            raise error
    if solved.cycle is not None:
        raise NegativeCycleError(source, cycle=[nodes[i] for i in solved.cycle])
    return nodes, idx, solved
