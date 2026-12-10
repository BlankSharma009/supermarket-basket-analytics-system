"""Top-k selection with a bounded min-heap (FR-30, FR-32, NFR-07).

Sorting n candidates costs O(n log n). Keeping a heap of at most k entries
costs O(n log k) time and O(k) space, because each candidate is compared with
the smallest of the current best k and replaces it only if it is better.

Ties are broken by key in ascending order, so results are deterministic and
can be compared exactly with SQL ``ORDER BY score DESC, key ASC LIMIT k``.
"""

from __future__ import annotations

import heapq
from collections.abc import Hashable, Iterable
from functools import total_ordering
from typing import Any, TypeVar

K = TypeVar("K", bound=Hashable)


@total_ordering
class _Entry:
    """Heap entry ordered so that the *worst* candidate is the heap minimum.

    Worse means a lower score, or the same score with a larger key.
    """

    __slots__ = ("key", "score")

    def __init__(self, score: float, key: Any) -> None:
        self.score = score
        self.key = key

    def __lt__(self, other: _Entry) -> bool:
        if self.score != other.score:
            return self.score < other.score
        return self.key > other.key

    def __eq__(self, other: object) -> bool:
        return isinstance(other, _Entry) and (self.score, self.key) == (other.score, other.key)


def top_k(scores: Iterable[tuple[K, float]], k: int) -> list[tuple[K, float]]:
    """Return the k highest-scoring ``(key, score)`` pairs, best first.

    ``k <= 0`` or no candidates give an empty list; ``k`` larger than the
    number of candidates returns them all, sorted.
    """
    if isinstance(k, bool) or not isinstance(k, int):
        raise TypeError("k must be an int")
    if k <= 0:
        return []
    heap: list[_Entry] = []
    for key, score in scores:
        entry = _Entry(score, key)
        if len(heap) < k:
            heapq.heappush(heap, entry)
        elif heap[0] < entry:
            heapq.heapreplace(heap, entry)
    best = sorted(heap, reverse=True)
    return [(e.key, e.score) for e in best]
