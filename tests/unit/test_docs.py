"""
Documentation examples must match the API.

Every ```python block of README.md and every language-python block of
index.html runs, in page order, in one namespace per document (blocks are often
snippets that reuse names from earlier blocks).  A block fails the test on
API drift: KeyError (wrong result key), TypeError (wrong arguments),
AttributeError / ImportError (renamed or removed API).  NameError from
context-dependent snippets and GraphError from examples that demonstrate an
error are tolerated.  Regression for the v0.6.0 doc bugs (result['path'],
flow['max_flow_value'], result['edges'], edge_prob=..., validate_graph(G)).
"""

import contextlib
import doctest
import html
import io
import re
import warnings
from pathlib import Path

import pytest

from logarithma import GraphError

ROOT = Path(__file__).resolve().parents[2]
API_DRIFT = (KeyError, TypeError, AttributeError, ImportError)


def _blocks(doc: str):
    text = (ROOT / doc).read_text(encoding="utf-8")
    if doc.endswith(".md"):
        pattern, unescape = r"```python\n(.*?)```", lambda s: s
    else:
        pattern, unescape = r'<code class="language-python">(.*?)</code>', html.unescape
    for m in re.finditer(pattern, text, re.S):
        yield text[: m.start()].count("\n") + 1, unescape(m.group(1))


@pytest.mark.parametrize("doc", ["README.md", "index.html"])
def test_doc_examples_match_api(doc):
    mpl = pytest.importorskip("matplotlib")
    mpl.use("Agg")
    ns = {}
    drift = []
    with warnings.catch_warnings(), contextlib.redirect_stdout(io.StringIO()):
        warnings.simplefilter("ignore")
        for line, code in _blocks(doc):
            try:
                exec(compile(code, f"{doc}:{line}", "exec"), ns)
            except GraphError:
                pass  # some GraphErrors subclass TypeError; they are documented behaviour
            except API_DRIFT as e:
                drift.append(f"{doc}:{line}: {type(e).__name__}: {e}")
            except Exception:
                pass
    import matplotlib.pyplot as plt

    plt.close("all")
    assert not drift, "doc examples out of sync with the API:\n" + "\n".join(drift)


@pytest.mark.parametrize(
    "page", sorted((ROOT / "documentation").glob("**/*.md")), ids=lambda p: p.stem
)
def test_documentation_site_examples(page, tmp_path, monkeypatch):
    """Each page's ``pycon`` blocks run as one session and print exactly what the page shows."""
    pytest.importorskip("matplotlib").use("Agg")
    monkeypatch.chdir(tmp_path)  # examples may save files
    text = page.read_text(encoding="utf-8")
    session = "\n".join(re.findall(r"```pycon\n(.*?)```", text, re.S))
    test = doctest.DocTestParser().get_doctest(session, {}, page.stem, str(page), 0)
    report = io.StringIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        result = doctest.DocTestRunner(verbose=False).run(test, out=report.write)
    import matplotlib.pyplot as plt

    plt.close("all")
    assert not result.failed, report.getvalue()


def test_documentation_site_lists_the_whole_api():
    import logarithma as lg

    pages = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "documentation/api").glob("*.md"))
    names = {n for n in lg.__all__ if not n.startswith("__")}
    missing = sorted(n for n in names if not re.search(rf"(autofunction:: |[:,] ){n}\b", pages))
    assert not missing


def test_readme_quick_start_runs_standalone():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    block = re.search(r"## Quick Start\s+```python\n(.*?)```", text, re.S).group(1)
    with contextlib.redirect_stdout(io.StringIO()):
        exec(compile(block, "README.md#quick-start", "exec"), {})


def test_generate_tree_graph_on_current_networkx():
    # regression: nx.random_tree was removed in NetworkX 3.4
    from logarithma.utils import generate_tree_graph

    G = generate_tree_graph(20, seed=1)
    assert G.number_of_nodes() == 20 and G.number_of_edges() == 19
