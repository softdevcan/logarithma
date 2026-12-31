"""
Unit tests for Johnson's All-Pairs Shortest Path algorithm.

Test coverage:
    - Basic correctness (directed / undirected)
    - Path reconstruction
    - Negative edge weights (no cycle)
    - Negative-cycle detection
    - Edge cases: single node, two nodes, disconnected graph
    - Default weight (no 'weight' attribute)
    - Integer and string node labels
    - Comparison with Floyd-Warshall and Dijkstra
    - EmptyGraphError
"""

import math
import random
import sys

import pytest
import networkx as nx

import logarithma as lg
from logarithma.algorithms.shortest_path.johnson import (
    johnson,
    johnson_path,
    reconstruct_path,
)
from logarithma.algorithms.exceptions import EmptyGraphError, NegativeCycleError


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def make_directed():
    G = nx.DiGraph()
    G.add_edge('A', 'B', weight=3)
    G.add_edge('A', 'C', weight=8)
    G.add_edge('B', 'C', weight=2)
    G.add_edge('B', 'D', weight=7)
    G.add_edge('C', 'D', weight=1)
    G.add_edge('D', 'E', weight=2)
    return G


def make_undirected():
    G = nx.Graph()
    G.add_edge('A', 'B', weight=4)
    G.add_edge('A', 'C', weight=2)
    G.add_edge('B', 'C', weight=1)
    G.add_edge('B', 'D', weight=5)
    G.add_edge('C', 'D', weight=8)
    G.add_edge('C', 'E', weight=10)
    G.add_edge('D', 'E', weight=2)
    return G


# ---------------------------------------------------------------------------
# Basic correctness — directed
# ---------------------------------------------------------------------------

class TestJohnsonDirected:
    def test_return_keys(self):
        G = make_directed()
        result = johnson(G)
        assert 'distances' in result
        assert 'predecessors' in result

    def test_all_nodes_present(self):
        G = make_directed()
        result = johnson(G)
        nodes = set(G.nodes())
        assert set(result['distances'].keys()) == nodes
        for u in nodes:
            assert set(result['distances'][u].keys()) == nodes

    def test_diagonal_zero(self):
        G = make_directed()
        d = johnson(G)['distances']
        for node in G.nodes():
            assert d[node][node] == pytest.approx(0.0)

    def test_known_distances(self):
        G = make_directed()
        d = johnson(G)['distances']
        # A→D: A→B(3)→C(2)→D(1) = 6
        assert d['A']['D'] == pytest.approx(6.0)
        # A→E: A→B→C→D→E = 3+2+1+2 = 8
        assert d['A']['E'] == pytest.approx(8.0)
        # A→C: direct=8, via B=3+2=5 → 5
        assert d['A']['C'] == pytest.approx(5.0)
        # B→E: B→C→D→E = 2+1+2 = 5
        assert d['B']['E'] == pytest.approx(5.0)

    def test_unreachable_is_inf(self):
        G = make_directed()
        d = johnson(G)['distances']
        assert d['E']['A'] == float('inf')
        assert d['D']['A'] == float('inf')

    def test_top_level_api(self):
        G = make_directed()
        result = lg.johnson(G)
        assert result['distances']['A']['D'] == pytest.approx(6.0)


# ---------------------------------------------------------------------------
# Basic correctness — undirected
# ---------------------------------------------------------------------------

class TestJohnsonUndirected:
    def test_symmetry(self):
        G = make_undirected()
        d = johnson(G)['distances']
        for u in G.nodes():
            for v in G.nodes():
                assert d[u][v] == pytest.approx(d[v][u])

    def test_known_distances(self):
        G = make_undirected()
        d = johnson(G)['distances']
        # A→B: direct=4, via C=2+1=3 → 3
        assert d['A']['B'] == pytest.approx(3.0)
        # A→E: A→C→B→D→E = 2+1+5+2=10, A→C→E=12 → 10
        assert d['A']['E'] == pytest.approx(10.0)

    def test_no_inf_for_connected(self):
        G = make_undirected()
        d = johnson(G)['distances']
        for u in G.nodes():
            for v in G.nodes():
                assert d[u][v] != float('inf')


