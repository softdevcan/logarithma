"""What moving the last Python algorithms to Rust changed: logarithma now vs v0.10.0 vs NetworkX.

    python scripts/dev/v1_port.py                  # n = 1000 10000 100000
    python scripts/dev/v1_port.py --sizes 1000 10000 --save

Each function runs on a NetworkX graph, as users call it: random G(n, m = 4n), seed 1,
uniform(0,1) weights; directed except for the spanning trees. Topological sort runs on the
arcs u -> v with u < v, maximum flow on integer capacities 1-10 from node 0 to node n - 1
with n / 100 nodes (at least 100). v0.10.0's Python code is read from the git tag. Times are
the best of --repeat runs in seconds; the NetworkX column is the function named in the row.
v0.10.0's breaking_barrier_sssp runs once and only up to 10,000 nodes.
--save writes tests/benchmarks/results/<date>_<--name>.json (cite it in claims).
"""

import argparse
import datetime
import json
import platform
import random
import subprocess
import sys
import time
import types
from pathlib import Path

import networkx as nx

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from bench import make, no_power_throttling, probe_drift, speed_probe  # noqa: E402

import logarithma as lg  # noqa: E402

ALGO = "src/logarithma/algorithms"


def released(path: str) -> types.ModuleType:
    """Module ``algorithms/<path>.py`` of the v0.10.0 tag."""
    src = subprocess.run(["git", "show", f"v0.10.0:{ALGO}/{path}.py"], cwd=ROOT, capture_output=True,
                         check=True).stdout.decode("utf-8")
    mod = types.ModuleType(f"logarithma.algorithms.{path.replace('/', '.')}")
    exec(compile(src, f"{path}.py@v0.10.0", "exec"), mod.__dict__)
    return mod


def old_functions() -> dict:
    for helper in ("block_heap", "graph_transform"):  # modules v1.0 no longer has
        mod = released(f"shortest_path/{helper}")
        sys.modules[mod.__name__] = mod
    where = {"bfs": "traversal/bfs", "bfs_path": "traversal/bfs", "dfs": "traversal/dfs",
             "detect_cycle": "traversal/dfs", "tarjan_scc": "graph_properties/tarjan_scc",
             "topological_sort": "graph_properties/topological_sort", "kruskal_mst": "mst/kruskal",
             "prim_mst": "mst/prim", "max_flow": "network_flow/max_flow",
             "breaking_barrier_sssp": "shortest_path/breaking_barrier"}
    return {name: getattr(released(path), name) for name, path in where.items()}


def graphs(n: int) -> dict:
    g = make(n, 4)
    dag = nx.DiGraph()
    dag.add_nodes_from(g)
    dag.add_edges_from((u, v) for u, v in g.edges() if u < v)
    both = nx.Graph()
    both.add_nodes_from(g)
    both.add_weighted_edges_from(g.edges(data="weight"))
    net = make(max(100, n // 100), 4)
    rnd = random.Random(1)
    for _, _, data in net.edges(data=True):
        data["capacity"] = rnd.randint(1, 10)
    return {"g": g, "dag": dag, "both": both, "net": net}


#: name -> (graph, positional arguments after it, NetworkX's function)
ROWS = {
    "bfs": ("g", lambda g: (0,), lambda g: nx.single_source_shortest_path_length(g, 0)),
    "bfs_path": ("g", lambda g: (0,), lambda g: nx.single_source_shortest_path(g, 0)),
    "dfs": ("g", lambda g: (0,), lambda g: list(nx.dfs_preorder_nodes(g, 0))),
    "detect_cycle": ("dag", lambda g: (), lambda g: nx.is_directed_acyclic_graph(g)),
    "tarjan_scc": ("g", lambda g: (), lambda g: list(nx.strongly_connected_components(g))),
    "topological_sort": ("dag", lambda g: (), lambda g: list(nx.topological_sort(g))),
    "kruskal_mst": ("both", lambda g: (),
                    lambda g: list(nx.minimum_spanning_edges(g, algorithm="kruskal"))),
    "prim_mst": ("both", lambda g: (), lambda g: list(nx.minimum_spanning_edges(g, algorithm="prim"))),
    "max_flow": ("net", lambda g: (0, len(g) - 1),
                 lambda g: nx.maximum_flow(g, 0, len(g) - 1, flow_func=nx.algorithms.flow.edmonds_karp)),
    "breaking_barrier_sssp": ("g", lambda g: (0,), lambda g: nx.single_source_dijkstra_path_length(g, 0)),
}


def best(fn, repeat: int) -> float:
    times = []
    for _ in range(repeat):
        start = time.perf_counter()
        fn()
        times.append(time.perf_counter() - start)
    return min(times)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sizes", nargs="+", type=int, default=[1000, 10000, 100000])
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--save", action="store_true")
    ap.add_argument("--name", default="v1.0_rust_port")
    a = ap.parse_args()
    throttling = no_power_throttling()
    old = old_functions()
    probes = {"start": speed_probe()}
    rows = []
    for n in a.sizes:
        made = graphs(n)
        for name, (kind, args_of, nx_fn) in ROWS.items():
            g = made[kind]
            args = args_of(g)
            slow = name == "breaking_barrier_sssp"
            new_s = best(lambda: getattr(lg, name)(g, *args), a.repeat)
            old_s = None if slow and n > 10000 else best(lambda: old[name](g, *args), 1 if slow else a.repeat)
            nx_s = best(lambda: nx_fn(g), a.repeat)
            rows.append({"function": name, "n": len(g), "m": g.number_of_edges(), "seconds": new_s,
                         "seconds_v0.10.0": old_s, "seconds_networkx": nx_s,
                         "ratio_vs_v0.10.0": old_s and new_s / old_s, "ratio_vs_networkx": new_s / nx_s})
            print(f"{name:22s} n={len(g):6d}  {new_s * 1e3:9.2f} ms   vs v0.10.0 "
                  f"{'-' if old_s is None else f'{new_s / old_s:.3f}'}   vs nx {new_s / nx_s:.3f}")
        probes[str(n)] = speed_probe()
    drift = probe_drift(probes)
    print(f"speed drift {drift:.2f}x")
    if a.save:
        report = {"date": datetime.date.today().isoformat(), "python": platform.python_version(),
                  "networkx": nx.__version__, "logarithma": lg.__version__, "platform": platform.platform(),
                  "power_throttling": throttling, "repeat": a.repeat, "speed_probes": probes,
                  "speed_drift": drift, "rows": rows}
        f = ROOT / "tests" / "benchmarks" / "results" / f"{report['date']}_{a.name}.json"
        f.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"saved {f.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
