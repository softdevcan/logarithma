"""
One-command quality gate.  Terse: one line per gate, details only on failure.

    python scripts/dev/check.py           # all gates incl. unit tests
    python scripts/dev/check.py --fast    # skip pytest (static gates only, <2s)

Gates
    exports   every name in a subpackage __all__ reaches logarithma.__all__
              (minus PUBLIC_EXEMPT) and every logarithma.__all__ name imports
    raises    no bare `raise ValueError/TypeError` in algorithms/ (use exceptions.py)
    version   pyproject == __version__ == index.html badges == CHANGELOG top
    cython    each compiled extension is newer than its .pyx (stale binary = old code runs)
    tests     pytest tests/unit -q

Exit code 1 if any gate fails.
"""

from __future__ import annotations

import importlib
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "logarithma"
ALGO = SRC / "algorithms"
sys.path.insert(0, str(ROOT / "src"))

# Subpackage names deliberately NOT promoted to `lg.` (internal building blocks).
PUBLIC_EXEMPT = {
    "BlockHeap", "to_constant_degree", "map_distances_back", "reconstruct_path",
    "validate_graph", "validate_source", "validate_target", "validate_weight",
    "validate_undirected",
}

results = []


def gate(name, problems):
    results.append((name, problems))


def check_exports():
    lg = importlib.import_module("logarithma")
    top = set(lg.__all__)
    problems = [f"lg.__all__ lists {n!r} but it is not importable" for n in top if not hasattr(lg, n)]
    for init in sorted(ALGO.glob("*/__init__.py")):
        mod = importlib.import_module(f"logarithma.algorithms.{init.parent.name}")
        for n in getattr(mod, "__all__", []):
            if n not in top and n not in PUBLIC_EXEMPT:
                problems.append(f"{init.parent.name}.__all__ has {n!r}, missing from logarithma.__all__")
    gate("exports", problems)


def check_raises():
    pat = re.compile(r"^\s*raise (ValueError|TypeError)\b")
    problems = []
    for f in sorted(ALGO.rglob("*.py")):
        if f.name == "exceptions.py":
            continue
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if pat.match(line):
                problems.append(f"{f.relative_to(ROOT)}:{i}: {line.strip()}  -> use logarithma.algorithms.exceptions")
    gate("raises", problems)


def check_version():
    pyproject = re.search(r'^version\s*=\s*"([^"]+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.M).group(1)
    init = re.search(r'__version__\s*=\s*"([^"]+)"', (SRC / "__init__.py").read_text(encoding="utf-8")).group(1)
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    badges = re.findall(r'class="(?:nav-badge|badge badge-blue)">v([\d.]+)<', html)
    changelog = re.search(r"^## \[([\d.]+)\]", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), re.M)
    found = {"pyproject.toml": pyproject, "__init__.__version__": init,
             "CHANGELOG top": changelog.group(1) if changelog else None}
    found.update({f"index.html badge#{i + 1}": b for i, b in enumerate(badges)})
    problems = [f"{k} = {v} (pyproject says {pyproject})" for k, v in found.items() if v != pyproject]
    if len(badges) < 2:
        problems.append(f"index.html: expected nav + hero version badges, found {len(badges)}")
    gate(f"version {pyproject}", problems)


def check_cython():
    problems = []
    for pyx in sorted(ALGO.rglob("*.pyx")):
        stem = "block_heap_cy" if pyx.stem == "block_heap" else pyx.stem
        for binary in list(pyx.parent.glob(f"{stem}.*.pyd")) + list(pyx.parent.glob(f"{stem}.*.so")):
            if binary.stat().st_mtime < pyx.stat().st_mtime:
                problems.append(f"{binary.name} older than {pyx.name} -> python setup_ext.py build_ext --inplace")
    gate("cython", problems)


def check_tests():
    r = subprocess.run([sys.executable, "-m", "pytest", "tests/unit", "-q", "-p", "no:cacheprovider", "--no-header"],
                       cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    lines = (r.stdout + r.stderr).strip().splitlines()
    summary = lines[-1] if lines else "no output"
    if r.returncode == 0:
        gate(f"tests ({summary.strip('= ')})", [])
    else:
        fails = [l for l in lines if l.startswith(("FAILED", "ERROR"))][:15]
        gate("tests", fails + [summary])


def main() -> int:
    check_exports()
    check_raises()
    check_version()
    check_cython()
    if "--fast" not in sys.argv:
        check_tests()
    bad = 0
    for name, problems in results:
        print(f"{'ok  ' if not problems else 'FAIL'} {name}")
        for p in problems:
            print(f"     {p}")
        bad += bool(problems)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
