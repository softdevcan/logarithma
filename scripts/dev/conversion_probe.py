"""
Does the deferral's speed probe follow what a real conversion costs?  Windows only.

    python scripts/dev/conversion_probe.py [--save]

Forces Windows power throttling (EcoQoS) off and on, a stand-in for a slower machine, and
measures in each state nx_backend's probe (_probe_seconds) and full conversions (reverse
arcs included, bench.make, degree 4).  slowdown = throttled / not throttled, medians of the rounds:
the probe is useful if its slowdown is nearer to the conversions' than 1 (no scaling) is.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import platform
import statistics
import sys
import time

import networkx as nx

from bench import ROOT, make
from throttling_effect import best, throttle

from logarithma import nx_backend
from logarithma.graph import Graph


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sizes", nargs="+", type=int, default=[1000, 10000, 100000])
    ap.add_argument("--rounds", type=int, default=5)
    ap.add_argument("--save", action="store_true")
    a = ap.parse_args()
    if sys.platform != "win32":
        ap.error("Windows only")
    graphs = {n: make(n, 4) for n in a.sizes}
    rows = []
    for i in range(2 * a.rounds):
        on = bool(i % 2)
        throttle(on)
        t = time.perf_counter()
        while time.perf_counter() < t + 0.3:  # a busy CPU, as in the query loop that needs the probe
            pass
        t = time.perf_counter()
        probe = nx_backend._probe_seconds()
        row = {"throttled": on, "probe_s": probe, "probe_total_s": time.perf_counter() - t,
               **{f"convert_{n}_s": best(lambda: Graph._compile(g, "weight", True), 3) for n, g in graphs.items()}}
        rows.append(row)
        print("  ".join(f"{k}={v if k == 'throttled' else format(v * 1e3, '.3f') + ' ms'}" for k, v in row.items()),
              flush=True)
    throttle(False)
    median = {on: {k: statistics.median(r[k] for r in rows if r["throttled"] is on) for k in rows[0] if k != "throttled"}
              for on in (False, True)}
    slow = {k: median[True][k] / median[False][k] for k in median[True]}
    print("slowdown " + "  ".join(f"{k} {v:.2f}x" for k, v in slow.items()))
    if a.save:
        report = {"date": dt.date.today().isoformat(), "python": platform.python_version(), "networkx": nx.__version__,
                  "platform": platform.platform(), "rounds": a.rounds, "rows": rows,
                  "median_not_throttled": median[False], "median_throttled": median[True], "slowdown": slow}
        f = ROOT / "tests" / "benchmarks" / "results" / f"{report['date']}_v0.10_conversion_probe.json"
        f.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"saved {f.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