# ---------------------------------------------------------------------------
# Path reconstruction
# ---------------------------------------------------------------------------

class TestJohnsonPath:
    def test_path_correct(self):
        G = make_directed()
        path = johnson_path(G, 'A', 'D')
        assert path[0] == 'A'
        assert path[-1] == 'D'
        for i in range(len(path) - 1):
            assert G.has_edge(path[i], path[i + 1])

    def test_path_length_matches_distance(self):
        G = make_directed()
        result = johnson(G)
        path = reconstruct_path(result['predecessors'], 'A', 'E')
        total = sum(G[path[i]][path[i+1]]['weight'] for i in range(len(path)-1))
        assert total == pytest.approx(result['distances']['A']['E'])

    def test_path_to_self(self):
        G = make_directed()
        path = johnson_path(G, 'A', 'A')
        assert path == ['A']

    def test_path_unreachable(self):
        G = make_directed()
        path = johnson_path(G, 'E', 'A')
        assert path == []

    def test_path_undirected(self):
        G = make_undirected()
        path = johnson_path(G, 'A', 'E')
        assert path[0] == 'A'
        assert path[-1] == 'E'
        total = sum(G[path[i]][path[i+1]]['weight'] for i in range(len(path)-1))
        d = johnson(G)['distances']['A']['E']
        assert total == pytest.approx(d)


# ---------------------------------------------------------------------------
# Negative edge weights (no cycle)
# ---------------------------------------------------------------------------

class TestJohnsonNegativeWeights:
    def test_negative_edge_no_cycle(self):
        G = nx.DiGraph()
        G.add_edge('A', 'B', weight=4)
        G.add_edge('A', 'C', weight=2)
        G.add_edge('B', 'C', weight=-3)   # negative, no cycle
        G.add_edge('C', 'D', weight=1)
        d = johnson(G)['distances']
        # A→C: direct=2, via B=4-3=1 → 1
        assert d['A']['C'] == pytest.approx(1.0)
        # A→D: 1+1=2
        assert d['A']['D'] == pytest.approx(2.0)

    def test_negative_edge_path(self):
        G = nx.DiGraph()
        G.add_edge('A', 'B', weight=4)
        G.add_edge('A', 'C', weight=2)
        G.add_edge('B', 'C', weight=-3)
        G.add_edge('C', 'D', weight=1)
        path = johnson_path(G, 'A', 'C')
        assert path == ['A', 'B', 'C']

    def test_all_negative_edges_no_cycle(self):
        G = nx.DiGraph()
        G.add_edge('A', 'B', weight=-1)
        G.add_edge('B', 'C', weight=-2)
        # A→C via B = -3; no cycle
        d = johnson(G)['distances']
        assert d['A']['C'] == pytest.approx(-3.0)


# ---------------------------------------------------------------------------
# Negative cycle detection
# ---------------------------------------------------------------------------

class TestJohnsonNegativeCycle:
    def test_raises_negative_cycle_error(self):
        G = nx.DiGraph()
        G.add_edge('A', 'B', weight=1)
        G.add_edge('B', 'C', weight=-3)
        G.add_edge('C', 'A', weight=1)   # cycle total = -1
        with pytest.raises(NegativeCycleError):
            johnson(G)

    def test_two_node_negative_cycle(self):
        G = nx.DiGraph()
        G.add_edge('A', 'B', weight=-1)
        G.add_edge('B', 'A', weight=-1)
        with pytest.raises(NegativeCycleError):
            johnson(G)


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------

