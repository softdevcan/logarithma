"""
Documentation examples must run.  Regression for the README Quick Start bug
(used result['path'] while the API returns 'paths'; fixed in v0.7).
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _python_block(text: str, heading: str) -> str:
    return re.search(rf"## {heading}\s+```python\n(.*?)```", text, re.S).group(1)


def test_readme_quick_start_runs():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    exec(compile(_python_block(text, "Quick Start"), "README.md#quick-start", "exec"), {})
