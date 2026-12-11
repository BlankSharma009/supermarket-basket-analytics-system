"""Recommendations, graph exploration and heap-vs-SQL checks (FR-26, FR-29 to FR-32)."""

from __future__ import annotations

import threading
import time
from collections import defaultdict
from dataclasses import dataclass
from typing import Literal

from basket_analytics.algorithms import CoOccurrenceGraph, bfs_neighbourhood, shortest_path, top_k
from basket_analytics.exceptions import ValidationError
from basket_analytics.logging_setup import ActivityLogger
from basket_analytics.models import LineFilter
from basket_analytics.repositories.ports import AnalyticsQueries, BasketRepository

RankBy = Literal["count", "confidence", "lift"]


@dataclass(frozen=True)
class Recommendation:
    item_name: str
    together: int  # baskets containing both items
    confidence: float  # P(recommended item | chosen item)
    lift: float  # > 1: bought together more often than chance


@dataclass(frozen=True)
class RankingComparison:
    """Heap result next to the equivalent SQL ORDER BY ... LIMIT result (FR-32)."""

    what: str
    k: int
    heap: list[tuple[object, object]]
    sql: list[tuple[object, object]]
    heap_ms: float
    sql_ms: float

    @property
    def matches(self) -> bool:
        return self.heap == self.sql


def _check_k(k: object, label: str = "k") -> int:
    if isinstance(k, bool) or not isinstance(k, int) or not 1 <= k <= 1000:
        raise ValidationError(f"{label} must be a whole number from 1 to 1000.")
    return k


