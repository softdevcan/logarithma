"""
Scaling benchmark: wall time vs n, ratio to NetworkX, empirical exponent.

    python scripts/dev/bench.py                              # dijkstra + breaking_barrier_sssp
    python scripts/dev/bench.py breaking_barrier_sssp --sizes 1000 4000 16000
    python scripts/dev/bench.py dijkstra --degree 8 --repeat 5 --save

Graph: random directed G(n, m = degree*n), uniform(0,1) weights, fixed seed.
`slope` is the least-squares exponent b in time ~ n^b over the sizes given
(m grows with n, so O(m log n) reads ~1.0-1.1; anything near 2 is quadratic).
--save writes tests/benchmarks/results/<date>_<algos or --name>.json (cite it in claims).
`ratio_vs_nx` divides by nx Dijkstra's time; `ratio_vs_ref` (when present) divides
`<X> backend (...)` by the NetworkX function it replaces, `nx.<X>`, run in the same report.
"""

from __future__ import annotations

import argparse
import os
import datetime as dt
import itertools
import json
import math
import platform
import random
import sys
import time
from pathlib import Path

import networkx as nx

ROOT = Path(__file__).resolve().parents[2]
nx.config.warnings_to_ignore.add("cache")  # "using cached converted graph" notices
sys.path.insert(0, str(ROOT / "src"))
import logarithma as lg  # noqa: E402

ALGOS = {
    "dijkstra": lambda g, s: lg.dijkstra(g, s),
    "breaking_barrier_sssp": lambda g, s: lg.breaking_barrier_sssp(g, s),
    "bellman_ford": lambda g, s: lg.bellman_ford(g, s),
    "bfs": lambda g, s: lg.bfs(g, s),
    "nx.dijkstra": lambda g, s: nx.single_source_dijkstra_path_length(g, s),
    "graph_conversion": lambda g, s: lg.Graph.from_networkx(g),
    # graph compiled once (outside the timer), then one query: the repeated-query path
    "dijkstra[lg.Graph]": lambda g, s: lg.dijkstra(_compiled(g), s),
    # 64 sources in parallel on a compiled graph vs. what nx needs for the same work
    "dijkstra_batch64": lambda g, s: lg.dijkstra_batch(_compiled(g), list(g)[:64]),
    "nx.dijkstra x64": lambda g, s: [nx.single_source_dijkstra_path_length(g, x) for x in list(g)[:64]],
    # NetworkX backend: what users of nx get (first call converts, later calls hit nx's cache)
    "nx backend (first call)": lambda g, s: (
        g.__networkx_cache__.clear(), nx.single_source_dijkstra_path_length(g, s, backend="logarithma"))[1],
    "nx backend (cached)": lambda g, s: nx.single_source_dijkstra_path_length(g, s, backend="logarithma"),
    # unweighted family (v0.9): NetworkX vs. the backend, first call and cached
    "nx.bfs_length": lambda g, s: nx.single_source_shortest_path_length(g, s),
    "bfs_length backend (first call)": lambda g, s: (
        g.__networkx_cache__.clear(), nx.single_source_shortest_path_length(g, s, backend="logarithma"))[1],
    "bfs_length backend (cached)": lambda g, s: nx.single_source_shortest_path_length(g, s, backend="logarithma"),
    "nx.bfs_path": lambda g, s: nx.single_source_shortest_path(g, s),
    "bfs_path backend (first call)": lambda g, s: (
        g.__networkx_cache__.clear(), nx.single_source_shortest_path(g, s, backend="logarithma"))[1],
    "bfs_path backend (cached)": lambda g, s: nx.single_source_shortest_path(g, s, backend="logarithma"),
    "nx.apsp_length x64": lambda g, s: list(itertools.islice(nx.all_pairs_shortest_path_length(g), 64)),
    "apsp_length x64 backend (cached)": lambda g, s: list(
        itertools.islice(nx.all_pairs_shortest_path_length(g, backend="logarithma"), 64)),
    # functions NetworkX may answer faster than a conversion costs (backend CHEAP set)
    "nx.target_length": lambda g, s: nx.single_target_shortest_path_length(g, s),
    "target_length backend (first call)": lambda g, s: (
        g.__networkx_cache__.clear(), nx.single_target_shortest_path_length(g, s, backend="logarithma"))[1],
    "target_length backend (cached)": lambda g, s: nx.single_target_shortest_path_length(g, s, backend="logarithma"),
    "nx.predecessor": lambda g, s: nx.predecessor(g, s),
    "predecessor backend (first call)": lambda g, s: (
        g.__networkx_cache__.clear(), nx.predecessor(g, s, backend="logarithma"))[1],
    "predecessor backend (cached)": lambda g, s: nx.predecessor(g, s, backend="logarithma"),
    "nx.bidir_bfs": lambda g, s: nx.bidirectional_shortest_path(g, s, _far(g)),
    "bidir_bfs backend (first call)": lambda g, s: (
        g.__networkx_cache__.clear(), nx.bidirectional_shortest_path(g, s, _far(g), backend="logarithma"))[1],
    "bidir_bfs backend (cached)": lambda g, s: nx.bidirectional_shortest_path(g, s, _far(g), backend="logarithma"),
    # centrality (v0.9): all sources, so use small sizes (e.g. --sizes 1000 2000)
    "nx.betweenness": lambda g, s: nx.betweenness_centrality(g),
    "betweenness backend (first call)": lambda g, s: (
        g.__networkx_cache__.clear(), nx.betweenness_centrality(g, backend="logarithma"))[1],
    "nx.betweenness_w": lambda g, s: nx.betweenness_centrality(g, weight="weight"),
    "betweenness_w backend (first call)": lambda g, s: (
        g.__networkx_cache__.clear(), nx.betweenness_centrality(g, weight="weight", backend="logarithma"))[1],
    "nx.closeness": lambda g, s: nx.closeness_centrality(g),
    "closeness backend (first call)": lambda g, s: (
        g.__networkx_cache__.clear(), nx.closeness_centrality(g, backend="logarithma"))[1],
    "nx.closeness_w": lambda g, s: nx.closeness_centrality(g, distance="weight"),
    "closeness_w backend (first call)": lambda g, s: (
        g.__networkx_cache__.clear(), nx.closeness_centrality(g, distance="weight", backend="logarithma"))[1],
}


