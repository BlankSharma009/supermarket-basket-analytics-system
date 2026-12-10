"""Charts for the dashboard and the report (FR-33, FR-36).

Charts are built with matplotlib's object API (``Figure``) rather than
``pyplot``, so no global state is shared between Streamlit sessions and no
display is needed. Every chart has a title, labelled axes and readable
labels, and uses one consistent palette.
"""

from __future__ import annotations

import math
import re
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # headless: render to files and the dashboard only
from matplotlib.figure import Figure  # noqa: E402

from basket_analytics.exceptions import ValidationError  # noqa: E402
from basket_analytics.logging_setup import ActivityLogger  # noqa: E402
from basket_analytics.services.algorithm_service import AlgorithmService  # noqa: E402
from basket_analytics.services.analytics import BasketAnalytics  # noqa: E402

PRIMARY = "#2563eb"
SECONDARY = "#94a3b8"
ACCENT = "#f59e0b"
TEXT = "#0f172a"
_SAFE_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")


def _style(ax, title: str, xlabel: str, ylabel: str) -> None:
    ax.set_title(title, fontsize=13, color=TEXT, loc="left", pad=12, fontweight="bold")
    ax.set_xlabel(xlabel, color=TEXT)
    ax.set_ylabel(ylabel, color=TEXT)
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="both", alpha=0.25)
    ax.set_axisbelow(True)