class AlgorithmService:
    """Owns the in-memory co-occurrence graph and the algorithms that use it.

    The graph is built from ``BasketRepository.basket_item_sets()`` and cached.
    Before each use the service compares ``data_version()`` with the version
    the graph was built from, and rebuilds after any import or CRUD change.
    SQLite stays the single source of truth.
    """

    def __init__(
        self, baskets: BasketRepository, queries: AnalyticsQueries, activity: ActivityLogger
    ) -> None:
        self.baskets = baskets
        self.queries = queries
        self.activity = activity
        self._graph: CoOccurrenceGraph | None = None
        self._graph_version: tuple[int, ...] | None = None
        self._lock = threading.Lock()
        self.build_count = 0

    # -- graph ------------------------------------------------------------------

    def graph(self) -> CoOccurrenceGraph:
        version = self.baskets.data_version()
        with self._lock:
            if self._graph is None or version != self._graph_version:
                started = time.perf_counter()
                self._graph = CoOccurrenceGraph.from_baskets(self.baskets.basket_item_sets())
                self._graph_version = version
                self.build_count += 1
                self.activity.record(
                    "graph_build",
                    nodes=self._graph.node_count,
                    edges=self._graph.edge_count,
                    ms=round((time.perf_counter() - started) * 1000, 1),
                )
            return self._graph

    def _resolve(self, item_name: str) -> str:
        """Canonical item name for user input (case, spacing and aliases)."""
        return self.baskets.get_item(item_name).item_name

    # -- recommendations (FR-26, FR-30) ---------------------------------------------

    def recommend(
        self, item_name: str, k: int = 5, rank_by: RankBy = "count", min_together: int = 1
    ) -> list[Recommendation]:
        """ "Customers who bought this also bought..." using a bounded heap.

        ``rank_by="count"`` favours popular items; ``"lift"`` favours items
        that are bought together more than chance, which is often more useful
        here because most popular pairs have lift below 1. ``min_together``
        removes pairs seen only a handful of times, which otherwise dominate a
        lift ranking.
        """
        _check_k(k)
        if rank_by not in ("count", "confidence", "lift"):
            raise ValidationError("rank_by must be 'count', 'confidence' or 'lift'.")
        if isinstance(min_together, bool) or not isinstance(min_together, int) or min_together < 1:
            raise ValidationError("min_together must be a whole number of at least 1.")
        item = self._resolve(item_name)
        graph = self.graph()
        candidates: list[tuple[str, tuple[float, int]]] = []
        stats = {}
        for neighbour, weight in graph.neighbours(item).items():
            if weight < min_together:
                continue
            edge = graph.edge_stats(item, neighbour)
            stats[neighbour] = edge
            primary = {"count": edge.together, "confidence": edge.confidence, "lift": edge.lift}[
                rank_by
            ]
            candidates.append((neighbour, (primary, edge.together)))
        best = top_k(candidates, k)
        self.activity.record("recommend", item=item, k=k, rank_by=rank_by, results=len(best))
        return [
            Recommendation(
                name,
                stats[name].together,
                round(stats[name].confidence, 6),
                round(stats[name].lift, 6),
            )
            for name, _ in best
        ]

    # -- graph exploration (FR-31) ----------------------------------------------------

    def neighbourhood(
        self, item_name: str, hops: int = 1, min_weight: int = 1
    ) -> list[tuple[str, int]]:
        if isinstance(hops, bool) or not isinstance(hops, int) or not 1 <= hops <= 10:
            raise ValidationError("Hops must be a whole number from 1 to 10.")
        if isinstance(min_weight, bool) or not isinstance(min_weight, int) or min_weight < 1:
            raise ValidationError("Minimum weight must be a whole number of at least 1.")
        item = self._resolve(item_name)
        result = bfs_neighbourhood(self.graph(), item, hops, min_weight)
        self.activity.record("bfs", item=item, hops=hops, min_weight=min_weight, found=len(result))
        return result

    def path_between(self, start: str, goal: str, min_weight: int = 1) -> list[str] | None:
        return shortest_path(self.graph(), self._resolve(start), self._resolve(goal), min_weight)

    def most_connected(self, k: int = 10, weighted: bool = False) -> list[tuple[str, int]]:
        """Items with the most distinct (or weighted) co-purchase partners."""
        _check_k(k)
        graph = self.graph()
        score = graph.weighted_degree if weighted else graph.degree
        return [
            (name, int(value)) for name, value in top_k(((n, score(n)) for n in graph.nodes()), k)
        ]

    # -- heap vs SQL (FR-32) ------------------------------------------------------------

    def _timed_sql(self, name: str, k: int) -> tuple[list[tuple], float]:
        started = time.perf_counter()
        result = self.queries.run(name, {"limit": k}).as_dicts()
        return result, (time.perf_counter() - started) * 1000

    def compare_top_items(self, k: int = 10) -> RankingComparison:
        return self._report(self._top_items_run(k))

    def compare_top_members(self, k: int = 10) -> RankingComparison:
        return self._report(self._top_members_run(k))

    def compare_largest_baskets(self, k: int = 10) -> RankingComparison:
        return self._report(self._largest_baskets_run(k))

    def benchmark(self, k: int = 10, repeats: int = 5) -> list[RankingComparison]:
        """Every ranking ``repeats`` times, for timing statistics (one log line)."""
        _check_k(k)
        _check_k(repeats, "repeats")
        if repeats > 50:
            raise ValidationError("repeats must be a whole number from 1 to 50.")
        runs = [
            run(k)
            for _ in range(repeats)
            for run in (self._top_items_run, self._top_members_run, self._largest_baskets_run)
        ]
        self.activity.record(
            "heap_vs_sql_benchmark",
            k=k,
            repeats=repeats,
            all_match=all(r.matches for r in runs),
        )
        return runs

    def scaling(self, ks: list[int], repeats: int = 3) -> list[RankingComparison]:
        """Top items by baskets for each k, to show how both methods scale with k."""
        runs = [self._top_items_run(_check_k(k)) for k in ks for _ in range(repeats)]
        self.activity.record("heap_vs_sql_scaling", ks=len(ks), repeats=repeats)
        return runs

    def _top_items_run(self, k: int) -> RankingComparison:
        _check_k(k)
        graph = self.graph()
        started = time.perf_counter()
        heap = top_k(graph.item_basket_counts().items(), k)
        heap_ms = (time.perf_counter() - started) * 1000
        rows, sql_ms = self._timed_sql("top_items", k)
        sql = [(r["item_name"], r["basket_count"]) for r in rows]
        return RankingComparison("items by baskets", k, heap, sql, heap_ms, sql_ms)

    def _top_members_run(self, k: int) -> RankingComparison:
        """Members by baskets, then lines; keyed by pseudonym."""
        _check_k(k)
        lines = self.queries.all_lines(LineFilter(), pseudonymise=True)
        started = time.perf_counter()
        baskets: dict[str, set[int]] = defaultdict(set)
        line_counts: dict[str, int] = defaultdict(int)
        key_i, tx_i = lines.columns.index("member_key"), lines.columns.index("transaction_id")
        for row in lines.rows:
            baskets[row[key_i]].add(row[tx_i])
            line_counts[row[key_i]] += 1
        ranked = top_k(((m, (len(b), line_counts[m])) for m, b in baskets.items()), k)
        heap_ms = (time.perf_counter() - started) * 1000
        heap = [(member, score) for member, score in ranked]
        rows, sql_ms = self._timed_sql("most_active_members", k)
        sql = [(r["member_key"], (r["basket_count"], r["line_count"])) for r in rows]
        return RankingComparison("members by baskets, lines", k, heap, sql, heap_ms, sql_ms)

    def _largest_baskets_run(self, k: int) -> RankingComparison:
        """Baskets by distinct items. Ties go to the lower basket id, as in SQL."""
        _check_k(k)
        sets = list(self._basket_sizes())
        started = time.perf_counter()
        # top_k breaks ties by ascending key; the key is the basket id.
        heap = top_k(sets, k)
        heap_ms = (time.perf_counter() - started) * 1000
        rows, sql_ms = self._timed_sql("largest_baskets", k)
        sql = [(r["transaction_id"], r["distinct_items"]) for r in rows]
        return RankingComparison("baskets by distinct items", k, heap, sql, heap_ms, sql_ms)

    def _basket_sizes(self):
        lines = self.queries.all_lines(LineFilter(), pseudonymise=True)
        tx_i = lines.columns.index("transaction_id")
        sizes: dict[int, int] = defaultdict(int)
        for row in lines.rows:
            sizes[row[tx_i]] += 1
        return sizes.items()

    def _report(self, comparison: RankingComparison) -> RankingComparison:
        self.activity.record(
            "heap_vs_sql",
            what=comparison.what.replace(" ", "_"),
            k=comparison.k,
            match=comparison.matches,
            heap_ms=round(comparison.heap_ms, 2),
            sql_ms=round(comparison.sql_ms, 2),
        )
        return comparison
