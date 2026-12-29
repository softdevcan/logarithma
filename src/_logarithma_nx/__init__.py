"""NetworkX backend metadata for logarithma.

NetworkX calls ``get_info`` while ``import networkx`` is still running, so this
package must not import networkx or logarithma (that would be circular).
The backend itself is ``logarithma.nx_backend``.
"""

_FUNCTIONS = (
    "single_source_dijkstra_path_length",
    "single_source_dijkstra_path",
    "single_source_dijkstra",
    "multi_source_dijkstra_path_length",
    "multi_source_dijkstra_path",
    "multi_source_dijkstra",
    "dijkstra_path_length",
    "dijkstra_path",
    "bidirectional_dijkstra",
    "all_pairs_dijkstra_path_length",
    "all_pairs_dijkstra_path",
    "all_pairs_dijkstra",
    "single_source_shortest_path_length",
    "single_source_shortest_path",
    "single_target_shortest_path_length",
    "single_target_shortest_path",
    "all_pairs_shortest_path_length",
    "all_pairs_shortest_path",
    "bidirectional_shortest_path",
    "predecessor",
    "bellman_ford_predecessor_and_distance",
    "bellman_ford_path",
    "bellman_ford_path_length",
    "single_source_bellman_ford",
    "single_source_bellman_ford_path",
    "single_source_bellman_ford_path_length",
    "all_pairs_bellman_ford_path",
    "all_pairs_bellman_ford_path_length",
    "negative_edge_cycle",
    "find_negative_cycle",
    "johnson",
    "floyd_warshall",
    "floyd_warshall_predecessor_and_distance",
    "astar_path",
    "astar_path_length",
    "betweenness_centrality",
    "closeness_centrality",
)

_NOTE = (
    "Runs on logarithma's Rust core with identical results (values, chosen path among "
    "equal-length paths, exceptions). Weight functions fall back to NetworkX, and so do "
    "negative weights in the Dijkstra family and weighted centrality (the Bellman-Ford "
    "family and Floyd-Warshall run them natively); unweighted functions ignore weights."
)


def get_info():
    return {
        "backend_name": "logarithma",
        "project": "logarithma",
        "package": "logarithma",
        "url": "https://github.com/softdevcan/logarithma",
        "short_summary": "Rust-accelerated shortest paths and centrality for NetworkX graphs.",
        "functions": {name: {"additional_docs": _NOTE} for name in _FUNCTIONS},
    }
