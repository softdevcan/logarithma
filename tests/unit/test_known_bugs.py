"""
Deterministic repros of known, not-yet-fixed bugs.

Every test here is xfail(strict=True): it FAILS today (expected).  The fix makes it
pass -> XPASS -> red, so whoever fixes the bug must delete the xfail marker,
and move the test to the module's own test file as a permanent regression test.

Empty since 2026-12-09: every tracked bug was fixed (see CHANGELOG).
"""
