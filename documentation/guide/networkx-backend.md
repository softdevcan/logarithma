# Speed up NetworkX code

logarithma registers itself as a
[NetworkX backend](https://networkx.org/documentation/stable/reference/backends.html) when you
install it. You do not have to import it.

## Switch it on

For every call in a program, without touching the code:

```bash
NETWORKX_BACKEND_PRIORITY=logarithma python my_script.py
```

In PowerShell:

```powershell
$env:NETWORKX_BACKEND_PRIORITY = "logarithma"
python my_script.py
```

From Python:

```pycon
>>> import networkx as nx
>>> nx.config.backend_priority.algos = ["logarithma"]
>>> G = nx.path_graph(200)
>>> nx.dijkstra_path_length(G, 0, 199)
199
>>> nx.config.backend_priority.algos = []
```

For a single call:

```pycon
>>> nx.dijkstra_path_length(G, 0, 199, backend="logarithma")
199
```

With the priority setting, logarithma decides per call whether converting the graph is worth it,
and leaves the rest to NetworkX. `backend="logarithma"` always converts. Prefer the setting unless
you want to force the backend.

## What is covered

| Family | Functions |
|---|---|
| Dijkstra | `single_source_dijkstra*`, `multi_source_dijkstra*`, `all_pairs_dijkstra*`, `dijkstra_path`, `dijkstra_path_length`, `bidirectional_dijkstra` |
| Unweighted | `single_source_shortest_path*`, `single_target_shortest_path*`, `all_pairs_shortest_path*`, `bidirectional_shortest_path`, `predecessor` |
| Bellman-Ford | `bellman_ford_*`, `single_source_bellman_ford*`, `all_pairs_bellman_ford_path*`, `negative_edge_cycle`, `find_negative_cycle`, `johnson` |
| Floyd-Warshall | `floyd_warshall`, `floyd_warshall_predecessor_and_distance` |
| A* | `astar_path`, `astar_path_length` |
| Centrality | `betweenness_centrality`, `closeness_centrality` |

`nx.shortest_path` and `nx.shortest_path_length` reach these through the priority setting only,
not through `backend="logarithma"`.

Results are those of NetworkX: the same distances and types, the same path among equally long ones,
the same order of the dictionaries, the same exceptions.

## When it pays off

The first call on a graph converts it, and NetworkX keeps the conversion for later calls. So the
gain grows with the work per graph:

- **Large gain:** centrality, all-pairs functions, one source to all nodes, and many calls on one
  graph.
- **Little or none:** a single query that touches a small part of a large graph. With
  `backend="logarithma"` such a query can be much slower than in NetworkX, because the whole graph
  is converted for it.

The [README](https://github.com/softdevcan/logarithma#faster-networkx-shortest-paths) has the
measurements, with the files and commands to reproduce them.

## Things to know

**Change graphs through their methods.** NetworkX does not notice an edit inside the attribute
dictionary, and the cached conversion goes stale:

```pycon
>>> G.add_edge(0, 1, weight=5)         # seen
>>> G[0][1]["weight"] = 7              # not seen ...
>>> G.__networkx_cache__.clear()       # ... until you clear the cache
```

**Silence the cache notice.** NetworkX warns when it reuses a conversion:

```pycon
>>> nx.config.warnings_to_ignore.add("cache")
```

**Limit the cores.** Centrality and the batch functions use all of them. Set `RAYON_NUM_THREADS=4`
before starting Python to use four.
