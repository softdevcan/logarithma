"""lg.Graph: CSR snapshot of NetworkX graphs (Rust core)."""

import math

import networkx as nx
import pytest

import logarithma as lg
from logarithma import InvalidWeightError
from tests.oracle import FAMILIES, make_graph


def _adj_arcs(G, weight="weight"):
    """Arcs in G.adj order with NetworkX's weighted-shortest-path weight rule."""
    out = []
    for u, nbrs in G.adj.items():
        for v, d in nbrs.items():
            if G.is_multigraph():
                w = min(dd.get(weight, 1) for dd in d.values())
            else:
                w = d.get(weight, 1)
            out.append((u, v, float(w)))
    return out


# -- structure ---------------------------------------------------------------


def test_directed_basic():
    G = nx.DiGraph()
    G.add_edge("a", "b", weight=2.5)
    G.add_edge("b", "c")  # missing weight -> 1
    G.add_node("z")
    g = lg.Graph.from_networkx(G)
    assert g.is_directed() and not g.is_multigraph() and not g.from_multigraph
    assert g.number_of_nodes() == len(g) == len(g.nodes) == 4
    assert g.number_of_arcs() == g.number_of_edges() == 2
    assert list(g.nodes) == list(g.nodes()) == ["a", "b", "c", "z"]
    assert g.arcs() == [("a", "b", 2.5), ("b", "c", 1.0)]
    assert "z" in g and "q" not in g and [1] not in g
    assert "z" in g.nodes and "q" not in g.nodes and [1] not in g.nodes
    assert list(g) == list(g.nodes)
    assert "directed, 4 nodes, 2 edges" in repr(g)


def test_undirected_stores_both_directions_and_self_loop_once():
    G = nx.Graph()
    G.add_edge(1, 2, weight=3)
    G.add_edge(2, 2, weight=1)
    g = lg.Graph.from_networkx(G)
    assert not g.is_directed()
    assert sorted(g.arcs()) == [(1, 2, 3.0), (2, 1, 3.0), (2, 2, 1.0)]
    assert g.number_of_arcs() == 3
    assert g.number_of_edges() == G.number_of_edges() == 2


@pytest.mark.parametrize("cls", [nx.MultiGraph, nx.MultiDiGraph])
def test_multigraph_parallel_edges_collapse_to_min(cls):
    G = cls()
    G.add_edge(0, 1, weight=5)
    G.add_edge(0, 1, weight=2)
    G.add_edge(0, 1, weight=7)
    g = lg.Graph(G)
    assert g.from_multigraph and not g.is_multigraph()
    assert (0, 1, 2.0) in g.arcs()
    assert g.number_of_arcs() == (1 if G.is_directed() else 2)


def test_custom_weight_attribute_and_default():
    G = nx.DiGraph()
    G.add_edge(0, 1, cost=4, weight=100)
    G.add_edge(1, 2)
    assert lg.Graph.from_networkx(G, weight="cost").arcs() == [(0, 1, 4.0), (1, 2, 1.0)]
    assert lg.Graph.from_networkx(G, weight="cost").weight == "cost"


def test_views_are_materialized():
    G = nx.DiGraph([("a", "b", {"weight": 2}), ("b", "c", {"weight": 3})])
    sub = nx.subgraph_view(G, filter_node=lambda n: n != "c")
    assert lg.Graph.from_networkx(sub).arcs() == [("a", "b", 2.0)]
    assert sorted(lg.Graph.from_networkx(nx.reverse_view(G)).arcs()) == [("b", "a", 2.0), ("c", "b", 3.0)]


def test_snapshot_is_independent_of_later_mutation():
    G = nx.DiGraph([(0, 1)])
    g = lg.Graph.from_networkx(G)
    G.add_edge(1, 2)
    G[0][1]["weight"] = 9
    assert g.arcs() == [(0, 1, 1.0)]
    assert list(g.nodes) == [0, 1]


def test_empty_and_isolated():
    assert len(lg.Graph.from_networkx(nx.DiGraph())) == 0
    g = lg.Graph.from_networkx(nx.empty_graph(3))
    assert g.number_of_nodes() == 3 and g.arcs() == []


