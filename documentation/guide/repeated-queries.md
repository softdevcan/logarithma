# Many queries on one graph

Most of the time of a single Dijkstra call goes into reading the NetworkX graph. `lg.Graph` does
that once:

```pycon
>>> import networkx as nx
>>> import logarithma as lg
>>> G = nx.DiGraph()
>>> G.add_weighted_edges_from([("s", "a", 1), ("a", "t", 2), ("s", "t", 5)])
>>> g = lg.Graph(G)
>>> lg.dijkstra(g, "s")
{'s': 0, 'a': 1, 't': 3}
>>> lg.bidirectional_dijkstra(g, "s", "t")["path"]
['s', 'a', 't']
```

Many sources at once, in parallel on all cores:

```pycon
>>> lg.dijkstra_batch(g, ["s", "a"])
{'s': {'s': 0, 'a': 1, 't': 3}, 'a': {'a': 0, 't': 2}}
```

## What to keep in mind

- **It is a snapshot.** Changing `G` later does not change `g`; build a new one.
- **The weight is chosen when you build it:** `lg.Graph(G, weight="minutes")`.
- **Parallel edges** of a multigraph become one edge with the smallest weight.
- **Which functions take it:** the Dijkstra functions, `lg.bidirectional_dijkstra`,
  `lg.breaking_barrier_sssp`, and the NetworkX functions the [backend](networkx-backend.md) covers.
  The others need the NetworkX graph.

```pycon
>>> G.add_edge("s", "t", weight=1)
>>> lg.dijkstra(g, "s")["t"], lg.dijkstra(G, "s")["t"]
(3, 1)
>>> nx.dijkstra_path_length(g, "s", "t")
3
```

## One query on a large graph

`lg.bidirectional_dijkstra` and `lg.astar` read a NetworkX graph as they go and only where the
search gets to. For a single route, pass `G` itself and skip `lg.Graph`.
