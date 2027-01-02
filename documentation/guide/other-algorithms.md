# Traversal, trees, flow and order

## BFS and DFS

```pycon
>>> import networkx as nx
>>> import logarithma as lg
>>> G = nx.Graph([("A", "B"), ("A", "C"), ("B", "D"), ("C", "D")])
>>> lg.bfs(G, "A")
{'A': 0, 'B': 1, 'C': 1, 'D': 2}
>>> lg.bfs_path(G, "A", "D")["paths"]["D"]
['A', 'B', 'D']
>>> lg.dfs(G, "A")
['A', 'B', 'D', 'C']
```

`lg.detect_cycle` says whether there is a cycle and shows one:

```pycon
>>> lg.detect_cycle(nx.path_graph(3))
(False, None)
>>> has_cycle, cycle = lg.detect_cycle(G)
>>> has_cycle, sorted(set(cycle))
(True, ['A', 'B', 'C', 'D'])
```

## Minimum spanning trees

`lg.kruskal_mst` and `lg.prim_mst` take an undirected graph. If it is not connected, you get one
tree per component.

```pycon
>>> N = nx.Graph()
>>> N.add_weighted_edges_from([("a", "b", 1), ("b", "c", 2), ("a", "c", 3)])
>>> tree = lg.kruskal_mst(N)
>>> tree["mst_edges"]
[('a', 'b', 1), ('b', 'c', 2)]
>>> tree["total_weight"], tree["num_components"]
(3.0, 1)
```

## Maximum flow

```pycon
>>> pipes = nx.DiGraph()
>>> pipes.add_edge("s", "a", capacity=3)
>>> pipes.add_edge("s", "b", capacity=2)
>>> pipes.add_edge("a", "t", capacity=2)
>>> pipes.add_edge("b", "t", capacity=4)
>>> flow = lg.max_flow(pipes, "s", "t")
>>> flow["flow_value"]
4.0
>>> flow["flow_dict"]["s"]
{'a': 2, 'b': 2}
```

An edge without a capacity is unlimited, as in NetworkX. If a whole path is unlimited, the flow is
`inf` (NetworkX raises an error there):

```pycon
>>> pipes.add_edge("s", "t")
>>> lg.max_flow(pipes, "s", "t")["flow_value"]
inf
```

## Components and topological order

```pycon
>>> D = nx.DiGraph([(1, 2), (2, 1), (2, 3)])
>>> [sorted(component) for component in lg.tarjan_scc(D)]
[[3], [1, 2]]
>>> tasks = nx.DiGraph([("shop", "cook"), ("cook", "eat")])
>>> lg.topological_sort(tasks)
['shop', 'cook', 'eat']
```

On a graph with a cycle there is no such order, and `lg.topological_sort` raises `NotDAGError`.
