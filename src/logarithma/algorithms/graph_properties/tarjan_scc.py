"""
Tarjan's Strongly Connected Components
=======================================

Iterative implementation of Tarjan's SCC algorithm.
Returns SCCs in reverse topological order of the condensation DAG
(sink SCC appears first).

Time Complexity : O(V + E)
Space Complexity: O(V)
"""

from typing import Any, List, Union

import networkx as nx

from logarithma import _core
from logarithma.algorithms.exceptions import validate_graph


def tarjan_scc(graph: Union[nx.DiGraph, nx.Graph]) -> List[List[Any]]:
    """Find all Strongly Connected Components using Tarjan's algorithm.

    Works on both directed and undirected graphs.  For undirected graphs
    every connected component is trivially an SCC, so the result equals
    the connected components.

    Args:
        graph: A NetworkX graph (directed or undirected).

    Returns:
        List of SCCs, each SCC being a list of nodes.  Returned in
        *reverse topological order* of the condensation DAG — the sink
        SCC (no outgoing edges in the condensation) comes first.
        Single-node SCCs without self-loops are included.

    Raises:
        UnsupportedInputError: If graph is not a NetworkX graph.
        EmptyGraphError: Graph has no nodes.

    Time Complexity: O(V + E)
    """
    validate_graph(graph, 'tarjan_scc')
    return _core.tarjan_scc(graph)
