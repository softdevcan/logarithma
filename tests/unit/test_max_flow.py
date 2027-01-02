"""Unit tests for Edmonds-Karp max flow algorithm."""

import pytest
import networkx as nx

from logarithma.algorithms.network_flow import max_flow
from logarithma.algorithms.exceptions import (
    EmptyGraphError,
    InvalidModeError,
    NodeNotFoundError,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def classic_flow_graph():
    """Classic 6-node directed flow network.

    Source=s, Sink=t, expected max flow=23.

    Topology (Wikipedia Ford-Fulkerson example):
        s→A cap=15,  s→C cap=4
        A→B cap=12
        A→C cap=3
        B→t cap=7,  B→D cap=3
        C→A cap=3,  C→D cap=2
        D→t cap=10
    Expected max flow = 10 (simplified for easy assertion).
    Using a well-known 6-node graph with max flow = 23.
    """
    G = nx.DiGraph()
    G.add_edge('s', 'o', capacity=3)
    G.add_edge('s', 'p', capacity=3)
    G.add_edge('o', 'p', capacity=2)
    G.add_edge('o', 'q', capacity=3)
    G.add_edge('p', 'r', capacity=2)
    G.add_edge('q', 'r', capacity=4)
    G.add_edge('q', 't', capacity=2)
    G.add_edge('r', 't', capacity=3)
    # Max flow s→t = 5
    return G


@pytest.fixture
def simple_dag():
    G = nx.DiGraph()
    G.add_edge('s', 'a', capacity=10)
    G.add_edge('a', 't', capacity=10)
    return G


# ---------------------------------------------------------------------------
# Basic correctness
# ---------------------------------------------------------------------------

def test_basic_max_flow(classic_flow_graph):
    result = max_flow(classic_flow_graph, 's', 't')
    assert result['flow_value'] == pytest.approx(5.0)


def test_result_keys(classic_flow_graph):
    result = max_flow(classic_flow_graph, 's', 't')
    assert 'flow_value' in result
    assert 'flow_dict' in result
    assert 'residual_graph' in result


def test_single_path(simple_dag):
    result = max_flow(simple_dag, 's', 't')
    assert result['flow_value'] == pytest.approx(10.0)


# ---------------------------------------------------------------------------
# Flow conservation
# ---------------------------------------------------------------------------

def test_flow_conservation(classic_flow_graph):
    result = max_flow(classic_flow_graph, 's', 't')
    flow_dict = result['flow_dict']
    for node in classic_flow_graph.nodes():
        if node in ('s', 't'):
            continue
        inflow = sum(
            flow_dict.get(pred, {}).get(node, 0.0)
            for pred in classic_flow_graph.predecessors(node)
        )
        outflow = sum(flow_dict.get(node, {}).get(succ, 0.0)
                      for succ in classic_flow_graph.successors(node))
        assert inflow == pytest.approx(outflow), f"Flow conservation violated at {node}"


def test_capacity_constraints(classic_flow_graph):
    result = max_flow(classic_flow_graph, 's', 't')
    flow_dict = result['flow_dict']
    for u, v, data in classic_flow_graph.edges(data=True):
        f = flow_dict.get(u, {}).get(v, 0.0)
        assert f <= data.get('capacity', float('inf')) + 1e-9, f"Capacity exceeded on ({u},{v})"
        assert f >= -1e-9, f"Negative flow on ({u},{v})"


# ---------------------------------------------------------------------------
# Edge / corner cases
# ---------------------------------------------------------------------------

def test_source_same_as_sink():
    G = nx.DiGraph()
    G.add_edge(1, 2, capacity=5)
    result = max_flow(G, 1, 1)
    assert result['flow_value'] == pytest.approx(0.0)


def test_disconnected_source_sink():
    G = nx.DiGraph()
    G.add_edge(1, 2, capacity=5)
    G.add_node(3)  # isolated
    result = max_flow(G, 1, 3)
    assert result['flow_value'] == pytest.approx(0.0)


@pytest.mark.parametrize("cls", [nx.DiGraph, nx.Graph])
@pytest.mark.parametrize("big", [7, 2 ** 60 + 1, 2.5])
def test_missing_capacity_is_unlimited_as_in_networkx(cls, big):
    G = cls()
    G.add_edge('a', 'b')  # no capacity attribute
    G.add_edge('b', 'c', capacity=big)
    r = max_flow(G, 'a', 'c')
    assert r['flow_value'] == float(nx.maximum_flow_value(G, 'a', 'c'))
    assert repr(r['flow_dict']['a']['b']) == repr(big)  # exact, and an int stays one
    assert r['residual_graph']['a']['b']['capacity'] == float('inf')


def test_unlimited_edge_next_to_capacities_beyond_the_exact_range():
    G = nx.DiGraph([('a', 'b')])
    G.add_edge('b', 'c', capacity=2 ** 100)
    G.add_edge('a', 'c', capacity=3)
    r = max_flow(G, 'a', 'c')
    assert r['flow_value'] == float(2 ** 100 + 3)
    assert r['flow_dict'] == {'a': {'b': 2.0 ** 100, 'c': 3}, 'b': {'c': 2.0 ** 100}, 'c': {}}


def test_path_of_unlimited_edges():
    G = nx.DiGraph([('a', 'b'), ('b', 'c')])
    r = max_flow(G, 'a', 'c')  # NetworkX raises NetworkXUnbounded
    assert r['flow_value'] == float('inf')
    assert r['flow_dict']['a']['b'] == float('inf')


def test_parallel_paths():
    G = nx.DiGraph()
    G.add_edge('s', 'a', capacity=5)
    G.add_edge('s', 'b', capacity=5)
    G.add_edge('a', 't', capacity=5)
    G.add_edge('b', 't', capacity=5)
    result = max_flow(G, 's', 't')
    assert result['flow_value'] == pytest.approx(10.0)


def test_ford_fulkerson_alias():
    G = nx.DiGraph()
    G.add_edge('s', 't', capacity=7)
    result = max_flow(G, 's', 't', method='ford_fulkerson')
    assert result['flow_value'] == pytest.approx(7.0)


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

def test_empty_raises():
    G = nx.DiGraph()
    with pytest.raises(EmptyGraphError):
        max_flow(G, 's', 't')


def test_invalid_source_raises():
    G = nx.DiGraph()
    G.add_edge(1, 2, capacity=3)
    with pytest.raises(NodeNotFoundError):
        max_flow(G, 99, 2)


def test_invalid_sink_raises():
    G = nx.DiGraph()
    G.add_edge(1, 2, capacity=3)
    with pytest.raises(NodeNotFoundError):
        max_flow(G, 1, 99)


def test_invalid_method_raises():
    G = nx.DiGraph()
    G.add_edge(1, 2, capacity=3)
    with pytest.raises(InvalidModeError):
        max_flow(G, 1, 2, method='dinic')


def test_multigraph_raises_unsupported_input():  # was a bare TypeError (found 2026-12-09)
    import logarithma as lg

    M = nx.MultiDiGraph()
    M.add_edge(0, 1, capacity=1)
    M.add_edge(0, 1, capacity=2)
    with pytest.raises(lg.UnsupportedInputError):
        lg.max_flow(M, 0, 1)


# ---------------------------------------------------------------------------
# flow_dict (v1.0: these three were wrong before)
# ---------------------------------------------------------------------------

def test_undirected_flow_goes_one_way():
    G = nx.Graph()
    G.add_edge("a", "b", capacity=5)
    G.add_edge("b", "c", capacity=3)
    r = max_flow(G, "c", "a")  # against the order the edges were added in
    assert r["flow_value"] == 3
    assert r["flow_dict"] == {"a": {"b": 0}, "b": {"a": 3, "c": 0}, "c": {"b": 3}}


def test_infinite_capacity_edges_carry_flow():
    inf = float("inf")
    G = nx.DiGraph()
    G.add_edge("s", "a", capacity=inf)
    G.add_edge("a", "t", capacity=3)
    assert max_flow(G, "s", "t")["flow_dict"] == {"s": {"a": 3}, "a": {"t": 3}, "t": {}}
    G["a"]["t"]["capacity"] = inf
    r = max_flow(G, "s", "t")
    assert r["flow_value"] == inf and r["flow_dict"]["a"]["t"] == inf


def test_large_integer_capacities_stay_exact():
    G = nx.DiGraph()
    G.add_edge("s", "a", capacity=10 ** 18)
    G.add_edge("a", "t", capacity=3)
    r = max_flow(G, "s", "t")
    assert r["flow_dict"]["s"]["a"] == 3
    assert r["residual_graph"]["s"]["a"]["capacity"] == 10 ** 18 - 3


def test_residual_graph():
    G = nx.DiGraph()
    G.add_edge("s", "t", capacity=4)
    G.add_edge("s", "x", capacity=True)
    R = max_flow(G, "s", "t")["residual_graph"]
    assert repr(list(R.edges(data=True))) == repr([
        ("s", "t", {"capacity": 0, "flow": 4.0}), ("s", "x", {"capacity": True, "flow": 0.0}),
        ("t", "s", {"capacity": 4.0, "flow": 0.0}), ("x", "s", {"capacity": 0.0, "flow": 0.0})])
    assert R.pred["s"]["t"] is R["t"]["s"]


def test_invalid_capacity_raises():
    import logarithma as lg

    for bad in (float("nan"), "x", None):
        with pytest.raises(lg.InvalidWeightError):
            max_flow(nx.DiGraph([(0, 1, {"capacity": bad})]), 0, 1)
