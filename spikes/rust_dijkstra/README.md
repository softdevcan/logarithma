# PROTOTYPE — Rust SSSP spike (throwaway, 2026-12-08)

**Question:** For single-source shortest paths on a *NetworkX graph*, does a Rust core
(PyO3/maturin) beat NetworkX, scipy, rustworkx and igraph **once nx→native conversion and an
nx-compatible `{node: dist}` result are counted**? This decides whether logarithma goes
"Rust core + NetworkX backend".

**Verdict: GO.** A naive binary-heap Dijkstra in Rust, with conversion done in Rust by walking
`G._adj`, is the fastest option in every scenario measured. The win depends on how it is used:

| Scenario (n=100k random, m=400k) | lg_spike vs nx | Next best |
|---|---|---|
| One call, conversion included (`e2e`) | **3.2x** faster | rustworkx 1.6x; scipy 1.1x; igraph 1.3x |
| Repeated query, graph cached (nx backends cache) | **21x** | scipy 14.6x |
| 64 sources (rayon, 20 cores) | **171x** | scipy 22.8x (single thread) |

The road-like grid (90k nodes) gives the same picture: e2e 3.3x, cached 16.6x, 64 sources 223x.
All other libraries are ≈nx or *slower* for a single call, because their conversion from
NetworkX costs more than the search itself.

## What it means for the design
- **Conversion dominates single calls** (~85% of e2e at 100k). So the product value is in:
  NetworkX-backend **caching**, an explicit `lg.Graph` (CSR) for repeated work, and batch/
  multi-source/APSP APIs. A single call is capped at ~3x unless conversion gets cheaper.
- Rust walking `G._adj` is 1.3–2x faster than the same Python loop, and 3–7x faster than
  `nx.to_scipy_sparse_array`. It is still bound by Python objects (≈0.3 µs per edge).
- `{node: dist}` output is cheap (5 ms at 100k), so returning NetworkX-identical results is affordable.

## Caveats (not measured here)
- One machine (Windows, CPython 3.12, 20 cores), best of 3 runs. Linux/macOS still need to be measured in CI.
- The multi-source result uses 20 threads, while scipy and igraph run single-threaded. The kernel-only gap is ~1.3x vs scipy.
- The rustworkx kernel includes its per-edge Python `edge_cost_fn` call, which is part of its API.
- Not covered: path reconstruction (predecessor array), negative weights, undirected input,
  multigraphs, non-float weights, and the nx test suite under the backend.
- Kernel is untuned (no radix/pairing heap, no u32 CSR). There is headroom.

## Windows build note (process finding)
This machine has **no MSVC C++ build tools**, and Git Bash's `/usr/bin/link` shadows `link.exe`.
`build.sh` works around both: GNU Rust toolchain + bundled mingw linker + a `dlltool` shim
that forwards to zig's llvm-dlltool (`tools/dlltool-shim`). For real development, install
**VS Build Tools (C++ workload)** or develop in WSL/Linux. CI builds wheels with
`maturin generate-ci github` regardless.

**Update (same day):** VS Build Tools 2026 (MSVC 14.52, SDK 10.0.26100) installed. Plain
`CARGO_TARGET_DIR=target-msvc maturin develop --release` (default msvc toolchain) works now; rustc
finds the MSVC linker itself. Re-run gave the same picture: e2e 3.0–4.6x, cached ~21x, 64 sources ~200x.

## Run
```
bash build.sh                              # once per Rust change
.venv/Scripts/python.exe bench.py          # ~1 min; writes results.json
```
Raw numbers: `results.json`. Code: `src/lib.rs` (kernel, multi-source, nx adjacency walk, dict output).
