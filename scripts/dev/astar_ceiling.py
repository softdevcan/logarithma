"""
What could a Rust A* gain, when the heuristic stays a Python function?

    python scripts/dev/astar_ceiling.py [--sizes 1000 10000 100000] [--save]

A Rust kernel would still call the heuristic as often as NetworkX does, so for each query:

    nx        nx.astar_path as it is
    h         the same heuristic calls (same arguments, same order) replayed from a bare
              Python loop, the loop's own time subtracted: what no kernel can remove
    convert   one conversion of the graph (lg.Graph._compile, as the backend does)

    ceiling_cached = h / nx               best case once the graph is converted
    ceiling_first  = (convert + h) / nx   best case for the first call

Both are lower bounds on the ratio (kernel time taken as 0); above 1 a Rust A* cannot win.
Since v0.10 the backend has that kernel, so its own time / nx is measured too:

    first     nx.astar_path(backend="logarithma") on a graph not yet converted
    cached    the same call once the conversion is cached
Graphs: a grid with 8 neighbours and random geometric graphs, weights = length x U(1, 1.3)
in the heuristic's own metric (great-circle for haversine), so every heuristic is admissible; pairs: random and near (about 10 hops apart).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import platform
import random
import statistics
import time

import networkx as nx

from bench import ROOT, lg, no_power_throttling, probe_drift, speed_probe


def grid(n: int, rnd: random.Random) -> nx.Graph:
    side = math.isqrt(n)
    G = nx.Graph()
    for x in range(side):
        for y in range(side):
            for dx, dy in ((1, 0), (0, 1), (1, 1), (1, -1)):
                if x + dx < side and 0 <= y + dy < side:
                    G.add_edge(x * side + y, (x + dx) * side + y + dy)
    G.graph["pos"] = {v: (v // side / side, v % side / side) for v in G}
    return G


def geometric(n: int, rnd: random.Random) -> nx.Graph:
    pos = {v: (rnd.random(), rnd.random()) for v in range(n)}
    G = nx.random_geometric_graph(n, math.sqrt(8 / (math.pi * n)), pos=pos)
    G = nx.Graph(G.subgraph(max(nx.connected_components(G), key=len)).edges)
    G.graph["pos"] = pos
    return G


def weigh(G: nx.Graph, metric, rnd: random.Random) -> None:
    for u, v, data in G.edges(data=True):
        data["weight"] = metric(u, v) * rnd.uniform(1, 1.3)
    G.__networkx_cache__.clear()


def heuristics(pos: dict) -> dict:
    return {
        "zero (None)": None,
        "math.dist": lambda u, v: math.dist(pos[u], pos[v]),
        "lg.euclidean_heuristic": lg.euclidean_heuristic(pos),
        "lg.haversine_heuristic": lg.haversine_heuristic(pos),
    }


def best(fn, repeat: int) -> float:
    times = []
    for _ in range(repeat):
        t = time.perf_counter()
        fn()
        times.append(time.perf_counter() - t)
    return min(times)


def replay(h, calls: list) -> None:
    for u, v in calls:
        h(u, v)


def bare(calls: list) -> None:
    for u, v in calls:
        pass


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sizes", nargs="+", type=int, default=[1000, 10000, 100000])
    ap.add_argument("--pairs", type=int, default=7)
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--name", default="astar_ceiling")
    ap.add_argument("--save", action="store_true")
    a = ap.parse_args()
    throttling = no_power_throttling()
    probes = {"start": speed_probe()}
    rows = []
    for n in a.sizes:
        for make in (grid, geometric):
            rnd = random.Random(n)
            G = make(n, rnd)
            nodes = list(G)
            euclid = lg.euclidean_heuristic(G.graph["pos"])
            weigh(G, euclid, rnd)
            convert = best(lambda: lg.Graph._compile(G), a.repeat)
            pairs = {"random": [tuple(rnd.sample(nodes, 2)) for _ in range(a.pairs)], "near": []}
            for _ in range(a.pairs):
                s = rnd.choice(nodes)
                hops = nx.single_source_shortest_path_length(G, s, cutoff=10, backend="networkx")
                pairs["near"].append((s, list(hops)[-1]))
            for name, h in heuristics(G.graph["pos"]).items():
                weigh(G, h if "haversine" in name else euclid, rnd)
                for kind, sts in pairs.items():
                    got = []
                    for s, t in sts:
                        def run(f=h):
                            return nx.astar_path(G, s, t, heuristic=f, backend="networkx")
                        calls: list = []
                        if h is not None:
                            run(lambda u, v: calls.append((u, v)) or h(u, v))
                        took = best(run, a.repeat)
                        in_h = max(0.0, best(lambda: replay(h, calls), a.repeat)
                                   - best(lambda: bare(calls), a.repeat)) if calls else 0.0
                        def ours():
                            return nx.astar_path(G, s, t, heuristic=h, backend="logarithma")
                        firsts = []
                        for _ in range(a.repeat):
                            G.__networkx_cache__.clear()
                            firsts.append(best(ours, 1))
                        cached = best(ours, a.repeat)
                        got.append({"first": min(firsts) / took, "cached": cached / took,
                                    "nx_s": took, "h_s": in_h, "calls": len(calls),
                                    "ceiling_cached": in_h / took, "ceiling_first": (convert + in_h) / took})
                    row = {"graph": make.__name__, "n": len(G), "m": G.number_of_edges(), "heuristic": name,
                           "pairs": kind, "convert_s": convert,
                           **{k: statistics.median(g[k] for g in got) for k in got[0]}}
                    rows.append(row)
                    print(f"{make.__name__:9s} n={len(G):6d} {name:23s} {kind:6s} nx={row['nx_s'] * 1e3:9.3f} ms  "
                          f"calls={row['calls']:7.0f}  cached>={row['ceiling_cached']:.2f}x  "
                          f"first>={row['ceiling_first']:.2f}x  measured cached={row['cached']:.2f}x first={row['first']:.2f}x",
                          flush=True)
        probes[f"after {n}"] = speed_probe()
    report = {"date": dt.date.today().isoformat(), "python": platform.python_version(), "networkx": nx.__version__,
              "cpu_count": os.cpu_count(), "platform": platform.platform(), "power_throttling": throttling,
              "speed_probe_s": probes, "speed_drift": probe_drift(probes), "pairs": a.pairs, "repeat": a.repeat,
              "note": "medians over the pairs, each column on its own; ceiling_* are lower bounds", "rows": rows}
    if a.save:
        f = ROOT / "tests" / "benchmarks" / "results" / f"{report['date']}_v0.10_{a.name}.json"
        f.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"saved {f.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
