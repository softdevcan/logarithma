"""
Compiled graph
==============

:class:`Graph` is an immutable snapshot of a NetworkX graph in compressed
sparse row (CSR) form, held by the Rust core.  Converting costs about a
quarter of one NetworkX Dijkstra run (100k nodes / 400k edges: 0.11 s, see
``tests/benchmarks/results/2026-12-08_graph_conversion.json``); queries on the
snapshot then skip the conversion.  Build one when you run several queries on
the same graph.
"""

from __future__ import annotations

from typing import Any, Iterator, List, Optional, Tuple

import networkx as nx

from logarithma import _core
from logarithma.algorithms.exceptions import UnsupportedInputError


class NodeView:
    """Read-only view of a :class:`Graph`'s nodes (like ``G.nodes`` in NetworkX).

    ``n in g.nodes`` is O(1); iteration yields nodes in snapshot order;
    calling it (``g.nodes()``) returns the view itself.
    """

    __slots__ = ("_core",)

    def __init__(self, core: "_core.CsrGraph"):
        self._core = core

    def __call__(self) -> "NodeView":
        return self

    def __contains__(self, node: Any) -> bool:
        try:
            return node in self._core
        except TypeError:  # unhashable
            return False

    def __iter__(self) -> Iterator[Any]:
        return iter(self._core.nodes())

    def __len__(self) -> int:
        return len(self._core)

    def __repr__(self) -> str:
        return f"NodeView({tuple(self)!r})"


def _check_inputs(graph: Any, weight: Any) -> None:
    if not isinstance(graph, nx.Graph):
        raise UnsupportedInputError(
            "graph", f"expected a NetworkX graph (Graph, DiGraph, MultiGraph, MultiDiGraph or a view), got {type(graph).__name__}"
        )
    if not isinstance(weight, str):
        raise UnsupportedInputError(
            "weight", f"expected an edge-attribute name (str), got {type(weight).__name__}; "
            "callable and None weights are not supported by the compiled core"
        )


