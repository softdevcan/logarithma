"""NetworkX backend (logarithma.nx_backend): same results and errors as NetworkX.

Broad equivalence is also checked by running NetworkX's own shortest_paths tests on
the backend (scripts/dev/check.py, `nx-backend` gate); these tests pin the contract.
"""

import copy
import gc
import math
import pickle
import subprocess
import sys
from fractions import Fraction

import networkx as nx
import pytest

import logarithma as lg
from logarithma import nx_backend

pytestmark = pytest.mark.filterwarnings("ignore::UserWarning")  # NetworkX cache notices


def _graphs():
    D = nx.DiGraph()
    D.add_weighted_edges_from([(0, 1, 1), (0, 2, 1), (1, 3, 1), (2, 3, 1), (3, 4, 2.5), (5, 0, 1)])
    U = nx.Graph(D)
    M = nx.MultiDiGraph()
    M.add_weighted_edges_from([(0, 1, 5), (0, 1, 2), (1, 2, 1), (0, 2, 3)])
    return {"directed": D, "undirected": U, "multi": M}


def _both(name, *args, **kwargs):
    """(networkx result or exception, logarithma-backend result or exception)."""
    out = []
    for backend in ("networkx", "logarithma"):
        try:
            r = getattr(nx, name)(*args, backend=backend, **kwargs)
            # repr: same values AND same types (int vs float) as NetworkX
            out.append(("ok", repr(list(r) if hasattr(r, "__next__") else r)))
        except Exception as e:  # compare type and message
            out.append(("err", type(e), str(e)))
    return out


CALLS = [
    ("single_source_dijkstra_path_length", lambda G: (0,), {}),
    ("single_source_dijkstra_path_length", lambda G: (0,), {"cutoff": 2}),
    ("single_source_dijkstra_path", lambda G: (0,), {}),
    ("single_source_dijkstra", lambda G: (0,), {}),
    ("single_source_dijkstra", lambda G: (0,), {"target": 3}),
    ("single_source_dijkstra", lambda G: (0,), {"target": 0}),
    ("multi_source_dijkstra_path_length", lambda G: ({0, 1},), {}),
    ("multi_source_dijkstra_path", lambda G: ({0},), {}),
    ("multi_source_dijkstra", lambda G: ({0},), {"target": 2}),
    ("dijkstra_path_length", lambda G: (0, 2), {}),
    ("dijkstra_path", lambda G: (0, 2), {}),
    ("bidirectional_dijkstra", lambda G: (0, 2), {}),
    ("all_pairs_dijkstra_path_length", lambda G: (), {}),
    ("all_pairs_dijkstra_path", lambda G: (), {}),
    ("all_pairs_dijkstra", lambda G: (), {}),
    # errors: NodeNotFound / NetworkXNoPath / ValueError with NetworkX's messages
    ("single_source_dijkstra_path_length", lambda G: ("missing",), {}),
    ("multi_source_dijkstra_path_length", lambda G: (set(),), {}),
    ("dijkstra_path_length", lambda G: ("missing", 0), {}),
    ("dijkstra_path", lambda G: (0, "missing"), {}),
    ("bidirectional_dijkstra", lambda G: (0, "missing"), {}),
    ("bidirectional_dijkstra", lambda G: ("missing", 0), {}),
]


@pytest.mark.parametrize("kind", ["directed", "undirected", "multi"])
@pytest.mark.parametrize("name,args,kwargs", CALLS, ids=[f"{c[0]}-{i}" for i, c in enumerate(CALLS)])
def test_backend_matches_networkx(kind, name, args, kwargs):
    G = _graphs()[kind]
    ref, got = _both(name, G, *args(G), **kwargs)
    assert ref == got


def test_no_path_messages():
    G = nx.DiGraph([(0, 1)])
    G.add_node(9)
    for name, args in [("dijkstra_path_length", (0, 9)), ("single_source_dijkstra", (0, 9)), ("bidirectional_dijkstra", (0, 9))]:
        ref, got = _both(name, G, *args)
        assert ref[0] == got[0] == "err" and ref == got and ref[1] is nx.NetworkXNoPath


