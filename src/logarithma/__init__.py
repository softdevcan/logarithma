"""
LOGARITHMA - Graph Algorithms Library
=====================================

Faster shortest paths and centrality for NetworkX, with identical results: a
Rust-core NetworkX backend (``backend="logarithma"`` or
``NETWORKX_BACKEND_PRIORITY=logarithma``). Also its own implementations of classic
graph algorithms, visualization helpers, and an experimental implementation of
Duan et al.'s (2025, arXiv:2504.17033v2) Breaking the Sorting Barrier SSSP.

Quick Start:
    >>> import logarithma as lg
    >>> import networkx as nx
    >>>
    >>> G = nx.Graph()
    >>> G.add_edge('A', 'B', weight=4)
    >>> G.add_edge('A', 'C', weight=2)
    >>> G.add_edge('B', 'C', weight=1)
    >>>
    >>> # Dijkstra — general shortest paths
    >>> distances = lg.dijkstra(G, 'A')
    >>>
    >>> # A* — heuristic-guided point-to-point
    >>> from logarithma import astar, euclidean_heuristic
    >>> pos = {'A': (0,0), 'B': (1,0), 'C': (0,1)}
    >>> result = astar(G, 'A', 'C', heuristic=euclidean_heuristic(pos))
    >>>
    >>> # Bellman-Ford — negative-weight edges
    >>> DG = nx.DiGraph()
    >>> DG.add_edge('X', 'Y', weight=-2)
    >>> result = lg.bellman_ford(DG, 'X')
    >>>
    >>> # Bidirectional Dijkstra — fast point-to-point
    >>> result = lg.bidirectional_dijkstra(G, 'A', 'C')
"""

__version__ = "1.0.0rc1"
__author__ = "Can AKYILDIRIM"

from .algorithms import (
    # Dijkstra
    dijkstra,
    dijkstra_with_path,
    dijkstra_batch,
    # A*
    astar,
    astar_with_stats,
    euclidean_heuristic,
    manhattan_heuristic,
    haversine_heuristic,
    zero_heuristic,
    # Bellman-Ford
    bellman_ford,
    bellman_ford_path,
    # Bidirectional Dijkstra
    bidirectional_dijkstra,
    # Breaking the Sorting Barrier
    breaking_barrier_sssp,
    # All-Pairs Shortest Path
    floyd_warshall,
    floyd_warshall_path,
    johnson,
    johnson_path,
    # MST
    kruskal_mst,
    prim_mst,
    # Network Flow
    max_flow,
    # Graph Properties
    tarjan_scc,
    topological_sort,
    # Exceptions
    GraphError,
    EmptyGraphError,
    NodeNotFoundError,
    NegativeWeightError,
    NegativeCycleError,
    InvalidModeError,
    NotDAGError,
    UndirectedGraphRequiredError,
    DirectedGraphRequiredError,
    InvalidWeightError,
    UnsupportedInputError,
)
from .algorithms.traversal import bfs, bfs_path, dfs, dfs_path, detect_cycle
from .graph import Graph

__all__ = [
    # Shortest Path
    'dijkstra',
    'dijkstra_with_path',
    'dijkstra_batch',
    'astar',
    'astar_with_stats',
    'euclidean_heuristic',
    'manhattan_heuristic',
    'haversine_heuristic',
    'zero_heuristic',
    'bellman_ford',
    'bellman_ford_path',
    'bidirectional_dijkstra',
    'breaking_barrier_sssp',
    # All-Pairs Shortest Path
    'floyd_warshall',
    'floyd_warshall_path',
    'johnson',
    'johnson_path',
    # Traversal
    'bfs',
    'bfs_path',
    'dfs',
    'dfs_path',
    'detect_cycle',
    # MST
    'kruskal_mst',
    'prim_mst',
    # Network Flow
    'max_flow',
    # Graph Properties
    'tarjan_scc',
    'topological_sort',
    # Exceptions
    'GraphError',
    'EmptyGraphError',
    'NodeNotFoundError',
    'NegativeWeightError',
    'NegativeCycleError',
    'InvalidModeError',
    'NotDAGError',
    'UndirectedGraphRequiredError',
    'DirectedGraphRequiredError',
    'InvalidWeightError',
    'UnsupportedInputError',
    # lg.Graph is public but kept out of __all__: `from logarithma import *` would
    # otherwise shadow networkx.Graph.
    # Metadata
    '__version__',
    '__author__',
]
