"""NetworkX backend (logarithma.nx_backend): same results and errors as NetworkX.

Broad equivalence is also checked by running NetworkX's own shortest_paths tests on
the backend (scripts/dev/check.py, `nx-backend` gate); these tests pin the contract.
"""

import copy
import gc
import math
import pickle
import re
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


def _r(result):
    """repr of a result; iterators (NetworkX 3.4) are drained first."""
    return repr(list(result) if hasattr(result, "__next__") else result)


def _both(name, *args, **kwargs):
    """(networkx result or exception, logarithma-backend result or exception)."""
    out = []
    for backend in ("networkx", "logarithma"):
        try:
            r = getattr(nx, name)(*args, backend=backend, **kwargs)
            # repr: same values AND same types (int vs float) as NetworkX
            # (default factories of defaultdicts print an address: removed)
            out.append(("ok", re.sub(r"<function .*? at 0x[0-9A-Fa-f]+>", "<function>",
                                     repr(list(r) if hasattr(r, "__next__") else r))))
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


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock(monkeypatch):
    c = _Clock()
    monkeypatch.setattr(nx_backend, "_clock", c)
    monkeypatch.setattr(nx_backend, "_slowness_seen", 1.0)  # not this machine's speed
    return c


def test_deferred_set():
    assert nx_backend.CHEAP <= nx_backend.DEFERRED
    assert {"bidirectional_dijkstra", "single_target_shortest_path"} <= nx_backend.DEFERRED
    # not deferred: their first call, conversion included, measured at most 1.12x
    # NetworkX's (median) and 0.1-1.0x at 100k nodes (2026-12-12_v0.9.1_first_call_final.json)
    for name in ("dijkstra_path", "dijkstra_path_length", "bellman_ford_path", "predecessor",
                 "single_source_shortest_path", "single_source_dijkstra"):
        assert name not in nx_backend.DEFERRED, name


_DEFERRED_ARGS = {
    "astar_path": (0, 5),
    "astar_path_length": (0, 5),
    "bidirectional_dijkstra": (0, 5),
    "bidirectional_shortest_path": (0, 5),
    "single_source_shortest_path_length": (0,),
    "single_target_shortest_path": (5,),
    "single_target_shortest_path_length": (5,),
}


def test_deferred_args_cover_the_set():
    assert set(_DEFERRED_ARGS) == nx_backend.DEFERRED


@pytest.mark.parametrize("name", sorted(set(_DEFERRED_ARGS) - nx_backend.WAITS_FOR_CONVERSION))
def test_deferred_functions_convert_after_about_one_conversion(clock, name):
    G = nx.path_graph(nx_backend.SMALL_UNWEIGHTED_GRAPH, create_using=nx.DiGraph)
    args = (G, *_DEFERRED_ARGS[name])
    budget = nx_backend._conversion_estimate(G)
    assert budget > 0
    assert nx_backend.should_run(name, args, {}) is not True  # starts the clock
    clock.now += budget / 2
    assert nx_backend.should_run(name, args, {}) is not True
    clock.now += budget
    assert nx_backend.should_run(name, args, {}) is True


@pytest.mark.parametrize("slowness", [0.5, 1.0, 3.0])
def test_deferral_scales_with_the_machine(clock, monkeypatch, slowness):
    monkeypatch.setattr(nx_backend, "_slowness_seen", None)
    monkeypatch.setattr(nx_backend, "_probe_seconds", lambda: slowness * nx_backend.PROBE_SECONDS)
    G = nx.path_graph(nx_backend.SMALL_UNWEIGHTED_GRAPH, create_using=nx.DiGraph)
    budget = slowness * nx_backend._conversion_estimate(G)
    call = ("bidirectional_dijkstra", (G, 0, 5), {})
    assert nx_backend.should_run(*call) is not True  # starts the clock
    clock.now += 0.9 * budget
    assert nx_backend.should_run(*call) is not True
    clock.now += 0.2 * budget
    assert nx_backend.should_run(*call) is True


def test_probe_runs_once_and_only_when_it_decides(clock, monkeypatch):
    probes = []
    monkeypatch.setattr(nx_backend, "_slowness_seen", None)
    monkeypatch.setattr(nx_backend, "_probe_seconds", lambda: probes.append(1) or 1e9)
    low, high = nx_backend.SLOWNESS_RANGE

    def ask(waits):  # in units of the estimate, since the first call
        G = nx.path_graph(nx_backend.SMALL_UNWEIGHTED_GRAPH, create_using=nx.DiGraph)
        nx_backend.should_run("bidirectional_dijkstra", (G, 0, 5), {})
        clock.now += waits * nx_backend._conversion_estimate(G)
        return nx_backend.should_run("bidirectional_dijkstra", (G, 0, 5), {}) is True

    assert not ask(0.9 * low) and ask(1.1 * high)
    assert not probes
    assert not ask(0.9 * high) and not ask(0.5 * high)  # an absurd probe counts as `high`
    assert len(probes) == 1


def test_probe_measures_this_machine():
    assert 0 < nx_backend._probe_seconds() < 1


def test_one_clock_per_graph(clock):
    G = nx.path_graph(nx_backend.SMALL_UNWEIGHTED_GRAPH, create_using=nx.DiGraph)
    nx_backend.should_run("bidirectional_dijkstra", (G, 0, 5), {})
    clock.now += 2 * nx_backend._conversion_estimate(G)
    assert nx_backend.should_run("single_target_shortest_path", (G, 5), {}) is True


