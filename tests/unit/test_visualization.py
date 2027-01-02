"""
Unit tests for visualization module
"""

import pytest
import networkx as nx
from logarithma.utils import generate_random_graph


class TestGraphPlotter:
    """Test graph plotting functions"""
    
    def test_plot_graph_import(self):
        """Test that plot_graph can be imported"""
        try:
            from logarithma.visualization import plot_graph
            assert plot_graph is not None
        except ImportError:
            pytest.skip("matplotlib not installed")
    
    def test_plot_shortest_path_import(self):
        """Test that plot_shortest_path can be imported"""
        try:
            from logarithma.visualization import plot_shortest_path
            assert plot_shortest_path is not None
        except ImportError:
            pytest.skip("matplotlib not installed")
    
    def test_plot_traversal_import(self):
        """Test that plot_traversal can be imported"""
        try:
            from logarithma.visualization import plot_traversal
            assert plot_traversal is not None
        except ImportError:
            pytest.skip("matplotlib not installed")
    
    def test_plot_graph_interactive_import(self):
        """Test that plot_graph_interactive can be imported"""
        try:
            from logarithma.visualization import plot_graph_interactive
            assert plot_graph_interactive is not None
        except ImportError:
            pytest.skip("plotly not installed")
    
    def test_invalid_layout(self):
        """Test that invalid layout raises ValueError"""
        try:
            from logarithma.visualization import plot_graph
            import matplotlib
            matplotlib.use('Agg')  # Non-interactive backend
            
            G = nx.karate_club_graph()
            with pytest.raises(ValueError, match="Unknown layout"):
                plot_graph(G, layout="invalid_layout")
        except ImportError:
            pytest.skip("matplotlib not installed")


class TestAlgorithmViz:
    """Test algorithm visualization functions"""
    
    def test_plot_algorithm_comparison_import(self):
        """Test that plot_algorithm_comparison can be imported"""
        try:
            from logarithma.visualization import plot_algorithm_comparison
            assert plot_algorithm_comparison is not None
        except ImportError:
            pytest.skip("matplotlib not installed")
    
    def test_plot_complexity_analysis_import(self):
        """Test that plot_complexity_analysis can be imported"""
        try:
            from logarithma.visualization import plot_complexity_analysis
            assert plot_complexity_analysis is not None
        except ImportError:
            pytest.skip("matplotlib not installed")
    
    def test_plot_path_comparison_import(self):
        """Test that plot_path_comparison can be imported"""
        try:
            from logarithma.visualization import plot_path_comparison
            assert plot_path_comparison is not None
        except ImportError:
            pytest.skip("matplotlib not installed")
    
    def test_plot_degree_distribution_import(self):
        """Test that plot_degree_distribution can be imported"""
        try:
            from logarithma.visualization import plot_degree_distribution
            assert plot_degree_distribution is not None
        except ImportError:
            pytest.skip("matplotlib not installed")
    
    def test_plot_graph_metrics_import(self):
        """Test that plot_graph_metrics can be imported"""
        try:
            from logarithma.visualization import plot_graph_metrics
            assert plot_graph_metrics is not None
        except ImportError:
            pytest.skip("matplotlib not installed")


class TestVisualizationModule:
    """Test visualization module structure"""
    
    def test_module_import(self):
        """Test that visualization module can be imported"""
        import logarithma.visualization
        assert logarithma.visualization is not None
    
    def test_all_exports(self):
        """Test that expected functions can be imported"""
        import logarithma.visualization as viz
        
        expected_functions = [
            'plot_graph',
            'plot_shortest_path',
            'plot_traversal',
            'plot_graph_interactive',
            'plot_distance_heatmap',
            'plot_algorithm_comparison',
            'plot_complexity_analysis',
            'plot_path_comparison',
            'plot_degree_distribution',
            'plot_graph_metrics',
        ]
        
        for func in expected_functions:
            assert hasattr(viz, func), f"{func} not available in visualization module"


# ---------------------------------------------------------------------------
# Plots that read algorithm internals or results edge by edge (v1.0)
# ---------------------------------------------------------------------------

def _labels(fig):
    return {t.get_text() for ax in fig.axes for t in ax.texts}


def test_kruskal_steps_with_mixed_nodes_and_ties():
    pytest.importorskip("matplotlib").use("Agg")
    import matplotlib.pyplot as plt

    from logarithma.visualization import plot_kruskal_steps

    G = nx.Graph()
    G.add_edge(1, "a", weight=2)
    G.add_edge("a", 3, weight=2)
    G.add_edge(1, 3, weight=2)
    fig = plot_kruskal_steps(G)
    titles = [ax.get_title() for ax in fig.axes if ax.get_visible()]
    assert titles == ["Step 1: Add (1–a, w=2)", "Step 2: Add (1–3, w=2)"]
    plot_kruskal_steps(nx.empty_graph(2))  # no step to show
    G[1]["a"]["weight"] = 123
    G[1][3]["weight"] = 123
    assert "w=123)" in plot_kruskal_steps(G).axes[1].get_title()  # not 1.2e+02
    plt.close("all")


def test_undirected_flow_against_edge_order_is_drawn():
    pytest.importorskip("matplotlib").use("Agg")
    import matplotlib.pyplot as plt

    from logarithma import max_flow
    from logarithma.visualization import plot_flow_network, plot_flow_paths

    G = nx.Graph()
    G.add_edge("A", "S", capacity=5)
    G.add_edge("A", "T", capacity=7)
    result = max_flow(G, "S", "T")
    for fig in (plot_flow_network(G, result, "S", "T"), plot_flow_paths(G, result, "S", "T")):
        assert {"5/5", "5/7"} <= _labels(fig)
    plt.close("all")


def test_plots_with_labels_that_do_not_compare(monkeypatch):
    pytest.importorskip("matplotlib").use("Agg")
    import matplotlib.pyplot as plt

    from logarithma import dijkstra
    from logarithma.visualization import plot_distance_heatmap, plot_mst, plot_mst_comparison

    monkeypatch.setattr(plt, "show", lambda: None)
    G = nx.Graph()
    G.add_weighted_edges_from([(1, "a", 2), ("a", (2, 3), 2), (1, (2, 3), 3)])
    plot_mst(G)
    plot_mst_comparison(G)
    plot_distance_heatmap(dijkstra(G, 1))
    assert [t.get_text() for t in plt.gca().get_xticklabels()] == ["1", "a", "(2, 3)"]
    plt.close("all")
