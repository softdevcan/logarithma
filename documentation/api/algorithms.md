# Algorithms

All of these are available as `lg.<name>` after `import logarithma as lg`.

```{eval-rst}
.. currentmodule:: logarithma
```

## Shortest paths

```{eval-rst}
.. autofunction:: dijkstra
.. autofunction:: dijkstra_with_path
.. autofunction:: dijkstra_batch
.. autofunction:: bidirectional_dijkstra
.. autofunction:: astar
.. autofunction:: astar_with_stats
.. autofunction:: bellman_ford
.. autofunction:: bellman_ford_path
.. autofunction:: breaking_barrier_sssp
```

## Heuristics for A*

```{eval-rst}
.. autofunction:: euclidean_heuristic
.. autofunction:: manhattan_heuristic
.. autofunction:: haversine_heuristic
.. autofunction:: zero_heuristic
```

## All pairs

```{eval-rst}
.. autofunction:: floyd_warshall
.. autofunction:: floyd_warshall_path
.. autofunction:: johnson
.. autofunction:: johnson_path
```

## Traversal

```{eval-rst}
.. autofunction:: bfs
.. autofunction:: bfs_path
.. autofunction:: dfs
.. autofunction:: dfs_path
.. autofunction:: detect_cycle
```

## Spanning trees

```{eval-rst}
.. autofunction:: kruskal_mst
.. autofunction:: prim_mst
```

## Flow

```{eval-rst}
.. autofunction:: max_flow
```

## Components and order

```{eval-rst}
.. autofunction:: tarjan_scc
.. autofunction:: topological_sort
```
