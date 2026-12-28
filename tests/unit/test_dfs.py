"""Unit tests for the DFS family: dfs, dfs_path, detect_cycle.

Order and reachability are also swept against NetworkX in tests/oracle.py
(checks dfs[recursive], dfs[iterative], dfs_path, detect_cycle).
"""

import networkx as nx
import pytest

import logarithma as lg
from logarithma.algorithms.exceptions import (
    EmptyGraphError,
    InvalidModeError,
    NodeNotFoundError,
)

LONG = 5000  # past Python's default recursion limit of 1000


@pytest.fixture
def tree():
    G = nx.Graph()
    G.add_edges_from([("A", "B"), ("B", "C"), ("A", "D")])
    return G


class TestDfs:
    @pytest.mark.parametrize("mode", ["recursive", "iterative"])
    def test_order_matches_networkx(self, tree, mode):
        assert lg.dfs(tree, "A", mode=mode) == list(nx.dfs_preorder_nodes(tree, "A"))

    def test_single_node(self):
        G = nx.Graph()
        G.add_node(0)
        assert lg.dfs(G, 0) == [0]

    @pytest.mark.parametrize("mode", ["recursive", "iterative"])
    def test_long_path_does_not_recurse(self, mode):
        G = nx.path_graph(LONG, create_using=nx.DiGraph)
        assert lg.dfs(G, 0, mode=mode) == list(range(LONG))

    def test_invalid_mode(self, tree):
        with pytest.raises(InvalidModeError):
            lg.dfs(tree, "A", mode="bfs")

    def test_missing_source(self, tree):
        with pytest.raises(NodeNotFoundError):
            lg.dfs(tree, "Z")

    def test_empty_graph(self):
        with pytest.raises(EmptyGraphError):
            lg.dfs(nx.Graph(), 0)


class TestDfsPath:
    def test_path(self, tree):
        assert lg.dfs_path(tree, "A", "C") == ["A", "B", "C"]

    def test_source_is_target(self, tree):
        assert lg.dfs_path(tree, "A", "A") == ["A"]

    def test_unreachable(self):
        G = nx.DiGraph([(0, 1)])
        G.add_node(2)
        assert lg.dfs_path(G, 0, 2) is None
        assert lg.dfs_path(G, 1, 0) is None

    def test_node_zero_target(self):
        G = nx.DiGraph([(1, 0)])
        assert lg.dfs_path(G, 1, 0) == [1, 0]

    def test_long_path_does_not_recurse(self):
        G = nx.path_graph(LONG, create_using=nx.DiGraph)
        assert lg.dfs_path(G, 0, LONG - 1) == list(range(LONG))

    def test_missing_target(self, tree):
        with pytest.raises(NodeNotFoundError):
            lg.dfs_path(tree, "A", "Z")


class TestDetectCycle:
    def test_empty(self):
        assert lg.detect_cycle(nx.Graph()) == (False, None)

    def test_tree_has_no_cycle(self, tree):
        assert lg.detect_cycle(tree) == (False, None)

    def test_directed_cycle(self):
        G = nx.DiGraph([("A", "B"), ("B", "C"), ("C", "A")])
        assert lg.detect_cycle(G) == (True, ["A", "B", "C", "A"])

    def test_directed_dag(self):
        G = nx.DiGraph([(0, 1), (0, 2), (1, 2)])
        assert lg.detect_cycle(G) == (False, None)

    def test_two_way_directed_edge_is_a_cycle(self):
        assert lg.detect_cycle(nx.DiGraph([(0, 1), (1, 0)])) == (True, [0, 1, 0])

    def test_undirected_triangle(self):
        has, cycle = lg.detect_cycle(nx.cycle_graph(3))
        assert has and cycle[0] == cycle[-1] and sorted(cycle[:-1]) == [0, 1, 2]

    @pytest.mark.parametrize("cls", [nx.Graph, nx.DiGraph])
    def test_self_loop(self, cls):
        G = cls()
        G.add_edge(0, 1)
        G.add_edge(1, 1)
        assert lg.detect_cycle(G) == (True, [1, 1])

    @pytest.mark.parametrize("cls", [nx.MultiGraph, nx.MultiDiGraph])
    def test_multigraph_self_loop(self, cls):
        assert lg.detect_cycle(cls([(0, 1), (1, 1)])) == (True, [1, 1])

    def test_nan_node_is_not_a_cycle(self):
        assert lg.detect_cycle(nx.Graph([(float("nan"), 1)])) == (False, None)

    def test_multigraph_parallel_edges_are_a_cycle(self):
        G = nx.MultiGraph([(0, 1), (0, 1)])
        assert lg.detect_cycle(G) == (True, [0, 1, 0])

    def test_multigraph_single_edges_are_not(self):
        assert lg.detect_cycle(nx.MultiGraph([(0, 1), (1, 2)])) == (False, None)

    def test_multidigraph_parallel_edges_are_not(self):
        assert lg.detect_cycle(nx.MultiDiGraph([(0, 1), (0, 1)])) == (False, None)

    @pytest.mark.parametrize("cls", [nx.Graph, nx.DiGraph])
    def test_long_cycle_does_not_recurse(self, cls):
        G = nx.cycle_graph(LONG, create_using=cls)
        has, cycle = lg.detect_cycle(G)
        assert has and len(cycle) == LONG + 1 and cycle[0] == cycle[-1]

    @pytest.mark.parametrize("cls", [nx.Graph, nx.DiGraph])
    def test_long_path_has_no_cycle(self, cls):
        assert lg.detect_cycle(nx.path_graph(LONG, create_using=cls)) == (False, None)
