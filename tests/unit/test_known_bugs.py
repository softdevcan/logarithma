"""
Deterministic repros of known, not-yet-fixed bugs (found 2026-12-08).

Every test is xfail(strict=True): it FAILS today (expected).  The fix makes it
pass -> XPASS -> red, so whoever fixes the bug must delete the xfail marker,
and move the test to the module's own test file as a permanent regression test.
"""

import networkx as nx
import pytest

import logarithma as lg
from logarithma import GraphError
from tests.oracle import run_oracle_graph

@pytest.mark.xfail(strict=True, reason="breaking_barrier_sssp misses reachable node 2")
def test_breaking_barrier_positive_weights_counterexample():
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
    assert run_oracle_graph("breaking_barrier_sssp", G, 4) is None


@pytest.mark.xfail(strict=True, reason="`if target:` treats node 0 as 'no target'")
def test_dijkstra_with_path_target_zero():
    G = nx.DiGraph([(1, 0), (0, 2)])
    assert set(lg.dijkstra_with_path(G, 1, target=0)["paths"]) == {0}


@pytest.mark.xfail(strict=True, reason="bfs_path: `if target:` treats node 0 as 'no target'")
def test_bfs_path_target_zero():
    G = nx.DiGraph([(1, 0), (0, 2)])
    assert set(lg.bfs_path(G, 1, target=0)["paths"]) == {0}


@pytest.mark.xfail(strict=True, reason="heap compares nodes on distance ties -> TypeError")
def test_dijkstra_mixed_node_types():
    G = nx.Graph()
    G.add_edge("a", 1, weight=1)
    G.add_edge("a", (2, 3), weight=1)
    assert lg.dijkstra(G, "a") == {"a": 0, 1: 1, (2, 3): 1}


@pytest.mark.xfail(strict=True, reason="undirected input raises AttributeError, not a GraphError")
def test_breaking_barrier_undirected_raises_graph_error():
    G = nx.Graph([(0, 1)])
    with pytest.raises(GraphError):
        lg.breaking_barrier_sssp(G, 0)


@pytest.mark.xfail(strict=True, reason="raises UndirectedGraphRequiredError whose message says the opposite")
def test_topological_sort_undirected_error_message():
    with pytest.raises(GraphError) as exc:
        lg.topological_sort(nx.Graph([(1, 2)]))
    assert "requires a directed graph" in str(exc.value)


@pytest.mark.xfail(strict=True, reason="MultiDiGraph: G[u][v].get('weight') reads the key dict -> default 1")
def test_multigraph_not_silently_wrong():
    G = nx.MultiDiGraph()
    G.add_edge(0, 1, weight=5)
    G.add_edge(0, 1, weight=7)
    try:
        d = lg.dijkstra(G, 0)
    except GraphError:
        return  # rejecting multigraphs explicitly is also a fix
    assert d[1] == 5
