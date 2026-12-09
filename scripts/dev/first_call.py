"""
First-call cost of every NetworkX backend function, against NetworkX itself.

    python scripts/dev/first_call.py                       # sizes 1000 10000 100000
    python scripts/dev/first_call.py --sizes 1000 --pairs 3
    python scripts/dev/first_call.py --save                # -> results/<date>_first_call.json

A user calling ``nx.<f>(G, ..., backend="logarithma")`` on a fresh NetworkX graph
pays the conversion inside that call.  For each function and size this reports
the time ratio backend / NetworkX in three modes:

    raw     first call with backend="logarithma" (NetworkX then skips should_run):
            conversion + kernel
    policy  first call with nx.config.backend_priority.algos = ["logarithma"] and no
            backend argument: should_run decides (thresholds, CHEAP)
    cached  the graph is already converted: the per-call cost after the first

Functions taking a target run on --pairs random (source, target) pairs, each
reported; the others on --pairs random sources.  Graph: bench.make (random
directed G(n, degree*n), uniform(0,1) weights).  All-pairs functions, johnson and
the centralities run only up to --all-pairs-max nodes.  Each cell is the best of
--repeat runs.  nx_backend.DEFERRED is chosen from the ``raw`` column together with
--loop: a function is deferred when one query's conversion costs about as much as
NetworkX's answer or more, and deferring does not cost loops of queries much.

    python scripts/dev/first_call.py --loop --save --name v0.9.1_query_loop

--loop instead times N queries in a row on a fresh graph (random pairs, N from
--loop-n) and reports total time / min(all in NetworkX, convert first and then run
every call on the converted graph): how far the dispatch policy is from the better
of the two strategies in hindsight.  Default functions: the deferred ones and
dijkstra_path; an N whose NetworkX total passes --loop-cap seconds ends that row.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import platform
import random
import statistics
import sys
import time
from pathlib import Path

import networkx as nx

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "dev"))
from bench import make  # noqa: E402

nx.config.warnings_to_ignore.add("cache")
from logarithma import nx_backend  # noqa: E402

#: name -> how it is called: "s" source, "st" source and target, "t" target only,
#: "ms" set of sources, "all" whole graph.
KIND = {
    "single_source_dijkstra_path_length": "s",
    "single_source_dijkstra_path": "s",
    "single_source_dijkstra": "s",
    "multi_source_dijkstra_path_length": "ms",
    "multi_source_dijkstra_path": "ms",
    "multi_source_dijkstra": "ms",
    "dijkstra_path_length": "st",
    "dijkstra_path": "st",
    "bidirectional_dijkstra": "st",
    "all_pairs_dijkstra_path_length": "all",
    "all_pairs_dijkstra_path": "all",
    "all_pairs_dijkstra": "all",
    "single_source_shortest_path_length": "s",
    "single_source_shortest_path": "s",
    "single_target_shortest_path_length": "t",
    "single_target_shortest_path": "t",
    "all_pairs_shortest_path_length": "all",
    "all_pairs_shortest_path": "all",
    "bidirectional_shortest_path": "st",
    "predecessor": "s",
    "bellman_ford_predecessor_and_distance": "s",
    "bellman_ford_path": "st",
    "bellman_ford_path_length": "st",
    "single_source_bellman_ford": "s",
    "single_source_bellman_ford_path": "s",
    "single_source_bellman_ford_path_length": "s",
    "all_pairs_bellman_ford_path": "all",
    "all_pairs_bellman_ford_path_length": "all",
    "negative_edge_cycle": "all",
    "find_negative_cycle": "s",
    "johnson": "all",
    "betweenness_centrality": "all",
    "closeness_centrality": "all",
}
#: Whole-graph functions whose cost is O(n * m): only small sizes.
QUADRATIC = {name for name, k in KIND.items() if k == "all"} - {"negative_edge_cycle"}


def call(name, g, s, t, backend):
    """backend: "networkx", "logarithma" (explicit) or "priority" (should_run decides)."""
    if backend == "priority":
        algos = nx.config.backend_priority.algos
        nx.config.backend_priority.algos = ["logarithma"]
        try:
            return _call(name, g, s, t, {})
        finally:
            nx.config.backend_priority.algos = algos
    return _call(name, g, s, t, {"backend": backend})


def _call(name, g, s, t, backend):
    fn = getattr(nx, name)
    kind = KIND[name]
    try:
        if kind == "s":
            r = fn(g, s, **backend)
        elif kind == "t":
            r = fn(g, t, **backend)
        elif kind == "st":
            r = fn(g, s, t, **backend)
        elif kind == "ms":
            r = fn(g, {s}, **backend)
        else:
            r = fn(g, **backend)
        if hasattr(r, "__next__"):
            r = dict(r) if name.startswith("all_pairs") else list(r)
        return r
    except (nx.NetworkXException, nx.NodeNotFound):
        return None  # e.g. no path, no negative cycle: both sides raise the same


def clear(g):
    g.__networkx_cache__.clear()


def best(fn, repeat, setup=None):
    """Best of repeat timings of fn(); setup() runs before each, untimed (freeing a
    100k-node conversion takes milliseconds, which must not count as the call's)."""
    ts = []
    for _ in range(repeat):
        if setup is not None:
            setup()
        t0 = time.perf_counter()
        fn()
        ts.append(time.perf_counter() - t0)
    return min(ts)


def measure(name, g, s, t, repeat):
    ref = best(lambda: call(name, g, s, t, "networkx"), repeat)

    raw = best(lambda: call(name, g, s, t, "logarithma"), repeat, setup=lambda: clear(g))
    policy = best(lambda: call(name, g, s, t, "priority"), repeat, setup=lambda: clear(g))
    clear(g)
    call(name, g, s, t, "logarithma")  # converted and cached from here on
    cached = best(lambda: call(name, g, s, t, "logarithma"), repeat)
    clear(g)
    return {"networkx_s": ref, "raw": raw / ref, "policy": policy / ref, "cached": cached / ref}


def loop(name, g, pairs, repeat):
    """(policy, networkx, eager) totals over the given pairs, best of repeat."""
    def run(backend):
        def go():
            for s, t in pairs:
                call(name, g, s, t, backend)
        return go

    run("networkx")()  # warm-up: NetworkX's first pass over g is cold
    nx_t = best(run("networkx"), repeat)
    eager = best(run("logarithma"), repeat, setup=lambda: clear(g))
    policy = best(run("priority"), repeat, setup=lambda: clear(g))
    clear(g)
    return policy, nx_t, eager


def main_loop(a) -> int:
    names = a.functions or sorted(nx_backend.DEFERRED) + ["dijkstra_path"]
    report = {"date": dt.date.today().isoformat(), "python": platform.python_version(),
              "networkx": nx.__version__, "cpu_count": os.cpu_count(), "platform": platform.platform(),
              "mode": "loop", "degree": a.degree, "repeat": a.repeat, "sizes": a.sizes,
              "loop_n": a.loop_n, "deferred": sorted(nx_backend.DEFERRED),
              "convert_seconds_per_item": nx_backend.CONVERT_SECONDS_PER_ITEM, "functions": {}}
    print(f"networkx {nx.__version__}  loop  degree={a.degree}  repeat={a.repeat}")
    for n in a.sizes:
        g = make(n, a.degree)
        rnd = random.Random(n)
        pool = [(rnd.randrange(n), rnd.randrange(n)) for _ in range(max(a.loop_n))]
        for name in names:
            rows = {}
            for N in a.loop_n:
                policy, nx_t, eager = loop(name, g, pool[:N], a.repeat)
                rows[str(N)] = {"policy_s": policy, "networkx_s": nx_t, "eager_s": eager,
                                "ratio": policy / min(nx_t, eager)}
                if nx_t > a.loop_cap:
                    break
            report["functions"].setdefault(name, {})[str(n)] = rows
            print(f"n={n:<7} {name:36s} " + "  ".join(
                f"N={N}: {r['ratio']:.2f}" for N, r in rows.items()), flush=True)
            report["functions"][name][str(n) + "_max_ratio"] = max(r["ratio"] for r in rows.values())
    if a.save:
        f = ROOT / "tests" / "benchmarks" / "results" / f"{report['date']}_{a.name}.json"
        f.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"saved {f.relative_to(ROOT)}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("functions", nargs="*", help="default: every backend function")
    ap.add_argument("--sizes", nargs="+", type=int, default=[1000, 10000, 100000])
    ap.add_argument("--degree", type=int, default=4)
    ap.add_argument("--pairs", type=int, default=5)
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--all-pairs-max", type=int, default=2000)
    ap.add_argument("--save", action="store_true")
    ap.add_argument("--name", default="first_call")
    ap.add_argument("--loop", action="store_true", help="time N queries in a row (see above)")
    ap.add_argument("--loop-n", nargs="+", type=int, default=[1, 2, 5, 20, 100, 1000])
    ap.add_argument("--loop-cap", type=float, default=20.0)
    a = ap.parse_args()
    names = a.functions or list(KIND)
    unknown = [n for n in names if n not in KIND]
    if unknown:
        ap.error(f"unknown functions {unknown}")
    missing = set(nx_backend.FUNCTIONS) - set(KIND)
    if missing:
        ap.error(f"backend functions without a call spec: {sorted(missing)}")
    if a.loop:
        return main_loop(a)

    report = {"date": dt.date.today().isoformat(), "python": platform.python_version(),
              "networkx": nx.__version__, "cpu_count": os.cpu_count(), "platform": platform.platform(),
              "rayon_threads": os.environ.get("RAYON_NUM_THREADS") or "all",
              "degree": a.degree, "pairs": a.pairs, "repeat": a.repeat, "sizes": a.sizes, "functions": {}}
    print(f"networkx {nx.__version__}  degree={a.degree}  pairs={a.pairs}  repeat={a.repeat}")
    for n in a.sizes:
        g = make(n, a.degree)
        rnd = random.Random(n)
        pairs = [(rnd.randrange(n), rnd.randrange(n)) for _ in range(a.pairs)]
        for name in names:
            if name in QUADRATIC and n > a.all_pairs_max:
                continue
            runs = pairs if KIND[name] in ("s", "st", "t", "ms") else pairs[:1]
            cells = [measure(name, g, s, t, a.repeat) for s, t in runs]
            row = {"pairs": [list(p) for p in runs], "runs": cells}
            for mode in ("raw", "policy", "cached"):
                vals = [c[mode] for c in cells]
                row[f"{mode}_median"] = statistics.median(vals)
                row[f"{mode}_max"] = max(vals)
            report["functions"].setdefault(name, {})[str(n)] = row
            print(f"n={n:<7} {name:40s} raw {row['raw_median']:6.2f}x (max {row['raw_max']:6.2f})  "
                  f"policy {row['policy_median']:6.2f}x (max {row['policy_max']:6.2f})  "
                  f"cached {row['cached_median']:6.2f}x", flush=True)
    if a.save:
        out = ROOT / "tests" / "benchmarks" / "results"
        f = out / f"{report['date']}_{a.name}.json"
        f.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"saved {f.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
