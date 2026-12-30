"""
lg.bidirectional_dijkstra on a NetworkX graph (rows read as the search needs them) against
converting the whole graph for every call, as v0.9.1 did, and against NetworkX.

    python scripts/dev/lg_bidirectional.py [--sizes 1000 10000 100000] [--save]

Graphs: random directed (bench.make, 4 edges per node, random pairs) and an undirected square
grid with random weights (random pairs, and opposite corners: the searches read nearly
everything, the worst case for not converting). Ratios are medians over the pairs; the
functions take turns, so a change in machine speed hits all of them.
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

import networkx as nx

from bench import ROOT, best_of, lg, make, no_power_throttling, probe_drift, speed_probe


def grid(n: int) -> nx.Graph:
    side = math.isqrt(n)
    G = nx.convert_node_labels_to_integers(nx.grid_2d_graph(side, side))
    rnd = random.Random(1)
    for _, _, d in G.edges(data=True):
        d["weight"] = rnd.random()
    return G


def old(G, s, t):
    """What v0.9.1 did: a fresh snapshot, G.pred included, for one query."""
    return lg.bidirectional_dijkstra(lg.Graph(G), s, t)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sizes", nargs="+", type=int, default=[1000, 10000, 100000])
    ap.add_argument("--pairs", type=int, default=7)
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--save", action="store_true")
    a = ap.parse_args()
    throttling = no_power_throttling()
    probes = {"start": speed_probe()}
    rows = []
    for n in a.sizes:
        for name, G in (("random", make(n, 4)), ("grid", grid(n))):
            rnd = random.Random(n)
            last = len(G) - 1
            cases = {"random pairs": [tuple(rnd.sample(range(len(G)), 2)) for _ in range(a.pairs)]}
            if name == "grid":
                cases["corners"] = [(0, last), (last, 0)]
            compiled = lg.Graph(G)
            for case, pairs in cases.items():
                got = []
                for s, t in pairs:
                    if lg.bidirectional_dijkstra(compiled, s, t)["path"] == []:
                        continue  # NetworkX raises
                    assert lg.bidirectional_dijkstra(G, s, t) == old(G, s, t)
                    fns = {"lg": lambda g, _: lg.bidirectional_dijkstra(g, s, t),
                           "old": lambda g, _: old(g, s, t),
                           "nx": lambda g, _: nx.bidirectional_dijkstra(g, s, t, backend="networkx"),
                           "compiled": lambda g, _: lg.bidirectional_dijkstra(compiled, s, t)}
                    got.append({f"{k}_s": best_of(fn, G, a.repeat) for k, fn in fns.items()})
                for g in got:
                    g.update(lg_vs_old=g["lg_s"] / g["old_s"], lg_vs_nx=g["lg_s"] / g["nx_s"])
                row = {"graph": name, "n": len(G), "m": G.number_of_edges(), "pairs": case, "count": len(got),
                       **{k: statistics.median(g[k] for g in got) for k in got[0]}}
                rows.append(row)
                print(f"{name:7s} n={len(G):6d} {case:13s} lg={row['lg_s'] * 1e3:9.3f} ms  /v0.9.1={row['lg_vs_old']:.4f}x"
                      f"  /nx={row['lg_vs_nx']:.3f}x  lg.Graph={row['compiled_s'] * 1e3:.3f} ms", flush=True)
        probes[f"after {n}"] = speed_probe()
    report = {"date": dt.date.today().isoformat(), "python": platform.python_version(), "networkx": nx.__version__,
              "cpu_count": os.cpu_count(), "platform": platform.platform(), "power_throttling": throttling,
              "speed_probe_s": probes, "speed_drift": probe_drift(probes), "repeat": a.repeat, "baseline": "conversion + query, as in v0.9.1",
              "note": "medians over the pairs, each column on its own; compiled = query on an existing lg.Graph",
              "rows": rows}
    print("drift", report["speed_drift"])
    if a.save:
        f = ROOT / "tests" / "benchmarks" / "results" / f"{report['date']}_v0.10_lg_bidirectional.json"
        f.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"saved {f.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
