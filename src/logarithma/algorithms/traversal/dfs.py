"""
Depth-First Search (DFS) Algorithm
==================================

DFS explores a graph by going as deep as possible before backtracking.
Useful for cycle detection, topological sorting, and finding connected components.

Time Complexity: O(V + E)
Space Complexity: O(V)

None of these functions recurse: the Rust core walks with an explicit stack, in the
order a recursive DFS visits, so long paths do not meet Python's recursion limit.
"""

from typing import List, Optional, Tuple, Union

import networkx as nx

from logarithma import _core
from logarithma.algorithms.exceptions import (
    InvalidModeError,
    validate_graph,
    validate_source,
    validate_networkx,
    validate_target,
)


def dfs(
    graph: Union[nx.Graph, nx.DiGraph],
    source: Union[int, str],
    mode: str = 'recursive'
) -> List[Union[int, str]]:
    """
    Perform Depth-First Search from source vertex.

    Returns the order in which vertices are visited.

    Args:
        graph: NetworkX Graph or DiGraph
        source: Starting vertex
        mode: 'recursive' or 'iterative' (default: 'recursive').  Both are the
            same search: no recursion, the visit order of a recursive DFS
            (same as ``nx.dfs_preorder_nodes``).

    Returns:
        List of vertices in DFS visit order

    Raises:
        UnsupportedInputError: If graph is not a NetworkX graph.
        EmptyGraphError:    If the graph has no nodes.
        NodeNotFoundError:  If source is not in the graph.
        InvalidModeError:   If mode is not 'recursive' or 'iterative'.

    Time Complexity:
        O(V + E) where V = vertices, E = edges

    Example:
        >>> import networkx as nx
        >>> from logarithma.algorithms.traversal import dfs
        >>>
        >>> G = nx.Graph()
        >>> G.add_edges_from([('A', 'B'), ('B', 'C'), ('A', 'D')])
        >>>
        >>> dfs(G, 'A')
        ['A', 'B', 'C', 'D']
    """
    # Validate input
    validate_graph(graph, "dfs")
    validate_source(graph, source)
    if mode not in ('recursive', 'iterative'):
        raise InvalidModeError(mode, ['recursive', 'iterative'])
    return _core.dfs(graph, source)


def dfs_path(
    graph: Union[nx.Graph, nx.DiGraph],
    source: Union[int, str],
    target: Union[int, str]
) -> List[Union[int, str]]:
    """
    Find a path from source to target using DFS.

    Note: DFS does not guarantee the shortest path. Use BFS for shortest paths.

    Args:
        graph: NetworkX Graph or DiGraph
        source: Starting vertex
        target: Target vertex

    Returns:
        List of vertices representing a path from source to target,
        or ``[]`` if there is none

    Raises:
        UnsupportedInputError: If graph is not a NetworkX graph.
        EmptyGraphError:    If the graph has no nodes.
        NodeNotFoundError:  If source or target is not in the graph.

    Time Complexity:
        O(V + E)

    Example:
        >>> import networkx as nx
        >>> G = nx.Graph([('A', 'B'), ('B', 'C'), ('A', 'D')])
        >>> dfs_path(G, 'A', 'C')
        ['A', 'B', 'C']
        >>> G.add_node('E')
        >>> dfs_path(G, 'A', 'E')
        []
    """
    # Validate input
    validate_graph(graph, "dfs_path")
    validate_source(graph, source)
    validate_target(graph, target)
    return _core.dfs_path(graph, source, target) or []


def detect_cycle(
    graph: Union[nx.Graph, nx.DiGraph]
) -> Tuple[bool, Optional[List]]:
    """
    Detect if graph contains a cycle using DFS.

    For directed graphs, detects directed cycles.
    For undirected graphs, detects any cycle, including a self-loop and,
    in a MultiGraph, two parallel edges between the same pair of nodes.

    Args:
        graph: NetworkX Graph or DiGraph

    Returns:
        Tuple of (has_cycle: bool, cycle: Optional[List])
        If cycle exists, returns the cycle as a list of vertices

    Raises:
        UnsupportedInputError: If graph is not a NetworkX graph.

    Time Complexity:
        O(V + E)

    Example:
        >>> G = nx.DiGraph()
        >>> G.add_edges_from([('A', 'B'), ('B', 'C'), ('C', 'A')])
        >>> detect_cycle(G)
        (True, ['A', 'B', 'C', 'A'])
    """
    validate_networkx(graph, "detect_cycle")
    if len(graph) == 0:
        return False, None
    cycle = _core.find_cycle(graph)
    return cycle is not None, cycle
