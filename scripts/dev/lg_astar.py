"""
lg.astar on the Rust core against its pure-Python version of v0.9.1 and against NetworkX.

    python scripts/dev/lg_astar.py [--sizes 1000 10000 100000] [--save]

    lg      lg.astar(G, s, t, heuristic); it reads G directly, so there is no conversion to cache
    v0.9.1  the same function from the v0.9.1 tag (needs the git history)
    nx      nx.astar_path(backend="networkx")

Graphs, weights and pairs as in astar_ceiling.py. Ratios are medians over the pairs; the three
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
import subprocess
import types

import networkx as nx

from astar_ceiling import best, geometric, grid, heuristics, weigh
from bench import ROOT, lg, no_power_throttling, probe_drift, speed_probe

BASE = "v0.9.1"


def released() -> types.ModuleType:
    src = subprocess.run(["git", "show", f"{BASE}:src/logarithma/algorithms/shortest_path/astar.py"],
                         cwd=ROOT, capture_output=True, check=True).stdout.decode("utf-8")
    mod = types.ModuleType("astar_released")
    exec(compile(src, f"astar.py@{BASE}", "exec"), mod.__dict__)
    return mod


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sizes", nargs="+", type=int, default=[1000, 10000, 100000])
    ap.add_argument("--pairs", type=int, default=5)
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--save", action="store_true")
    a = ap.parse_args()
    old = released()
    throttling = no_power_throttling()
    probes = {"start": speed_probe()}
    rows = []
    for n in a.sizes:
        for make in (grid, geometric):
            rnd = random.Random(n)
            G = make(n, rnd)
            nodes = list(G)
            pairs = {"random": [tuple(rnd.sample(nodes, 2)) for _ in range(a.pairs)], "near": []}
            for _ in range(a.pairs):
                s = rnd.choice(nodes)
                hops = nx.single_source_shortest_path_length(G, s, cutoff=10, backend="networkx")
                pairs["near"].append((s, list(hops)[-1]))
            euclid = lg.euclidean_heuristic(G.graph["pos"])
            for name, h in heuristics(G.graph["pos"]).items():
                weigh(G, h if "haversine" in name else euclid, rnd)
                for kind, sts in pairs.items():
                    got = []
                    for s, t in sts:
                        fns = {
                            "lg": lambda: lg.astar(G, s, t, heuristic=h),
                            "old": lambda: old.astar(G, s, t, heuristic=h),
                            "nx": lambda: nx.astar_path(G, s, t, heuristic=h, backend="networkx"),
                        }
                        assert fns["lg"]() == fns["old"]()
                        took = dict.fromkeys(fns, math.inf)
                        for _ in range(a.repeat):
                            for k, fn in fns.items():
                                took[k] = min(took[k], best(fn, 1))
                        got.append({"lg_s": took["lg"], "old_s": took["old"], "nx_s": took["nx"],
                                    "lg_vs_old": took["lg"] / took["old"], "lg_vs_nx": took["lg"] / took["nx"]})
                    row = {"graph": make.__name__, "n": len(G), "m": G.number_of_edges(), "heuristic": name,
                           "pairs": kind, **{k: statistics.median(g[k] for g in got) for k in got[0]}}
                    rows.append(row)
                    print(f"{make.__name__:9s} n={len(G):6d} {name:23s} {kind:6s} lg={row['lg_s'] * 1e3:9.3f} ms  "
                          f"/{BASE}={row['lg_vs_old']:.3f}x  /nx={row['lg_vs_nx']:.3f}x", flush=True)
        probes[f"after {n}"] = speed_probe()
    report = {"date": dt.date.today().isoformat(), "python": platform.python_version(), "networkx": nx.__version__,
              "cpu_count": os.cpu_count(), "platform": platform.platform(), "power_throttling": throttling,
              "speed_probe_s": probes, "speed_drift": probe_drift(probes), "pairs": a.pairs, "repeat": a.repeat,
              "baseline": BASE, "note": "medians over the pairs, each column on its own", "rows": rows}
    print("drift", report["speed_drift"])
    if a.save:
        f = ROOT / "tests" / "benchmarks" / "results" / f"{report['date']}_v0.10_lg_astar.json"
        f.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"saved {f.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
