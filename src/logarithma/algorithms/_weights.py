"""Edge-weight lookups that are correct on every NetworkX graph class.

On a MultiGraph ``G[u][v]`` is the ``{key: data}`` dict of the parallel edges,
not an edge's data, so ``G[u][v].get('weight', 1)`` silently reads 1.  These
helpers follow NetworkX's weighted functions instead: a missing attribute
counts as 1 and parallel edges count with their minimum weight.
"""

from typing import Any, Iterator, Tuple

import networkx as nx


def edge_weight(graph: nx.Graph, u: Any, v: Any, weight: str = "weight") -> Any:
    """Weight of the edge u -> v; the minimum over parallel edges."""
    data = graph[u][v]
    if graph.is_multigraph():
        return min(d.get(weight, 1) for d in data.values())
    return data.get(weight, 1)


def weighted_neighbors(graph: nx.Graph, u: Any, weight: str = "weight") -> Iterator[Tuple[Any, Any]]:
    """``(v, weight)`` for each neighbour v of u, parallel edges collapsed to their minimum."""
    if graph.is_multigraph():
        for v, keydict in graph[u].items():
            yield v, min(d.get(weight, 1) for d in keydict.values())
    else:
        for v, data in graph[u].items():
            yield v, data.get(weight, 1)
