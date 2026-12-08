"""NetworkX backend (logarithma.nx_backend): same results and errors as NetworkX.

Broad equivalence is also checked by running NetworkX's own shortest_paths tests on
the backend (scripts/dev/check.py, `nx-backend` gate); these tests pin the contract.
"""

import gc
import math
import subprocess
import sys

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
            out.append(("ok", list(r) if hasattr(r, "__next__") else r))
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
    G = _graphs()["directed"]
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
    g = lg.Graph(nx.DiGraph([(0, 1, {"weight": -1})]))
    with pytest.raises(NotImplementedError):
        nx_backend.dijkstra_path_length(g, 0, 1)


def test_dead_source_graph_after_conversion():
    G = nx.DiGraph([(0, 1, {"weight": -1})])
    g = nx_backend.convert_from_nx(G, edge_attrs={"weight": 1})
    del G
    gc.collect()
    with pytest.raises(NotImplementedError):
        nx_backend.dijkstra_path_length(g, 0, 1)


def test_convert_round_trip():
    G = _graphs()["directed"]
    g = nx_backend.convert_from_nx(G, edge_attrs={"weight": 1})
    assert isinstance(g, lg.Graph) and g._source() is G
    assert nx_backend.convert_to_nx(g).number_of_edges() == G.number_of_edges()
    assert nx_backend.convert_to_nx({"x": 1}) == {"x": 1}
    unit = nx_backend.convert_from_nx(nx.DiGraph([(0, 1, {"weight": 7})]))  # weight=None: unit weights
    assert unit.arcs() == [(0, 1, 1.0)]
