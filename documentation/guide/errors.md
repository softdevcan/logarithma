# Handle errors

Every error logarithma raises on purpose is a `GraphError`, so one `except` catches them all:

```pycon
>>> import networkx as nx
>>> import logarithma as lg
>>> G = nx.Graph()
>>> G.add_edge("a", "b", weight=-1)
>>> try:
...     lg.dijkstra(G, "a")
... except lg.GraphError as error:
...     print(type(error).__name__)
NegativeWeightError
```

| Error | What to do |
|---|---|
| `NodeNotFoundError` | The source or target is not in the graph. `error.node` names it. |
| `NegativeWeightError` | Use `lg.bellman_ford` or `lg.johnson`. |
| `NegativeCycleError` | There is no shortest path. `error.cycle` lists the nodes. |
| `InvalidWeightError` | A weight is NaN or not a number. `error.u` and `error.v` name the edge. |
| `EmptyGraphError` | The graph has no nodes. |
| `NotDAGError` | `topological_sort` met a cycle; see `error.cycle`. |
| `UndirectedGraphRequiredError` | Spanning trees need an undirected graph: `G.to_undirected()`. |
| `DirectedGraphRequiredError` | The function needs a directed graph: `G.to_directed()`. |
| `InvalidModeError` | Unknown `mode` or `method`; `error.valid_modes` lists the known ones. |
| `UnsupportedInputError` | The argument is of a kind the function does not take. |

They are also `ValueError`s, or `TypeError`s where the kind of input is wrong, so existing handlers
keep working. An unreachable node is not an error: [](choosing.md#what-comes-back) shows what you get.

Called through NetworkX, the backend raises NetworkX's own exceptions instead.
