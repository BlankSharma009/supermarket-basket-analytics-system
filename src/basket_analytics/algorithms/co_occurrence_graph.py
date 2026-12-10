"""Item co-occurrence graph stored as a weighted adjacency list (FR-29).

Nodes are item names. An undirected edge between items *a* and *b* carries
the number of baskets that contain both. The structure is a dictionary of
dictionaries, ``adjacency[a][b] == adjacency[b][a] == weight``, which gives
O(1) average lookup of an edge and O(d) iteration over an item's d neighbours.

Let B be the number of baskets, m the largest number of distinct items in a
basket, V the number of items and E the number of item pairs seen together.

========================  ===============  ===========
Operation                 Time             Space
========================  ===============  ===========
build from B baskets      O(B * m^2)       O(V + E)
edge weight, degree       O(1)             O(1)
neighbours of an item     O(d)             O(d)
weighted degree           O(d)             O(1)
========================  ===============  ===========

On the coursework data, B = 14,963, m = 10, V = 167, so the m^2 term is small
and a full build takes a few tens of milliseconds.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from itertools import combinations


@dataclass(frozen=True)
class EdgeStats:
    """Association measures for the rule ``source -> target``."""

    source: str
    target: str
    together: int  # baskets containing both
    support: float  # together / all baskets
    confidence: float  # together / baskets containing source
    lift: float  # confidence / (baskets containing target / all baskets)


class CoOccurrenceGraph:
    def __init__(self) -> None:
        self._adjacency: dict[str, dict[str, int]] = {}
        self._item_baskets: dict[str, int] = {}
        self._basket_count = 0

    @classmethod
    def from_baskets(cls, baskets: Iterable[Iterable[str]]) -> CoOccurrenceGraph:
        graph = cls()
        for basket in baskets:
            graph.add_basket(basket)
        return graph

    # -- building ---------------------------------------------------------------

    def add_basket(self, items: Iterable[str]) -> None:
        """Add one basket. Repeats of an item inside a basket count once.

        Empty baskets still count towards the basket total, because they are
        baskets in which no pair occurred (this keeps support honest).
        """
        unique = sorted(set(items))
        self._basket_count += 1
        for item in unique:
            self._item_baskets[item] = self._item_baskets.get(item, 0) + 1
            self._adjacency.setdefault(item, {})
        for a, b in combinations(unique, 2):
            self._adjacency[a][b] = self._adjacency[a].get(b, 0) + 1
            self._adjacency[b][a] = self._adjacency[b].get(a, 0) + 1

    # -- queries ----------------------------------------------------------------

    @property
    def basket_count(self) -> int:
        return self._basket_count

    @property
    def node_count(self) -> int:
        return len(self._adjacency)

    @property
    def edge_count(self) -> int:
        return sum(len(n) for n in self._adjacency.values()) // 2

    def __contains__(self, item: object) -> bool:
        return item in self._adjacency

    def nodes(self) -> list[str]:
        return sorted(self._adjacency)

    def edges(self) -> Iterator[tuple[str, str, int]]:
        """Each undirected edge once, as (a, b, weight) with a < b."""
        for a, neighbours in self._adjacency.items():
            for b, weight in neighbours.items():
                if a < b:
                    yield a, b, weight

    def neighbours(self, item: str) -> dict[str, int]:
        """A copy of ``{neighbour: weight}``; empty for unknown items."""
        return dict(self._adjacency.get(item, {}))

    def edge_weight(self, a: str, b: str) -> int:
        return self._adjacency.get(a, {}).get(b, 0)

    def degree(self, item: str) -> int:
        return len(self._adjacency.get(item, {}))

    def weighted_degree(self, item: str) -> int:
        return sum(self._adjacency.get(item, {}).values())

    def item_basket_count(self, item: str) -> int:
        return self._item_baskets.get(item, 0)

    def item_basket_counts(self) -> dict[str, int]:
        return dict(self._item_baskets)

    def edge_stats(self, source: str, target: str) -> EdgeStats:
        """Support, confidence and lift for ``source -> target`` (FR-25)."""
        together = self.edge_weight(source, target)
        n = self._basket_count
        source_n = self._item_baskets.get(source, 0)
        target_n = self._item_baskets.get(target, 0)
        support = together / n if n else 0.0
        confidence = together / source_n if source_n else 0.0
        lift = confidence / (target_n / n) if n and target_n else 0.0
        return EdgeStats(source, target, together, support, confidence, lift)