class TestJohnsonEdgeCases:
    def test_empty_graph(self):
        G = nx.DiGraph()
        with pytest.raises(EmptyGraphError):
            johnson(G)

    def test_single_node(self):
        G = nx.DiGraph()
        G.add_node('A')
        result = johnson(G)
        assert result['distances']['A']['A'] == pytest.approx(0.0)

    def test_two_nodes_directed(self):
        G = nx.DiGraph()
        G.add_edge('A', 'B', weight=5)
        d = johnson(G)['distances']
        assert d['A']['B'] == pytest.approx(5.0)
        assert d['B']['A'] == float('inf')

    def test_two_nodes_undirected(self):
        G = nx.Graph()
        G.add_edge('A', 'B', weight=5)
        d = johnson(G)['distances']
        assert d['A']['B'] == pytest.approx(5.0)
        assert d['B']['A'] == pytest.approx(5.0)

    def test_disconnected_graph(self):
        G = nx.DiGraph()
        G.add_edge('A', 'B', weight=1)
        G.add_edge('C', 'D', weight=2)
        d = johnson(G)['distances']
        assert d['A']['B'] == pytest.approx(1.0)
        assert d['C']['D'] == pytest.approx(2.0)
        assert d['A']['C'] == float('inf')
        assert d['A']['D'] == float('inf')

    def test_default_weight_one(self):
        G = nx.DiGraph()
        G.add_edge('A', 'B')
        G.add_edge('B', 'C')
        d = johnson(G)['distances']
        assert d['A']['C'] == pytest.approx(2.0)

    def test_integer_node_labels(self):
        G = nx.DiGraph()
        G.add_edge(0, 1, weight=1)
        G.add_edge(1, 2, weight=2)
        G.add_edge(0, 2, weight=10)
        d = johnson(G)['distances']
        assert d[0][2] == pytest.approx(3.0)

    def test_no_edges(self):
        G = nx.DiGraph()
        G.add_nodes_from(['A', 'B', 'C'])
        d = johnson(G)['distances']
        assert d['A']['B'] == float('inf')
        assert d['A']['A'] == pytest.approx(0.0)

    def test_linear_chain(self):
        G = nx.DiGraph()
        for i in range(5):
            G.add_edge(i, i + 1, weight=1)
        d = johnson(G)['distances']
        assert d[0][5] == pytest.approx(5.0)
        assert d[5][0] == float('inf')


# ---------------------------------------------------------------------------
# Comparison with Floyd-Warshall and Dijkstra
# ---------------------------------------------------------------------------

class TestJohnsonVsOtherAlgorithms:
    def _random_positive_graph(self, seed=7):
        import random
        rng = random.Random(seed)
        G = nx.DiGraph()
        nodes = list(range(10))
        G.add_nodes_from(nodes)
        for u in nodes:
            for v in nodes:
                if u != v and rng.random() < 0.4:
                    G.add_edge(u, v, weight=rng.randint(1, 20))
        return G

    def test_matches_floyd_warshall(self):
        from logarithma.algorithms.shortest_path.floyd_warshall import floyd_warshall
        G = self._random_positive_graph()
        j = johnson(G)['distances']
        fw = floyd_warshall(G)['distances']
        for u in G.nodes():
            for v in G.nodes():
                j_d = j[u][v]
                fw_d = fw[u][v]
                if math.isinf(j_d):
                    assert math.isinf(fw_d)
                else:
                    assert j_d == pytest.approx(fw_d, rel=1e-9)

    def test_matches_dijkstra(self):
        G = self._random_positive_graph()
        j = johnson(G)['distances']
        for src in G.nodes():
            dijk = lg.dijkstra(G, src)
            for tgt in G.nodes():
                j_d = j[src][tgt]
                dijk_d = dijk[tgt]
                if math.isinf(j_d):
                    assert math.isinf(dijk_d)
                else:
                    assert j_d == pytest.approx(dijk_d, rel=1e-9)

    def test_negative_weights_matches_floyd_warshall(self):
        from logarithma.algorithms.shortest_path.floyd_warshall import floyd_warshall
        G = nx.DiGraph()
        G.add_edge('A', 'B', weight=4)
        G.add_edge('A', 'C', weight=2)
        G.add_edge('B', 'C', weight=-3)
        G.add_edge('C', 'D', weight=1)
        G.add_edge('D', 'B', weight=2)
        j = johnson(G)['distances']
        fw = floyd_warshall(G)['distances']
        for u in G.nodes():
            for v in G.nodes():
                j_d = j[u][v]
                fw_d = fw[u][v]
                if math.isinf(j_d):
                    assert math.isinf(fw_d)
                else:
                    assert j_d == pytest.approx(fw_d, rel=1e-9)


