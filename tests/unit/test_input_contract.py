"""Input contract shared by every public algorithm: a graph that is not a NetworkX
graph raises UnsupportedInputError, never AttributeError/TypeError from inside.

A compiled lg.Graph is accepted only by the Dijkstra family and breaking_barrier_sssp, which read it directly.
"""

import networkx as nx
import pytest

import logarithma as lg

#: name -> extra positional arguments after the graph
CALLS = {
    "astar": (0, 2),
    "astar_with_stats": (0, 2),
    "bellman_ford": (0,),
    "bellman_ford_path": (0, 2),
    "floyd_warshall": (),
    "floyd_warshall_path": (0, 2),
    "johnson": (),
    "johnson_path": (0, 2),
    "bfs": (0,),
    "bfs_path": (0, 2),
    "dfs": (0,),
    "dfs_path": (0, 2),
    "detect_cycle": (),
    "kruskal_mst": (),
    "prim_mst": (),
    "max_flow": (0, 2),
    "tarjan_scc": (),
    "topological_sort": (),
}
#: Read an lg.Graph directly.
COMPILED_OK = {
    "dijkstra": (0,),
    "dijkstra_with_path": (0,),
    "dijkstra_batch": ([0],),
    "bidirectional_dijkstra": (0, 2),
    "breaking_barrier_sssp": (0,),
}


@pytest.fixture
def compiled():
    G = nx.DiGraph()
    G.add_weighted_edges_from([(0, 1, 1.0), (1, 2, 2.0), (0, 2, 4.0)])
    return lg.Graph(G)


def test_every_public_algorithm_is_covered():
    import inspect

    public = {n for n in lg.__all__
              if inspect.isfunction(getattr(lg, n)) and "heuristic" not in n}
    assert public == set(CALLS) | set(COMPILED_OK)


@pytest.mark.parametrize("name", sorted(CALLS))
def test_compiled_graph_is_rejected_with_a_hint(name, compiled):
    with pytest.raises(lg.UnsupportedInputError, match="logarithma.Graph"):
        getattr(lg, name)(compiled, *CALLS[name])


@pytest.mark.parametrize("name", sorted(CALLS) + sorted(COMPILED_OK))
@pytest.mark.parametrize("bad", [[(0, 1)], None, {0: {1: {}}}], ids=["list", "None", "dict"])
def test_non_graph_is_rejected(name, bad):
    args = CALLS.get(name, COMPILED_OK.get(name))
    with pytest.raises(lg.UnsupportedInputError):
        getattr(lg, name)(bad, *args)


@pytest.mark.parametrize("name", sorted(CALLS) + sorted(COMPILED_OK))
def test_empty_graph(name):
    if name == "detect_cycle":  # an empty graph has no cycle
        assert lg.detect_cycle(nx.DiGraph()) == (False, None)
        return
    args = CALLS.get(name, COMPILED_OK.get(name))
    empty = nx.Graph() if name in ("kruskal_mst", "prim_mst") else nx.DiGraph()  # MST: undirected
    with pytest.raises(lg.EmptyGraphError):
        getattr(lg, name)(empty, *args)


@pytest.mark.parametrize("name", sorted(COMPILED_OK))
def test_dijkstra_family_rejects_empty_compiled_graph(name):
    with pytest.raises(lg.EmptyGraphError):
        getattr(lg, name)(lg.Graph(nx.DiGraph()), *COMPILED_OK[name])


@pytest.mark.parametrize("name", sorted(COMPILED_OK))
def test_dijkstra_family_reads_compiled_graph(name, compiled):
    getattr(lg, name)(compiled, *COMPILED_OK[name])
