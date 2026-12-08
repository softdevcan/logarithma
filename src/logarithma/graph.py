"""
Compiled graph
==============

:class:`Graph` is an immutable snapshot of a NetworkX graph in compressed
sparse row (CSR) form, held by the Rust core.  Converting costs about as much
as one NetworkX Dijkstra run; queries on the snapshot then skip the conversion.
Build one when you run many queries on the same graph.
"""

from __future__ import annotations

from typing import Any, Iterator, List, Optional, Tuple

import networkx as nx

from logarithma import _core


class Graph:
    """Immutable CSR snapshot of a NetworkX graph for fast repeated queries.

    Semantics follow NetworkX's weighted shortest-path functions:

    * the weight of an edge is ``data.get(weight, 1)``;
    * a multigraph's parallel edges collapse to their minimum weight;
    * an undirected edge is stored as two arcs;
    * neighbour order is ``G.adj`` order.

    Mutating the source graph afterwards does not affect the snapshot.

    Example:
        >>> import networkx as nx
        >>> import logarithma as lg
        >>> G = nx.DiGraph()
        >>> G.add_edge("a", "b", weight=2.5)
        >>> g = lg.Graph.from_networkx(G)
        >>> g.number_of_nodes(), g.number_of_arcs()
        (2, 1)
        >>> "a" in g
        True

    Raises:
        InvalidWeightError: (from :meth:`from_networkx`) if an edge weight is NaN
            or not a real number.
    """

    __slots__ = ("_core",)

    def __init__(self, core: "_core.CsrGraph"):
        if not isinstance(core, _core.CsrGraph):
            raise TypeError("use Graph.from_networkx(G) to build a Graph")
        self._core = core

    @classmethod
    def from_networkx(cls, graph: nx.Graph, weight: str = "weight") -> "Graph":
        """Snapshot ``graph`` (``Graph``, ``DiGraph``, ``MultiGraph``, ``MultiDiGraph`` or a view).

        Args:
            graph:  The NetworkX graph.
            weight: Edge attribute holding the weight; missing attributes count as 1.

        Raises:
            InvalidWeightError: If an edge weight is NaN or not a real number.
        """
        return cls(_core.CsrGraph.from_networkx(graph, weight))

    # -- structure --------------------------------------------------------

    def number_of_nodes(self) -> int:
        return self._core.number_of_nodes

    def number_of_arcs(self) -> int:
        """Stored arcs: an undirected edge counts twice, a self-loop once."""
        return self._core.number_of_arcs

    def is_directed(self) -> bool:
        return self._core.is_directed

    def is_multigraph(self) -> bool:
        """Whether the source graph was a multigraph (parallel edges are already collapsed)."""
        return self._core.is_multigraph

    @property
    def weight(self) -> str:
        """Edge attribute the weights were read from."""
        return self._core.weight

    @property
    def nodes(self) -> List[Any]:
        """Nodes in snapshot order (a copy)."""
        return self._core.nodes()

    def arcs(self) -> List[Tuple[Any, Any, float]]:
        """All arcs as ``(u, v, weight)`` in storage order."""
        return self._core.arcs()

    def negative_arc(self) -> Optional[Tuple[Any, Any, float]]:
        """The first arc with a negative weight, or ``None``."""
        return self._core.negative_arc()

    def to_networkx(self) -> nx.Graph:
        """A ``DiGraph`` (or ``Graph``) with the snapshot's nodes and weights.

        Parallel edges of a multigraph source come back as one edge with the minimum weight.
        """
        G = nx.DiGraph() if self.is_directed() else nx.Graph()
        G.add_nodes_from(self.nodes)
        G.add_weighted_edges_from(self.arcs(), weight=self.weight)
        return G

    # -- container protocol ----------------------------------------------

    def __len__(self) -> int:
        return len(self._core)

    def __contains__(self, node: Any) -> bool:
        try:
            return node in self._core
        except TypeError:  # unhashable
            return False

    def __iter__(self) -> Iterator[Any]:
        return iter(self.nodes)

    def __repr__(self) -> str:
        kind = "directed" if self.is_directed() else "undirected"
        return f"<logarithma.Graph {kind}, {self.number_of_nodes()} nodes, {self.number_of_arcs()} arcs>"