def _parallel_edge_multigraph():
    import networkx as nx

    M = nx.MultiGraph()
    M.add_edge(0, 1, weight=5)
    M.add_edge(0, 1, weight=7)
    M.add_edge(1, 2, weight=3)
    return M  # parallel edges count with their minimum weight: 0 -> 2 = 8


def test_multigraph_uses_minimum_parallel_weight():  # fixed 2026-12-09
    import networkx as nx
    import logarithma as lg

    assert lg.johnson(_parallel_edge_multigraph())["distances"][0][1] == 5
    D = nx.MultiDiGraph()
    D.add_edge(0, 1, weight=-1)
    D.add_edge(0, 1, weight=4)  # added last: must not overwrite the minimum
    D.add_edge(1, 2, weight=2)
    assert lg.johnson(D)["distances"][0][2] == 1


def test_mixed_node_types_on_equal_distances():
    import networkx as nx
    import logarithma as lg

    G = nx.DiGraph([(0, "a", {"weight": 1}), (0, 2, {"weight": 1})])
    assert lg.johnson(G)["distances"][0] == {0: 0, "a": 1, 2: 1}


# ---------------------------------------------------------------------------
# Rust core: what the Python loop it replaced did
# ---------------------------------------------------------------------------

def test_values_types_and_order():
    G = nx.DiGraph()
    G.add_nodes_from(["d", "c", "b", "a"])
    G.add_weighted_edges_from([("a", "b", 1), ("a", "c", 1), ("c", "d", 1), ("b", "d", 1)])
    r = johnson(G)
    assert r["distances"]["a"] == {"d": 2.0, "c": 1.0, "b": 1.0, "a": 0.0}
    assert all(type(x) is float for row in r["distances"].values() for x in row.values())
    for table in r.values():
        assert list(table) == list(G)
        assert all(list(row) == list(G) for row in table.values())
    # a -> d is 2 through b and through c: b comes first in the adjacency of a
    assert r["predecessors"]["a"] == {"d": "b", "c": "a", "b": "a", "a": None}
    assert r["predecessors"]["d"] == {"d": None, "c": None, "b": None, "a": None}


@pytest.mark.parametrize("fn", [johnson, lambda G: johnson_path(G, 9, 9)])
def test_negative_cycle_names_node_and_cycle(fn):
    G = nx.DiGraph()
    G.add_weighted_edges_from([(9, 1, 1), (1, 2, 1), (2, 3, -3), (3, 1, 1)])
    with pytest.raises(NegativeCycleError) as e:
        fn(G)
    assert (e.value.source, e.value.cycle) == (2, [3, 1, 2, 3])


def test_negative_cycle_is_never_empty():  # fixed after 0.10.0
    G = nx.Graph()
    G.add_weighted_edges_from([(0, 1, 14), (1, 2, 14), (1, 3, 10), (2, 3, -6)])
    with pytest.raises(NegativeCycleError) as e:
        johnson(G)
    assert sorted(set(e.value.cycle)) == [2, 3]
    found = 0
    for seed in range(1500):
        rnd = random.Random(seed)
        G = nx.gnp_random_graph(rnd.randint(2, 7), rnd.random(), seed=seed, directed=rnd.random() < 0.7)
        for _, _, data in G.edges(data=True):
            data["weight"] = rnd.randint(-4, 15)
        if nx.negative_edge_cycle(G):
            found += 1
            with pytest.raises(NegativeCycleError) as e:
                johnson(G)
            cycle = e.value.cycle
            assert cycle[0] == cycle[-1] and nx.path_weight(G, cycle, "weight") < 0
    assert found > 300


