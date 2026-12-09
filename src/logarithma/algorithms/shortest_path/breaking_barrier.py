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
    - The constant-degree transform (graph_transform.py).

What it does not: D (Lemma 3.3) is ``PullHeap``, a heap with lazy deletion and
the lemma's interface but not its block structure or amortized bounds, so the
paper's time bound is not met (decision 2026-12-09, see shortest_path/CLAUDE.md).

Evidence: tests/oracle.py breaking_barrier_sssp and its forced-(k, t) checks
(Dijkstra's distances); relaxation counts and the faithfulness counters in
tests/benchmarks/results/2026-12-09_v0.9_breaking_barrier_ops_faithful.json
(scripts/dev/bb_ops.py).
"""

import heapq
import math
from typing import Any, Dict, List, Optional, Tuple

import networkx as nx

from logarithma.algorithms.exceptions import (
    validate_directed,
    validate_graph,
    validate_source,
)
from logarithma.algorithms.shortest_path.block_heap import PullHeap
from logarithma.algorithms.shortest_path.graph_transform import (
    to_constant_degree,
    map_distances_back,
)

# ---------------------------------------------------------------------------
# Type aliases
# ---------------------------------------------------------------------------

Node = Any


# ---------------------------------------------------------------------------
# Integer-mapped core — all internal nodes are contiguous ints 0..n-1
# ---------------------------------------------------------------------------

def _build_int_graph(G_prime: nx.DiGraph):
    """Map G' nodes to integers 0..n-1 and build flat adjacency lists.

    Returns:
        n          : number of nodes
        adj        : list of lists — adj[u] = [(v, weight), ...]
        node_to_id : dict mapping G' node → int id
        id_to_node : list mapping int id → G' node
    """
    nodes = list(G_prime.nodes())
    n = len(nodes)
    node_to_id: Dict[Any, int] = {node: i for i, node in enumerate(nodes)}
    id_to_node: List[Any] = nodes

    # Pre-allocate adjacency as list-of-lists
    adj: List[List[Tuple[int, float]]] = [[] for _ in range(n)]
    nti = node_to_id  # local alias — avoids repeated global lookup
    raw = G_prime._adj
    for u_node in nodes:
        u = nti[u_node]
        nbrs = raw[u_node]
        adj_u = adj[u]
        for v_node, data in nbrs.items():
            adj_u.append((nti[v_node], float(data.get('weight', 1))))

    return n, adj, node_to_id, id_to_node


# ---------------------------------------------------------------------------
# Parameters (§3): k = floor(log^{1/3} n), t = floor(log^{2/3} n), l = ceil(log n / t)
# ---------------------------------------------------------------------------

#: Debug counters, off unless a test or scripts/dev/bb_ops.py sets a dict:
#: "relax" (edge relaxation tests), "repull" (a pulled node was already complete),
#: "overlap" (U_i met U: Remark 3.8 disjointness broken), "pivots_over"
#: (|P| > |W| / k, against Lemma 3.2), "lemma39" (|U| > 4k 2^{lt}, against
#: Lemma 3.9) and "prepend_violation" (BatchPrepend value not below min(D), Lemma
#: 3.3's precondition): all 0 when faithful. Informational, not an invariant:
#: "pseudocode_diverged" (D emptied with B'_i < B: line 22's min() would differ).
_STATS: Optional[Dict[str, int]] = None

#: B at the top level: above every (d, alpha, node) key.
_INF_KEY = (math.inf,)


def _icbrt(x: float) -> int:
    """floor(x ** (1/3)) for x >= 0, exact at perfect cubes (8 ** (1/3) < 2 in floats)."""
    r = int(round(x ** (1.0 / 3.0)))
    while r ** 3 > x:
        r -= 1
    while (r + 1) ** 3 <= x:
        r += 1
    return r


def _compute_params(n: int) -> Tuple[int, int, int]:
    """(k, t, l) for n vertices, logarithms base 2 as in the paper."""
    if n <= 1:
        return 1, 1, 1
    lg = math.log2(n)
    k = max(1, _icbrt(lg))
    t = max(1, _icbrt(lg * lg))
    return k, t, max(1, math.ceil(lg / t))


# ---------------------------------------------------------------------------
# Algorithms 1-3 on integer nodes 0..n-1
# ---------------------------------------------------------------------------

def _run(adj: List[List[Tuple[int, float]]], s: int, k: int, t: int, l: int) -> List[float]:
    """BMSSP(l, B = inf, S = {s}); returns the distance list.

    Assumption 2.1 is applied everywhere: every comparison, value in D and bound
    (B, B_i, B'_i, BaseCase's B') is the key (d, alpha, node) -- path length,
    then hop count, then node -- so all keys are distinct and Pull's separator
    is strict, as Lemma 3.3 needs.
    """
    n = len(adj)
    d = [math.inf] * n
    pred = [-1] * n
    alpha = [0] * n
    d[s] = 0.0
    stats = _STATS

    def key(v: int):
        return (d[v], alpha[v], v)

    def valid(u: int, v: int, w: float) -> bool:
        """d[u] + w <= d[v] in Assumption 2.1's order (Remark 3.4: u == Pred[v] is valid)."""
        if stats is not None:
            stats["relax"] = stats.get("relax", 0) + 1
        c = d[u] + w
        if c != d[v]:
            return c < d[v]
        a = alpha[u] + 1
        if a != alpha[v]:
            return a < alpha[v]
        return pred[v] == -1 or u <= pred[v]

    def relax(u: int, v: int, w: float) -> None:
        d[v] = d[u] + w
        pred[v] = u
        alpha[v] = alpha[u] + 1

    def find_pivots(B, S):
        """Algorithm 1: k relaxation rounds from S; pivots = roots in S of trees of >= k nodes."""
        W = set(S)
        frontier = list(S)
        for _ in range(k):
            W_i = set()
            for u in frontier:
                for v, w in adj[u]:
                    if valid(u, v, w):
                        relax(u, v, w)
                        if key(v) < B:
                            W_i.add(v)
            W |= W_i
            if len(W) > k * len(S):
                return set(S), W
            frontier = W_i
        # forest F: tight edges (d[v] = d[u] + w) between nodes of W, by predecessor
        children: Dict[int, List[int]] = {u: [] for u in W}
        has_parent = set()
        for v in W:
            p = pred[v]
            if p != -1 and p != v and p in W:
                for x, w in adj[p]:
                    if x == v:  # tight in Assumption 2.1's order: length and hops
                        if d[v] == d[p] + w and alpha[v] == alpha[p] + 1:
                            children[p].append(v)
                            has_parent.add(v)
                        break
        P = set()
        for u in S:
            if u in has_parent:
                continue
            size, stack = 0, [u]
            while stack and size < k:
                size += 1
                stack.extend(children[stack.pop()])
            if size >= k:
                P.add(u)
        if stats is not None and len(P) * k > len(W):
            stats["pivots_over"] = stats.get("pivots_over", 0) + 1
        return P, W

    def base_case(B, S):
        """Algorithm 2: Dijkstra from the single node of S until k + 1 nodes complete."""
        (x,) = S
        U0 = set()
        H = [(key(x), x)]
        while H and len(U0) < k + 1:
            ku, u = heapq.heappop(H)
            if u in U0 or ku != key(u):
                continue
            U0.add(u)
            for v, w in adj[u]:
                if valid(u, v, w) and (d[u] + w, alpha[u] + 1, v) < B:
                    relax(u, v, w)
                    heapq.heappush(H, (key(v), v))
        if len(U0) <= k:
            return B, U0
        Bp = max(key(v) for v in U0)
        return Bp, {v for v in U0 if key(v) < Bp}

    def bmssp(level: int, B, S):
        """Algorithm 3."""
        if level == 0:
            return base_case(B, S)
        P, W = find_pivots(B, S)
        D = PullHeap(2 ** ((level - 1) * t), B)
        for x in P:
            D.insert(x, key(x))
        Bp_i = min((key(x) for x in P), default=B)
        U = set()
        limit = k * 2 ** (level * t)
        while len(U) < limit and not D.is_empty():
            S_i, B_i = D.pull()
            if stats is not None and not U.isdisjoint(S_i):
                stats["repull"] = stats.get("repull", 0) + 1
            Bp_i, U_i = bmssp(level - 1, B_i, list(S_i))
            if stats is not None and not U.isdisjoint(U_i):
                stats["overlap"] = stats.get("overlap", 0) + 1
            U |= U_i
            for u in U_i:  # Castro et al. (arXiv:2511.03007): completed nodes leave D
                D.delete(u)
            K = []
            for u in U_i:
                for v, w in adj[u]:
                    if valid(u, v, w):
                        relax(u, v, w)
                        kv = key(v)
                        if B_i <= kv < B:
                            D.insert(v, kv)
                        elif Bp_i <= kv < B_i:
                            K.append((v, kv))
            for x in S_i:  # line 21, with each node's current key
                kx = key(x)
                if Bp_i <= kx < B_i:
                    K.append((x, kx))
            if stats is not None and K and not D.is_empty() and max(v for _, v in K) >= D.min_value():
                stats["prepend_violation"] = stats.get("prepend_violation", 0) + 1
            D.batch_prepend(K)
        # line 22: B' = min(B'_i, B); when D emptied the execution is successful and
        # B' = B (§3.1 step 5; Lemma 3.9's proof, p. 13), which min() misses when the
        # last sub-call was partial. Sound: with D empty, Lemma 3.7 (a), (b) at
        # i = q + 1 leave no incomplete node of T(P) below B.
        if D.is_empty():
            if stats is not None and Bp_i < B:
                stats["pseudocode_diverged"] = stats.get("pseudocode_diverged", 0) + 1
            Bp = B
        else:
            Bp = min(Bp_i, B)
        U |= {x for x in W if key(x) < Bp}
        if stats is not None and len(U) > 4 * k * 2 ** (level * t):
            stats["lemma39"] = stats.get("lemma39", 0) + 1  # Lemma 3.9: |U| <= 4k 2^{lt}
        return Bp, U

    bmssp(l, _INF_KEY, [s])
    return d


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def breaking_barrier_sssp(
    graph: nx.DiGraph,
    source: Node,
) -> Dict[Node, float]:
    """Shortest paths from source with Duan et al.'s (2025) algorithm (experimental).

    SSSP on directed graphs with real non-negative edge weights.  The paper's
    bound, O(m log^{2/3} n), beats Dijkstra's sorting barrier asymptotically;
    this implementation is not yet in that bound and is much slower than
    Dijkstra in practice: use ``dijkstra`` for real work.

    Args:
        graph:  Directed graph (nx.DiGraph) with non-negative edge weights.
                Edge weights are read from the 'weight' attribute (default 1).
        source: Source vertex.

    Returns:
        Dictionary {node: shortest_distance} for every vertex reachable from
        source.  Unreachable vertices are not included.

    Raises:
        EmptyGraphError:            If the graph has no nodes.
        UnsupportedInputError:      If graph is not a NetworkX graph.
        DirectedGraphRequiredError: If the graph is undirected.
        NodeNotFoundError:          If source is not in the graph.
        NegativeWeightError:        If any edge weight is negative.

    Time Complexity:
        paper: O(m log^{2/3} n) where m = |E|, n = |V|; not met here (the heap D
        is not Lemma 3.3's structure). Measured time ~n^1.10, 66-71x NetworkX's
        Dijkstra at 1,000-8,000 nodes
        (tests/benchmarks/results/2026-12-09_v0.9_breaking_barrier_faithful.json).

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
    validate_graph(graph, "breaking_barrier_sssp")
    validate_directed(graph, "breaking_barrier_sssp")
    validate_source(graph, source)

    from logarithma.algorithms.exceptions import NegativeWeightError
    for u, v, data in graph.edges(data=True):
        w = data.get('weight', 1)
        if w < 0:
            raise NegativeWeightError(u, v, w, "breaking_barrier_sssp")

    return _sssp(graph, source)


def _sssp(graph: nx.DiGraph, source: Node, kt: Optional[Tuple[int, int]] = None) -> Dict[Node, float]:
    """The algorithm on a validated graph. ``kt`` forces (k, t) — l follows as
    ceil(log2 n' / t) — so tests reach the k >= 2 / deep-recursion paths on small
    graphs (with the paper's parameters, k >= 2 needs n' >= 256)."""
    # --- Constant-degree transform (§2, p.3) ---
    G_prime, source_prime, node_map = to_constant_degree(graph, source)

    # --- Map G' nodes to integers 0..n-1 ---
    n, adj, node_to_id, id_to_node = _build_int_graph(G_prime)

    if kt is None:
        k, t, l = _compute_params(n)
    else:
        k, t = kt
        l = max(1, math.ceil(math.log2(n) / t)) if n > 1 else 1

    d = _run(adj, node_to_id[source_prime], k, t, l)
    dist_prime = {id_to_node[i]: x for i, x in enumerate(d) if x < math.inf}
    return map_distances_back(dist_prime, node_map)