class VisualisationService:
    def __init__(
        self,
        analytics: BasketAnalytics,
        algorithms: AlgorithmService,
        output_dir: Path,
        activity: ActivityLogger,
    ) -> None:
        self.analytics = analytics
        self.algorithms = algorithms
        self.output_dir = Path(output_dir)
        self.activity = activity

    # -- charts -----------------------------------------------------------------------

    def top_items_chart(self, n: int = 10) -> Figure:
        data = self.analytics.top_items(n).iloc[::-1]
        fig = Figure(figsize=(9, max(3.5, 0.42 * len(data) + 1.2)), layout="constrained")
        ax = fig.subplots()
        ax.barh(data["item_name"], data["basket_count"], color=PRIMARY)
        for y, value in enumerate(data["basket_count"]):
            ax.text(value, y, f" {value:,}", va="center", fontsize=9, color=TEXT)
        _style(ax, f"Top {len(data)} items by number of baskets", "Baskets containing the item", "")
        ax.grid(axis="y", visible=False)
        return fig

    def monthly_trend_chart(self) -> Figure:
        data = self.analytics.monthly_activity()
        fig = Figure(figsize=(10, 4.2), layout="constrained")
        ax = fig.subplots()
        ax.plot(
            data["purchase_year_month"],
            data["basket_count"],
            marker="o",
            color=PRIMARY,
            linewidth=2,
        )
        _style(ax, "Baskets per month", "Month", "Baskets")
        ax.set_ylim(bottom=0)
        ax.tick_params(axis="x", rotation=60, labelsize=8)
        return fig

    def active_members_chart(self, n: int = 10) -> Figure:
        data = self.analytics.active_members(n).iloc[::-1]
        fig = Figure(figsize=(9, max(3.5, 0.42 * len(data) + 1.2)), layout="constrained")
        ax = fig.subplots()
        ax.barh(data["member_key"], data["basket_count"], color=PRIMARY)
        _style(ax, f"Top {len(data)} most active members (pseudonymised)", "Baskets", "")
        ax.tick_params(axis="y", labelsize=8)
        ax.grid(axis="y", visible=False)
        return fig

    def basket_size_chart(self) -> Figure:
        data = self.analytics.basket_size_distribution()
        stats = self.analytics.basket_size_stats()
        fig = Figure(figsize=(8, 4.2), layout="constrained")
        ax = fig.subplots()
        ax.bar(data["basket_size"], data["basket_count"], color=PRIMARY, width=0.8)
        if stats.get("mean_size") is not None:
            ax.axvline(
                stats["mean_size"],
                color=ACCENT,
                linestyle="--",
                linewidth=1.5,
                label=f"mean {stats['mean_size']:.2f}",
            )
            ax.legend(frameon=False)
        _style(ax, "Basket size distribution", "Distinct items in basket", "Baskets")
        ax.set_xticks(list(data["basket_size"]))
        return fig

    def category_chart(self) -> Figure:
        data = self.analytics.categories()
        data = data[data["basket_count"] > 0].iloc[::-1]
        fig = Figure(figsize=(9, max(3.5, 0.38 * len(data) + 1.2)), layout="constrained")
        ax = fig.subplots()
        ax.barh(data["category_name"], data["basket_share_pct"], color=PRIMARY)
        _style(ax, "Share of baskets containing each category", "% of baskets", "")
        ax.grid(axis="y", visible=False)
        return fig

    def weekday_chart(self) -> Figure:
        data = self.analytics.weekdays()
        fig = Figure(figsize=(7, 4), layout="constrained")
        ax = fig.subplots()
        colours = [ACCENT if weekend else PRIMARY for weekend in data["is_weekend"]]
        ax.bar(data["day_name"], data["baskets_per_day"], color=colours)
        _style(ax, "Average baskets per trading day", "Day of week", "Baskets per day")
        return fig

    def network_chart(self, top_n: int = 15, min_weight: int = 50) -> Figure:
        """Co-occurrence network of the most frequent items (circular layout).

        Node area shows how many baskets contain the item; edge width shows how
        many baskets contain both. Edges below ``min_weight`` are hidden.
        """
        if not 2 <= top_n <= 40:
            raise ValidationError("Show between 2 and 40 items in the network.")
        graph = self.algorithms.graph()
        counts = graph.item_basket_counts()
        nodes = [name for name, _ in sorted(counts.items(), key=lambda x: (-x[1], x[0]))[:top_n]]
        positions = {
            name: (math.cos(2 * math.pi * i / len(nodes)), math.sin(2 * math.pi * i / len(nodes)))
            for i, name in enumerate(nodes)
        }
        fig = Figure(figsize=(9, 9), layout="constrained")
        ax = fig.subplots()
        edges = [
            (a, b, graph.edge_weight(a, b))
            for i, a in enumerate(nodes)
            for b in nodes[i + 1 :]
            if graph.edge_weight(a, b) >= min_weight
        ]
        heaviest = max((w for _, _, w in edges), default=1)
        for a, b, weight in sorted(edges, key=lambda e: e[2]):
            (x1, y1), (x2, y2) = positions[a], positions[b]
            ax.plot(
                [x1, x2],
                [y1, y2],
                color=SECONDARY,
                linewidth=0.5 + 5 * weight / heaviest,
                alpha=0.35 + 0.6 * weight / heaviest,
                zorder=1,
            )
        largest = max((counts[n] for n in nodes), default=1)
        for name in nodes:
            x, y = positions[name]
            ax.scatter(
                [x],
                [y],
                s=200 + 2200 * counts[name] / largest,
                color=PRIMARY,
                zorder=2,
                edgecolors="white",
                linewidths=1.5,
            )
            offset = 1.12 + 0.12 * counts[name] / largest
            ha = "left" if x > 0.3 else "right" if x < -0.3 else "center"
            ax.annotate(name, (x * offset, y * offset), ha=ha, va="center", fontsize=9, color=TEXT)
        ax.set_title(
            f"Co-occurrence network: top {len(nodes)} items, "
            f"edges with at least {min_weight} shared baskets",
            fontsize=12,
            color=TEXT,
            loc="left",
            fontweight="bold",
        )
        ax.set_xlim(-1.75, 1.75)
        ax.set_ylim(-1.35, 1.35)
        ax.set_aspect("equal")
        ax.axis("off")
        return fig

    # -- charts from any table (filtered views, recommendations) ------------------------

    @staticmethod
    def bar_chart(frame, label: str, value: str, title: str, xlabel: str) -> Figure:
        """Horizontal bar chart of ``value`` per ``label``, largest at the top."""
        data = frame.iloc[::-1]
        fig = Figure(figsize=(9, max(3.0, 0.42 * len(data) + 1.2)), layout="constrained")
        ax = fig.subplots()
        ax.barh(data[label].astype(str), data[value], color=PRIMARY)
        for y, number in enumerate(data[value]):
            text = f" {number:,.2f}" if isinstance(number, float) else f" {number:,}"
            ax.text(number, y, text, va="center", fontsize=9, color=TEXT)
        _style(ax, title, xlabel, "")
        ax.grid(axis="y", visible=False)
        return fig

    @staticmethod
    def line_chart(frame, x: str, y: str, title: str, xlabel: str, ylabel: str) -> Figure:
        fig = Figure(figsize=(10, 4.2), layout="constrained")
        ax = fig.subplots()
        ax.plot(frame[x].astype(str), frame[y], marker="o", color=PRIMARY, linewidth=2)
        _style(ax, title, xlabel, ylabel)
        ax.set_ylim(bottom=0)
        ax.tick_params(axis="x", rotation=60, labelsize=8)
        if len(frame) > 40:  # daily data: show about 20 labels
            step = max(1, len(frame) // 20)
            for i, tick in enumerate(ax.get_xticklabels()):
                tick.set_visible(i % step == 0)
        return fig

    # -- saving -------------------------------------------------------------------------

    def save(self, figure: Figure, name: str, dpi: int = 200) -> Path:
        """Save as ``<output_dir>/charts/<name>.png``. Names are restricted to a safe set
        of characters, so a chart name can never write outside the output folder."""
        if not _SAFE_NAME.fullmatch(name):
            raise ValidationError("Chart name may use letters, digits, '-' and '_' only (max 64).")
        path = self.output_dir / "charts" / f"{name}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        figure.savefig(path, dpi=dpi, facecolor="white")
        self.activity.record("chart_saved", name=name)
        return path

    def save_all(self) -> list[Path]:
        """Every report chart as PNG (FR-36)."""
        charts = {
            "top_items": self.top_items_chart,
            "monthly_trend": self.monthly_trend_chart,
            "active_members": self.active_members_chart,
            "basket_sizes": self.basket_size_chart,
            "categories": self.category_chart,
            "weekdays": self.weekday_chart,
            "co_occurrence_network": self.network_chart,
        }
        return [self.save(build(), name) for name, build in charts.items()]
