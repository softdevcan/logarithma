"""
A* (A-Star) Shortest Path Algorithm
====================================

A* is an informed search algorithm that extends Dijkstra's approach by using
a heuristic function h(n) to guide the search toward the goal. It is optimal
and complete when the heuristic is *admissible* (never overestimates the true
cost to the goal).

Evaluation function:  f(n) = g(n) + h(n)
    g(n) — exact cost from source to node n (known)
    h(n) — estimated cost from n to target (heuristic)

Time Complexity:  O(b^d) worst case, where b = branching factor, d = solution depth.
                  In practice, with a good admissible heuristic, A* visits far fewer
                  nodes than Dijkstra.
Space Complexity: O(V) — open set can hold all vertices in the worst case.

Optimality conditions:
    - Admissibility:  h(n) ≤ true_cost(n, target)  → guarantees optimal solution
    - Consistency:    h(n) ≤ w(n,m) + h(m)          → no node is expanded twice
    An admissible but inconsistent heuristic still gives the optimal path; nodes are then
    expanded again when a cheaper way to them turns up, which can take much longer.

The search runs in the Rust core (``rust/src/lazy_astar.rs``); the heuristic stays a Python
function. Only the neighbour lists of expanded nodes are read, so a query does not pay for
converting the whole graph, and a negative weight outside the explored part goes unnoticed.

References:
    Hart, P. E., Nilsson, N. J., & Raphael, B. (1968).
    "A Formal Basis for the Heuristic Determination of Minimum Cost Paths."
    IEEE Transactions on Systems Science and Cybernetics, 4(2), 100–107.
"""

import math
from typing import Any, Callable, Dict, Optional, Tuple, Union

import networkx as nx

from logarithma import _core
from logarithma.algorithms.exceptions import (
    validate_graph,
    validate_source,
    validate_target,
)


# ---------------------------------------------------------------------------
# Built-in admissible heuristics
# ---------------------------------------------------------------------------

def euclidean_heuristic(pos: Dict[Any, Tuple[float, float]]) -> Callable:
    """
    Euclidean distance heuristic for 2-D coordinate graphs.

    Admissible when edge weights represent actual Euclidean distances.

    Args:
        pos: Dictionary mapping node → (x, y) coordinates.

    Returns:
        Callable h(node, target) → float
    """
    def h(node: Any, target: Any) -> float:
        x1, y1 = pos[node]
        x2, y2 = pos[target]
        return math.sqrt((x1 - x2) ** 2 + (y1 - y2) ** 2)
    return h


def manhattan_heuristic(pos: Dict[Any, Tuple[float, float]]) -> Callable:
    """
    Manhattan distance heuristic for grid-based graphs.

    Admissible when movement is axis-aligned and edge weights are unit distances.

    Args:
        pos: Dictionary mapping node → (x, y) coordinates.

    Returns:
        Callable h(node, target) → float
    """
    def h(node: Any, target: Any) -> float:
        x1, y1 = pos[node]
        x2, y2 = pos[target]
        return abs(x1 - x2) + abs(y1 - y2)
    return h


def haversine_heuristic(pos: Dict[Any, Tuple[float, float]]) -> Callable:
    """
    Haversine distance heuristic for geographic (lat/lon) graphs.

    Returns the great-circle distance in kilometres. Admissible when edge
    weights are geographic distances (km).

    Args:
        pos: Dictionary mapping node → (latitude, longitude) in degrees.

    Returns:
        Callable h(node, target) → float
    """
    EARTH_RADIUS_KM = 6371.0

    def h(node: Any, target: Any) -> float:
        lat1, lon1 = map(math.radians, pos[node])
        lat2, lon2 = map(math.radians, pos[target])
        dlat = lat2 - lat1
        dlon = lon2 - lon1
        a = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
        return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))
    return h


def zero_heuristic(_node: Any, _target: Any) -> float:
    """
    Zero heuristic — degenerates A* to Dijkstra's algorithm.

    Useful for correctness verification: astar(..., heuristic=zero_heuristic)
    must produce the same result as dijkstra().
    """
    return 0.0


# ---------------------------------------------------------------------------
# Core algorithm
# ---------------------------------------------------------------------------