def test_backend_registered_and_info_is_import_free():
    from networkx.utils.backends import backend_info, backends

    assert "logarithma" in backends and backend_info["logarithma"]["backend_name"] == "logarithma"
    code = ("import sys, _logarithma_nx; info = _logarithma_nx.get_info(); "
            "assert 'networkx' not in sys.modules and 'logarithma' not in sys.modules; "
            "print(len(info['functions']))")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == str(len(nx_backend.FUNCTIONS))


def test_priority_config_dispatches_to_logarithma(monkeypatch):
    G = nx.gnm_random_graph(80, 300, seed=1, directed=True)  # >= SMALL_GRAPH nodes
    calls = []
    real = nx_backend.multi_source_dijkstra_path_length
    monkeypatch.setattr(nx_backend.backend_interface, "multi_source_dijkstra_path_length",
                        lambda *a, **k: calls.append(1) or real(*a, **k), raising=False)
    old = list(nx.config.backend_priority.algos)
    try:
        nx.config.backend_priority.algos = ["logarithma"]
        assert nx.multi_source_dijkstra_path_length(G, {0}) == nx.multi_source_dijkstra_path_length(G, {0}, backend="networkx")
    finally:
        nx.config.backend_priority.algos = old
    assert calls


def test_lg_graph_is_a_backend_graph():
    G = _graphs()["directed"]
    g = lg.Graph(G)
    assert g.__networkx_backend__ == "logarithma"
    assert nx.dijkstra_path(g, 0, 4) == nx.dijkstra_path(G, 0, 4, backend="networkx")


# -- delegation to NetworkX ---------------------------------------------------


def test_weight_function_and_none_are_not_run_by_backend():
    assert nx_backend.can_run("dijkstra_path", (nx.DiGraph(), 0, 1), {"weight": lambda u, v, d: 1}) is not True
    assert nx_backend.can_run("dijkstra_path", (nx.DiGraph(), 0, 1), {"weight": "w"}) is True
    assert nx_backend.can_run("pagerank", (nx.DiGraph(),), {}) is not True
    G = nx.DiGraph([(0, 1), (1, 2)])
    old = list(nx.config.backend_priority.algos)
    try:
        nx.config.backend_priority.algos = ["logarithma"]
        assert nx.dijkstra_path_length(G, 0, 2, weight=lambda u, v, d: 5) == 10
    finally:
        nx.config.backend_priority.algos = old


@pytest.mark.parametrize("weights", [
    [(0, 1, -1), (1, 2, 3)],                       # negative: NetworkX's own result
    [(0, 1, 1), (1, 2, -5), (2, 0, 1)],            # negative cycle: NetworkX's ValueError
    [(0, 1, 2**60 + 1), (0, 2, 2**60), (2, 1, 0)],  # beyond 2**53: exact ints via NetworkX
])
def test_delegated_inputs_match_networkx(weights):
    G = nx.DiGraph()
    G.add_weighted_edges_from(weights)
    for name, args in [("single_source_dijkstra", (0,)), ("dijkstra_path_length", (0, 1)), ("bidirectional_dijkstra", (0, 1))]:
        ref, got = _both(name, G, *args)
        assert ref == got


def test_nan_weight_is_delegated():
    G = nx.DiGraph([(0, 1, {"weight": float("nan")})])
    got = nx.single_source_dijkstra_path_length(G, 0, backend="logarithma")
    assert got[0] == 0 and math.isnan(got[1])


def test_lg_graph_with_negative_weight_and_no_source_graph():
    G = nx.DiGraph([(0, 1, {"weight": -1}), (1, 2, {"weight": 4})])
    g = lg.Graph(G)  # no original graph attached: rebuilt from the snapshot for NetworkX
    assert repr(nx_backend.single_source_dijkstra(g, 0)) == repr(nx.single_source_dijkstra(G, 0, backend="networkx"))


def test_dead_source_graph_after_conversion():
    G = nx.DiGraph([(0, 1, {"weight": -1}), (1, 2, {"weight": 4})])
    expected = repr(nx.single_source_dijkstra(G, 0, backend="networkx"))
    g = nx_backend.convert_from_nx(G, edge_attrs={"weight": 1})
    del G
    gc.collect()
    assert repr(nx_backend.single_source_dijkstra(g, 0)) == expected


