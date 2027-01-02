"""
Prim's Minimum Spanning Tree
=============================

Builds the MST (or MSF for disconnected graphs) by greedily expanding
the current tree using a min-heap of crossing edges.

Time Complexity : O((V + E) log V) with binary heap
Space Complexity: O(V + E)
"""

from typing import Any, Dict, Optional

import networkx as nx

from logarithma import _core
from logarithma.algorithms.exceptions import (
    validate_graph,
    validate_source,
    validate_undirected,
)


def prim_mst(
    graph: nx.Graph,
    start: Optional[Any] = None,
    weight: str = 'weight',
) -> Dict[str, Any]:
    """Prim's Minimum Spanning Tree (or Forest) algorithm.

    Args:
        graph:  Undirected weighted NetworkX graph (nx.Graph).
                Passing a DiGraph raises UndirectedGraphRequiredError.
        start:  Starting vertex.  If None, the first node in
                graph.nodes() is used.
        weight: Edge attribute name for weights.  Missing attributes
                default to 1.

    Returns:
        Dictionary with keys:
          'mst_edges'      : List[Tuple[Any, Any, Any]] — (u, v, weight as the graph holds it)
          'total_weight'   : float — sum of MST edge weights
          'num_components' : int   — 1 for a spanning tree, >1 for a forest

    Raises:
        UnsupportedInputError: If graph is not a NetworkX graph.
        EmptyGraphError:              Graph has no nodes.
        NodeNotFoundError:            start node not in graph.
        UndirectedGraphRequiredError: A DiGraph was supplied.
        InvalidWeightError:           A weight is NaN or not a real number.

    Time Complexity: O((V + E) log V)
    """
    validate_undirected(graph, 'prim_mst')
    validate_graph(graph, 'prim_mst')

    if start is not None:
        validate_source(graph, start)

    mst_edges, total_weight, num_components = _core.prim(graph, start, weight)
    return {
        'mst_edges': mst_edges,
        'total_weight': total_weight,
        'num_components': num_components,
    }