def test_negative_self_loop_and_undirected_edge():
    G = nx.DiGraph()
    G.add_edge(0, 0, weight=-1)
    with pytest.raises(NegativeCycleError) as e:
        johnson(G)
    assert e.value.cycle == [0, 0]
    with pytest.raises(NegativeCycleError):
        johnson(nx.Graph([(0, 1, {"weight": -1})]))


def test_weights_are_whatever_float_takes():
    G = nx.DiGraph()
    G.add_weighted_edges_from([(0, 1, "3"), (1, 2, True), (0, 2, float("nan")), (2, 3, float("inf"))])
    assert johnson(G)["distances"][0] == {0: 0.0, 1: 3.0, 2: 4.0, 3: math.inf}
    G.add_edge(0, 1, weight=None)
    with pytest.raises(TypeError):
        johnson(G)


def test_path_with_unknown_nodes_is_empty():
    G = make_directed()
    assert johnson_path(G, "A", "nope") == johnson_path(G, "nope", "A") == []


def test_path_when_rounding_loses_small_weights():
    # 1 + 1e17 - 1e17 is 0: Floyd-Warshall's predecessors form a cycle here, Johnson's cannot
    G = nx.DiGraph()
    G.add_weighted_edges_from([("s", "a", 1), ("a", "b", 1e17), ("b", "a", -1e17)])
    assert johnson_path(G, "s", "a") == ["s", "a"]


@pytest.mark.parametrize("negative", [False, True])
def test_parallel_batches_match_dijkstra(negative):
    # 150 nodes: three batches of sources, each large enough for several threads
    G = nx.gnm_random_graph(150, 900, seed=3, directed=True)
    shift = {v: (v * 37) % 50 if negative else 0 for v in G}
    for u, v, data in G.edges(data=True):
        data["w0"] = (u * 7 + v * 13) % 20
        data["weight"] = data["w0"] + shift[u] - shift[v]
    r = johnson(G)
    for s in G:
        want = nx.single_source_dijkstra_path_length(G, s, weight="w0", backend="networkx")
        assert r["distances"][s] == {v: want[v] + shift[s] - shift[v] if v in want else math.inf for v in G}
        path = reconstruct_path(r["predecessors"], s, 149)
        assert path == johnson_path(G, s, 149)
        if path:
            assert nx.path_weight(G, path, "weight") == r["distances"][s][149]


def test_results_hold_the_graphs_own_node_objects():
    G = nx.DiGraph()
    G.add_nodes_from([0, 1, 2])
    G.add_edge(0, 1.0, weight=1)  # node 1, spelled as a float
    G.add_edge(1, 2, weight=1)
    assert type(johnson(G)["predecessors"][0][2]) is int


# Sums of finite weights beyond the range of a float (fixed after 0.10.0)

_BIG = 1e308


def _weighted(*edges):
    G = nx.DiGraph()
    G.add_weighted_edges_from(edges)
    return G


@pytest.mark.parametrize("fn", [johnson, lambda G: johnson_path(G, 0, 1)])
def test_negative_cycle_of_huge_weights(fn):
    with pytest.raises(NegativeCycleError) as e:
        fn(_weighted((0, 1, 1), (1, 2, -_BIG), (2, 1, -_BIG)))
    assert sorted(set(e.value.cycle)) == [1, 2]