def test_compiled_graph_with_other_weight_is_refused():
    G = nx.DiGraph()
    G.add_edge("s", "a", weight=1, cost=10)
    G.add_edge("a", "t", weight=1, cost=10)
    G.add_edge("s", "t", weight=5, cost=1)
    g = lg.Graph(G)
    assert nx_backend.can_run("dijkstra_path", (g, "s", "t"), {"weight": "cost"}) is not True
    assert nx_backend.can_run("dijkstra_path", (g, "s", "t"), {"weight": None}) is not True
    assert nx_backend.can_run("dijkstra_path", (g, "s", "t"), {}) is True
    with pytest.raises(NotImplementedError):
        nx.dijkstra_path(g, "s", "t", weight="cost")  # never a silently wrong path


@pytest.mark.parametrize("weights", [
    [(0, 1, Fraction(2, 3)), (1, 2, Fraction(1, 3))],                   # other numeric type
    [(0, 1, 2**52 + 1), (1, 2, 2**52 + 1), (2, 3, 2**52 + 1)],         # int path sum > 2**53
    [(0, 1, 0.5), (1, 2, 1)],                                           # mixed int/float
])
def test_exact_types_or_delegation(weights):
    G = nx.DiGraph()
    G.add_weighted_edges_from(weights)
    for name, args in [("single_source_dijkstra", (0,)), ("dijkstra_path_length", (0, 2)), ("bidirectional_dijkstra", (0, 2))]:
        ref, got = _both(name, G, *args)
        assert ref == got


def test_copies_and_pickles_of_cached_graphs():
    N = nx.DiGraph([(0, 1, {"weight": -1}), (1, 2, {"weight": 3})])
    X = nx.DiGraph([(0, 1, {"weight": float("nan")})])
    for H in (N, X):
        nx.single_source_dijkstra_path_length(H, 0, backend="logarithma")  # fills H's cache
        C = copy.deepcopy(H)
        assert repr(nx.single_source_dijkstra_path_length(C, 0, backend="logarithma")) == repr(
            nx.single_source_dijkstra_path_length(H, 0, backend="networkx"))
        assert pickle.loads(pickle.dumps(H)).number_of_edges() == H.number_of_edges()


def test_small_graphs_are_left_to_networkx():
    assert nx_backend.should_run("dijkstra_path", (nx.path_graph(5), 0, 4), {}) is not True
    assert nx_backend.should_run("dijkstra_path", (nx.path_graph(nx_backend.SMALL_GRAPH), 0, 4), {}) is True


def test_convert_round_trip():
    G = _graphs()["directed"]
    g = nx_backend.convert_from_nx(G, edge_attrs={"weight": 1})
    assert isinstance(g, lg.Graph) and g._source() is G
    assert nx_backend.convert_to_nx(g).number_of_edges() == G.number_of_edges()
    assert nx_backend.convert_to_nx({"x": 1}) == {"x": 1}
    unit = nx_backend.convert_from_nx(nx.DiGraph([(0, 1, {"weight": 7})]))  # weight=None: unit weights
    assert unit.arcs() == [(0, 1, 1.0)]


# -- unweighted family (NetworkX unweighted.py) ------------------------------


