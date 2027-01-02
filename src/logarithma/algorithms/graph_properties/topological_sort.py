"""
Topological Sort
================

Topological ordering of a Directed Acyclic Graph (DAG).

Two methods are provided:
  - 'dfs'  : DFS-based post-order reversal (O(V + E))
  - 'kahn' : Kahn's BFS/in-degree algorithm (O(V + E))

Both raise NotDAGError if there is a cycle; 'dfs' names it in the error's ``cycle``.
"""

from typing import Any, List

import networkx as nx

from logarithma import _core
from logarithma.algorithms.exceptions import (
    InvalidModeError,
    NotDAGError,
    validate_directed,
    validate_graph,
)

_VALID_METHODS = ['dfs', 'kahn']


def topological_sort(
    graph: nx.DiGraph,
    method: str = 'dfs',
) -> List[Any]:
    """Return a topological ordering of the nodes in a DAG.

    Args:
        graph:  Directed graph (nx.DiGraph).  Passing an undirected graph
                raises DirectedGraphRequiredError.
        method: 'dfs' (default) or 'kahn'.  Raises InvalidModeError for any
                other value.

    Returns:
        List of nodes in topological order (earlier nodes have no incoming
        edges from later nodes).

    Raises:
        EmptyGraphError:               Graph has no nodes.
        UnsupportedInputError:         graph is not a NetworkX graph.
        DirectedGraphRequiredError:    An nx.Graph was supplied.
        InvalidModeError:              Unknown method string.
        NotDAGError:                   Graph contains a cycle.

    Time Complexity: O(V + E) for both methods.
    """
    validate_directed(graph, 'topological_sort')
    validate_graph(graph, 'topological_sort')
    if method not in _VALID_METHODS:
        raise InvalidModeError(method, _VALID_METHODS, 'method')

    order, cycle = _core.topological_sort(graph, method == 'kahn')
    if order is None:
        raise NotDAGError('topological_sort', cycle)
    return order
