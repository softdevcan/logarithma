"""
One-command quality gate.  Terse: one line per gate, details only on failure.

    python scripts/dev/check.py           # all gates incl. unit tests
    python scripts/dev/check.py --fast    # skip pytest, clippy, cargo test (<5s)

Gates
    exports   every name in a subpackage __all__ reaches logarithma.__all__
              (minus PUBLIC_EXEMPT) and every logarithma.__all__ name imports
    raises    no bare `raise ValueError/TypeError` in algorithms/ (use exceptions.py)
    version   pyproject == __version__ == rust/Cargo.toml == index.html badges == CHANGELOG top
    rust      logarithma._core imports, matches the package version and is newer than every
              rust/ source (stale binary = old code runs); cargo fmt --check;
              full mode adds cargo clippy -D warnings and cargo test
    tests     pytest tests/unit -q
    nx-backend  NetworkX's own shortest_paths tests on the logarithma backend
              (NETWORKX_TEST_BACKEND=logarithma, NETWORKX_FALLBACK_TO_NX=True: functions the
              backend does not implement run on NetworkX; needs scipy). That the backend
              itself runs is asserted by tests/unit/test_nx_backend.py.

Exit code 1 if any gate fails.
"""

from __future__ import annotations

import importlib
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "logarithma"
ALGO = SRC / "algorithms"
RUST = ROOT / "rust"
sys.path.insert(0, str(ROOT / "src"))

# Subpackage names deliberately NOT promoted to `lg.` (internal building blocks).
PUBLIC_EXEMPT = {
    "reconstruct_path",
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
    badges = re.findall(r'class="(?:nav-badge|badge badge-blue)">v([\w.]+)<', html)
    changelog = re.search(r"^## \[(\d[\w.]*)\]", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), re.M)
    cargo = re.search(r'^version\s*=\s*"([^"]+)"', (RUST / "Cargo.toml").read_text(encoding="utf-8"), re.M).group(1)
    cargo = cargo.replace("-rc.", "rc")  # SemVer 1.0.0-rc.1 is 1.0.0rc1 in Python
    found = {"pyproject.toml": pyproject, "__init__.__version__": init, "rust/Cargo.toml": cargo,
             "CHANGELOG top": changelog.group(1) if changelog else None}
    found.update({f"index.html badge#{i + 1}": b for i, b in enumerate(badges)})
    problems = [f"{k} = {v} (pyproject says {pyproject})" for k, v in found.items() if v != pyproject]
    if len(badges) < 2:
        problems.append(f"index.html: expected nav + hero version badges, found {len(badges)}")
    gate(f"version {pyproject}", problems)


def _cargo(*args, timeout=900):
    env = dict(os.environ, PYO3_PYTHON=sys.executable)
    try:
        r = subprocess.run(["cargo", *args], cwd=RUST, env=env, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout)
    except FileNotFoundError:
        return 127, ["cargo not found -> install Rust (https://rustup.rs)"]
    return r.returncode, (r.stdout + r.stderr).strip().splitlines()


def check_rust(full: bool):
    problems = []
    # 1) the extension the tests will import is built from the current sources
    binaries = list(SRC.glob("_core*.pyd")) + list(SRC.glob("_core*.so"))
    sources = list((RUST / "src").rglob("*.rs")) + [RUST / "Cargo.toml", RUST / "Cargo.lock"]
    newest_src = max(s.stat().st_mtime for s in sources)
    if not binaries:
        problems.append("logarithma._core not built -> pip install -e . (or maturin develop --release)")
    elif max(b.stat().st_mtime for b in binaries) < newest_src:
        problems.append("logarithma._core is older than rust/ sources -> maturin develop --release")
    else:
        try:
            core = importlib.import_module("logarithma._core")
            lg = importlib.import_module("logarithma")
            if core.ping() != "pong":
                problems.append("_core.ping() did not return 'pong'")
            if core.__version__ != lg.__version__:
                problems.append(f"_core {core.__version__} != logarithma {lg.__version__}: rebuild")
        except ImportError as e:
            problems.append(f"import logarithma._core failed: {e}")
    # 2) cargo gates
    steps = [("fmt", ["fmt", "--check"])]
    if full:
        steps += [("clippy", ["clippy", "--all-targets", "--", "-D", "warnings"]), ("test", ["test", "-q"])]
    for name, args in steps:
        code, lines = _cargo(*args)
        if code:
            problems.append(f"cargo {name} failed:")
            problems += [f"  {l}" for l in lines[-12:]]
    gate("rust" if full else "rust (fast: no clippy/test)", problems)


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


def check_nx_backend():
    env = dict(os.environ, NETWORKX_TEST_BACKEND="logarithma", NETWORKX_FALLBACK_TO_NX="True")
    r = subprocess.run([sys.executable, "-m", "pytest", "--pyargs", "networkx.algorithms.shortest_paths",
                        "networkx.algorithms.centrality.tests.test_betweenness_centrality",
                        "networkx.algorithms.centrality.tests.test_closeness_centrality",
                        "-q", "-p", "no:cacheprovider", "--no-header"],
                       cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    lines = (r.stdout + r.stderr).strip().splitlines()
    summary = lines[-1] if lines else "no output"
    if r.returncode == 0:
        gate(f"nx-backend ({summary.strip('= ')}, with NetworkX fallback)", [])
    else:
        gate("nx-backend", [l for l in lines if l.startswith(("FAILED", "ERROR", "E "))][:15] + [summary])


def main() -> int:
    check_exports()
    check_raises()
    check_version()
    full = "--fast" not in sys.argv
    check_rust(full)
    if full:
        check_tests()
        check_nx_backend()
    bad = 0
    for name, problems in results:
        print(f"{'ok  ' if not problems else 'FAIL'} {name}")
        for p in problems:
            print(f"     {p}")
        bad += bool(problems)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
