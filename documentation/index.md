# logarithma

Faster shortest paths and centrality for NetworkX, with identical results.

logarithma is a graph library with a Rust core. You can use it in two ways:

- **As a NetworkX backend.** Your NetworkX code stays as it is; shortest-path and centrality
  calls run on the Rust core and return what NetworkX returns. Start with
  [](guide/networkx-backend.md).
- **Through its own functions**, `lg.*`: shortest paths, traversal, spanning trees, maximum flow,
  components and topological order. Start with [](guide/getting-started.md).

```bash
pip install logarithma
```

```pycon
>>> import networkx as nx
>>> import logarithma as lg
>>> G = nx.Graph()
>>> G.add_weighted_edges_from([("A", "B", 4), ("A", "C", 2), ("B", "C", 1), ("C", "D", 8)])
>>> lg.dijkstra(G, "A")
{'A': 0, 'C': 2, 'B': 3, 'D': 10}
>>> nx.dijkstra_path(G, "A", "D", backend="logarithma")
['A', 'C', 'D']
```

```{toctree}
:caption: Guide
:hidden:

guide/getting-started
guide/networkx-backend
guide/choosing
guide/repeated-queries
guide/other-algorithms
guide/errors
guide/visualization
```

```{toctree}
:caption: Reference
:hidden:

api/algorithms
api/graph
api/exceptions
api/utils
api/visualization
Changelog <https://github.com/softdevcan/logarithma/blob/main/CHANGELOG.md>
```
