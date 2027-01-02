"""
Kruskal's Minimum Spanning Tree
================================

Builds the MST (or MSF for disconnected graphs) by sorting all edges
by weight and greedily adding non-cycle-forming edges using Union-Find
(path halving, union by size).

Time Complexity : O(E log E)
Space Complexity: O(V + E)
"""

from typing import Any, Dict

import networkx as nx

from logarithma import _core
from logarithma.algorithms.exceptions import (
    validate_graph,
    validate_undirected,
)


def kruskal_mst(
    graph: nx.Graph,
    weight: str = 'weight',
) -> Dict[str, Any]:
    """Kruskal's Minimum Spanning Tree (or Forest) algorithm.

    Args:
        graph:  Undirected weighted NetworkX graph (nx.Graph).
                Passing a DiGraph raises UndirectedGraphRequiredError.
        weight: Edge attribute name for weights.  Missing attributes
                default to 1.  Edges of equal weight are taken in the
                order of ``graph.edges``.

    Returns:
        Dictionary with keys:
          'mst_edges'      : List[Tuple[Any, Any, Any]] — (u, v, weight as the graph holds it)
          'total_weight'   : float — sum of MST edge weights
          'num_components' : int   — 1 for a spanning tree, >1 for a forest

    Raises:
        UnsupportedInputError: If graph is not a NetworkX graph.
        EmptyGraphError:              Graph has no nodes.
        UndirectedGraphRequiredError: A DiGraph was supplied.
        InvalidWeightError:           A weight is NaN or not a real number.

    Time Complexity: O(E log E)
    """
    validate_undirected(graph, 'kruskal_mst')
    validate_graph(graph, 'kruskal_mst')

    mst_edges, total_weight, num_components = _core.kruskal(graph, weight)
    return {
        'mst_edges': mst_edges,
        'total_weight': total_weight,
        'num_components': num_components,
    }
