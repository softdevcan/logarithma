"""Claude Code project hooks (wired in .claude/settings.json).

    python .claude/hooks/guard.py pre    PreToolUse,  Edit|Write
    python .claude/hooks/guard.py post   PostToolUse, Edit|Write

pre : 1) deny edits to generated/build files (compiled _core, rust/target, egg-info, build/, dist/, venv/)
      2) deny a NEW bare `raise ValueError/TypeError` in src/logarithma/algorithms
         (rule: use logarithma.algorithms.exceptions helpers)
post: 1) algorithm source edited -> run its unit tests + its oracle checks + known-bug
         repros; on failure feed the tail back to Claude (decision: block)
      2) rust/ source edited -> `cargo check`; on error feed it back (block), else remind to rebuild
      3) version/export surfaces edited -> run scripts/dev/check.py --fast, report (non-blocking)
A hook error never breaks the tool: unexpected situations exit 0 silently.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "logarithma"
ALGO = SRC / "algorithms"
UNIT = ROOT / "tests" / "unit"

RUST = ROOT / "rust"
GENERATED_DIRS = [ROOT / "build", ROOT / "dist", ROOT / "venv", ROOT / "src" / "logarithma.egg-info",
                  RUST / "target"]
RAISE = re.compile(r"^\s*raise (ValueError|TypeError)\b", re.M)

# module stem -> (unit test stems, oracle -k expression)
BB = (["breaking_barrier", "graph_transform"], "breaking_barrier")
MAP = {
    "breaking_barrier": BB, "block_heap": BB, "graph_transform": BB,
    "dijkstra": (["dijkstra"], "dijkstra"),
    "bidirectional_dijkstra": (["bidirectional_dijkstra"], "bidirectional"),
    "astar": (["astar"], "astar"),
    "bellman_ford": (["bellman_ford"], "bellman_ford"),
    "floyd_warshall": (["floyd_warshall"], "floyd_warshall"),
    "johnson": (["johnson"], "johnson"),
    "bfs": ([], "bfs"), "dfs": ([], None),
    "kruskal": (["kruskal"], "kruskal"), "prim": (["prim"], "prim"),
    "max_flow": (["max_flow"], "max_flow"),
    "tarjan_scc": (["tarjan_scc"], "tarjan"),
    "topological_sort": (["topological_sort"], "topological"),
}
SURFACES = {ROOT / "pyproject.toml", ROOT / "index.html", ROOT / "CHANGELOG.md", SRC / "__init__.py"}


def emit(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False))
    sys.exit(0)


def resolve(p):
    try:
        q = Path(p)
        return (q if q.is_absolute() else ROOT / q).resolve()
    except Exception:
        return None


def under(path, base):
    try:
        path.relative_to(base)
        return True
    except ValueError:
        return False


def read(p):
    try:
        return p.read_text(encoding="utf-8")
    except Exception:
        return ""


def python():
    for rel in (("venv", "Scripts", "python.exe"), ("venv", "bin", "python")):
        p = ROOT.joinpath(*rel)
        if p.exists():
            return str(p)
    return sys.executable


# --------------------------------------------------------------------------- pre

def pre(data):
    tool, ti = data.get("tool_name"), data.get("tool_input") or {}
    path = resolve(ti.get("file_path", ""))
    if path is None:
        return
    deny = lambda why: emit({"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": why}})

    if any(under(path, d) for d in GENERATED_DIRS):
        deny(f"{path.relative_to(ROOT)} is generated/build output. Edit the source and rebuild instead.")
    if under(path, SRC) and path.suffix in (".pyd", ".so"):
        deny(f"{path.name} is the compiled Rust extension. Edit rust/src/*.rs, then "
             "`venv/Scripts/maturin develop --release`.")

    if under(path, ALGO) and path.suffix == ".py" and path.name != "exceptions.py":
        if tool == "Edit":
            before, after = ti.get("old_string", ""), ti.get("new_string", "")
        else:
            before, after = read(path), ti.get("content", "")
        if len(RAISE.findall(after)) > len(RAISE.findall(before)):
            deny("New bare `raise ValueError/TypeError` in algorithms/. Use the validators/exceptions in "
                 "src/logarithma/algorithms/exceptions.py; add a new GraphError subclass there if none fits.")


# --------------------------------------------------------------------------- post

def run(args, timeout=240):
    r = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=timeout)
    return r.returncode, (r.stdout + r.stderr).strip().splitlines()


def post(data):
    ti = data.get("tool_input") or {}
    path = resolve(ti.get("file_path", ""))
    if path is None:
        return
    notes = []

    if under(path, RUST) and (path.suffix == ".rs" or path.name == "Cargo.toml"):
        env = dict(os.environ, PYO3_PYTHON=python())
        r = subprocess.run(["cargo", "check", "--all-targets", "--message-format", "short"], cwd=RUST, env=env,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240)
        if r.returncode:
            errs = [l for l in (r.stdout + r.stderr).splitlines() if "error" in l or "warning" in l][:20]
            emit({"decision": "block",
                  "reason": f"cargo check failed after editing {path.name}:\n" + "\n".join(errs)})
        notes.append(f"{path.name}: cargo check ok. Python still loads the OLD _core until "
                     "`venv/Scripts/maturin develop --release` (scripts/dev/check.py flags a stale build).")

    if path in SURFACES or (path.name == "__init__.py" and under(path, SRC)):
        code, lines = run([python(), "-X", "utf8", "scripts/dev/check.py", "--fast"], timeout=60)
        if code:
            notes.append("check.py --fast (fine mid-edit; must be clean before commit):\n" + "\n".join(lines))

    if under(path, ALGO) and path.suffix == ".py" and path.stem in MAP:
        stems, oracle_k = MAP[path.stem]
        targets = [str(UNIT / f"test_{s}.py") for s in stems if (UNIT / f"test_{s}.py").exists()]
        targets.append(str(UNIT / "test_known_bugs.py"))
        args = [python(), "-m", "pytest", "-q", "-p", "no:cacheprovider", "--no-header", *targets]
        code, lines = run(args)
        if oracle_k:
            c2, l2 = run([python(), "-m", "pytest", "-q", "-p", "no:cacheprovider", "--no-header",
                          str(UNIT / "test_oracle.py"), "-k", oracle_k])
            code, lines = code or c2, lines + l2
        if code:
            fails = [l for l in lines if l.startswith(("FAILED", "ERROR", "E "))][:20]
            tail = lines[-1] if lines else ""
            emit({"decision": "block", "reason":
                  f"{path.name} edit broke its tests (unit + oracle + known-bug repros):\n"
                  + "\n".join(fails + [tail])
                  + "\nXPASS(strict) in test_known_bugs.py means you fixed a tracked bug: delete its xfail "
                    "marker (and its KNOWN_BUGS entry in tests/oracle.py)."})
        summary = [l.strip("= ") for l in lines if " passed" in l or " failed" in l]
        notes.append(f"{path.name}: tests green ({' | '.join(summary)})")

    if notes:
        emit({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": "\n".join(notes)}})


def main():
    try:
        data = json.load(sys.stdin)
        {"pre": pre, "post": post}[sys.argv[1]](data)
    except SystemExit:
        raise
    except Exception:
        pass
    sys.exit(0)


if __name__ == "__main__":
    main()