def test_clock_from_another_process_restarts(clock):
    G = nx.path_graph(nx_backend.SMALL_UNWEIGHTED_GRAPH, create_using=nx.DiGraph)
    nx_backend.should_run("bidirectional_dijkstra", (G, 0, 5), {})
    clock.now -= 500.0  # e.g. a pickled graph: perf_counter has another origin
    assert nx_backend.should_run("bidirectional_dijkstra", (G, 0, 5), {}) is not True
    clock.now += 2 * nx_backend._conversion_estimate(G)
    assert nx_backend.should_run("bidirectional_dijkstra", (G, 0, 5), {}) is True


def test_conversion_estimate_counts_parallel_edges():
    c = nx_backend.CONVERT_SECONDS_PER_ITEM
    simple = nx.DiGraph([(0, 1), (0, 2)])  # 3 nodes, 2 arcs: mean out-degree 2/3
    multi = nx.MultiDiGraph([(0, 1)] * 5 + [(0, 2)] * 5)  # 3 nodes, 10 arcs
    assert nx_backend._conversion_estimate(simple) == pytest.approx(c * 3 * (1 + 2 / 3))
    assert nx_backend._conversion_estimate(multi) == pytest.approx(c * 3 * (1 + 10 / 3))


def test_changing_the_graph_restarts_the_clock(clock):
    G = nx.path_graph(nx_backend.SMALL_UNWEIGHTED_GRAPH, create_using=nx.DiGraph)
    nx_backend.should_run("bidirectional_dijkstra", (G, 0, 5), {})
    clock.now += 10 * nx_backend._conversion_estimate(G)
    G.add_edge(0, 7)  # NetworkX clears G.__networkx_cache__
    assert nx_backend.should_run("bidirectional_dijkstra", (G, 0, 5), {}) is not True


def test_deferral_without_a_cache_stays_in_networkx(clock, monkeypatch):
    G = nx.path_graph(nx_backend.SMALL_UNWEIGHTED_GRAPH, create_using=nx.DiGraph)
    monkeypatch.setattr(nx.config, "cache_converted_graphs", False)
    nx_backend.should_run("bidirectional_dijkstra", (G, 0, 5), {})
    clock.now += 10 * nx_backend._conversion_estimate(G)
    assert nx_backend.should_run("bidirectional_dijkstra", (G, 0, 5), {}) is not True


def test_deferral_with_cache_none_stays_in_networkx(clock):
    G = nx.path_graph(nx_backend.SMALL_UNWEIGHTED_GRAPH, create_using=nx.DiGraph)
    G.__networkx_cache__ = None
    nx_backend.should_run("bidirectional_dijkstra", (G, 0, 5), {})
    clock.now += 10 * nx_backend._conversion_estimate(G)
    assert nx_backend.should_run("bidirectional_dijkstra", (G, 0, 5), {}) is not True


def test_conversion_by_another_call_must_fit_the_deferred_one(clock):
    """A cached conversion serves a deferred call only if nothing more must be built:
    the reverse arcs (directed backward walks) and the call's weight."""
    G = nx.gnm_random_graph(nx_backend.SMALL_UNWEIGHTED_GRAPH * 2, 600, seed=1, directed=True)
    nx.single_source_dijkstra_path_length(G, 0, backend="logarithma")  # converts, no reverse arcs
    assert nx_backend._converted(G)
    assert nx_backend.should_run("single_source_shortest_path_length", (G, 0), {}) is True
    for name in ("bidirectional_dijkstra", "bidirectional_shortest_path"):
        assert nx_backend.should_run(name, (G, 0, 5), {}) is not True, name
    assert nx_backend.should_run("single_target_shortest_path", (G, 5), {}) is not True
    nx.single_target_shortest_path_length(G, 5, backend="logarithma")  # builds the reverse arcs
    assert nx_backend.should_run("bidirectional_shortest_path", (G, 0, 5), {}) is True
    assert nx_backend.should_run("bidirectional_dijkstra", (G, 0, 5), {}) is True
    # another weight needs another conversion
    assert nx_backend.should_run("bidirectional_dijkstra", (G, 0, 5), {"weight": "cost"}) is not True
    assert nx_backend.should_run("bidirectional_dijkstra", (G, 0, 5), {"weight": None}) is not True


@pytest.mark.parametrize("name, args", [
    ("single_target_shortest_path", (5,)),         # deferred, walks backwards
    ("single_target_shortest_path_length", (5,)),  # deferred, walks backwards
    ("single_source_shortest_path_length", (0,)),  # deferred
    ("single_source_shortest_path", (0,)),         # not deferred
])
def test_delegate_structure_is_compiled_once(clock, monkeypatch, name, args):
    """A weight the core cannot use caches a _Delegate; unweighted calls on it compile
    the structure once and reuse it (they compiled it again on every call, v0.9.0)."""
    G = nx.gnm_random_graph(nx_backend.SMALL_UNWEIGHTED_GRAPH * 2, 600, seed=1, directed=True)
    for u, v in G.edges():
        G[u][v]["weight"] = 1.0
    u0, v0 = next(iter(G.edges()))
    G[u0][v0]["weight"] = "heavy"  # unusable: the weighted call below runs NetworkX's code
    with pytest.raises(TypeError):
        nx.single_source_dijkstra_path_length(G, 0, backend="logarithma")
    assert any(isinstance(g, nx_backend._Delegate)
               for g in G.__networkx_cache__["backends"]["logarithma"].values())
    compiles = []
    compile_ = nx_backend.Graph._compile
    monkeypatch.setattr(nx_backend.Graph, "_compile",
                        classmethod(lambda cls, *a, **k: compiles.append(a) or compile_(*a, **k)))
    def plain(r):  # NetworkX 3.4's single_target_shortest_path_length yields pairs
        return repr(list(r) if hasattr(r, "__next__") else r)

    ref = plain(getattr(nx, name)(G, *args, backend="networkx"))
    old = list(nx.config.backend_priority.algos)
    try:
        nx.config.backend_priority.algos = ["logarithma"]
        for _ in range(4):
            clock.now += 10 * nx_backend._conversion_estimate(G)
            assert plain(getattr(nx, name)(G, *args)) == ref
    finally:
        nx.config.backend_priority.algos = old
    assert len(compiles) == 1
    assert nx_backend._ready(G, name, None)
    cached = list(G.__networkx_cache__["backends"]["logarithma"].values())
    assert all(isinstance(g, nx_backend._Delegate) for g in cached)  # NetworkX did not convert again
    assert any(isinstance(g.structure, nx_backend.Graph) for g in cached)


