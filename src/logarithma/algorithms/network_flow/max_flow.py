"""
Maximum Flow — Edmonds-Karp Algorithm
======================================

Edmonds-Karp is Ford-Fulkerson with BFS for augmenting path selection,
giving a deterministic O(V * E^2) worst-case complexity independent of
edge capacities.

Supports both directed and undirected graphs.  For undirected graphs
each edge is treated as having capacity in both directions.

Time Complexity : O(V * E^2)
Space Complexity: O(V + E)
"""

from typing import Any, Dict, Union

import networkx as nx

from logarithma import _core
from logarithma.algorithms.exceptions import (
    InvalidModeError,
    UnsupportedInputError,
    validate_graph,
    validate_source,
    validate_target,
)

_VALID_METHODS = ['edmonds_karp', 'ford_fulkerson']


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def max_flow(
    graph: Union[nx.DiGraph, nx.Graph],
    source: Any,
    sink: Any,
    capacity: str = 'capacity',
    method: str = 'edmonds_karp',
) -> Dict[str, Any]:
    """Compute the maximum flow from source to sink.

    Args:
        graph:    Directed or undirected NetworkX graph with edge capacity
                  attributes.  An edge without one has unlimited capacity, as in
                  NetworkX.  Integers below 2**95 are exact; if any edge has
                  another number, all count as floats.
        source:   Flow source node.
        sink:     Flow sink node.
        capacity: Edge attribute name for capacity.  Default: 'capacity'.
        method:   Algorithm variant.  'edmonds_karp' (default) or
                  'ford_fulkerson' (alias for the same implementation).

    Returns:
        Dictionary with keys:

        - 'flow_value': float — total maximum flow from source to sink; ``inf``
          if a path has only unlimited edges (NetworkX raises NetworkXUnbounded)
        - 'flow_dict': Dict[Any, Dict[Any, float]] — flow on each edge, as an int or a
          float of the same value.  An undirected edge has its flow in the direction
          it goes and 0 in the other.
        - 'residual_graph': nx.DiGraph — residual network after max flow

    Raises:
        EmptyGraphError:       Graph has no nodes.
        UnsupportedInputError: Not a NetworkX graph, or a MultiGraph / MultiDiGraph.
        NodeNotFoundError:     source or sink not in graph.
        InvalidModeError:      Unknown method string.
        InvalidWeightError:    A capacity is NaN or not a real number.

    Time Complexity: O(V * E^2)
    """
    validate_graph(graph, 'max_flow')
    if graph.is_multigraph():
        raise UnsupportedInputError(
            "graph", "max_flow does not support MultiGraph / MultiDiGraph; "
            "merge parallel edges first (their capacities add up)")
    validate_source(graph, source)
    validate_target(graph, sink)
    if method not in _VALID_METHODS:
        raise InvalidModeError(method, _VALID_METHODS, 'method')

    residual = nx.DiGraph()
    residual.add_nodes_from(graph.nodes())
    flow_value, flow_dict = _core.max_flow(graph, source, sink, capacity, residual)
    return {
        'flow_value': flow_value,
        'flow_dict': flow_dict,
        'residual_graph': residual,
    }
