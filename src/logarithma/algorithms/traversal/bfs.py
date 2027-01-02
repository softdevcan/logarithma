"""
Breadth-First Search (BFS) Algorithm
====================================

BFS explores a graph level by level, visiting all neighbors
of a vertex before moving to the next level.

Time Complexity: O(V + E)
Space Complexity: O(V)
"""

from typing import Dict, List, Optional, Union

import networkx as nx

from logarithma import _core
from logarithma.algorithms.exceptions import (
    validate_graph,
    validate_source,
    validate_target,
)


def bfs(
    graph: Union[nx.Graph, nx.DiGraph],
    source: Union[int, str]
) -> Dict[Union[int, str], int]:
    """
    Perform Breadth-First Search from source vertex.
    
    Returns the distance (number of edges) from source to all reachable vertices.
    Useful for finding shortest paths in unweighted graphs.

    Args:
        graph: NetworkX Graph or DiGraph (unweighted)
        source: Starting vertex

    Returns:
        Dictionary mapping each reachable vertex to its distance from source.
        Unreachable vertices are not included in the result.

    Raises:
        UnsupportedInputError: If graph is not a NetworkX graph.
        EmptyGraphError:    If the graph has no nodes.
        NodeNotFoundError:  If source is not in the graph.

    Time Complexity:
        O(V + E) where V = vertices, E = edges

    Example:
        >>> import networkx as nx
        >>> from logarithma.algorithms.traversal import bfs
        >>>
        >>> G = nx.Graph()
        >>> G.add_edges_from([('A', 'B'), ('B', 'C'), ('A', 'D')])
        >>>
        >>> distances = bfs(G, 'A')
        >>> print(distances)
        {'A': 0, 'B': 1, 'D': 1, 'C': 2}
    """
    # Validate input
    validate_graph(graph, "bfs")
    validate_source(graph, source)
    return _core.bfs(graph, source)


def bfs_path(
    graph: Union[nx.Graph, nx.DiGraph],
    source: Union[int, str],
    target: Optional[Union[int, str]] = None
) -> Dict[str, Union[Dict, List]]:
    """
    BFS with path reconstruction.
    
    Finds shortest paths (by number of edges) from source to target or all vertices.

    Args:
        graph: NetworkX Graph or DiGraph (unweighted)
        source: Starting vertex
        target: Optional target vertex. If specified, returns only path to target
                and may terminate early.

    Returns:
        Dictionary with two keys:
            - 'distances': Dict mapping vertices to distances
            - 'paths': Dict mapping vertices to shortest paths (list of vertices)
                      (with a target: only its path, an empty list if
                      it is unreachable)

    Raises:
        UnsupportedInputError: If graph is not a NetworkX graph.
        EmptyGraphError:    If the graph has no nodes.
        NodeNotFoundError:  If source or target is not in the graph.

    Time Complexity:
        O(V + E), may be faster with target specified

    Example:
        >>> G = nx.Graph([('A', 'B'), ('B', 'C'), ('A', 'D')])
        >>> result = bfs_path(G, 'A', 'C')
        >>> result['distances']['C']
        2
        >>> result['paths']['C']
        ['A', 'B', 'C']
    """
    # Validate input
    validate_graph(graph, "bfs_path")
    validate_source(graph, source)
    if target is not None:
        validate_target(graph, target)
    distances, paths = _core.bfs_path(graph, source, target)
    return {'distances': distances, 'paths': paths}
