"""
Differential tests: every algorithm vs NetworkX on every supported graph family.

Harness, families and the shrinker live in tests/oracle.py.  This file only
parametrizes it.  ORACLE_SEEDS (env) raises the per-family seed count for a
deeper local sweep:  ORACLE_SEEDS=500 pytest tests/unit/test_oracle.py
"""

import os

import pytest

from tests.oracle import CHECKS, KNOWN_BUGS, sweep

SEEDS = int(os.environ.get("ORACLE_SEEDS", "30"))

CASES = []
for name, check in CHECKS.items():
    for fam in check.families:
        marks = []
        if name in KNOWN_BUGS:
            marks.append(pytest.mark.xfail(reason=KNOWN_BUGS[name], strict=False))
        CASES.append(pytest.param(name, fam, id=f"{name}-{fam}", marks=marks))


@pytest.mark.parametrize("name,family", CASES)
def test_matches_networkx(name, family):
    fails = sweep(name, family, SEEDS)
    if fails:
        seed, err = fails[0]
        pytest.fail(
            f"{len(fails)}/{SEEDS} seeds disagree with NetworkX; first seed={seed}: {err}\n"
            f"shrink: python tests/oracle.py {name} --family {family} --seeds {seed + 1} --shrink"
        )
