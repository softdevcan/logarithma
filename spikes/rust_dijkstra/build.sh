#!/usr/bin/env bash
# PROTOTYPE build (Windows, Git Bash, NO MSVC on this machine):
#   GNU Rust toolchain + its bundled mingw linker; dlltool calls forwarded to zig (tools/dlltool-shim).
# One-time:  rustup toolchain install stable-x86_64-pc-windows-gnu --profile minimal
#            .venv/Scripts/python.exe -m pip install maturin ziglang networkx scipy numpy rustworkx igraph
# Then:      bash build.sh && .venv/Scripts/python.exe bench.py
set -euo pipefail
cd "$(dirname "$0")"
GNU="$HOME/.rustup/toolchains/stable-x86_64-pc-windows-gnu/lib/rustlib/x86_64-pc-windows-gnu/bin/self-contained"
export RUSTUP_TOOLCHAIN=stable-x86_64-pc-windows-gnu
export ZIG="$(pwd -W)/.venv/Lib/site-packages/ziglang/zig.exe"
export PATH="$(pwd)/tools/bin:$GNU:$PATH"
if [ ! -f tools/bin/dlltool.exe ]; then
  cargo build -q --release --manifest-path tools/dlltool-shim/Cargo.toml --target-dir tools/target
  mkdir -p tools/bin && cp tools/target/release/dlltool.exe tools/bin/
fi
VIRTUAL_ENV="$(pwd -W)/.venv" .venv/Scripts/maturin.exe develop --release
