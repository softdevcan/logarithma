"""Sphinx configuration (docs/ is the maintainers' untracked notes, hence documentation/)."""

import logarithma

project = "logarithma"
author = "Can AKYILDIRIM"
copyright = "2025-2027, Can AKYILDIRIM"
version = release = logarithma.__version__

extensions = [
    "myst_parser",
    "sphinx.ext.autodoc",
    "sphinx.ext.napoleon",
    "sphinx.ext.intersphinx",
]
exclude_patterns = ["_build"]

html_theme = "furo"
html_title = f"logarithma {release}"

myst_enable_extensions = ["colon_fence"]
myst_heading_anchors = 3

autodoc_member_order = "bysource"
autodoc_typehints = "none"  # the docstrings describe the parameters
napoleon_custom_sections = [
    "Time Complexity",
    "Space Complexity",
    "Complexity",
    ("When to use", "notes"),
]

intersphinx_mapping = {
    "python": ("https://docs.python.org/3", None),
    "networkx": ("https://networkx.org/documentation/stable", None),
}
