"""
PROTOTYPE benchmark — throwaway.  Question: for SSSP on a *NetworkX graph*, does a
Rust core beat NetworkX, scipy, rustworkx and igraph once nx->native conversion
and nx-compatible ({node: dist}) output are counted?

    .venv/Scripts/python.exe bench.py            # all graphs
    .venv/Scripts/python.exe bench.py --quick    # small graphs only

Every library starts from the same nx.DiGraph.  Times are best-of-R, in ms.
  conv     nx graph -> library's native structure
  kernel   one single-source query on the native structure
  e2e      what an nx-backend user pays for ONE call: conv + kernel + {node: dist}
  cached   repeated query on an already-converted graph (nx backends cache conversions)
  multi64  64 sources (lg_spike: rayon threads; others: their own batch API)
"""

import argparse
import json
import math
import platform
import random
import time

import igraph as ig
import networkx as nx
import numpy as np
import rustworkx as rx
import scipy
from scipy.sparse.csgraph import dijkstra as sp_dijkstra

import lg_spike

R = 3


def best(fn, r=R):
    ts, out = [], None
    for _ in range(r):
        t = time.perf_counter()
        out = fn()
        ts.append(time.perf_counter() - t)
    return min(ts) * 1000, out


def random_graph(n, deg=4, seed=1):
    g = nx.gnm_random_graph(n, deg * n, seed=seed, directed=True)
    rnd = random.Random(seed)
    for u, v, d in g.edges(data=True):
        d["weight"] = rnd.random()
    return g


def grid_graph(side, seed=1):
    """Road-network-like: 2D grid, both directions, positive weights."""
    rnd = random.Random(seed)
    g = nx.DiGraph()
    for (u, v) in nx.grid_2d_graph(side, side).edges():
        w = rnd.uniform(1, 10)
        g.add_edge(u, v, weight=w)
        g.add_edge(v, u, weight=w * rnd.uniform(0.9, 1.1))
    return nx.convert_node_labels_to_integers(g)


def csr_python(g):
    nodes = list(g)
    idx = {v: i for i, v in enumerate(nodes)}
    indptr = [0]
    indices, ws = [], []
    for u, nbrs in g._adj.items():
        for v, d in nbrs.items():
            indices.append(idx[v])
            ws.append(d.get("weight", 1.0))
        indptr.append(len(indices))
    return nodes, np.array(indptr, np.int64), np.array(indices, np.int64), np.array(ws, np.float64)


def edge_list(g):
    idx = {v: i for i, v in enumerate(g)}
    return [(idx[u], idx[v], d.get("weight", 1.0)) for u, v, d in g.edges(data=True)]


def to_rx(g):
    rg = rx.PyDiGraph()
    rg.add_nodes_from(list(g))
    rg.add_edges_from(edge_list(g))
    return rg


def to_ig(g):
    el = edge_list(g)
    ig_g = ig.Graph(n=len(g), edges=[(u, v) for u, v, _ in el], directed=True)
    ig_g.es["weight"] = [w for _, _, w in el]
    return ig_g