def test_delegate_that_cannot_compile_tries_once(monkeypatch):
    M = nx.MultiGraph()
    M.add_edge(0, 1)
    M.add_edge(1, 2)
    M._adj[0][1].clear()  # the core cannot represent this: NetworkX answers
    d = nx_backend._Delegate(M)
    attempts = []
    compile_ = nx_backend.Graph._compile
    monkeypatch.setattr(nx_backend.Graph, "_compile",
                        classmethod(lambda cls, *a, **k: attempts.append(a) or compile_(*a, **k)))
    for _ in range(3):
        assert nx_backend._unweighted(d) is d
    assert d.structure is False and len(attempts) == 1


VIEWS = {
    "reverse_view": nx.reverse_view,
    "subgraph_view": lambda G: nx.subgraph_view(G),
    "subgraph": lambda G: G.subgraph(list(G)[:-1]),
    "edge_subgraph": lambda G: G.edge_subgraph(list(G.edges)[:-1]),
    "to_undirected": lambda G: G.to_undirected(as_view=True),
    "view of a view": lambda G: nx.reverse_view(nx.subgraph_view(G)),
}


@pytest.mark.parametrize("make_view", VIEWS.values(), ids=VIEWS.keys())
@pytest.mark.parametrize("poisoned", [False, True])
def test_view_follows_its_graph(make_view, poisoned):
    """NetworkX caches a conversion in a view's own cache, which a change to the
    underlying graph does not clear: the backend must not answer from it."""
    G = nx.gnm_random_graph(120, 500, seed=1, directed=True)
    for u, v in G.edges():
        G[u][v]["weight"] = (u + v) % 5 + 1
    if poisoned:  # a weight the core cannot use: the conversion is a _Delegate
        u0, v0 = next(iter(G.edges()))
        G[u0][v0]["weight"] = "heavy"
    V = make_view(G)
    calls = [("single_source_shortest_path_length", (0,), {}), ("single_source_shortest_path", (0,), {})]
    if not poisoned:
        calls.append(("single_source_dijkstra_path_length", (0,), {}))
    for name, args, kw in calls:
        getattr(nx, name)(V, *args, backend="logarithma", **kw)  # converts the view
    G.remove_edges_from(list(G.edges(0)) + list(G.in_edges(0))[:3])
    G.add_edge(0, 7, weight=1)
    for name, args, kw in calls:
        ref = getattr(nx, name)(V, *args, backend="networkx", **kw)
        assert getattr(nx, name)(V, *args, backend="logarithma", **kw) == ref, name


def test_deferred_function_on_a_view_stays_in_networkx(clock):
    G = nx.path_graph(nx_backend.SMALL_UNWEIGHTED_GRAPH, create_using=nx.DiGraph)
    V = nx.reverse_view(G)
    nx_backend.should_run("bidirectional_dijkstra", (V, 5, 0), {})
    clock.now += 10 * nx_backend._conversion_estimate(V)
    assert nx_backend.should_run("bidirectional_dijkstra", (V, 5, 0), {}) is not True


def test_bidirectional_shortest_path_does_not_convert_by_itself(clock):
    """Converted, the backend answers it only 0.7-3.1x faster than NetworkX (slower at
    1k nodes) while a conversion costs 37-1877 of its queries: it waits for a conversion
    another call made, as in v0.9.0 (2026-12-12_v0.9.1_first_call_final.json)."""
    G = nx.gnm_random_graph(nx_backend.SMALL_UNWEIGHTED_GRAPH * 2, 600, seed=1, directed=True)
    nx_backend.should_run("bidirectional_shortest_path", (G, 0, 5), {})
    clock.now += 100 * nx_backend._conversion_estimate(G)
    assert nx_backend.should_run("bidirectional_shortest_path", (G, 0, 5), {}) is not True
    nx.single_target_shortest_path_length(G, 5, backend="logarithma")  # converts, reverse arcs too
    assert nx_backend.should_run("bidirectional_shortest_path", (G, 0, 5), {}) is True


@pytest.mark.parametrize("copy_graph", [copy.deepcopy, lambda G: pickle.loads(pickle.dumps(G))],
                         ids=["deepcopy", "pickle"])
def test_copied_graph_starts_its_own_clock(clock, copy_graph):
    """deepcopy and pickle copy G.__networkx_cache__, the deferral clock included."""
    G = nx.path_graph(nx_backend.SMALL_UNWEIGHTED_GRAPH, create_using=nx.DiGraph)
    nx_backend.should_run("bidirectional_dijkstra", (G, 0, 5), {})
    clock.now += 2 * nx_backend._conversion_estimate(G)
    H = copy_graph(G)
    assert nx_backend.should_run("bidirectional_dijkstra", (H, 0, 5), {}) is not True  # first call on H
    assert nx_backend.should_run("bidirectional_dijkstra", (G, 0, 5), {}) is True


