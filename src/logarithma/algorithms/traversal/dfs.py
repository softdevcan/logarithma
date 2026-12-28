"""
Depth-First Search (DFS) Algorithm
==================================

DFS explores a graph by going as deep as possible before backtracking.
Useful for cycle detection, topological sorting, and finding connected components.

Time Complexity: O(V + E)
Space Complexity: O(V)

None of these functions recurse: an explicit stack of neighbor iterators keeps
the recursive visit order without Python's recursion limit (a path longer than
~1000 nodes used to raise RecursionError).
"""

from typing import List, Optional, Tuple, Union
import networkx as nx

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
        mode: 'recursive' or 'iterative' (default: 'recursive').  Both run
            without recursion; 'recursive' keeps the order of a recursive DFS
            (same as ``nx.dfs_preorder_nodes``), which 'iterative' also matches.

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

    if mode == 'recursive':
        return _dfs_recursive(graph, source)
    else:
        return _dfs_iterative(graph, source)


def _dfs_recursive(
    graph: Union[nx.Graph, nx.DiGraph],
    source: Union[int, str]
) -> List[Union[int, str]]:
    """Recursive-order DFS on an explicit stack of neighbor iterators."""
    visited = [source]
    visited_set = {source}
    stack = [iter(graph.neighbors(source))]

    while stack:
        for neighbor in stack[-1]:
            if neighbor not in visited_set:
                visited_set.add(neighbor)
                visited.append(neighbor)
                stack.append(iter(graph.neighbors(neighbor)))
                break
        else:
            stack.pop()

    return visited


def _dfs_iterative(
    graph: Union[nx.Graph, nx.DiGraph],
    source: Union[int, str]
) -> List[Union[int, str]]:
    """Iterative DFS implementation using stack"""
    visited = []
    visited_set = set()
    stack = [source]

    while stack:
        node = stack.pop()

        if node not in visited_set:
            visited_set.add(node)
            visited.append(node)

            # Add neighbors to stack (reverse order for consistent traversal)
            neighbors = list(graph.neighbors(node))
            for neighbor in reversed(neighbors):
                if neighbor not in visited_set:
                    stack.append(neighbor)

    return visited


def dfs_path(
    graph: Union[nx.Graph, nx.DiGraph],
    source: Union[int, str],
    target: Union[int, str]
) -> Optional[List[Union[int, str]]]:
    """
    Find a path from source to target using DFS.

    Note: DFS does not guarantee the shortest path. Use BFS for shortest paths.

    Args:
        graph: NetworkX Graph or DiGraph
        source: Starting vertex
        target: Target vertex

    Returns:
        List of vertices representing a path from source to target,
        or None if no path exists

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
    """
    # Validate input
    validate_graph(graph, "dfs_path")
    validate_source(graph, source)
    validate_target(graph, target)

    # DFS with path tracking: path[i] is the node whose iterator is stack[i]
    if source == target:
        return [source]
    visited = {source}
    path = [source]
    stack = [iter(graph.neighbors(source))]

    while stack:
        for neighbor in stack[-1]:
            if neighbor not in visited:
                visited.add(neighbor)
                path.append(neighbor)
                if neighbor == target:
                    return path
                stack.append(iter(graph.neighbors(neighbor)))
                break
        else:
            stack.pop()
            path.pop()

    return None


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

    is_directed = graph.is_directed()
    is_multi = graph.is_multigraph()
    visited = set()
    parent = {}  # DFS tree; follows back from a node to an ancestor
    on_stack = set()  # directed graphs: the current DFS path

    def cycle_through(node, ancestor):
        cycle = [ancestor]
        current = node
        while current != ancestor:
            cycle.append(current)
            current = parent[current]
        cycle.append(ancestor)
        return cycle[::-1]

    # Try DFS from each unvisited node
    for root in graph.nodes():
        if root in visited:
            continue
        visited.add(root)
        on_stack.add(root)
        parent[root] = None
        stack = [(root, iter(graph.neighbors(root)))]
        while stack:
            node, neighbors = stack[-1]
            for neighbor in neighbors:
                if neighbor not in visited:
                    visited.add(neighbor)
                    on_stack.add(neighbor)
                    parent[neighbor] = node
                    stack.append((neighbor, iter(graph.neighbors(neighbor))))
                    break
                if is_directed:
                    # Directed graph: an edge back into the current path is a cycle
                    if neighbor in on_stack:
                        return True, cycle_through(node, neighbor)
                elif (neighbor is not parent[node] and neighbor != parent[node]) or (
                    is_multi and graph.number_of_edges(node, neighbor) > 1
                ):  # identity first: a node unequal to itself (NaN) is still the parent
                    # Undirected graph: every non-tree edge closes a cycle, and so
                    # does a second edge to the parent in a MultiGraph
                    return True, cycle_through(node, neighbor)
            else:
                stack.pop()
                on_stack.discard(node)

    return False, None
