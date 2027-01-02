# Draw graphs and results

Install the plotting extras first:

```bash
pip install "logarithma[viz]"
```

```pycon
>>> import networkx as nx
>>> import logarithma as lg
>>> from logarithma.visualization import plot_kruskal_steps, plot_shortest_path
>>> G = nx.Graph()
>>> G.add_weighted_edges_from([("A", "B", 4), ("A", "C", 2), ("B", "C", 1), ("C", "D", 8)])
>>> path = lg.bidirectional_dijkstra(G, "A", "D")["path"]
>>> plot_shortest_path(G, path, title="A to D")
```

Most functions return a Matplotlib figure, which you can save:

```pycon
>>> figure = plot_kruskal_steps(G)
>>> figure.savefig("kruskal.png")
```

| To show | Use |
|---|---|
| A graph | `plot_graph`, `plot_graph_interactive` |
| A path | `plot_shortest_path`, `plot_shortest_path_comparison` |
| How a search went | `plot_astar_search`, `plot_bidirectional_search`, `plot_dfs_tree` |
| A negative cycle | `plot_negative_cycle` |
| A spanning tree | `plot_mst`, `plot_kruskal_steps` |
| A flow | `plot_flow_network`, `plot_flow_paths` |
| Components and order | `plot_scc`, `plot_topological_order` |

All of them are in the [reference](../api/visualization.md).
