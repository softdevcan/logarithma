"""Unit tests for bfs_path."""

import networkx as nx

import logarithma as lg


def test_bfs_path_target_zero():  # fixed 2026-12-09: node 0 is a valid target
    G = nx.DiGraph([(1, 0), (0, 2)])
    result = lg.bfs_path(G, 1, target=0)
    assert result["paths"] == {0: [1, 0]}
    assert 2 not in result["distances"]  # stops once the target is dequeued


def test_bfs_order_and_target():
    G = nx.DiGraph([("s", "a"), ("s", "b"), ("a", "c"), ("b", "c"), ("c", "d")])
    assert list(lg.bfs(G, "s").items()) == [("s", 0), ("a", 1), ("b", 1), ("c", 2), ("d", 3)]
    r = lg.bfs_path(G, "s", "b")  # stops at b: a's neighbour c is known, d is not
    assert r == {"distances": {"s": 0, "a": 1, "b": 1, "c": 2}, "paths": {"b": ["s", "b"]}}
    assert lg.bfs_path(G, "s")["paths"] == nx.single_source_shortest_path(G, "s")
    G.add_node("x")
    assert lg.bfs_path(G, "s", "x")["paths"] == {"x": []}


def test_walks_read_views_and_survive_a_graph_that_changes():
    G = nx.path_graph(6)
    view = nx.subgraph_view(G, filter_node=lambda v: v != 3)
    assert lg.bfs(view, 0) == {0: 0, 1: 1, 2: 2}
    assert lg.dfs(view, 5) == [5, 4]

    class Node:  # hashing it adds a node to the graph being walked
        def __hash__(self):
            H.add_node(object())
            return 7

    H = nx.DiGraph()
    node = Node()
    H.add_edge(0, node)
    H.add_edge(node, 2)
    assert list(lg.bfs(H, 0)) == [0, node, 2] == lg.dfs(H, 0)
