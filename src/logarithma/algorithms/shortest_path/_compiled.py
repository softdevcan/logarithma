"""
Shared entry for algorithms that run on the Rust core.

``prepare`` turns the user's graph (a NetworkX graph or an ``lg.Graph``) into
an ``lg.Graph`` and applies the checks every compiled algorithm needs.
"""

import math
from typing import Any, Optional

from logarithma.algorithms.exceptions import (
    EmptyGraphError,
    NegativeWeightError,
    UnsupportedInputError,
)
from logarithma.graph import Graph


def as_cutoff(cutoff: Any) -> Optional[float]:
    """``cutoff`` as a float for the core; ints beyond float range become +-inf
    (NetworkX compares exact ints, so a huge cutoff means "no limit")."""
    if cutoff is None:
        return None
    try:
        return float(cutoff)
    except OverflowError:
        return math.inf if cutoff > 0 else -math.inf
    except (TypeError, ValueError):
        raise UnsupportedInputError("cutoff", f"expected a number or None, got {cutoff!r}") from None


def prepare(
    graph: Any,
    weight: str,
    algorithm: str,
    *,
    with_pred: bool = False,
    nonnegative: bool = True,
) -> Graph:
    """Compile ``graph`` (or reuse an ``lg.Graph``) and validate it for ``algorithm``.

    Raises:
        UnsupportedInputError: ``graph`` is not a NetworkX graph / ``lg.Graph``, ``weight``
            is not a str, or an ``lg.Graph`` was compiled with a different ``weight``.
        InvalidWeightError:    An edge weight is NaN or not a real number.
        EmptyGraphError:       The graph has no nodes.
        NegativeWeightError:   ``nonnegative`` and some edge weight is negative
            (anywhere in the graph, not only on reachable edges).
    """
    if isinstance(graph, Graph):
        if weight != graph.weight:
            raise UnsupportedInputError(
                "weight",
                f"this lg.Graph was compiled with weight={graph.weight!r}, got weight={weight!r}; "
                f"compile it again with lg.Graph(G, weight={weight!r})",
            )
        g = graph
    else:
        g = Graph._compile(graph, weight, with_pred)
    if len(g) == 0:
        raise EmptyGraphError(algorithm)
    if nonnegative:
        neg = g.negative_arc()
        if neg is not None:
            raise NegativeWeightError(neg[0], neg[1], neg[2], algorithm)
    return g