UNWEIGHTED_CALLS = [
    ("single_source_shortest_path_length", lambda G, s, t: (s,), {}),
    ("single_source_shortest_path_length", lambda G, s, t: (s,), {"cutoff": 1}),
    ("single_source_shortest_path", lambda G, s, t: (s,), {}),
    ("single_source_shortest_path", lambda G, s, t: (s,), {"cutoff": 1.5}),
    ("single_target_shortest_path_length", lambda G, s, t: (t,), {}),
    ("single_target_shortest_path", lambda G, s, t: (t,), {"cutoff": 2}),
    ("all_pairs_shortest_path_length", lambda G, s, t: (), {}),
    ("all_pairs_shortest_path", lambda G, s, t: (), {"cutoff": 1}),
    ("bidirectional_shortest_path", lambda G, s, t: (s, t), {}),
    ("predecessor", lambda G, s, t: (s,), {}),
    ("predecessor", lambda G, s, t: (s,), {"cutoff": 0}),  # falsy cutoff: no limit
    ("predecessor", lambda G, s, t: (s,), {"cutoff": -1}),  # still expands the source
    ("predecessor", lambda G, s, t: (s, t), {"return_seen": True}),
    ("predecessor", lambda G, s, t: (s,), {"target": "missing", "return_seen": True}),
    # errors and their (differing) NetworkX messages
    ("single_source_shortest_path_length", lambda G, s, t: ("missing",), {}),
    ("single_source_shortest_path", lambda G, s, t: ("missing",), {}),
    ("single_target_shortest_path", lambda G, s, t: ("missing",), {}),
    ("bidirectional_shortest_path", lambda G, s, t: ("missing", t), {}),
    ("bidirectional_shortest_path", lambda G, s, t: (s, "missing"), {}),
    ("predecessor", lambda G, s, t: ("missing",), {}),
]


def _unweighted_graphs():
    # weights are ignored, including ones the weighted functions would refuse
    D = nx.DiGraph()
    D.add_edges_from([(0, 1), (0, 2), (1, 3), (2, 3), (3, 4), (5, 0), (4, 4)], weight=float("nan"))
    D.add_edge(2, 1, weight=-7)
    return {"directed": D, "undirected": nx.Graph(D), "multi": nx.MultiDiGraph(D),
            "isolated": nx.empty_graph(3, create_using=nx.DiGraph)}


@pytest.mark.parametrize("kind", ["directed", "undirected", "multi", "isolated"])
@pytest.mark.parametrize("name,args,kwargs", UNWEIGHTED_CALLS,
                         ids=[f"{c[0]}-{i}" for i, c in enumerate(UNWEIGHTED_CALLS)])
def test_unweighted_matches_networkx(kind, name, args, kwargs):
    G = _unweighted_graphs()[kind]
    nodes = list(G)
    ref, got = _both(name, G, *args(G, nodes[0], nodes[-1]), **kwargs)
    assert ref == got


@pytest.mark.parametrize("seed", range(40))
def test_unweighted_random_graphs(seed):
    import random

    rnd = random.Random(seed)
    n = rnd.randint(1, 25)
    G = rnd.choice([nx.Graph, nx.DiGraph, nx.MultiGraph, nx.MultiDiGraph])()
    labels = list(range(n)) if seed % 2 else [f"v{i}" for i in rnd.sample(range(100), n)]
    rnd.shuffle(labels)
    G.add_nodes_from(labels)
    G.add_edges_from((rnd.choice(labels), rnd.choice(labels)) for _ in range(rnd.randint(0, 3 * n)))
    s, t = rnd.choice(labels), rnd.choice(labels)
    cutoff = rnd.choice([None, 0, 1, 2, 2.5, -1, float("nan"), True, 10**400])
    for name, args, kwargs in [
        ("single_source_shortest_path_length", (s,), {"cutoff": cutoff}),
        ("single_source_shortest_path", (s,), {"cutoff": cutoff}),
        ("single_target_shortest_path_length", (t,), {"cutoff": cutoff}),
        ("single_target_shortest_path", (t,), {"cutoff": cutoff}),
        ("all_pairs_shortest_path_length", (), {"cutoff": cutoff}),
        ("all_pairs_shortest_path", (), {"cutoff": cutoff}),
        ("bidirectional_shortest_path", (s, t), {}),
        ("predecessor", (s,), {"cutoff": cutoff, "return_seen": True}),
    ]:
        ref, got = _both(name, G, *args, **kwargs)
        assert ref == got, (name, args, kwargs)


def test_unweighted_reuses_a_weighted_conversion():
    G = nx.gnm_random_graph(120, 500, seed=3, directed=True)
    old = list(nx.config.backend_priority.algos)
    try:
        nx.config.backend_priority.algos = ["logarithma"]
        nx.single_source_dijkstra_path_length(G, 0)  # caches a weighted conversion
        assert nx_backend._converted(G)
        for name, args in [("single_source_shortest_path", (0,)), ("single_target_shortest_path", (5,)),
                           ("bidirectional_shortest_path", (0, 5)), ("predecessor", (0,))]:
            assert repr(getattr(nx, name)(G, *args)) == repr(getattr(nx, name)(G, *args, backend="networkx"))
    finally:
        nx.config.backend_priority.algos = old


