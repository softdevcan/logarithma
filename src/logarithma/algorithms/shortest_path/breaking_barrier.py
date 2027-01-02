"""
Breaking the Sorting Barrier SSSP
==================================

Duan, Mao, Mao, Shu, Yin (2025), "Breaking the Sorting Barrier for Directed
Single-Source Shortest Paths", arXiv:2504.17033v2: a deterministic
O(m log^{2/3} n) SSSP for directed graphs with real non-negative weights.

What this module follows (experimental; for study, not speed):
    - Algorithms 1-3 (FindPivots, BaseCase, BMSSP) line by line, with
      k = floor(log^{1/3} n), t = floor(log^{2/3} n), l = ceil(log n / t), log base 2.
    - Assumption 2.1 everywhere: every comparison, value in D and bound is the
      key (length, hops, node), and Remark 3.4's u == Pred[v] counts as valid.
    - Castro et al.'s correction to Remark 3.8 (arXiv:2511.03007): nodes a
      sub-call completes are deleted from D.
    - The constant-degree transform (section 2).

The code is rust/src/breaking_barrier.rs.

What it does not: D (Lemma 3.3) is ``PullHeap``, a heap with lazy deletion and
the lemma's interface but not its block structure or amortized bounds, so the
paper's time bound is not met (decision 2026-12-09, see shortest_path/CLAUDE.md).

Evidence: tests/oracle.py breaking_barrier_sssp and its forced-(k, t) checks
(Dijkstra's distances); relaxation counts and the faithfulness counters in
tests/benchmarks/results/2027-01-02_v1.0_breaking_barrier_ops_rust.json
(scripts/dev/bb_ops.py).
"""

from typing import Any, Dict, Optional, Tuple, Union

import networkx as nx

from logarithma.algorithms.exceptions import (
    DirectedGraphRequiredError,
    validate_source,
)
from logarithma.algorithms.shortest_path._compiled import prepare
from logarithma.graph import Graph

Node = Any


def breaking_barrier_sssp(
    graph: Union[nx.DiGraph, Graph],
    source: Node,
) -> Dict[Node, float]:
    """Shortest paths from source with Duan et al.'s (2025) algorithm (experimental).

    SSSP on directed graphs with real non-negative edge weights.  The paper's
    bound, O(m log^{2/3} n), beats Dijkstra's sorting barrier asymptotically;
    this implementation is not yet in that bound and is slower than
    Dijkstra in practice: use ``dijkstra`` for real work.

    Args:
        graph:  Directed graph (nx.DiGraph or ``lg.Graph``) with non-negative edge weights.
                Edge weights are read from the 'weight' attribute (default 1).
        source: Source vertex.

    Returns:
        Dictionary {node: shortest_distance} for every vertex reachable from
        source.  Unreachable vertices are not included.

    Raises:
        EmptyGraphError:            If the graph has no nodes.
        UnsupportedInputError:      If graph is neither a NetworkX graph nor an lg.Graph.
        DirectedGraphRequiredError: If the graph is undirected.
        NodeNotFoundError:          If source is not in the graph.
        NegativeWeightError:        If any edge weight is negative.
        InvalidWeightError:         If an edge weight is NaN or not a real number.

    Time Complexity:
        paper: O(m log^{2/3} n) for m edges and n nodes; not met here (the heap D
        is not Lemma 3.3's structure). Measured 1.2-1.8x the time of
        NetworkX's Dijkstra, which is Python code, at 1,000-100,000 nodes
        (tests/benchmarks/results/2027-01-02_v1.0_rust_port.json).

    Example:
        >>> import networkx as nx
        >>> from logarithma.algorithms.shortest_path import breaking_barrier_sssp
        >>>
        >>> G = nx.DiGraph()
        >>> G.add_edge('s', 'A', weight=2)
        >>> G.add_edge('s', 'B', weight=5)
        >>> G.add_edge('A', 'C', weight=1)
        >>> G.add_edge('B', 'C', weight=2)
        >>>
        >>> breaking_barrier_sssp(G, 's')
        {'s': 0.0, 'A': 2.0, 'B': 5.0, 'C': 3.0}
    """
    return _run(graph, source)[0]


def _run(
    graph: Union[nx.DiGraph, Graph], source: Node, kt: Optional[Tuple[int, int]] = None
) -> Tuple[Dict[Node, float], Dict[str, int]]:
    """Distances and the counts of the run (``Stats`` in rust/src/breaking_barrier.rs).

    ``kt`` forces (k, t), l follows as ceil(log2 n' / t), so tests reach the k >= 2 and
    deep-recursion paths on small graphs (the paper's parameters need n' >= 256)."""
    if isinstance(graph, (nx.Graph, Graph)) and len(graph) and not graph.is_directed():
        raise DirectedGraphRequiredError("breaking_barrier_sssp")
    g = prepare(graph, graph.weight if isinstance(graph, Graph) else "weight", "breaking_barrier_sssp")
    validate_source(g, source)
    return g._core.breaking_barrier(source, kt)
