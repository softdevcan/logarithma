"""
Unit tests for Dijkstra algorithm
"""

import pytest
import networkx as nx
from logarithma.algorithms.shortest_path import dijkstra, dijkstra_with_path


class TestDijkstra:
    """Test cases for Dijkstra algorithm"""

    def test_basic_dijkstra(self):
        """Test basic Dijkstra functionality"""
        # Create simple graph
        G = nx.Graph()
        G.add_edge('A', 'B', weight=4)
        G.add_edge('A', 'C', weight=2)
        G.add_edge('B', 'C', weight=1)

        # Run Dijkstra
        result = dijkstra(G, 'A')

        # Verify results
        assert result['A'] == 0
        assert result['C'] == 2
        assert result['B'] == 3

    def test_dijkstra_with_path(self):
        """Test Dijkstra with path reconstruction"""
        G = nx.Graph()
        G.add_edge('A', 'B', weight=4)
        G.add_edge('A', 'C', weight=2)
        G.add_edge('B', 'C', weight=1)

        result = dijkstra_with_path(G, 'A')

        # Check distances
        assert result['distances']['A'] == 0
        assert result['distances']['C'] == 2
        assert result['distances']['B'] == 3

        # Check paths
        assert result['paths']['A'] == ['A']
        assert result['paths']['C'] == ['A', 'C']
        assert result['paths']['B'] == ['A', 'C', 'B']
    
    def test_directed_graph(self):
        """Test Dijkstra on directed graph"""
        DG = nx.DiGraph()
        DG.add_edge('A', 'B', weight=1)
        DG.add_edge('B', 'C', weight=2)
        DG.add_edge('A', 'C', weight=5)
        
        result = dijkstra(DG, 'A')
        
        assert result['A'] == 0
        assert result['B'] == 1
        assert result['C'] == 3
    
    def test_disconnected_graph(self):
        """Test with disconnected components"""
        G = nx.Graph()
        G.add_edge('A', 'B', weight=1)
        G.add_edge('C', 'D', weight=1)
        
        result = dijkstra(G, 'A')
        
        assert result['A'] == 0
        assert result['B'] == 1
        # v0.8: unreachable nodes are omitted, as in NetworkX
        assert 'C' not in result and 'D' not in result
    
    def test_single_node(self):
        """Test with single node graph"""
        G = nx.Graph()
        G.add_node('A')
        
        result = dijkstra(G, 'A')
        
        assert result['A'] == 0
    
    def test_no_weights(self):
        """Test with unweighted graph (default weight=1)"""
        G = nx.Graph()
        G.add_edge('A', 'B')
        G.add_edge('B', 'C')
        G.add_edge('A', 'C')
        
        result = dijkstra(G, 'A')
        
        assert result['A'] == 0
        assert result['B'] == 1
        assert result['C'] == 1
    
    def test_integer_nodes(self):
        """Test with integer node labels"""
        G = nx.Graph()
        G.add_edge(1, 2, weight=5)
        G.add_edge(2, 3, weight=3)
        G.add_edge(1, 3, weight=10)
        
        result = dijkstra(G, 1)
        
        assert result[1] == 0
        assert result[2] == 5
        assert result[3] == 8
    
    def test_source_not_in_graph(self):
        """Test error handling for invalid source"""
        G = nx.Graph()
        G.add_edge('A', 'B', weight=1)
        
        with pytest.raises(ValueError, match="Source vertex 'Z' not found"):
            dijkstra(G, 'Z')
    
    def test_empty_graph(self):
        """Test error handling for empty graph"""
        G = nx.Graph()
        
        with pytest.raises(ValueError, match="graph is empty"):
            dijkstra(G, 'A')
    
    def test_negative_weight(self):
        """Test error handling for negative weights"""
        G = nx.Graph()
        G.add_edge('A', 'B', weight=-1)
        
        with pytest.raises(ValueError, match="Negative edge weight"):
            dijkstra(G, 'A')


class TestDijkstraWithPath:
    """Test cases for Dijkstra with path reconstruction"""
    
    def test_path_to_target(self):
        """Test path reconstruction to specific target"""
        G = nx.Graph()
        G.add_edge('A', 'B', weight=1)
        G.add_edge('B', 'C', weight=1)
        G.add_edge('A', 'D', weight=5)
        G.add_edge('D', 'C', weight=1)
        
        result = dijkstra_with_path(G, 'A', 'C')
        
        assert result['distances']['C'] == 2
        assert result['paths']['C'] == ['A', 'B', 'C']
    
    def test_unreachable_node(self):
        """Test path to unreachable node"""
        G = nx.Graph()
        G.add_edge('A', 'B', weight=1)
        G.add_node('C')
        
        result = dijkstra_with_path(G, 'A')
        
        # v0.8: unreachable nodes are omitted, as in NetworkX
        assert 'C' not in result['distances'] and 'C' not in result['paths']
        assert dijkstra_with_path(G, 'A', 'C')['paths'] == {'C': []}
    
    def test_target_not_in_graph(self):
        """Test error handling for invalid target"""
        G = nx.Graph()
        G.add_edge('A', 'B', weight=1)
        
        with pytest.raises(ValueError, match="Target vertex 'Z' not found"):
            dijkstra_with_path(G, 'A', 'Z')
    
    def test_directed_graph_path(self):
        """Test path reconstruction in directed graph"""
        DG = nx.DiGraph()
        DG.add_edge('A', 'B', weight=1)
        DG.add_edge('B', 'C', weight=1)
        # No edge from C back to A
        
        result = dijkstra_with_path(DG, 'A', 'C')
        
        assert result['paths']['C'] == ['A', 'B', 'C']
        
    def test_self_loop(self):
        """Test handling of self-loops"""
        G = nx.Graph()
        G.add_edge('A', 'A', weight=1)  # Self-loop
        G.add_edge('A', 'B', weight=2)
        
        result = dijkstra_with_path(G, 'A')
        
        # Should find shortest path without using self-loop
        assert result['distances']['A'] == 0
        assert result['distances']['B'] == 2