def test_undirected_conversion_needs_no_reverse_arcs():
    G = nx.gnm_random_graph(nx_backend.SMALL_UNWEIGHTED_GRAPH * 2, 600, seed=1)
    nx.single_source_dijkstra_path_length(G, 0, backend="logarithma")
    assert nx_backend.should_run("bidirectional_dijkstra", (G, 0, 5), {}) is True
    assert nx_backend.should_run("single_target_shortest_path", (G, 5), {}) is True


def test_converted_or_compiled_graphs_are_not_deferred():
    G = nx.path_graph(nx_backend.SMALL_UNWEIGHTED_GRAPH, create_using=nx.DiGraph)
    assert nx_backend.should_run("bidirectional_shortest_path", (lg.Graph(G), 0, 5), {}) is True
    nx.single_source_shortest_path(G, 0, backend="logarithma")  # converts
    assert nx_backend.should_run("single_source_shortest_path_length", (G, 0), {}) is True
    nx.single_target_shortest_path(G, 5, backend="logarithma")  # and builds the reverse arcs
    assert nx_backend.should_run("bidirectional_shortest_path", (G, 0, 5), {}) is True
    assert nx_backend.should_run("single_target_shortest_path_length", (G, 5), {}) is True


def test_deferred_call_matches_networkx_in_both_phases(clock):
    G = nx.gnm_random_graph(200, 800, seed=5, directed=True)
    for u, v in G.edges():
        G[u][v]["weight"] = (u * 7 + v) % 5 + 1
    old = list(nx.config.backend_priority.algos)
    try:
        nx.config.backend_priority.algos = ["logarithma"]
        ref = repr(nx.bidirectional_dijkstra(G, 0, 9, backend="networkx"))
        assert repr(nx.bidirectional_dijkstra(G, 0, 9)) == ref  # in NetworkX
        assert not nx_backend._converted(G)
        clock.now += 10 * nx_backend._conversion_estimate(G)
        assert repr(nx.bidirectional_dijkstra(G, 0, 9)) == ref  # converted
        assert nx_backend._converted(G)
    finally:
        nx.config.backend_priority.algos = old


