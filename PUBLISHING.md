# Publishing

Releases are built and uploaded by GitHub Actions (`.github/workflows/python-publish.yml`):
abi3 wheels with the compiled Rust core for Linux x86_64/aarch64 (manylinux + musllinux),
Windows x64 and macOS x86_64/arm64, plus an sdist. The installed wheel is smoke-tested, then
published to PyPI with trusted publishing (no API token). Do not upload with twine by hand:
a local build produces a wheel for one platform only.

## Checklist

1. `python -X utf8 scripts/dev/check.py` is green (exports, raises, version, rust, tests).
2. Bump the version in all three places, then rebuild:
   `pyproject.toml`, `src/logarithma/__init__.py` (`__version__`), `rust/Cargo.toml`;
   `maturin develop --release`. The `version` gate of `check.py` fails until they agree
   (it also checks `index.html` badges and the top `CHANGELOG.md` entry).
3. `CHANGELOG.md`: rename `[Unreleased]` to `[X.Y.Z] - YYYY-MM-DD`; list breaking changes.
4. Dry run: `gh workflow run python-publish.yml --ref <branch>` builds every wheel and the sdist
   and runs the smoke test without publishing.
5. Merge to `main`, then tag and release:
   ```bash
   git tag vX.Y.Z && git push origin vX.Y.Z
   gh release create vX.Y.Z --generate-notes
   ```
   For a release candidate the version is `X.Y.ZrcN` (`X.Y.Z-rc.N` in `rust/Cargo.toml`), and
   `gh release create` takes `--prerelease`.

   Publishing the GitHub release triggers the build and the PyPI upload.
6. Verify: `pip index versions logarithma`, then `pip install logarithma==X.Y.Z` in a clean env.

Inside Claude Code, `/surum-cikar` walks through the same steps.