def run(name, g, quick):
    n, m = g.number_of_nodes(), g.number_of_edges()
    s = 0
    sources = random.Random(7).sample(range(n), min(64, n))
    res = {"graph": name, "n": n, "m": m}

    t, ref = best(lambda: nx.single_source_dijkstra_path_length(g, s))
    res["nx"] = {"e2e": t, "cached": t}
    t_nx_multi, _ = best(lambda: [nx.single_source_dijkstra_path_length(g, x) for x in sources], r=1)
    res["nx"]["multi64"] = t_nx_multi

    # --- lg_spike (Rust) ---
    t_conv_py, _ = best(lambda: csr_python(g))
    t_conv, (nodes, ip, ix, w) = best(lambda: lg_spike.csr_from_nx(g._adj, "weight", 1.0))
    t_k, dist = best(lambda: lg_spike.dijkstra(ip, ix, w, s))
    t_dict, out = best(lambda: lg_spike.dist_to_dict(nodes, dist))
    t_multi, _ = best(lambda: lg_spike.dijkstra_multi(ip, ix, w, sources))
    err = max(abs(out[k] - ref[k]) for k in ref)
    assert set(out) == set(ref) and err < 1e-9, f"lg_spike wrong on {name}: err={err}"
    res["lg_spike"] = {"conv": t_conv, "conv_pyloop": t_conv_py, "kernel": t_k, "to_dict": t_dict,
                       "e2e": t_conv + t_k + t_dict, "cached": t_k + t_dict, "multi64": t_multi}

    # --- scipy ---
    t_conv, A = best(lambda: nx.to_scipy_sparse_array(g, weight="weight", format="csr"))
    t_k, d = best(lambda: sp_dijkstra(A, indices=s))
    t_multi, _ = best(lambda: sp_dijkstra(A, indices=sources))
    order = list(g)
    t_dict, _ = best(lambda: {order[i]: x for i, x in enumerate(d.tolist()) if x != math.inf})
    res["scipy"] = {"conv": t_conv, "kernel": t_k, "e2e": t_conv + t_k + t_dict,
                    "cached": t_k + t_dict, "multi64": t_multi}

    # --- rustworkx (cost fn = Python callback per edge, inherent to its API) ---
    t_conv, rg = best(lambda: to_rx(g))
    t_k, d = best(lambda: rx.digraph_dijkstra_shortest_path_lengths(rg, s, edge_cost_fn=float))
    t_multi, _ = best(lambda: [rx.digraph_dijkstra_shortest_path_lengths(rg, x, edge_cost_fn=float) for x in sources], r=1)
    t_dict, _ = best(lambda: {rg[i]: x for i, x in d.items()})
    res["rustworkx"] = {"conv": t_conv, "kernel": t_k, "e2e": t_conv + t_k + t_dict,
                        "cached": t_k + t_dict, "multi64": t_multi}

    # --- igraph ---
    t_conv, gg = best(lambda: to_ig(g))
    t_k, d = best(lambda: gg.distances(source=s, weights="weight"))
    t_multi, _ = best(lambda: gg.distances(source=sources, weights="weight"))
    t_dict, _ = best(lambda: {order[i]: x for i, x in enumerate(d[0]) if x != math.inf})
    res["igraph"] = {"conv": t_conv, "kernel": t_k, "e2e": t_conv + t_k + t_dict,
                     "cached": t_k + t_dict, "multi64": t_multi}
    return res


def show(r):
    print(f"\n== {r['graph']}  n={r['n']:,}  m={r['m']:,}   (ms; x = speedup vs nx, >1 is faster)")
    nx_ = r["nx"]
    print(f"{'lib':10s} {'conv':>9s} {'kernel':>9s} {'e2e':>9s} {'x':>6s} {'cached':>9s} {'x':>6s} {'multi64':>9s} {'x':>6s}")
    for lib in ["nx", "lg_spike", "scipy", "rustworkx", "igraph"]:
        x = r[lib]
        f = lambda k: f"{x[k]:9.2f}" if k in x else f"{'-':>9s}"
        sp = lambda k: f"{nx_[k] / x[k]:6.1f}" if k in x else f"{'':6s}"
        print(f"{lib:10s} {f('conv')} {f('kernel')} {f('e2e')} {sp('e2e')} {f('cached')} {sp('cached')} {f('multi64')} {sp('multi64')}")
    lg = r["lg_spike"]
    print(f"   lg_spike conv: Rust walk of G._adj {lg['conv']:.1f} ms vs Python loop {lg['conv_pyloop']:.1f} ms;"
          f" to_dict {lg['to_dict']:.2f} ms")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    a = ap.parse_args()
    print(f"python {platform.python_version()} {platform.system()}  nx {nx.__version__}  scipy {scipy.__version__}"
          f"  rustworkx {rx.__version__}  igraph {ig.__version__}")
    cases = [("random n=1k", lambda: random_graph(1_000)), ("random n=10k", lambda: random_graph(10_000))]
    if not a.quick:
        cases += [("random n=100k", lambda: random_graph(100_000)), ("grid 300x300 (road-like)", lambda: grid_graph(300))]
    results = []
    for name, make in cases:
        r = run(name, make(), a.quick)
        show(r)
        results.append(r)
    with open("results.json", "w") as f:
        json.dump({"python": platform.python_version(), "platform": platform.platform(), "results": results}, f, indent=1)
    print("\nsaved results.json")


if __name__ == "__main__":
    main()
