"""The Rust extension (logarithma._core) is built, importable and in sync."""

import logarithma as lg
from logarithma import _core


def test_core_ping():
    assert _core.ping() == "pong"


def test_core_version_matches_package():
    assert _core.__version__ == lg.__version__