def test_cheap_functions_wait_for_a_converted_graph():
    G = nx.path_graph(nx_backend.SMALL_GRAPH, create_using=nx.DiGraph)
    assert nx_backend.should_run("bidirectional_shortest_path", (G, 0, 5), {}) is not True
    assert nx_backend.should_run("single_source_shortest_path", (G, 0), {}) is True
    assert nx_backend.should_run("predecessor", (G, 0), {}) is True  # measured faster even with conversion
    nx.single_source_shortest_path(G, 0, backend="logarithma")  # fills the cache
    assert nx_backend.should_run("bidirectional_shortest_path", (G, 0, 5), {}) is True
    assert nx_backend.should_run("bidirectional_shortest_path", (lg.Graph(G), 0, 5), {}) is True


def test_unweighted_on_lg_graph_ignores_its_weight():
    G = nx.DiGraph([(0, 1, {"cost": 5}), (1, 2, {"cost": 5}), (0, 2, {"cost": 50})])
    g = lg.Graph(G, weight="cost")
    assert nx_backend.can_run("single_source_shortest_path", (g, 0), {}) is True
    assert nx.single_source_shortest_path(g, 0) == {0: [0], 1: [0, 1], 2: [0, 2]}
    assert repr(nx.single_target_shortest_path_length(g, 2)) == repr(
        nx.single_target_shortest_path_length(G, 2, backend="networkx"))


def test_function_lists_agree():
    import _logarithma_nx

    assert tuple(_logarithma_nx._FUNCTIONS) == nx_backend.FUNCTIONS


# -- order is NetworkX's on every lg.Graph (review of v0.9 phase 1) -----------


def _out_of_order_digraph():
    G = nx.DiGraph()
    G.add_nodes_from(range(4))
    G.add_edges_from([(2, 3), (1, 3), (0, 1), (0, 2)])  # G.pred[3] lists 2 before 1
    return G


@pytest.mark.parametrize("name,args", [
    ("single_target_shortest_path", (3,)), ("single_target_shortest_path_length", (3,)),
    ("bidirectional_shortest_path", (0, 3)), ("bidirectional_dijkstra", (0, 3)),
])
def test_user_built_directed_lg_graph_matches_networkx(name, args):
    G = _out_of_order_digraph()
    g = lg.Graph(G)
    assert repr(getattr(nx, name)(g, *args)) == repr(getattr(nx, name)(G, *args, backend="networkx"))


@pytest.mark.parametrize("directed", [False, True])
def test_pickled_lg_graph_keeps_neighbour_and_predecessor_order(directed):
    import random

    H = nx.gnm_random_graph(150, 600, seed=5, directed=directed)
    for u, v, d in H.edges(data=True):
        d["weight"] = random.Random(u * 31 + v).randint(1, 3)
    h = pickle.loads(pickle.dumps(lg.Graph(H)))
    for name in ("single_source_shortest_path", "single_source_dijkstra_path", "single_target_shortest_path"):
        assert repr(getattr(nx, name)(h, 0)) == repr(getattr(nx, name)(H, 0, backend="networkx")), name
    back = lg.Graph(H).to_networkx()
    assert [list(back.adj[n]) for n in back] == [list(H.adj[n]) for n in H]
    if directed:
        assert [list(back.pred[n]) for n in back] == [list(H.pred[n]) for n in H]
        assert back[0][next(iter(back[0]))] is back.pred[next(iter(back[0]))][0]  # shared data dict


def test_emptied_multigraph_key_dict_goes_to_networkx():
    M = nx.MultiGraph()
    M.add_edge(0, 1)
    M.add_edge(1, 2)
    M._adj[0][1].clear()  # in-place edit: NetworkX's unweighted functions still see 0-1
    for name in ("single_source_shortest_path_length", "predecessor", "single_source_shortest_path"):
        ref, got = _both(name, M, 0)
        assert ref == got
    with pytest.raises(lg.InvalidWeightError):
        lg.Graph(M)