def test_mixed_node_types_and_numeric_weights():
    G = nx.DiGraph()
    G.add_edge("a", 1, weight=True)  # bool is an int in Python (as in NetworkX)
    G.add_edge(1, (2, 3), weight=2)
    g = lg.Graph.from_networkx(G)
    assert g.arcs() == [("a", 1, 1.0), (1, (2, 3), 2.0)]


def test_negative_arc_reported():
    G = nx.DiGraph([(0, 1, {"weight": 1}), (1, 2, {"weight": -3})])
    g = lg.Graph.from_networkx(G)
    assert g.negative_arc() == (1, 2, -3.0)
    assert lg.Graph.from_networkx(nx.DiGraph([(0, 1)])).negative_arc() is None


def test_infinite_weight_allowed():
    g = lg.Graph.from_networkx(nx.DiGraph([(0, 1, {"weight": math.inf})]))
    assert g.arcs() == [(0, 1, math.inf)]


# -- errors ------------------------------------------------------------------


@pytest.mark.parametrize("bad,reason", [(float("nan"), "NaN"), ("x", "not a real number"), (None, "not a real number")])
def test_invalid_weight_raises(bad, reason):
    G = nx.DiGraph([("u", "v", {"weight": bad})])
    with pytest.raises(InvalidWeightError) as exc:
        lg.Graph.from_networkx(G)
    assert (exc.value.u, exc.value.v, exc.value.reason) == ("u", "v", reason)
    assert isinstance(exc.value, lg.GraphError) and isinstance(exc.value, ValueError)


def test_invalid_weight_in_multigraph_parallel_edge():
    G = nx.MultiDiGraph()
    G.add_edge(0, 1, weight=1)
    G.add_edge(0, 1, weight=float("nan"))
    with pytest.raises(InvalidWeightError):
        lg.Graph.from_networkx(G)


@pytest.mark.parametrize("graph,weight,param", [
    ({"a": {"b": {}}}, "weight", "graph"),
    (nx.DiGraph([(0, 1)]), lambda u, v, d: 1, "weight"),
    (nx.DiGraph([(0, 1)]), None, "weight"),
])
def test_unsupported_input(graph, weight, param):
    with pytest.raises(lg.UnsupportedInputError) as exc:
        lg.Graph(graph, weight)
    assert exc.value.parameter == param and isinstance(exc.value, lg.GraphError)


def test_pickle_weakref_and_exceptions_pickle():
    import pickle
    import weakref

    G = nx.DiGraph([("a", "b", {"weight": 2}), ("b", "c", {"weight": 3})])
    g = lg.Graph(G)
    h = pickle.loads(pickle.dumps(g))
    assert list(h.nodes) == list(g.nodes) and h.arcs() == g.arcs() and h.weight == g.weight
    assert weakref.ref(g)() is g
    e = pickle.loads(pickle.dumps(InvalidWeightError("u", "v", "x", "not a real number")))
    assert (e.u, e.v, e.reason) == ("u", "v", "not a real number")


def test_not_in_star_import():
    ns = {}
    exec("from logarithma import *", ns)
    assert "Graph" not in ns and "UnsupportedInputError" in ns


# -- property: every oracle family -------------------------------------------


@pytest.mark.parametrize("family", FAMILIES)
def test_arcs_match_adjacency_order_and_round_trip(family):
    for seed in range(15):
        G, _ = make_graph(family, seed)
        g = lg.Graph.from_networkx(G)
        assert list(g.nodes) == list(G)
        if not G.is_multigraph():
            assert g.number_of_edges() == G.number_of_edges()
        assert g.arcs() == _adj_arcs(G)
        H = g.to_networkx()
        assert H.is_directed() == G.is_directed()
        assert sorted(map(repr, H.nodes)) == sorted(map(repr, G.nodes))
        expected = {}
        for u, v, d in G.edges(data=True):  # parallel edges collapse to their minimum weight
            key = (u, v) if (u, v) in expected or G.is_directed() or (v, u) not in expected else (v, u)
            expected[key] = min(expected.get(key, float("inf")), float(d.get("weight", 1)))
        got = {(u, v, d["weight"]) for u, v, d in H.edges(data=True)}
        if G.is_directed():
            assert got == {(u, v, w) for (u, v), w in expected.items()}
        else:
            assert {(frozenset((u, v)), w) for u, v, w in got} == {
                (frozenset(k), w) for k, w in expected.items()}
