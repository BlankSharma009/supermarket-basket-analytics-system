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
FocusKind = Literal["item", "category"]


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


@dataclass(frozen=True)
class Link:
    """One edge of a focus graph: how ``partner`` relates to the centre."""

    partner: str
    category: str  # the partner's category (for a category graph: itself)
    group: str  # the partner's category group, used for colour
    together: int  # baskets containing both
    partner_baskets: int  # baskets containing the partner
    confidence: float  # share of the centre's baskets that also contain the partner
    lift: float  # > 1: bought together more often than chance


@dataclass(frozen=True)
class FocusGraph:
    """An item (or category) at the centre, its strongest partners and the links among them."""

    kind: FocusKind
    centre: str
    centre_group: str
    centre_baskets: int
    basket_count: int
    rank_by: RankBy
    min_together: int
    links: list[Link]
    # Partner-to-partner edges (a, b, together, lift), strongest first.
    cross_links: list[tuple[str, str, int, float]]


@dataclass(frozen=True)
class PairMatrix:
    """Shared baskets and lift for every pair of the most popular items."""

    items: list[str]
    groups: list[str]
    together: list[list[int]]
    lift: list[list[float]]
    basket_count: int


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
        self._categories: dict[str, tuple[str, str]] | None = None
        self._category_graph: CoOccurrenceGraph | None = None
        self._category_version: tuple[int, ...] | None = None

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

    def item_categories(self) -> dict[str, tuple[str, str]]:
        """``{item: (category, category group)}`` for every catalogue item."""
        self._refresh_categories()
        return dict(self._categories or {})

    def category_graph(self) -> CoOccurrenceGraph:
        """Co-occurrence of categories: an edge counts baskets with items of both."""
        self._refresh_categories()
        return self._category_graph or CoOccurrenceGraph()

    def _refresh_categories(self) -> None:
        version = self.baskets.data_version()
        if self._category_graph is not None and version == self._category_version:
            return
        groups = {c.category_name: c.category_group for c in self.baskets.list_categories()}
        mapping = {
            item.item_name: (item.category_name, groups.get(item.category_name, "Other"))
            for item in self.baskets.list_items()
        }
        graph = CoOccurrenceGraph.from_baskets(
            {mapping.get(name, ("Uncategorised", "Other"))[0] for name in basket}
            for basket in self.baskets.basket_item_sets()
        )
        with self._lock:
            self._categories, self._category_graph = mapping, graph
            self._category_version = version

    def categories(self) -> list[str]:
        """Categories that appear in at least one basket."""
        return self.category_graph().nodes()

    def focus(
        self,
        name: str,
        kind: FocusKind = "item",
        k: int = 8,
        rank_by: RankBy = "lift",
        min_together: int = 10,
        cross_links: int = 8,
    ) -> FocusGraph:
        """The ``k`` strongest partners of an item or category, for the focus chart.

        Partners must share at least ``min_together`` baskets with the centre
        (rare pairs get extreme lift by chance). ``cross_links`` keeps that many
        partner-to-partner edges, strongest lift first, so the chart can show
        which partners are also bought with each other.
        """
        _check_k(k)
        if kind not in ("item", "category"):
            raise ValidationError("kind must be 'item' or 'category'.")
        if rank_by not in ("count", "confidence", "lift"):
            raise ValidationError("rank_by must be 'count', 'confidence' or 'lift'.")
        if isinstance(min_together, bool) or not isinstance(min_together, int) or min_together < 1:
            raise ValidationError("min_together must be a whole number of at least 1.")
        categories = self.item_categories()
        if kind == "item":
            graph, centre = self.graph(), self._resolve(name)
            group_of = {item: group for item, (_, group) in categories.items()}
            category_of = {item: category for item, (category, _) in categories.items()}
        else:
            graph, centre = self.category_graph(), name
            if centre not in graph:
                raise ValidationError(f"No baskets contain the category '{name}'.")
            group_of = {category: group for _, (category, group) in categories.items()}
            category_of = {category: category for category in graph.nodes()}
        ranked: list[tuple[str, tuple[float, int]]] = []
        edges = {}
        for partner, weight in graph.neighbours(centre).items():
            if weight < min_together:
                continue
            edge = graph.edge_stats(centre, partner)
            edges[partner] = edge
            score = {"count": edge.together, "confidence": edge.confidence, "lift": edge.lift}
            ranked.append((partner, (score[rank_by], edge.together)))
        best = [partner for partner, _ in top_k(ranked, k)]
        links = [
            Link(
                partner,
                category_of.get(partner, "Uncategorised"),
                group_of.get(partner, "Other"),
                edges[partner].together,
                graph.item_basket_count(partner),
                round(edges[partner].confidence, 6),
                round(edges[partner].lift, 6),
            )
            for partner in best
        ]
        pairs = []
        for i, a in enumerate(best):
            for b in best[i + 1 :]:
                together = graph.edge_weight(a, b)
                if together >= min_together:
                    pairs.append((a, b, together, round(graph.edge_stats(a, b).lift, 6)))
        pairs.sort(key=lambda edge: (-edge[3], -edge[2], edge[0], edge[1]))
        self.activity.record(
            "graph_focus", kind=kind, centre=centre, k=k, rank_by=rank_by, links=len(links)
        )
        return FocusGraph(
            kind,
            centre,
            group_of.get(centre, "Other"),
            graph.item_basket_count(centre),
            graph.basket_count,
            rank_by,
            min_together,
            links,
            pairs[:cross_links],
        )

    def pair_matrix(self, top_n: int = 15) -> PairMatrix:
        """Shared baskets and lift between each pair of the ``top_n`` most popular items."""
        if isinstance(top_n, bool) or not isinstance(top_n, int) or not 2 <= top_n <= 40:
            raise ValidationError("Show between 2 and 40 items in the matrix.")
        graph = self.graph()
        items = [name for name, _ in top_k(graph.item_basket_counts().items(), top_n)]
        categories = self.item_categories()
        together = [[graph.edge_weight(a, b) if a != b else 0 for b in items] for a in items]
        lift = [
            [round(graph.edge_stats(a, b).lift, 6) if a != b else 0.0 for b in items] for a in items
        ]
        return PairMatrix(
            items,
            [categories.get(item, ("", "Other"))[1] for item in items],
            together,
            lift,
            graph.basket_count,
        )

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
