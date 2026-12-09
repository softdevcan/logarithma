"""Unit tests for bfs_path."""

import networkx as nx

import logarithma as lg


def test_bfs_path_target_zero():  # fixed 2026-12-09: node 0 is a valid target
    G = nx.DiGraph([(1, 0), (0, 2)])
    result = lg.bfs_path(G, 1, target=0)
    assert result["paths"] == {0: [1, 0]}
    assert 2 not in result["distances"]  # stops once the target is dequeued
