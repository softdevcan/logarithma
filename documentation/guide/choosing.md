# Choose a shortest-path function

| You want | Use |
|---|---|
| Distances from one node to all others | `lg.dijkstra` |
| The paths as well | `lg.dijkstra_with_path` |
| One route between two nodes | `lg.bidirectional_dijkstra` |
| One route, and you can estimate the remaining distance | `lg.astar` |
| Distances from many nodes | `lg.dijkstra_batch` |
| Some weights are negative | `lg.bellman_ford`, `lg.bellman_ford_path` |
| Every pair, dense graph | `lg.floyd_warshall` |
| Every pair, sparse graph | `lg.johnson` |
| Fewest edges, weights ignored | `lg.bfs`, `lg.bfs_path` |

`lg.breaking_barrier_sssp` is an experimental implementation of a 2025 paper, slower than
`lg.dijkstra`. It is there for study.

## What comes back

The functions do not all return the same shape, and they report an unreachable node differently:

| Function | Returns | Unreachable node |
|---|---|---|
| `dijkstra`, `bfs` | `{node: distance}` | not in the dictionary |
| `dijkstra_with_path` | `{'distances': ..., 'paths': ...}` | not in the dictionaries; `[]` for a given `target` |
| `bidirectional_dijkstra`, `astar`, `bellman_ford_path` | `{'distance': ..., 'path': ...}` | `inf` and `[]` |
| `bellman_ford` | `{'distances': ..., 'predecessors': ...}` | `inf` |
| `floyd_warshall`, `johnson` | the same two keys, one dictionary per source | `inf` |
| `floyd_warshall_path`, `johnson_path` | the list of nodes | `[]` |
| `dfs_path` | the list of nodes | `None` |

```pycon
>>> import networkx as nx
>>> import logarithma as lg
>>> G = nx.DiGraph([("a", "b"), ("c", "b")])
>>> lg.dijkstra(G, "a")
{'a': 0, 'b': 1}
>>> lg.bfs(G, "a")
{'a': 0, 'b': 1}
>>> lg.bidirectional_dijkstra(G, "a", "c")
{'distance': inf, 'path': []}
>>> lg.astar(G, "a", "c")
{'distance': inf, 'path': []}
>>> lg.bellman_ford(G, "a")["distances"]
{'a': 0.0, 'b': 1.0, 'c': inf}
>>> lg.johnson_path(G, "a", "c")
[]
>>> lg.dfs_path(G, "a", "c") is None
True
```

## A* with coordinates

A heuristic estimates the distance that is left. If it never overestimates, the path is a shortest
one. logarithma has three ready-made ones: `euclidean_heuristic`, `manhattan_heuristic` and
`haversine_heuristic` (latitude and longitude). Each takes the positions of the nodes:

```pycon
>>> H = nx.Graph()
>>> H.add_weighted_edges_from([("A", "B", 3), ("B", "C", 4), ("A", "C", 10)])
>>> pos = {"A": (0, 0), "B": (3, 0), "C": (3, 4)}
>>> lg.astar(H, "A", "C", heuristic=lg.euclidean_heuristic(pos))
{'distance': 7.0, 'path': ['A', 'B', 'C']}
```

Your own heuristic is a function of a node and the target:

```pycon
>>> def straight_line(node, target):
...     (x1, y1), (x2, y2) = pos[node], pos[target]
...     return ((x1 - x2) ** 2 + (y1 - y2) ** 2) ** 0.5
>>> lg.astar(H, "A", "C", heuristic=straight_line)["path"]
['A', 'B', 'C']
```

## Negative weights

The Dijkstra functions refuse negative weights. Bellman-Ford handles them, and names the cycle if
going round it makes paths ever shorter:

```pycon
>>> D = nx.DiGraph()
>>> D.add_weighted_edges_from([("A", "B", 4), ("B", "C", -3)])
>>> lg.bellman_ford_path(D, "A", "C")
{'distance': 1.0, 'path': ['A', 'B', 'C']}
>>> D.add_edge("C", "A", weight=-2)
>>> try:
...     lg.bellman_ford(D, "A")
... except lg.NegativeCycleError as error:
...     print(sorted(set(error.cycle)))
['A', 'B', 'C']
```