class Graph:
    """Immutable CSR snapshot of a NetworkX graph for fast repeated queries.

    ``lg.Graph(G)`` (or ``lg.Graph.from_networkx(G)``) compiles ``G`` once.
    Semantics follow NetworkX's weighted shortest-path functions:

    * the weight of an edge is ``data.get(weight, 1)``, stored as a float
      (integers above 2**53 lose precision);
    * a multigraph's parallel edges collapse to their minimum weight, so the
      snapshot itself is never a multigraph (see :attr:`from_multigraph`);
    * an undirected edge is stored as two arcs (a self-loop as one);
    * neighbour order is ``G.adj`` order, and for a directed graph the
      predecessor order of ``G.pred`` is kept too, so searches that walk edges
      backwards choose NetworkX's path among equal-length paths.

    Mutating the source graph afterwards does not affect the snapshot.
    Not exported by ``from logarithma import *`` (it would shadow
    ``networkx.Graph``); use ``lg.Graph``.

    Example:
        >>> import networkx as nx
        >>> import logarithma as lg
        >>> G = nx.DiGraph()
        >>> G.add_edge("a", "b", weight=2.5)
        >>> g = lg.Graph(G)
        >>> g.number_of_nodes(), g.number_of_edges()
        (2, 1)
        >>> "a" in g.nodes
        True

    Raises:
        InvalidWeightError:    If an edge weight is NaN or not a real number.
        UnsupportedInputError: If ``graph`` is not a NetworkX graph or ``weight`` is not a str.
    """

    __slots__ = ("_core", "_n_edges", "_source", "_neg", "__weakref__")

    #: Lets NetworkX dispatch ``nx.<function>(lg.Graph, ...)`` to the logarithma backend.
    __networkx_backend__ = "logarithma"

    def __init__(self, graph: nx.Graph, weight: str = "weight"):
        _check_inputs(graph, weight)
        # directed: also snapshot G._pred now (the source may change later)
        self._core = _core.CsrGraph.from_networkx(graph, weight, True)
        self._n_edges: Optional[int] = None
        self._source = None  # weakref to the source nx graph (set by the NetworkX backend)
        self._neg: Any = None  # cached negative_arc(): None = unknown, False = none, else the arc

    @classmethod
    def _compile(cls, graph: nx.Graph, weight: str = "weight", with_pred: bool = False) -> "Graph":
        """Internal: like ``Graph(graph, weight)``; ``with_pred`` also snapshots ``G._pred``
        (directed graphs) so backward searches follow NetworkX's predecessor order."""
        _check_inputs(graph, weight)
        self = cls.__new__(cls)
        self._core = _core.CsrGraph.from_networkx(graph, weight, with_pred)
        self._n_edges = None
        self._source = None
        self._neg = None
        return self

    @classmethod
    def from_networkx(cls, graph: nx.Graph, weight: str = "weight") -> "Graph":
        """Same as ``Graph(graph, weight)``.

        Args:
            graph:  ``Graph``, ``DiGraph``, ``MultiGraph``, ``MultiDiGraph`` or a view of one.
            weight: Edge attribute holding the weight; missing attributes count as 1.

        Raises:
            InvalidWeightError:    If an edge weight is NaN or not a real number.
            UnsupportedInputError: If ``graph`` is not a NetworkX graph or ``weight`` is not a str.
        """
        return cls(graph, weight)

    # -- structure --------------------------------------------------------

    def number_of_nodes(self) -> int:
        """Number of nodes (as ``G.number_of_nodes()``)."""
        return self._core.number_of_nodes

    def number_of_edges(self) -> int:
        """Number of edges as NetworkX counts them for a simple graph:
        arcs for a directed snapshot, (arcs + self-loops) / 2 for an undirected one.
        Parallel edges of a multigraph source count once."""
        if self._n_edges is None:
            arcs = self._core.number_of_arcs
            if not self.is_directed():
                loops = sum(1 for u, v, _ in self._core.arcs() if u == v)
                arcs = (arcs + loops) // 2
            self._n_edges = arcs
        return self._n_edges

    def number_of_arcs(self) -> int:
        """Stored arcs: an undirected edge counts twice, a self-loop once."""
        return self._core.number_of_arcs

    def is_directed(self) -> bool:
        """Whether the source graph was directed (as ``G.is_directed()``)."""
        return self._core.is_directed

    def is_multigraph(self) -> bool:
        """Always ``False``: parallel edges were collapsed when compiling."""
        return False

    @property
    def from_multigraph(self) -> bool:
        """Whether the source graph was a multigraph."""
        return self._core.is_multigraph

    @property
    def weight(self) -> str:
        """Edge attribute the weights were read from."""
        return self._core.weight

    @property
    def nodes(self) -> NodeView:
        """Read-only node view: ``n in g.nodes`` (O(1)), ``list(g.nodes)``, ``len(g.nodes)``."""
        return NodeView(self._core)

    def arcs(self) -> List[Tuple[Any, Any, float]]:
        """All arcs as ``(u, v, weight)`` in storage order (weights are floats)."""
        return self._core.arcs()

    def negative_arc(self) -> Optional[Tuple[Any, Any, float]]:
        """The first arc with a negative weight, or ``None`` (computed once per snapshot)."""
        if self._neg is None:
            arc = self._core.negative_arc()
            self._neg = arc if arc is not None else False
        return self._neg or None

    def to_networkx(self) -> nx.Graph:
        """A ``DiGraph`` (or ``Graph``) with the snapshot's structure and weights only.

        Node, edge and graph attributes other than the weight are not kept; weights come
        back under :attr:`weight` as ints if every source weight was an int, else as floats;
        parallel edges of a multigraph source come back as one edge with the minimum weight.
        """
        G = nx.DiGraph() if self.is_directed() else nx.Graph()
        G.add_nodes_from(self.nodes)
        attr, as_int = self.weight, self._core.int_weights  # all ints: give them back as ints
        # Fill the adjacency dicts directly, row by row, so every row keeps the snapshot's
        # order (adding edges one by one would reorder the rows of their other endpoint).
        # Both directions of an edge share one data dict, as in NetworkX.
        data: dict = {}
        adj = G._adj
        for u, v, w in self.arcs():
            d = data.get((v, u)) if not G.is_directed() else None
            if d is None:
                d = data[(u, v)] = {attr: int(w) if as_int else w}
            adj[u][v] = d
        if G.is_directed():
            pred = G._pred
            for v, u, _ in self._core.reverse_arcs():
                pred[v][u] = data[(u, v)]
        return G

    # -- protocols ----------------------------------------------------------

    def __len__(self) -> int:
        return len(self._core)

    def __contains__(self, node: Any) -> bool:
        return node in self.nodes

    def __iter__(self) -> Iterator[Any]:
        return iter(self.nodes)

    def __reduce__(self):
        # Rebuilt from structure + weights (nodes, weights, neighbour order and the
        # predecessor order survive; the multigraph origin flag does not).
        return (_rebuild, (self.to_networkx(), self.weight))

    def __repr__(self) -> str:
        kind = "directed" if self.is_directed() else "undirected"
        return f"<logarithma.Graph {kind}, {self.number_of_nodes()} nodes, {self.number_of_edges()} edges>"


def _rebuild(graph: nx.Graph, weight: str) -> Graph:
    return Graph(graph, weight)
