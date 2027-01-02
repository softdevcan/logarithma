"""
Tests for breaking_barrier_sssp
================================

Correctness is validated by comparing against Dijkstra on random graphs.
"""

import math
import random

import networkx as nx
import pytest

from logarithma import breaking_barrier_sssp, dijkstra
from logarithma.algorithms.exceptions import (
    EmptyGraphError,
    NodeNotFoundError,
    NegativeWeightError,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _assert_distances_equal(result: dict, expected: dict, tol: float = 1e-9):
    """Both dicts must have the same keys and values within tol."""
    assert set(result.keys()) == set(expected.keys()), (
        f"Key mismatch: got {set(result.keys())}, expected {set(expected.keys())}"
    )
    for node in expected:
        assert abs(result[node] - expected[node]) < tol, (
            f"d[{node}]: got {result[node]}, expected {expected[node]}"
        )


def _dijkstra_reachable(G, source):
    """Return Dijkstra distances for reachable nodes only."""
    all_dist = dijkstra(G, source)
    return {n: d for n, d in all_dist.items() if d < float('inf')}


# ---------------------------------------------------------------------------
# Walkthrough graph (hand-verified)
# ---------------------------------------------------------------------------

@pytest.fixture
def walkthrough_graph():
    G = nx.DiGraph()
    G.add_edge('s', 'A', weight=2)
    G.add_edge('s', 'B', weight=5)
    G.add_edge('A', 'C', weight=1)
    G.add_edge('A', 'D', weight=4)
    G.add_edge('B', 'D', weight=1)
    G.add_edge('B', 'E', weight=3)
    G.add_edge('C', 'F', weight=3)
    G.add_edge('D', 'F', weight=1)
    G.add_edge('D', 'G', weight=2)
    G.add_edge('E', 'G', weight=1)
    G.add_edge('F', 'G', weight=2)
    return G


def test_walkthrough_graph(walkthrough_graph):
    result = breaking_barrier_sssp(walkthrough_graph, 's')
    expected = {'s': 0, 'A': 2, 'B': 5, 'C': 3, 'D': 6, 'E': 8, 'F': 6, 'G': 8}
    _assert_distances_equal(result, expected)


# ---------------------------------------------------------------------------
# Basic correctness
# ---------------------------------------------------------------------------

def test_single_node():
    G = nx.DiGraph()
    G.add_node('x')
    result = breaking_barrier_sssp(G, 'x')
    assert result == {'x': 0}


def test_two_nodes_connected():
    G = nx.DiGraph()
    G.add_edge('A', 'B', weight=3)
    result = breaking_barrier_sssp(G, 'A')
    assert result == {'A': 0, 'B': 3}


def test_two_nodes_no_path():
    G = nx.DiGraph()
    G.add_edge('A', 'B', weight=3)
    result = breaking_barrier_sssp(G, 'B')
    assert result == {'B': 0}


def test_linear_chain():
    G = nx.DiGraph()
    for i in range(5):
        G.add_edge(i, i + 1, weight=1)
    result = breaking_barrier_sssp(G, 0)
    expected = {i: float(i) for i in range(6)}
    _assert_distances_equal(result, expected)


def test_zero_weight_edges():
    G = nx.DiGraph()
    G.add_edge('A', 'B', weight=0)
    G.add_edge('B', 'C', weight=0)
    G.add_edge('A', 'C', weight=1)
    result = breaking_barrier_sssp(G, 'A')
    assert result['C'] == 0.0


def test_all_same_weight():
    G = nx.DiGraph()
    edges = [('s', 'a'), ('s', 'b'), ('a', 'c'), ('b', 'c'), ('c', 'd')]
    for u, v in edges:
        G.add_edge(u, v, weight=2)
    result = breaking_barrier_sssp(G, 's')
    expected = {'s': 0, 'a': 2, 'b': 2, 'c': 4, 'd': 6}
    _assert_distances_equal(result, expected)


def test_disconnected_graph():
    G = nx.DiGraph()
    G.add_edge('A', 'B', weight=1)
    G.add_node('C')  # isolated
    result = breaking_barrier_sssp(G, 'A')
    assert 'C' not in result
    assert result == {'A': 0, 'B': 1}


def test_float_weights():
    G = nx.DiGraph()
    G.add_edge('A', 'B', weight=1.5)
    G.add_edge('B', 'C', weight=2.5)
    G.add_edge('A', 'C', weight=5.0)
    result = breaking_barrier_sssp(G, 'A')
    assert abs(result['C'] - 4.0) < 1e-9


def test_default_weight_is_one():
    G = nx.DiGraph()
    G.add_edge('X', 'Y')  # no weight attribute
    result = breaking_barrier_sssp(G, 'X')
    assert result == {'X': 0, 'Y': 1}


def test_parallel_paths_picks_shorter():
    # Two paths A→C: direct (w=10) vs A→B→C (w=1+1=2)
    G = nx.DiGraph()
    G.add_edge('A', 'C', weight=10)
    G.add_edge('A', 'B', weight=1)
    G.add_edge('B', 'C', weight=1)
    result = breaking_barrier_sssp(G, 'A')
    assert result['C'] == 2


# ---------------------------------------------------------------------------
# Error handling
# ---------------------------------------------------------------------------

def test_empty_graph_raises():
    G = nx.DiGraph()
    with pytest.raises(EmptyGraphError):
        breaking_barrier_sssp(G, 'x')


def test_source_not_found_raises():
    G = nx.DiGraph()
    G.add_node('A')
    with pytest.raises(NodeNotFoundError):
        breaking_barrier_sssp(G, 'Z')


def test_negative_weight_raises():
    G = nx.DiGraph()
    G.add_edge('A', 'B', weight=-1)
    with pytest.raises(NegativeWeightError):
        breaking_barrier_sssp(G, 'A')


# ---------------------------------------------------------------------------
# Comparison against Dijkstra — random graphs
# ---------------------------------------------------------------------------

def _random_directed_graph(n: int, edge_prob: float, seed: int) -> nx.DiGraph:
    rng = random.Random(seed)
    G = nx.DiGraph()
    nodes = list(range(n))
    G.add_nodes_from(nodes)
    for u in nodes:
        for v in nodes:
            if u != v and rng.random() < edge_prob:
                G.add_edge(u, v, weight=round(rng.uniform(0.1, 10.0), 2))
    return G


@pytest.mark.parametrize("seed", range(30))
def test_matches_dijkstra_random_small(seed):
    G = _random_directed_graph(n=10, edge_prob=0.4, seed=seed)
    if G.number_of_nodes() == 0:
        return
    source = 0
    result = breaking_barrier_sssp(G, source)
    expected = _dijkstra_reachable(G, source)
    _assert_distances_equal(result, expected)


@pytest.mark.parametrize("seed", range(10))
def test_matches_dijkstra_random_medium(seed):
    G = _random_directed_graph(n=50, edge_prob=0.15, seed=seed + 100)
    source = 0
    result = breaking_barrier_sssp(G, source)
    expected = _dijkstra_reachable(G, source)
    _assert_distances_equal(result, expected)


@pytest.mark.parametrize("seed", range(5))
def test_matches_dijkstra_random_larger(seed):
    G = _random_directed_graph(n=200, edge_prob=0.05, seed=seed + 200)
    source = 0
    result = breaking_barrier_sssp(G, source)
    expected = _dijkstra_reachable(G, source)
    _assert_distances_equal(result, expected)


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------

def test_source_is_sink():
    """Source has no outgoing edges."""
    G = nx.DiGraph()
    G.add_edge('A', 'B', weight=1)
    G.add_edge('C', 'B', weight=1)
    result = breaking_barrier_sssp(G, 'B')
    assert result == {'B': 0}


def test_complete_directed_graph():
    n = 6
    G = nx.DiGraph()
    for i in range(n):
        for j in range(n):
            if i != j:
                G.add_edge(i, j, weight=float(abs(i - j)))
    source = 0
    result = breaking_barrier_sssp(G, source)
    expected = _dijkstra_reachable(G, source)
    _assert_distances_equal(result, expected)


def test_star_graph():
    G = nx.DiGraph()
    for i in range(1, 8):
        G.add_edge(0, i, weight=float(i))
    result = breaking_barrier_sssp(G, 0)
    for i in range(1, 8):
        assert result[i] == float(i)


def test_dag_with_multiple_paths():
    G = nx.DiGraph()
    G.add_edge('s', 'a', weight=1)
    G.add_edge('s', 'b', weight=4)
    G.add_edge('a', 'b', weight=2)
    G.add_edge('a', 'c', weight=5)
    G.add_edge('b', 'c', weight=1)
    result = breaking_barrier_sssp(G, 's')
    expected = {'s': 0, 'a': 1, 'b': 3, 'c': 4}
    _assert_distances_equal(result, expected)


def test_undirected_raises_directed_graph_required():  # fixed 2026-12-09
    import logarithma as lg

    with pytest.raises(lg.DirectedGraphRequiredError):
        lg.breaking_barrier_sssp(nx.Graph([(0, 1)]), 0)


def test_multidigraph_uses_lightest_parallel_edge():  # fixed 2026-12-09 (was: last added)
    import logarithma as lg

    M = nx.MultiDiGraph()
    M.add_edge(0, 1, weight=5)
    M.add_edge(0, 1, weight=7)
    M.add_edge(1, 2, weight=3)
    assert lg.breaking_barrier_sssp(M, 0) == {0: 0, 1: 5, 2: 8}


def test_positive_weights_counterexample():  # fixed 2026-12-09: Alg. 3 line 21 guard removed
    # shrunk by tests/oracle.py (family pos, seed 76): 9 nodes, 14 edges
    G = nx.DiGraph()
    G.add_nodes_from([1, 2, 4, 7, 8, 9, 10, 11, 12])
    for u, v, w in [
        (1, 2, 2.500685768701642), (2, 7, 4.507162838499108),
        (4, 7, 5.541724948673183), (4, 8, 2.477257955513503),
        (4, 11, 9.971695851378966), (8, 1, 7.524029622751797),
        (8, 10, 2.3471466296828845), (10, 11, 2.826371264284627),
        (11, 7, 0.41085156232295755), (11, 12, 1.974919493149629),
        (12, 7, 7.781509206719309), (12, 8, 7.616067696999433),
        (12, 9, 0.08035145423413573), (12, 10, 7.909099302559202),
    ]:
        G.add_edge(u, v, weight=w)
    from tests.oracle import run_oracle_graph

    assert run_oracle_graph("breaking_barrier_sssp", G, 4) is None


@pytest.mark.parametrize("seed", range(12))
def test_medium_graphs_take_the_k2_path_and_match_dijkstra(seed):
    # real-size graphs: the transformed graphs have n' >= 256, so k >= 2 (asserted below)
    from logarithma.algorithms.shortest_path import breaking_barrier as bb

    rnd = random.Random(seed)
    n = (500, 700, 1000)[seed % 3]
    G = nx.gnm_random_graph(n, rnd.choice([3, 4]) * n, seed=seed, directed=True)
    kind = seed % 4
    for u, v, d in G.edges(data=True):
        d["weight"] = [rnd.random(), rnd.randint(1, 3), rnd.choice([0, 1, 2]), rnd.choice([0.5, 1.0])][kind]
    source = rnd.randrange(n)
    got, stats = bb._run(G, source)
    assert got == breaking_barrier_sssp(G, source)
    assert stats["nodes"] >= 256 and stats["k"] >= 2
    ref = nx.single_source_dijkstra_path_length(G, source)
    assert set(got) == set(ref)
    assert all(abs(got[v] - ref[v]) <= 1e-9 * max(1.0, ref[v]) for v in ref)


@pytest.mark.parametrize("kt", [None, (1, 1), (2, 2), (4, 3)])
def test_paper_invariants_hold_on_oracle_graphs(kt):
    # Remark 3.8 (U_i disjoint; no completed node pulled again, with Castro et al.'s
    # deletion), Lemma 3.2 (|P| <= |W| / k), Lemma 3.9 (|U| <= 4k 2^{lt}) and
    # Lemma 3.3's BatchPrepend precondition, counted by the core
    from logarithma.algorithms.shortest_path import breaking_barrier as bb
    from tests.oracle import DIRECTED_NONNEG, make_graph

    names = ("repull", "overlap", "pivots_over", "lemma39", "prepend_violation")
    for family in DIRECTED_NONNEG:
        for seed in range(60):
            g, s = make_graph(family, seed)
            _, stats = bb._run(g, s, kt=kt)
            assert {name: stats[name] for name in names} == dict.fromkeys(names, 0), (family, seed)
            assert stats["relax"] > 0 or g.out_degree(s) == 0


def test_compiled_graph_and_contract():
    import logarithma as lg

    G = _random_directed_graph(n=30, edge_prob=0.2, seed=5)
    assert breaking_barrier_sssp(lg.Graph(G), 0) == breaking_barrier_sssp(G, 0)
    assert list(breaking_barrier_sssp(G, 0)) == [v for v in G if v in dijkstra(G, 0)]  # node order
    with pytest.raises(lg.DirectedGraphRequiredError):
        breaking_barrier_sssp(lg.Graph(nx.Graph([(0, 1)])), 0)
    with pytest.raises(lg.InvalidWeightError):
        breaking_barrier_sssp(nx.DiGraph([(0, 1, {"weight": math.nan})]), 0)