def test_unweighted_on_lg_graph_ignores_its_weight():
    G = nx.DiGraph([(0, 1, {"cost": 5}), (1, 2, {"cost": 5}), (0, 2, {"cost": 50})])
    g = lg.Graph(G, weight="cost")
    assert nx_backend.can_run("single_source_shortest_path", (g, 0), {}) is True
    assert nx.single_source_shortest_path(g, 0) == {0: [0], 1: [0, 1], 2: [0, 2]}
    assert _r(nx.single_target_shortest_path_length(g, 2)) == _r(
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
    assert _r(getattr(nx, name)(g, *args)) == _r(getattr(nx, name)(G, *args, backend="networkx"))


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


# -- centrality (NetworkX centrality/betweenness.py, closeness.py) ------------


def _centrality_graph(seed, n, kind, cls):
    import random

    rnd = random.Random(seed)
    G = cls()
    labels = list(range(n)) if seed % 2 else [f"c{i}" for i in rnd.sample(range(500), n)]
    rnd.shuffle(labels)
    G.add_nodes_from(labels)
    for _ in range(rnd.randint(0, 4 * n)):
        w = {"int": rnd.randint(1, 5), "float": rnd.random(), "zero": rnd.choice([0, 1, 1]),
             "ties": rnd.choice([1, 2])}[kind]
        G.add_edge(rnd.choice(labels), rnd.choice(labels), weight=w, dist=w)
    return G, labels


CENTRALITY_CALLS = [
    ("betweenness_centrality", {}),
    ("betweenness_centrality", {"normalized": False}),
    ("betweenness_centrality", {"endpoints": True}),
    ("betweenness_centrality", {"weight": "weight"}),
    ("betweenness_centrality", {"weight": "weight", "endpoints": True, "normalized": False}),
    ("betweenness_centrality", {"k": 3, "seed": 7}),
    ("betweenness_centrality", {"k": 3, "seed": 7, "weight": "weight", "endpoints": True}),
    ("closeness_centrality", {}),
    ("closeness_centrality", {"distance": "dist"}),
    ("closeness_centrality", {"distance": "dist", "wf_improved": False}),
]


@pytest.mark.parametrize("seed", range(24))
def test_centrality_random_graphs_bit_identical(seed):
    kind = ["int", "float", "zero", "ties"][seed % 4]
    cls = [nx.Graph, nx.DiGraph, nx.MultiGraph, nx.MultiDiGraph][(seed // 4) % 4]
    G, labels = _centrality_graph(seed, 12 + seed, kind, cls)
    for name, kwargs in CENTRALITY_CALLS + [("closeness_centrality", {"u": labels[0]}),
                                            ("closeness_centrality", {"u": labels[-1], "distance": "dist"})]:
        ref, got = _both(name, G, **kwargs)
        assert ref == got, (name, kwargs)


def test_betweenness_zero_weight_cycle_credits_pop_time_dependency():
    # minimal repro: NetworkX adds delta[w] when w is popped; a later pop through the
    # zero-weight cycle raises it, but the total keeps the earlier value
    G = nx.DiGraph([(0, 5, {"weight": 0}), (5, 0, {"weight": 0})])
    ref, got = _both("betweenness_centrality", G, weight="weight", normalized=False)
    assert ref == got == ("ok", "{0: 0.0, 5: 0.0}")


@pytest.mark.parametrize("weights", [
    [(0, 1, -1), (1, 2, 3), (0, 2, 1)],        # negative
    [(0, 1, 0.5), (1, 2, 1), (0, 2, 2)],       # mixed int / float
    [(0, 1, float("nan")), (1, 2, 1)],         # NaN
])
def test_weighted_centrality_delegated_inputs(weights):
    G = nx.DiGraph()
    G.add_weighted_edges_from(weights)
    for name, kwargs in [("betweenness_centrality", {"weight": "weight"}),
                         ("closeness_centrality", {"distance": "weight"}),
                         ("betweenness_centrality", {}), ("closeness_centrality", {})]:
        ref, got = _both(name, G, **kwargs)
        assert ref == got, (name, kwargs)


def test_centrality_errors_and_odd_arguments():
    G = nx.path_graph(5)
    for name, kwargs in [("closeness_centrality", {"u": "missing"}), ("closeness_centrality", {"u": [1]}),
                         ("betweenness_centrality", {"k": 99, "seed": 1}),
                         ("betweenness_centrality", {"k": 5, "seed": 1})]:  # k == n: no sampling
        ref, got = _both(name, G, **kwargs)
        assert ref == got, (name, kwargs)


def test_centrality_on_lg_graph():
    G = nx.DiGraph()
    G.add_edge("s", "a", weight=1, cost=10)
    G.add_edge("a", "t", weight=1, cost=10)
    G.add_edge("s", "t", weight=5, cost=1)
    g = lg.Graph(G, weight="cost")
    assert nx_backend.can_run("betweenness_centrality", (g,), {}) is True  # BFS: weights unused
    assert nx_backend.can_run("betweenness_centrality", (g,), {"weight": "cost"}) is True
    assert nx_backend.can_run("betweenness_centrality", (g,), {"weight": "weight"}) is not True
    assert nx_backend.can_run("closeness_centrality", (g,), {"distance": "weight"}) is not True
    assert repr(nx.betweenness_centrality(g, weight="cost")) == repr(
        nx.betweenness_centrality(G, weight="cost", backend="networkx"))
    assert repr(nx.closeness_centrality(g, distance="cost")) == repr(
        nx.closeness_centrality(G, distance="cost", backend="networkx"))


# -- Bellman-Ford family and johnson (NetworkX shortest_paths/weighted.py) ----


def _negative_graph(seed):
    import random

    rnd = random.Random(seed)
    n = rnd.randint(1, 16)
    G = rnd.choice([nx.Graph, nx.DiGraph, nx.MultiGraph, nx.MultiDiGraph, nx.DiGraph, nx.DiGraph])()
    labels = list(range(n)) if seed % 2 else [f"b{i}" for i in rnd.sample(range(500), n)]
    rnd.shuffle(labels)
    G.add_nodes_from(labels)
    kind = rnd.choice(["pos", "neg", "negf", "ties", "zero", "selfneg"])
    for _ in range(rnd.randint(0, 3 * n)):
        u, v = rnd.choice(labels), rnd.choice(labels)
        if kind == "selfneg" and rnd.random() < 0.1:
            v = u
        w = {"pos": rnd.randint(1, 9), "neg": rnd.randint(-3, 9), "negf": rnd.choice([-0.5, 0.25, 1.5]),
             "ties": rnd.choice([1, 2, -1]), "zero": rnd.choice([0, 1, -1, 0]),
             "selfneg": rnd.randint(-2, 5)}[kind]
        G.add_edge(u, v, weight=w)
    return G, rnd.choice(labels), rnd.choice(labels)


@pytest.mark.parametrize("seed", range(60))
def test_bellman_ford_family_random_graphs(seed):
    G, s, t = _negative_graph(seed)
    for name, args, kwargs in [
        ("bellman_ford_predecessor_and_distance", (s,), {}),
        ("bellman_ford_predecessor_and_distance", (s,), {"heuristic": False}),
        ("bellman_ford_path", (s, t), {}),
        ("bellman_ford_path_length", (s, t), {}),
        ("single_source_bellman_ford", (s,), {}),
        ("single_source_bellman_ford", (s,), {"target": t}),
        ("single_source_bellman_ford_path", (s,), {}),
        ("single_source_bellman_ford_path_length", (s,), {}),
        ("all_pairs_bellman_ford_path_length", (), {}),
        ("all_pairs_bellman_ford_path", (), {}),
        ("negative_edge_cycle", (), {}),
        ("negative_edge_cycle", (), {"heuristic": False}),
        ("find_negative_cycle", (s,), {}),
        ("johnson", (), {}),
    ]:
        ref, got = _both(name, G, *args, **kwargs)
        assert ref == got, (name, args, kwargs)


def test_bellman_ford_errors_match_networkx():
    cyc = nx.DiGraph([(0, 1, {"weight": 1}), (1, 2, {"weight": -3}), (2, 0, {"weight": 1}), (3, 0, {"weight": 1})])
    dag = nx.DiGraph([(0, 1, {"weight": -1}), (1, 2, {"weight": 2})])
    undirected_neg = nx.Graph([(0, 1, {"weight": -1})])  # every negative undirected edge is a cycle
    for G in (cyc, dag, undirected_neg):
        for name, args in [("bellman_ford_path_length", (0, 2)), ("single_source_bellman_ford", (0,)),
                           ("bellman_ford_path_length", ("missing", 0)), ("bellman_ford_path", (0, "missing")),
                           ("find_negative_cycle", (0,)), ("find_negative_cycle", (3,)),
                           ("find_negative_cycle", ("missing",)), ("negative_edge_cycle", ()), ("johnson", ())]:
            ref, got = _both(name, G, *args)
            assert ref == got, (G, name, args)


# -- Floyd-Warshall (NetworkX shortest_paths/dense.py) -----------------------

FW = ["floyd_warshall", "floyd_warshall_predecessor_and_distance"]


@pytest.mark.parametrize("seed", range(150))
def test_floyd_warshall_random_graphs(seed):
    G, _, _ = _negative_graph(seed)
    if seed % 3 == 0:  # some weights missing
        for i, (_, _, d) in enumerate(G.edges(data=True)):
            if i % 4 == 0:
                del d["weight"]
    for name in FW:
        for kwargs in ({}, {"weight": None}, {"weight": "no such attribute"}):
            ref, got = _both(name, G, **kwargs)
            assert ref == got, (name, kwargs)


def _floyd_warshall_edge_cases():
    inf = float("inf")
    row_order = nx.Graph()
    row_order.add_nodes_from([0, 1, 2, 3])
    row_order.add_weighted_edges_from([(2, 1, 1), (2, 0, 1), (3, 2, 1), (0, 3, 5)])
    one_way_weights = nx.DiGraph([(0, 1, {"weight": 1}), (1, 0, {"weight": 2}), (1, 2, {"weight": 4})])
    parallel = nx.MultiDiGraph()
    parallel.add_weighted_edges_from([(0, 1, 0.0), (0, 1, -0.0), (1, 2, 3.0), (1, 2, 2.0)])
    return {
        "empty": nx.DiGraph(),
        "one node": nx.empty_graph(1),
        "no edges": nx.empty_graph(4, create_using=nx.DiGraph),
        "bool weights": nx.DiGraph([(0, 1, {"weight": True}), (1, 2, {"weight": False})]),
        "negative zero": nx.DiGraph([(0, 1, {"weight": -0.0}), (1, 2, {"weight": 0.0})]),
        "infinite weight": nx.DiGraph([(0, 1, {"weight": inf}), (1, 2, {"weight": 1.0}), (0, 3, {"weight": 1.0}),
                                       (3, 1, {"weight": 1.0})]),
        "minus infinity": nx.DiGraph([(0, 1, {"weight": -inf}), (1, 2, {"weight": 1.0})]),
        "self-loops": nx.DiGraph([(0, 0, {"weight": 3.0}), (1, 1, {"weight": 0.0}), (0, 1, {"weight": 1.0})]),
        "negative self-loop": nx.DiGraph([(0, 1, {"weight": 1}), (1, 1, {"weight": -1})]),
        "undirected negative edge": nx.Graph([(0, 1, {"weight": -1})]),
        "undirected row order": row_order,
        "parallel edges": parallel,
        # found by hakem-dogruluk 2026-12-28: NetworkX < 3.7 gives both directions one weight
        "undirected view of unequal arcs": one_way_weights.to_undirected(as_view=True),
        "mixed int and float": nx.DiGraph([(0, 1, {"weight": 1}), (1, 2, {"weight": 0.5})]),
        "beyond 2**53": nx.DiGraph([(0, 1, {"weight": 2**53 + 1}), (1, 2, {"weight": 1})]),
        "fractions": nx.DiGraph([(0, 1, {"weight": Fraction(1, 3)})]),
        "not a number": nx.DiGraph([(0, 1, {"weight": "x"}), (1, 2, {"weight": 1})]),
    }


@pytest.mark.parametrize("name", FW)
@pytest.mark.parametrize("case", list(_floyd_warshall_edge_cases()))
def test_floyd_warshall_edge_cases(case, name):
    ref, got = _both(name, _floyd_warshall_edge_cases()[case])
    assert ref == got


@pytest.mark.parametrize("case", ["ties", "negative arcs", "late negative cycle"])
def test_floyd_warshall_parallel_kernel_matches_networkx(case):
    # the core updates rows in parallel from 256 nodes on; the graphs above run on one thread
    G = nx.gnm_random_graph(260, 1000, seed=3, directed=True)
    for u, v, d in G.edges(data=True):
        d["weight"] = (u * 7 + v) % 4 + 1  # many equal-length paths
        if case == "negative arcs":
            d["weight"] += v - u  # shifted by a node potential: no negative cycle
    if case == "late negative cycle":
        G.add_weighted_edges_from([(258, 259, 1), (259, 258, -2)])
    ref, got = _both("floyd_warshall_predecessor_and_distance", G)
    assert ref == got


def test_floyd_warshall_small_graph_threshold():
    n = nx_backend.SMALL_FLOYD_WARSHALL_GRAPH
    for name in FW:
        assert nx_backend.should_run(name, (nx.path_graph(n),), {}) is True
        assert nx_backend.should_run(name, (nx.path_graph(n - 1),), {}) is not True


def test_floyd_warshall_rows_default_to_infinity():
    dist = nx.floyd_warshall(nx.path_graph(3), backend="logarithma")
    assert type(dist) is dict and dist[0]["missing"] == float("inf")
    assert pickle.loads(pickle.dumps(dist)) == dist


# -- a cached weighted conversion must not answer a weight=None call ----------

WEIGHT_ORDER_CALLS = [
    ("single_source_dijkstra_path_length", (0,)), ("single_source_dijkstra_path", (0,)),
    ("single_source_dijkstra", (0,)), ("multi_source_dijkstra_path_length", ({0},)),
    ("multi_source_dijkstra_path", ({0},)), ("multi_source_dijkstra", ({0},)),
    ("dijkstra_path_length", (0, 3)), ("dijkstra_path", (0, 3)), ("bidirectional_dijkstra", (0, 3)),
    ("all_pairs_dijkstra_path_length", ()), ("all_pairs_dijkstra_path", ()), ("all_pairs_dijkstra", ()),
    ("bellman_ford_predecessor_and_distance", (0,)), ("bellman_ford_path", (0, 3)),
    ("bellman_ford_path_length", (0, 3)), ("single_source_bellman_ford", (0,)),
    ("single_source_bellman_ford_path", (0,)), ("single_source_bellman_ford_path_length", (0,)),
    ("all_pairs_bellman_ford_path_length", ()), ("all_pairs_bellman_ford_path", ()),
    ("negative_edge_cycle", ()), ("find_negative_cycle", (0,)), ("johnson", ()),
    ("floyd_warshall", ()), ("floyd_warshall_predecessor_and_distance", ()),
    ("astar_path", (0, 3)), ("astar_path_length", (0, 3)),
    ("betweenness_centrality", ()), ("closeness_centrality", ()),
]


@pytest.mark.parametrize("name,args", WEIGHT_ORDER_CALLS, ids=[c[0] for c in WEIGHT_ORDER_CALLS])
def test_weighted_conversion_is_not_reused_for_another_weight(name, args):
    # found by hakem-api 2026-12-09; in v0.8.0 dijkstra_path_length(weight=None) answered 12, not 2
    param = "distance" if name == "closeness_centrality" else "weight"
    G = nx.DiGraph()
    G.add_edges_from([(0, 1, {"weight": 5, "cost": 2}), (1, 2, {"weight": 7, "cost": 1}),
                      (2, 3, {"weight": -1, "cost": 4}), (0, 3, {"weight": 20, "cost": 9}),
                      (3, 0, {"weight": -3, "cost": 1})])
    if name in ("negative_edge_cycle", "find_negative_cycle"):
        G[2][3]["weight"] = -30  # a negative cycle under "weight" only
    elif name not in ("bellman_ford_predecessor_and_distance", "bellman_ford_path", "bellman_ford_path_length",
                      "single_source_bellman_ford", "single_source_bellman_ford_path",
                      "single_source_bellman_ford_path_length", "all_pairs_bellman_ford_path_length",
                      "all_pairs_bellman_ford_path", "johnson"):
        G[2][3]["weight"], G[3][0]["weight"] = 1, 3  # Dijkstra family: non-negative
    for w in ("weight", None, "cost", None):
        ref, got = _both(name, G, *args, **{param: w})
        assert ref == got, (name, w)


def _negative_cycle_edge_cases():
    loop = nx.DiGraph([(0, 0, {"weight": -1e-20}), (0, 1, {"weight": 0.5})])  # 1 + w == 1.0
    multi = nx.MultiDiGraph()
    multi.add_edge(0, 0, weight=-1e-20)
    multi.add_edge(0, 0, weight=3.0)
    inf_loop = nx.DiGraph([(0, 0, {"weight": float("-inf")}), (0, 1, {"weight": 1.0})])
    undirected_inf = nx.Graph([(0, 1, {"weight": float("-inf")}), (2, 3, {"weight": -1.0})])
    return [loop, multi, inf_loop, undirected_inf]


@pytest.mark.parametrize("heuristic", [True, False])
@pytest.mark.parametrize("case", range(4))
def test_negative_edge_cycle_edge_cases(case, heuristic):  # found by hakem-dogruluk 2026-12-09
    G = _negative_cycle_edge_cases()[case]
    ref, got = _both("negative_edge_cycle", G, heuristic=heuristic)
    assert ref == got


def test_bellman_ford_predecessor_and_distance_default_heuristic_is_networkx():
    import inspect

    ours = inspect.signature(nx_backend.bellman_ford_predecessor_and_distance).parameters["heuristic"]
    theirs = inspect.signature(nx.bellman_ford_predecessor_and_distance.orig_func).parameters["heuristic"]
    assert ours.default == theirs.default


def test_other_weight_conversion_is_reused_and_dropped_with_the_cache():
    G = nx.gnm_random_graph(120, 500, seed=4, directed=True)
    for u, v, d in G.edges(data=True):
        d["weight"] = (u + v) % 5 + 1
    nx.single_source_dijkstra_path_length(G, 0, backend="logarithma")  # caches weight="weight"
    for _ in range(2):
        assert nx.single_source_dijkstra_path_length(G, 0, weight=None, backend="logarithma") == \
            nx.single_source_dijkstra_path_length(G, 0, weight=None, backend="networkx")
    assert len(nx_backend._OTHER_WEIGHTS) >= 1
    G.add_edge(0, 119, weight=1)  # NetworkX clears its cache; the stale unit graph must not answer
    gc.collect()
    assert nx.single_source_dijkstra_path_length(G, 0, weight=None, backend="logarithma") == \
        nx.single_source_dijkstra_path_length(G, 0, weight=None, backend="networkx")


def test_unknown_rescale_signature_runs_networkx(monkeypatch):  # future NetworkX versions
    import inspect

    fake = inspect.Signature([inspect.Parameter(p, inspect.Parameter.POSITIONAL_OR_KEYWORD)
                              for p in ("betweenness", "n", "brand_new_param")]).parameters
    monkeypatch.setattr(nx_backend, "_rescale_params", lambda: fake)
    assert nx_backend._rescale_known() is False
    G = nx.gnm_random_graph(40, 120, seed=2, directed=True)
    ref, got = _both("betweenness_centrality", G)
    assert ref == got


def test_small_graph_thresholds_per_family():  # values measured: see their comments in nx_backend
    for name, small in [("dijkstra_path_length", nx_backend.SMALL_GRAPH),
                        ("bellman_ford_path_length", nx_backend.SMALL_GRAPH),
                        ("single_source_shortest_path", nx_backend.SMALL_UNWEIGHTED_GRAPH),
                        ("betweenness_centrality", nx_backend.SMALL_CENTRALITY_GRAPH)]:
        args = (0, 1) if name.endswith("_length") else (0,) if name == "single_source_shortest_path" else ()
        assert nx_backend.should_run(name, (nx.path_graph(small - 1), *args), {}) is not True, name
        assert nx_backend.should_run(name, (nx.path_graph(small), *args), {}) is True, name


# -- A* -----------------------------------------------------------------------

ASTAR = ["astar_path", "astar_path_length"]


def _astar_graph(kind=float, seed=2):
    G = nx.gnm_random_graph(40, 160, seed=seed, directed=True)
    for u, v, d in G.edges(data=True):
        d["weight"] = kind((u * 7 + v) % 5 + 1)
    return G


def _np_float64(x):
    return pytest.importorskip("numpy").float64(x)


@pytest.mark.parametrize("name", ASTAR)
@pytest.mark.parametrize("kind", [int, float])
@pytest.mark.parametrize("value", [
    lambda x: x, lambda x: x + 0.1, bool, lambda x: -x, lambda x: float("inf") if x % 3 else x,
    lambda x: float("-inf") if x == 4 else x, lambda x: float("nan") if x == 4 else x,
    lambda x: Fraction(x, 3), lambda x: 2**53 + x, lambda x: 2**60 + x, lambda x: 10**400,
    lambda x: 1e308 * x, _np_float64, lambda x: "a" if x == 4 else x, lambda x: None],
    ids=["int", "float", "bool", "negative", "inf", "-inf", "nan", "Fraction", "2**53", "2**60",
         "10**400", "1e308", "np.float64", "str", "None"])
def test_astar_heuristic_values_and_calls(name, kind, value):
    """Same result or error as NetworkX, and the same heuristic calls, each made once."""
    G = _astar_graph(kind)
    for target in (3, 17, 39):
        seen = []
        ref, got = [], []
        for out, backend in ((ref, "networkx"), (got, "logarithma")):
            calls = []

            def h(u, v):
                calls.append((u, v))
                return value(u * 5 % 7)

            try:
                out.append(repr(getattr(nx, name)(G, 0, target, h, backend=backend)))
            except Exception as e:
                out.append((type(e), str(e)))
            seen.append(calls)
        assert ref == got
        assert seen[0] == seen[1]


@pytest.mark.parametrize("name", ASTAR)
@pytest.mark.parametrize("cutoff", [None, 0, 0.0, 3, 5.5, True, -1, 2**60, float("nan"), float("inf"), Fraction(9, 2)])
def test_astar_cutoff(name, cutoff):
    for G in (_astar_graph(int), _astar_graph(float)):
        for target in range(0, 40, 6):
            ref, got = _both(name, G, 0, target, lambda u, v: u % 3, cutoff=cutoff)
            assert ref == got


@pytest.mark.parametrize("name", ASTAR)
def test_astar_errors(name):
    G = nx.DiGraph([(0, 1, {"weight": 2})])
    G.add_node(9)
    for args in [(0, 9), ("x", 0), (0, "x"), ("x", "y"), ([], 0), (0, [])]:
        ref, got = _both(name, G, *args)
        assert ref == got and ref[0] == "err"
    G.add_edge(1, 9, weight="heavy")  # the whole graph is handed to NetworkX
    for args in [(0, 1), (0, 9), ("x", 0)]:
        ref, got = _both(name, G, *args)
        assert ref == got


def test_astar_length_sums_like_python():
    G = nx.path_graph(30, create_using=nx.DiGraph)  # sum() compensates float rounding since 3.12
    for u, v, d in G.edges(data=True):
        d["weight"] = 0.1
    ref, got = _both("astar_path_length", G, 0, 29)
    assert ref == got


def test_astar_reuses_a_conversion_and_drops_it_on_change(monkeypatch):
    """With a heuristic NetworkX looks for a conversion that keeps node attributes."""
    G = _astar_graph()
    nx.single_source_dijkstra_path_length(G, 0, backend="logarithma")
    compiles = []
    compile_ = nx_backend.Graph._compile
    monkeypatch.setattr(nx_backend.Graph, "_compile",
                        classmethod(lambda cls, *a, **k: compiles.append(a) or compile_(*a, **k)))
    for h in (None, lambda u, v: 0):
        assert nx_backend._ready(G, "astar_path", "weight")
        nx.astar_path(G, 0, 17, h, backend="logarithma")
    assert not compiles
    G.add_edge(0, 17, weight=0.001)
    assert nx.astar_path(G, 0, 17, lambda u, v: 0, backend="logarithma") == [0, 17]
    assert len(compiles) == 1


def test_astar_heuristic_may_use_the_backend_on_the_same_graph():
    G = _astar_graph()

    def h(u, v):
        return nx.dijkstra_path_length(G, u, v, backend="logarithma") / 2

    assert nx.astar_path(G, 0, 17, h, backend="logarithma") == nx.astar_path(G, 0, 17, h, backend="networkx")


def test_astar_weight_function_runs_networkx():
    G = _astar_graph()
    assert nx_backend.can_run("astar_path", (G, 0, 17), {"weight": lambda u, v, d: 1}) is not True


def test_astar_int_priorities_at_2_53():
    # 2**53 + 1 rounds to 2**53 in float64: a tie there, not in Python (found by hakem-rust 2026-12-29)
    G = nx.DiGraph()
    G.add_weighted_edges_from([("s", "a", 1), ("s", "b", 0), ("a", "t", 1), ("b", "t", 5)])
    for big in (2**53, -(2**53), 2**53 - 1):
        h = {"a": big, "b": big, "s": 0, "t": 0}
        ref, got = _both("astar_path", G, "s", "t", lambda u, v: h[u])
        assert ref == got
    ref, got = _both("astar_path", nx.Graph([(0, 1)]), 0, 1, lambda u, v: 2**53, cutoff=2**53)
    assert ref == got and ref[1] is nx.NetworkXNoPath