_CACHE: dict = {}


def _compiled(g):
    """lg.Graph for g, built once per graph (first call happens in an untimed warm-up)."""
    key = id(g)
    if key not in _CACHE:
        _CACHE[key] = lg.Graph(g)
    return _CACHE[key]


def _far(g):
    """Last node a BFS from node 0 reaches (cached; first computed in the untimed warm-up)."""
    key = ("far", id(g))
    if key not in _CACHE:
        _CACHE[key] = list(nx.single_source_shortest_path_length(g, 0, backend="networkx"))[-1]
    return _CACHE[key]


def make(n: int, degree: int, seed: int = 1) -> nx.DiGraph:
    g = nx.gnm_random_graph(n, degree * n, seed=seed, directed=True)
    rnd = random.Random(seed)
    for u, v in g.edges():
        g[u][v]["weight"] = rnd.random()
    return g


def best_of(fn, g, repeat: int) -> float:
    fn(g, 0)  # warm-up (also builds any cached lg.Graph)
    times = []
    for _ in range(repeat):
        t = time.perf_counter()
        fn(g, 0)
        times.append(time.perf_counter() - t)
    return min(times)


def slope(ns, ts) -> float:
    xs, ys = [math.log(n) for n in ns], [math.log(t) for t in ts]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sum((x - mx) ** 2 for x in xs)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("algos", nargs="*", help=f"default: dijkstra breaking_barrier_sssp; choices: {', '.join(ALGOS)}")
    ap.add_argument("--sizes", nargs="+", type=int, default=[1000, 2000, 4000, 8000])
    ap.add_argument("--degree", type=int, default=4)
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--save", action="store_true")
    ap.add_argument("--name", help="file name for --save (default: the algo names joined)")
    a = ap.parse_args()
    a.algos = a.algos or ["dijkstra", "breaking_barrier_sssp"]
    for name in a.algos:
        if name not in ALGOS:
            ap.error(f"unknown algo {name!r}")

    try:
        from logarithma import _core
        core = _core.__version__
    except ImportError:
        core = None
    print(f"python {platform.python_version()}  rust_core={core}  degree={a.degree}  repeat={a.repeat}")

    graphs = {n: make(n, a.degree) for n in a.sizes}
    base = {n: best_of(ALGOS["nx.dijkstra"], graphs[n], a.repeat) for n in a.sizes}
    report = {"date": dt.date.today().isoformat(), "python": platform.python_version(), "rust_core": core,
              "cpu_count": os.cpu_count(), "platform": platform.platform(),
              "rayon_threads": os.environ.get("RAYON_NUM_THREADS") or "all",
              "degree": a.degree, "sizes": a.sizes, "nx_dijkstra_s": base, "algos": {}}
    for name in a.algos:
        ts = [best_of(ALGOS[name], graphs[n], a.repeat) for n in a.sizes]
        b = slope(a.sizes, ts) if len(a.sizes) > 1 else None  # None: strict JSON (no NaN)
        cells = "  ".join(f"n={n}: {t:.4f}s ({t / base[n]:.1f}x nx)" for n, t in zip(a.sizes, ts))
        print(f"{name:24s} slope={'-' if b is None else f'{b:.2f}'}  {cells}")
        report["algos"][name] = {"seconds": ts, "ratio_vs_nx": [t / base[n] for n, t in zip(a.sizes, ts)], "slope": b}
    for name, row in report["algos"].items():
        ref = "nx." + name.split(" backend")[0] if " backend" in name else None
        if ref in report["algos"]:
            row["ref"] = ref
            row["ratio_vs_ref"] = [t / r for t, r in zip(row["seconds"], report["algos"][ref]["seconds"])]
            print(f"{name:34s} vs {ref}: " + "  ".join(f"{x:.2f}x time" for x in row["ratio_vs_ref"]))
    if a.save:
        out = ROOT / "tests" / "benchmarks" / "results"
        out.mkdir(parents=True, exist_ok=True)
        f = out / f"{report['date']}_{a.name or '+'.join(a.algos)}.json"
        f.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"saved {f.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
