"""
D of Lemma 3.3 (Duan et al., 2025) by its interface
===================================================

Duan, Mao, Mao, Shu, Yin (2025), "Breaking the Sorting Barrier for Directed
Single-Source Shortest Paths", arXiv:2504.17033v2, Lemma 3.3.

BMSSP (Algorithm 3) keeps its frontier in a structure D with

    Insert(key, value)     keep the smaller value per key
    BatchPrepend(pairs)    insert values all smaller than any value in D
    Delete(key)            remove a key (Castro et al., arXiv:2511.03007: completed
                           nodes leave D, keeping Remark 3.8's U_i disjoint)
    Pull()                 the M smallest (key, value) and a separator x: x = B if
                           D is now empty, else max(S') < x <= min(D)

``PullHeap`` implements that contract on a binary heap with lazy deletion. It is
NOT the lemma's block-linked-list structure and does not meet its amortized
bounds (Insert here is O(log N)); the paper's time bound needs that structure,
deferred by decision (2026-12-09, see shortest_path/CLAUDE.md). Values are
Assumption 2.1 keys (d, alpha, node): distinct, so the separator is strict.

The earlier ``BlockHeap`` (a simplified block list) was removed in 0.9.0: it
kept stale copies in D0, collected Pull's blocks greedily and scanned all of D
per Pull (deviations #10, #12, #13 of the 2026-12-09 paper review).
"""

from __future__ import annotations

import heapq
from typing import Any, Dict, Iterable, List, Tuple


class PullHeap:
    """Lemma 3.3's interface (Insert, BatchPrepend, Delete, Pull) on a lazy heap.

    Args:
        M: Pull size (2^{(l-1)t} at recursion level l).
        B: Upper bound returned as the separator once D is empty.
    """

    __slots__ = ("M", "B", "_val", "_heap")

    def __init__(self, M: int, B: Any) -> None:
        self.M = M
        self.B = B
        self._val: Dict[Any, Any] = {}
        self._heap: List[Tuple[Any, Any]] = []

    def __len__(self) -> int:
        return len(self._val)

    def insert(self, key: Any, value: Any) -> None:
        """Keep ``value`` for ``key`` if it is smaller than the one held."""
        old = self._val.get(key)
        if old is None or value < old:
            self._val[key] = value
            heapq.heappush(self._heap, (value, key))

    def batch_prepend(self, pairs: Iterable[Tuple[Any, Any]]) -> None:
        """Insert (key, value) pairs; the algorithm only passes values below min(D)."""
        for key, value in pairs:
            self.insert(key, value)

    def delete(self, key: Any) -> None:
        """Remove ``key`` if present (its heap entries become stale)."""
        self._val.pop(key, None)

    def is_empty(self) -> bool:
        return not self._val

    def min_value(self) -> Any:
        """Smallest value held (D must not be empty)."""
        return self._top()[0]

    def _top(self):
        heap, val = self._heap, self._val
        while heap and val.get(heap[0][1]) != heap[0][0]:
            heapq.heappop(heap)
        return heap[0] if heap else None

    def pull(self) -> Tuple[Dict[Any, Any], Any]:
        """Remove and return the M smallest as ``{key: value}`` with the separator x."""
        out: Dict[Any, Any] = {}
        while len(out) < self.M:
            top = self._top()
            if top is None:
                break
            value, key = heapq.heappop(self._heap)
            del self._val[key]
            out[key] = value
        top = self._top()
        return out, (top[0] if top is not None else self.B)