def test_huge_weights_without_negative_cycle():
    G = _weighted((0, 1, -_BIG), (1, 2, -_BIG), (2, 3, _BIG / 8), (0, 4, _BIG), (4, 5, _BIG), (5, 6, -_BIG))
    G.add_node(7)
    r = johnson(G)
    inf = math.inf
    assert r["distances"][0] == {0: 0, 1: -_BIG, 2: -inf, 3: -inf, 4: _BIG, 5: inf, 6: _BIG, 7: inf}
    assert r["predecessors"][0] == {0: None, 1: 0, 2: 1, 3: 2, 4: 0, 5: 4, 6: 5, 7: None}
    assert r["distances"][2][3] == pytest.approx(_BIG / 8)
    assert all(r["distances"][v][v] == 0 for v in G)
    assert johnson_path(G, 0, 5) == [0, 4, 5]
    assert johnson_path(G, 0, 7) == []


def test_huge_weights_match_exact_arithmetic():
    """Weights k * 2**1020: every sum is exact, so integers give the right answer."""
    unit = 2.0 ** 1020
    cycles = overflows = 0
    for seed in range(1000):
        rnd = random.Random(seed)
        n = rnd.randint(2, 7)
        low = rnd.choice([-15, -4, 0])
        directed = rnd.random() < 0.7
        exact = nx.gnp_random_graph(n, rnd.random(), seed=seed, directed=directed)
        for _, _, data in exact.edges(data=True):
            data["weight"] = rnd.randint(low, 15)
        G = nx.DiGraph() if directed else nx.Graph()
        G.add_nodes_from(exact)
        G.add_weighted_edges_from((u, v, w * unit) for u, v, w in exact.edges(data="weight"))
        if nx.negative_edge_cycle(exact):
            cycles += 1
            with pytest.raises(NegativeCycleError) as e:
                johnson(G)
            cycle = e.value.cycle
            assert sum(exact[u][v]["weight"] for u, v in zip(cycle, cycle[1:])) < 0
            continue
        r = johnson(G)
        for s in exact:
            want = nx.single_source_bellman_ford_path_length(exact, s)
            for v in exact:
                d = want.get(v)
                path = reconstruct_path(r["predecessors"], s, v)
                assert path == johnson_path(G, s, v)
                if d is None:
                    assert (r["distances"][s][v], path) == (math.inf, [])
                    continue
                in_range = abs(d) < 16
                overflows += not in_range
                assert r["distances"][s][v] == (d * unit if in_range else d * math.inf)
                assert (path[0], path[-1]) == (s, v)
                assert sum(exact[a][b]["weight"] for a, b in zip(path, path[1:])) == d
    assert cycles > 100 and overflows > 100


def test_weights_just_below_the_wide_path():
    """The largest weights still solved in plain floats (``may_overflow`` in johnson.rs)
    must not overflow: scaling them down by a power of two changes nothing."""
    down = 2.0 ** -400
    cycles = 0
    for seed in range(300):
        rnd = random.Random(seed)
        n = rnd.randint(2, 12)
        # a chain of negative edges, some edges back and some forward
        edges = {(v, v + 1): -1.0 for v in range(n - 1)}
        for _ in range(rnd.randint(0, 2 * n)):
            u, v = rnd.sample(range(n), 2)
            edges[u, v] = rnd.uniform(-1, 0) if u < v else rnd.uniform(0, 1) * rnd.choice([1, v - u, u - v]) / n
        largest = sys.float_info.max / (4 * (n + 1) * (n + 1 + len(edges))) * 0.999
        outcomes = []
        for scale in (1.0, down):
            G = _weighted(*((u, v, w * largest * scale) for (u, v), w in edges.items()))
            try:
                r = johnson(G)
                rows = {u: {v: d * down / scale for v, d in row.items()} for u, row in r["distances"].items()}
                outcomes.append((rows, r["predecessors"]))
            except NegativeCycleError as e:
                outcomes.append((e.source, e.cycle))
        cycles += not isinstance(outcomes[0][0], dict)
        assert outcomes[0] == outcomes[1]
    assert 30 < cycles < 270