# -- regressions fixed by the Rust core (v0.8); were strict-xfail in test_known_bugs.py --

import logarithma as lg  # noqa: E402
from logarithma import GraphError  # noqa: E402


def test_dijkstra_with_path_target_zero():
    G = nx.DiGraph([(1, 0), (0, 2)])
    assert set(lg.dijkstra_with_path(G, 1, target=0)["paths"]) == {0}


def test_dijkstra_mixed_node_types():
    G = nx.Graph()
    G.add_edge("a", 1, weight=1)
    G.add_edge("a", (2, 3), weight=1)
    assert lg.dijkstra(G, "a") == {"a": 0, 1: 1, (2, 3): 1}


def test_multigraph_not_silently_wrong():
    G = nx.MultiDiGraph()
    G.add_edge(0, 1, weight=5)
    G.add_edge(0, 1, weight=7)
    try:
        d = lg.dijkstra(G, 0)
    except GraphError:
        return  # rejecting multigraphs explicitly is also a fix
    assert d[1] == 5


# -- dijkstra_batch, weight= / cutoff= (v0.8) --

import math  # noqa: E402

from logarithma import NodeNotFoundError, UnsupportedInputError  # noqa: E402
import importlib  # noqa: E402

dijkstra_module = importlib.import_module("logarithma.algorithms.shortest_path.dijkstra")


def _random_digraph(seed=3, n=60, m=240):
    G = nx.gnm_random_graph(n, m, seed=seed, directed=True)
    for i, (u, v) in enumerate(G.edges()):
        G[u][v]["weight"] = (i * 7919) % 13 + 0.5
    return G


@pytest.mark.parametrize("chunk", [1, 7, 64])
def test_dijkstra_batch_equals_single_runs_across_chunks(monkeypatch, chunk):
    monkeypatch.setattr(dijkstra_module, "BATCH_CHUNK", chunk)
    G = _random_digraph()
    sources = list(G)[:20]
    out = lg.dijkstra_batch(G, sources)
    assert list(out) == sources
    for s in sources:
        assert list(out[s].items()) == list(lg.dijkstra(G, s).items())


def test_dijkstra_batch_on_lg_graph_with_cutoff_and_errors():
    G = _random_digraph()
    g = lg.Graph(G)
    out = lg.dijkstra_batch(g, [0, 1], cutoff=3)
    assert out[0] == nx.single_source_dijkstra_path_length(G, 0, cutoff=3)
    with pytest.raises(NodeNotFoundError):
        lg.dijkstra_batch(g, [0, "missing"])
    assert lg.dijkstra_batch(g, []) == {}


def test_weight_attribute_and_compiled_graph_mismatch():
    G = nx.DiGraph()
    G.add_edge("a", "b", cost=1, weight=10)
    G.add_edge("a", "c", cost=5, weight=1)
    G.add_edge("c", "b", cost=1, weight=1)
    assert lg.dijkstra(G, "a", weight="cost") == {"a": 0.0, "b": 1.0, "c": 5.0}
    with pytest.raises(UnsupportedInputError):
        lg.dijkstra(lg.Graph(G), "a", weight="cost")  # compiled with weight="weight"


def test_cutoff_huge_int_and_non_number():
    G = nx.path_graph(4)
    assert lg.dijkstra(G, 0, cutoff=10**400) == lg.dijkstra(G, 0)
    with pytest.raises(UnsupportedInputError):
        lg.dijkstra(G, 0, cutoff="x")


def test_cutoff_boundary_matches_networkx():
    G = nx.path_graph(5)
    assert lg.dijkstra(G, 0, cutoff=2) == nx.single_source_dijkstra_path_length(G, 0, cutoff=2)
    assert math.isclose(max(lg.dijkstra(G, 0, cutoff=2).values()), 2.0)


def test_big_int_weight_rejected():
    G = nx.DiGraph([(0, 1, {"weight": 2**53 + 1})])
    with pytest.raises(lg.InvalidWeightError):
        lg.dijkstra(G, 0)
    assert lg.dijkstra(nx.DiGraph([(0, 1, {"weight": 2**53})]), 0)[1] == float(2**53)
