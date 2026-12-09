"""Operation counts of breaking_barrier_sssp: deterministic evidence for its growth.

    python scripts/dev/bb_ops.py                       # n = 1000 2000 4000 8000
    python scripts/dev/bb_ops.py --sizes 1000 16000 --save

Same graphs as scripts/dev/bench.py (random directed G(n, m = degree*n), uniform(0,1)
weights, seed 1, source 0). Counts come from the core's debug hook
(``breaking_barrier._STATS``): ``relax`` = edge relaxation tests, plus the
faithfulness counters ``repull`` / ``overlap`` / ``pivots_over`` / ``lemma39`` /
``prepend_violation`` (all 0 when the paper's invariants hold), plus the informational
``pseudocode_diverged`` (runs where line 22's min() would differ from B' = B). Each row also gives
n' (nodes after the constant-degree transform, what the algorithm runs on), the
(k, t, l) used and relax / n'. Wall time grows too slowly between log^{2/3} n and
log n to tell the bounds apart at practical n; these counts do not depend on timing
noise, but a slope near 1 shows only that no superlinear term is left, not the
paper's bound. ``slope`` is the least-squares exponent b in relax ~ n'^b.
``--kt K T`` forces (k, t) (with the paper's parameters k = 2 up to n' < 2^27).
--save writes tests/benchmarks/results/<date>_<--name>.json (cite it in claims).
"""

import argparse
import datetime
import json
import math
import platform
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from bench import make, slope  # noqa: E402

from logarithma.algorithms.shortest_path import breaking_barrier as bb  # noqa: E402
from logarithma.algorithms.shortest_path.graph_transform import to_constant_degree  # noqa: E402


COUNTERS = ("repull", "overlap", "pivots_over", "lemma39", "prepend_violation", "pseudocode_diverged")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sizes", nargs="+", type=int, default=[1000, 2000, 4000, 8000])
    ap.add_argument("--degree", type=int, default=4)
    ap.add_argument("--save", action="store_true")
    ap.add_argument("--name", default="breaking_barrier_ops")
    ap.add_argument("--kt", nargs=2, type=int, metavar=("K", "T"), help="force (k, t)")
    a = ap.parse_args()
    rows = []
    for n in a.sizes:
        g = make(n, a.degree)
        n_prime = bb._build_int_graph(to_constant_degree(g, 0)[0])[0]
        kt = tuple(a.kt) if a.kt else None
        if kt is None:
            k, t, levels = bb._compute_params(n_prime)
        else:
            k, t, levels = kt[0], kt[1], max(1, math.ceil(math.log2(n_prime) / kt[1]))
        bb._STATS = {}
        start = time.perf_counter()
        bb._sssp(g, 0, kt=kt)
        seconds = time.perf_counter() - start
        stats, bb._STATS = bb._STATS, None
        counters = {c: stats.get(c, 0) for c in COUNTERS}
        rows.append({"n": n, "m": g.number_of_edges(), "n_prime": n_prime, "k": k, "t": t, "l": levels,
                     "relax": stats.get("relax", 0), "relax_per_n_prime": stats.get("relax", 0) / n_prime,
                     **counters, "seconds_one_run": seconds})
        print(f"n={n:6d} n'={n_prime:7d} (k,t,l)=({k},{t},{levels})  relax={stats.get('relax', 0):10d} "
              f"({stats.get('relax', 0) / n_prime:.2f}/n')  "
              + " ".join(f"{c}={v}" for c, v in counters.items()) + f"  ({seconds:.2f}s, one run)")
    b = slope([r["n_prime"] for r in rows], [r["relax"] for r in rows]) if len(rows) > 1 else None
    print(f"relax slope = {'-' if b is None else f'{b:.3f}'}")
    if a.save:
        report = {"date": datetime.date.today().isoformat(), "python": platform.python_version(),
                  "platform": platform.platform(), "degree": a.degree, "sizes": a.sizes,
                  "forced_kt": a.kt,
                  "rows": rows, "relax_slope": b}
        out = ROOT / "tests" / "benchmarks" / "results"
        out.mkdir(parents=True, exist_ok=True)
        f = out / f"{report['date']}_{a.name}.json"
        f.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"saved {f.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
