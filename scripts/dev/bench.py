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
import subprocess
import sys
import time
import types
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
    "lg.bellman_ford_path": lambda g, s: lg.bellman_ford_path(g, s, len(g) - 1),
    "lg.bellman_ford v0.9.1": lambda g, s: _released("bellman_ford")(g, s),  # pure Python; needs the git history
    "nx.bellman_ford": lambda g, s: nx.bellman_ford_predecessor_and_distance(g, s, backend="networkx"),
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
    # all pairs in O(n^3): small sizes (e.g. --sizes 100 200 400)
    "nx.floyd_warshall": lambda g, s: nx.floyd_warshall_predecessor_and_distance(g, backend="networkx"),
    "lg.floyd_warshall": lambda g, s: lg.floyd_warshall(g),
    "lg.floyd_warshall_path": lambda g, s: lg.floyd_warshall_path(g, s, len(g) - 1),
    "lg.johnson": lambda g, s: lg.johnson(g),
    "lg.johnson_path": lambda g, s: lg.johnson_path(g, s, len(g) - 1),
    "lg.johnson v0.9.1": lambda g, s: _released("johnson")(g),  # pure Python; needs the git history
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


def _released(name):
    """lg.<name> of the v0.9.1 tag, for functions in shortest_path/<name>.py."""
    key = ("released", name)
    if key not in _CACHE:
        src = subprocess.run(["git", "show", f"v0.9.1:src/logarithma/algorithms/shortest_path/{name}.py"],
                             cwd=ROOT, capture_output=True, check=True).stdout.decode("utf-8")
        mod = types.ModuleType(f"{name}_released")
        exec(compile(src, f"{name}.py@v0.9.1", "exec"), mod.__dict__)
        _CACHE[key] = getattr(mod, name)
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


def no_power_throttling() -> str:
    """Opt this process out of Windows power throttling (EcoQoS).

    Windows 11 throttles the processes of apps not in the foreground: forced on, it
    made NetworkX 2.1x and a backend conversion 2.2x slower at 100k nodes
    (tests/benchmarks/results/2026-12-11_throttling_effect.json,
    scripts/dev/throttling_effect.py), and a slowdown that starts mid-run skews any
    ratio against a fixed-seconds threshold.  Returns what the report records: "off",
    "unsupported" (not Windows) or "failed"."""
    if sys.platform != "win32":
        return "unsupported"
    import ctypes
    from ctypes import wintypes as w

    class State(ctypes.Structure):  # PROCESS_POWER_THROTTLING_STATE
        _fields_ = [("Version", w.ULONG), ("ControlMask", w.ULONG), ("StateMask", w.ULONG)]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GetCurrentProcess.restype = w.HANDLE
    k32.SetProcessInformation.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    # ProcessPowerThrottling = 4; control EXECUTION_SPEED (0x1), state 0: never throttle
    state = State(1, 0x1, 0x0)
    ok = k32.SetProcessInformation(k32.GetCurrentProcess(), 4, ctypes.byref(state), ctypes.sizeof(state))
    return "off" if ok else "failed"


def speed_probe() -> float:
    """Seconds of a fixed NetworkX workload (best of 3).  Taken at the start of a run
    and after each size: a drift between them means the machine's speed changed
    during the run, and the run's ratios across that drift are not comparable."""
    key = "probe"
    if key not in _CACHE:
        _CACHE[key] = make(20000, 4, seed=7)
    g = _CACHE[key]
    nx.single_source_dijkstra_path_length(g, 0, backend="networkx")  # untimed: the first run is cold
    times = []
    for _ in range(3):
        t = time.perf_counter()
        nx.single_source_dijkstra_path_length(g, 0, backend="networkx")
        times.append(time.perf_counter() - t)
    return min(times)


def probe_drift(probes: dict) -> float:
    """Slowest / fastest speed probe of a run (1.0 = steady); prints a warning past 1.25."""
    drift = max(probes.values()) / min(probes.values())
    if drift > 1.25:
        print(f"WARNING: machine speed drifted {drift:.2f}x during the run ({probes}); "
              "keep the terminal in the foreground or the machine idle, and run again")
    return drift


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
    throttling = no_power_throttling()
    print(f"python {platform.python_version()}  rust_core={core}  degree={a.degree}  repeat={a.repeat}  "
          f"power_throttling={throttling}")

    probes = {"start": speed_probe()}
    graphs = {n: make(n, a.degree) for n in a.sizes}
    base = {n: best_of(ALGOS["nx.dijkstra"], graphs[n], a.repeat) for n in a.sizes}
    report = {"date": dt.date.today().isoformat(), "python": platform.python_version(), "rust_core": core,
              "cpu_count": os.cpu_count(), "platform": platform.platform(),
              "rayon_threads": os.environ.get("RAYON_NUM_THREADS") or "all",
              "power_throttling": throttling, "speed_probe_s": probes,
              "degree": a.degree, "sizes": a.sizes, "nx_dijkstra_s": base, "algos": {}}
    for name in a.algos:
        ts = [best_of(ALGOS[name], graphs[n], a.repeat) for n in a.sizes]
        b = slope(a.sizes, ts) if len(a.sizes) > 1 else None  # None: strict JSON (no NaN)
        cells = "  ".join(f"n={n}: {t:.4f}s ({t / base[n]:.1f}x nx)" for n, t in zip(a.sizes, ts))
        print(f"{name:24s} slope={'-' if b is None else f'{b:.2f}'}  {cells}")
        report["algos"][name] = {"seconds": ts, "ratio_vs_nx": [t / base[n] for n, t in zip(a.sizes, ts)], "slope": b}
        probes[f"after {name}"] = speed_probe()
    report["speed_drift"] = probe_drift(probes)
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