def astar(
    graph: Union[nx.Graph, nx.DiGraph],
    source: Any,
    target: Any,
    heuristic: Optional[Callable[[Any, Any], float]] = None,
) -> Dict[str, Any]:
    """
    Find the shortest path from *source* to *target* using the A* algorithm.

    Unlike Dijkstra, A* is a *single-pair* algorithm — it terminates as soon
    as *target* is extracted from the open set, making it highly efficient for
    point-to-point queries when a good heuristic is available.

    Args:
        graph:     NetworkX Graph or DiGraph with non-negative edge weights.
                   If an edge lacks a 'weight' attribute, weight defaults to 1.
        source:    Starting vertex.
        target:    Goal vertex.
        heuristic: Callable h(node, target) → estimated cost to goal.
                   Must be admissible (never overestimates) to guarantee
                   optimality. Defaults to zero_heuristic (equivalent to
                   Dijkstra).

    Returns:
        Dictionary with two keys:
            'distance': float — optimal distance from source to target,
                        or float('inf') if target is unreachable.
            'path':     List[node] — optimal path as a list of vertices,
                        or [] if target is unreachable.

    Raises:
        UnsupportedInputError: If graph is not a NetworkX graph.
        EmptyGraphError:     If the graph has no nodes.
        NodeNotFoundError:   If source or target is not in the graph.
        NegativeWeightError: If any edge weight is negative.

    Time Complexity:
        O(b^d) worst case. With an admissible and consistent heuristic the
        effective branching factor drops significantly; in the best case (near-
        perfect heuristic) approaches O(m) like Dijkstra.

    Example:
        >>> import networkx as nx
        >>> from logarithma.algorithms.shortest_path.astar import (
        ...     astar, euclidean_heuristic
        ... )
        >>>
        >>> G = nx.Graph()
        >>> pos = {'A': (0, 0), 'B': (1, 0), 'C': (1, 1), 'D': (2, 1)}
        >>> G.add_edge('A', 'B', weight=1)
        >>> G.add_edge('B', 'C', weight=1)
        >>> G.add_edge('A', 'C', weight=2)
        >>> G.add_edge('C', 'D', weight=1)
        >>>
        >>> h = euclidean_heuristic(pos)
        >>> result = astar(G, 'A', 'D', heuristic=h)
        >>> print(result['distance'])   # 3
        >>> print(result['path'])       # ['A', 'B', 'C', 'D']
    """
    # --- Input validation ---
    validate_graph(graph, "astar")
    validate_source(graph, source)
    validate_target(graph, target)

    distance, path, _, _ = _core.lazy_astar(graph, source, target, heuristic, "astar")
    return {'distance': distance, 'path': path}


def astar_with_stats(
    graph: Union[nx.Graph, nx.DiGraph],
    source: Any,
    target: Any,
    heuristic: Optional[Callable[[Any, Any], float]] = None,
) -> Dict[str, Any]:
    """
    A* with diagnostic statistics — useful for benchmarking and heuristic
    quality analysis.

    Returns the same result as :func:`astar` plus:
        'nodes_expanded': int — number of expansions; a node counts again each time an
                          inconsistent heuristic makes the search reopen it.
        'nodes_generated': int — total nodes pushed onto the open set.

    The ratio ``nodes_expanded / |V|`` measures heuristic effectiveness:
    closer to 0 means the heuristic guides search more precisely.

    Args:
        graph:     NetworkX Graph or DiGraph.
        source:    Starting vertex.
        target:    Goal vertex.
        heuristic: Admissible heuristic callable h(node, target) → float.

    Returns:
        Dict with keys: 'distance', 'path', 'nodes_expanded', 'nodes_generated'.

    Raises:
        UnsupportedInputError: If graph is not a NetworkX graph.
        EmptyGraphError:     If the graph has no nodes.
        NodeNotFoundError:   If source or target is not in the graph.
        NegativeWeightError: If any edge weight is negative.

    Example:
        >>> result = astar_with_stats(G, 'A', 'D', heuristic=h)
        >>> print(result['nodes_expanded'])
        >>> print(result['nodes_generated'])
    """
    validate_graph(graph, "astar_with_stats")
    validate_source(graph, source)
    validate_target(graph, target)

    distance, path, expanded, generated = _core.lazy_astar(
        graph, source, target, heuristic, "astar_with_stats"
    )
    return {
        'distance': distance,
        'path': path,
        'nodes_expanded': expanded,
        'nodes_generated': generated,
    }
