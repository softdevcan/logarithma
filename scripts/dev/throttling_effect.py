"""
How much Windows power throttling (EcoQoS) slows NetworkX and a backend conversion.

    python scripts/dev/throttling_effect.py --save   # -> results/<date>_throttling_effect.json

Windows 11 throttles the processes of apps not in the foreground.  This forces the
throttling on and off for this process (SetProcessInformation, ProcessPowerThrottling)
and times, at 100k nodes (bench.make, degree 4): NetworkX's bidirectional_dijkstra on
20 random pairs, and the backend's first bidirectional_dijkstra call (conversion
included).  Each cell is the best of --repeat runs, measured off, on, off.  bench.py
and first_call.py opt out of throttling for this reason.  Windows only.
"""

from __future__ import annotations

import argparse
import ctypes
import datetime as dt
import json
import platform
import random
import sys
import time
from ctypes import wintypes as w
from pathlib import Path

import networkx as nx

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "dev"))
from bench import make  # noqa: E402


def throttle(on: bool) -> None:
    class State(ctypes.Structure):  # PROCESS_POWER_THROTTLING_STATE
        _fields_ = [("Version", w.ULONG), ("ControlMask", w.ULONG), ("StateMask", w.ULONG)]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GetCurrentProcess.restype = w.HANDLE
    k32.SetProcessInformation.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    state = State(1, 0x1, 0x1 if on else 0x0)  # EXECUTION_SPEED; ProcessPowerThrottling = 4
    if not k32.SetProcessInformation(k32.GetCurrentProcess(), 4, ctypes.byref(state), ctypes.sizeof(state)):
        raise OSError(ctypes.get_last_error(), "SetProcessInformation failed")


def best(fn, repeat, setup=None):
    ts = []
    for _ in range(repeat):
        if setup is not None:
            setup()
        t0 = time.perf_counter()
        fn()
        ts.append(time.perf_counter() - t0)
    return min(ts)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--n", type=int, default=100000)
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--save", action="store_true")
    a = ap.parse_args()
    if sys.platform != "win32":
        ap.error("Windows only")
    g = make(a.n, 4)
    rnd = random.Random(a.n)
    pairs = [(rnd.randrange(a.n), rnd.randrange(a.n)) for _ in range(20)]

    def nx20():
        for s, t in pairs:
            try:
                nx.bidirectional_dijkstra(g, s, t, backend="networkx")
            except nx.NetworkXNoPath:
                pass

    def first():
        try:
            nx.bidirectional_dijkstra(g, *pairs[0], backend="logarithma")
        except nx.NetworkXNoPath:
            pass

    rows = []
    for on in (False, True, False):
        throttle(on)
        time.sleep(1)
        row = {"throttled": on, "networkx_20_pairs_s": best(nx20, a.repeat),
               "backend_first_call_s": best(first, a.repeat, setup=g.__networkx_cache__.clear)}
        rows.append(row)
        print(f"throttled={on!s:5}  networkx 20 pairs {row['networkx_20_pairs_s'] * 1e3:7.1f} ms  "
              f"backend first call {row['backend_first_call_s'] * 1e3:6.0f} ms", flush=True)
    off = [r for r in rows if not r["throttled"]]
    on = rows[1]
    slow = {k: on[k] / min(r[k] for r in off) for k in ("networkx_20_pairs_s", "backend_first_call_s")}
    print("slowdown " + "  ".join(f"{k} {v:.2f}x" for k, v in slow.items()))
    if a.save:
        report = {"date": dt.date.today().isoformat(), "python": platform.python_version(),
                  "networkx": nx.__version__, "platform": platform.platform(), "n": a.n, "degree": 4,
                  "repeat": a.repeat, "rows": rows, "slowdown": slow}
        f = ROOT / "tests" / "benchmarks" / "results" / f"{report['date']}_throttling_effect.json"
        f.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"saved {f.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
