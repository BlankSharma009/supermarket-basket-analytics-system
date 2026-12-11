"""Charts for the dashboard and the report (FR-33, FR-36).

Charts are built with matplotlib's object API (``Figure``) rather than
``pyplot``, so no global state is shared between Streamlit sessions and no
display is needed. Every chart has a title, labelled axes and readable
labels, and uses one consistent palette.
"""

from __future__ import annotations

import math
import re
import textwrap
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # headless: render to files and the dashboard only
from matplotlib.colors import TwoSlopeNorm, to_rgb  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import PathPatch  # noqa: E402
from matplotlib.path import Path as BezierPath  # noqa: E402

from basket_analytics.exceptions import ValidationError  # noqa: E402
from basket_analytics.logging_setup import ActivityLogger  # noqa: E402
from basket_analytics.services.algorithm_service import (  # noqa: E402
    AlgorithmService,
    FocusGraph,
    PairMatrix,
)
from basket_analytics.services.analytics import BasketAnalytics  # noqa: E402

# Same palette as the dashboard theme (frontend/theme.py).
PRIMARY = "#0d9488"
PRIMARY_LIGHT = "#5eead4"
SECONDARY = "#94a3b8"
ACCENT = "#f59e0b"
TEXT = "#0f172a"
MUTED = "#64748b"
INDIGO = "#4f46e5"
ROSE = "#e11d48"
GREEN = "#059669"
LIGHT = "#cbd5e1"
GRID = "#e2e8f0"
NAVY = "#0f172a"

# Node colour = category group of the product.
GROUP_COLOURS = {
    "Fresh food": "#65a30d",
    "Chilled and frozen": "#0284c7",
    "Food cupboard": "#d97706",
    "Drinks": "#7c3aed",
    "Household": "#db2777",
    "Personal care": "#0891b2",
    "Other": "#64748b",
}
# Link colour = lift band: how much more (or less) often than chance.
LIFT_BANDS = [
    (1.3, "#0f766e", "Strong: lift 1.3 or more"),
    (1.1, "#2dd4bf", "Above chance: 1.1 to 1.3"),
    (0.9, "#94a3b8", "About chance: 0.9 to 1.1"),
    (0.0, "#fb7185", "Below chance: under 0.9"),
]


def lift_colour(lift: float) -> str:
    """Colour of the lift band a value falls in."""
    return next(colour for floor, colour, _ in LIFT_BANDS if lift >= floor)


def group_colour(group: str) -> str:
    return GROUP_COLOURS.get(group, GROUP_COLOURS["Other"])


def _lift_legend() -> list[Line2D]:
    return [
        Line2D([], [], color=colour, linewidth=4, label=label) for _, colour, label in LIFT_BANDS
    ]


def _group_legend(groups) -> list[Line2D]:
    return [
        Line2D(
            [],
            [],
            marker="o",
            linestyle="",
            markersize=10,
            markerfacecolor=group_colour(group),
            markeredgecolor="white",
            label=group,
        )
        for group in GROUP_COLOURS
        if group in set(groups)
    ]


_SAFE_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")


def _style(ax, title: str, xlabel: str, ylabel: str) -> None:
    ax.set_title(title, fontsize=13, color=TEXT, loc="left", pad=14, fontweight="bold")
    ax.set_xlabel(xlabel, color=MUTED, fontsize=10, labelpad=8)
    ax.set_ylabel(ylabel, color=MUTED, fontsize=10, labelpad=8)
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=MUTED, length=0, pad=6)
    for label in ax.get_yticklabels() + ax.get_xticklabels():
        label.set_color(TEXT)
    ax.grid(axis="both", color=GRID, linewidth=0.9)
    ax.set_axisbelow(True)


def _ramp(count: int) -> list:
    """Teal shades from light to dark, one per bar (smallest value lightest)."""
    if count <= 0:
        return []
    light, dark = to_rgb(PRIMARY_LIGHT), to_rgb(PRIMARY)
    if count == 1:
        return [dark]
    return [
        tuple(a + (b - a) * i / (count - 1) for a, b in zip(light, dark, strict=True))
        for i in range(count)
    ]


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
        ax.barh(data["item_name"], data["basket_count"], color=_ramp(len(data)), height=0.7)
        for y, value in enumerate(data["basket_count"]):
            ax.text(value, y, f" {value:,}", va="center", fontsize=9, color=MUTED)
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
            markersize=5,
            color=PRIMARY,
            linewidth=2.2,
        )
        ax.fill_between(
            data["purchase_year_month"], data["basket_count"], color=PRIMARY, alpha=0.12
        )
        _style(ax, "Baskets per month", "Month", "Baskets")
        ax.set_ylim(bottom=0)
        ax.tick_params(axis="x", rotation=60, labelsize=8)
        return fig

    def active_members_chart(self, n: int = 10) -> Figure:
        data = self.analytics.active_members(n).iloc[::-1]
        fig = Figure(figsize=(9, max(3.5, 0.42 * len(data) + 1.2)), layout="constrained")
        ax = fig.subplots()
        ax.barh(data["member_key"], data["basket_count"], color=_ramp(len(data)), height=0.7)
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
        ax.barh(data["category_name"], data["basket_share_pct"], color=_ramp(len(data)), height=0.7)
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
                color=lift_colour(graph.edge_stats(a, b).lift),
                linewidth=0.6 + 5 * weight / heaviest,
                alpha=0.45 + 0.5 * weight / heaviest,
                solid_capstyle="round",
                zorder=1,
            )
        groups = {item: group for item, (_, group) in self.algorithms.item_categories().items()}
        largest = max((counts[n] for n in nodes), default=1)
        for name in nodes:
            x, y = positions[name]
            ax.scatter(
                [x],
                [y],
                s=200 + 2200 * counts[name] / largest,
                color=group_colour(groups.get(name, "Other")),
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
        fig.legend(
            handles=_lift_legend() + _group_legend(groups.get(n, "Other") for n in nodes),
            loc="outside lower center",
            ncol=4,
            frameon=False,
            fontsize=8,
        )
        return fig

    @staticmethod
    def focus_chart(focus: FocusGraph) -> Figure:
        """One item (or category) in the centre with its strongest partners around it.

        Each spoke is one link: width = baskets containing both, colour = lift
        band, label = "shared baskets · ×lift". Partner circles are coloured by
        category group and sized by how many baskets contain them. Faint
        curves inside the ring link partners that are also bought together.
        """
        links = focus.links
        fig = Figure(figsize=(12, 9.2), layout="constrained")
        ax = fig.subplots()
        ax.set_xlim(-2.05, 2.05)
        ax.set_ylim(-1.55, 1.5)
        ax.set_aspect("equal")
        ax.axis("off")
        noun = "products" if focus.kind == "item" else "categories"
        rank = {"count": "shared baskets", "lift": "lift", "confidence": "confidence"}
        ax.set_title(
            f"What is bought with {focus.centre}",
            fontsize=15,
            color=TEXT,
            loc="left",
            fontweight="bold",
            pad=22,
        )
        ax.text(
            0,
            1.015,
            f"Top {len(links)} {noun} by {rank[focus.rank_by]} (pairs in at least "
            f"{focus.min_together} baskets). Line width = baskets with both; "
            "colour = lift; label = shared baskets · lift.",
            transform=ax.transAxes,
            fontsize=9.5,
            color=MUTED,
        )
        if not links:
            ax.text(0, 0, "No partner meets the threshold", ha="center", fontsize=12, color=MUTED)
            return fig
        n = len(links)
        angles = [math.pi / 2 - 2 * math.pi * i / n for i in range(n)]
        points = {
            link.partner: (math.cos(a), math.sin(a)) for link, a in zip(links, angles, strict=True)
        }
        heaviest = max(link.together for link in links)
        largest = max([link.partner_baskets for link in links] + [focus.centre_baskets])

        # partner-to-partner links: faint curves bowed towards the centre
        for a, b, together, lift in focus.cross_links:
            (x1, y1), (x2, y2) = points[a], points[b]
            control = ((x1 + x2) * 0.3, (y1 + y2) * 0.3)
            curve = BezierPath(
                [(x1, y1), control, (x2, y2)],
                [BezierPath.MOVETO, BezierPath.CURVE3, BezierPath.CURVE3],
            )
            ax.add_patch(
                PathPatch(
                    curve,
                    facecolor="none",
                    edgecolor=lift_colour(lift),
                    linewidth=0.8 + 1.6 * together / heaviest,
                    linestyle=(0, (4, 3)),
                    alpha=0.55,
                    zorder=1,
                )
            )

        # spokes from the centre, with a label on each
        for index, link in enumerate(links):
            x, y = points[link.partner]
            colour = lift_colour(link.lift)
            ax.plot(
                [0, x],
                [0, y],
                color=colour,
                linewidth=1.5 + 9 * link.together / heaviest,
                solid_capstyle="round",
                alpha=0.9,
                zorder=2,
            )
            at = 0.5 if index % 2 == 0 or n <= 6 else 0.68
            ax.text(
                x * at,
                y * at,
                f"{link.together:,} · ×{link.lift:.2f}",
                ha="center",
                va="center",
                fontsize=8.5,
                fontweight="bold",
                color=TEXT,
                zorder=5,
                bbox={
                    "boxstyle": "round,pad=0.3",
                    "facecolor": "white",
                    "edgecolor": colour,
                    "linewidth": 1.2,
                },
            )

        # partner nodes and their labels
        for link, angle in zip(links, angles, strict=True):
            x, y = points[link.partner]
            size = 350 + 2600 * math.sqrt(link.partner_baskets / largest)
            ax.scatter(
                [x],
                [y],
                s=size,
                color=group_colour(link.group),
                edgecolors="white",
                linewidths=2,
                zorder=3,
            )
            radius = 1.0 + 0.1 + 0.11 * math.sqrt(size / 3000)
            lx, ly = math.cos(angle) * radius, math.sin(angle) * radius
            ha = (
                "left"
                if math.cos(angle) > 0.25
                else "right"
                if math.cos(angle) < -0.25
                else "center"
            )
            va = (
                "bottom" if math.sin(angle) > 0.8 else "top" if math.sin(angle) < -0.8 else "center"
            )
            detail = f"{link.confidence:.1%} of {focus.centre} baskets"
            if focus.kind == "item":
                detail = f"{link.category} · {detail}"
            ax.text(
                lx,
                ly,
                f"{link.partner}\n",
                ha=ha,
                va=va,
                fontsize=10.5,
                fontweight="bold",
                color=TEXT,
                zorder=4,
                linespacing=1.4,
            )
            ax.text(
                lx,
                ly,
                f"\n{detail}",
                ha=ha,
                va=va,
                fontsize=8.5,
                color=MUTED,
                zorder=4,
                linespacing=1.4,
            )

        # centre node: the name wrapped to fit inside the circle
        name = textwrap.fill(focus.centre, 11)
        lines = name.count("\n") + 1
        ax.scatter([0], [0], s=7000, color=NAVY, edgecolors="white", linewidths=3, zorder=6)
        ax.text(
            0,
            0.04 + 0.03 * (lines - 1),
            name,
            ha="center",
            va="center",
            fontsize=10 if lines == 1 else 9,
            fontweight="bold",
            color="white",
            zorder=7,
            linespacing=1.1,
        )
        ax.text(
            0,
            -0.1 - 0.03 * (lines - 1),
            f"{focus.centre_baskets:,} baskets",
            ha="center",
            va="center",
            fontsize=8,
            color="#99f6e4",
            zorder=7,
        )
        handles = _lift_legend() + _group_legend([link.group for link in links])
        if focus.cross_links:
            handles.append(
                Line2D(
                    [],
                    [],
                    color=MUTED,
                    linestyle=(0, (4, 3)),
                    label="Partners also bought together",
                )
            )
        fig.legend(
            handles=handles,
            loc="outside lower center",
            ncol=4,
            frameon=False,
            fontsize=9,
        )
        return fig

    @staticmethod
    def pair_matrix_chart(
        matrix: PairMatrix, measure: str = "lift", min_together: int = 10
    ) -> Figure:
        """Every pair of the top items: lift (diverging around 1) or shared baskets.

        Lift cells for pairs seen in fewer than ``min_together`` baskets are
        greyed out, because lift on a handful of baskets is noise.
        """
        if measure not in ("lift", "together"):
            raise ValidationError("measure must be 'lift' or 'together'.")
        items, n = matrix.items, len(matrix.items)
        size = max(7.5, 0.5 * n + 3)
        fig = Figure(figsize=(size + 1.6, size), layout="constrained")
        ax = fig.subplots()
        if measure == "lift":
            values = [
                [
                    matrix.lift[i][j]
                    if i != j and matrix.together[i][j] >= min_together
                    else float("nan")
                    for j in range(n)
                ]
                for i in range(n)
            ]
            shown = [v for row in values for v in row if not math.isnan(v)]
            low, high = min(shown, default=0.8), max(shown, default=1.2)
            spread = max(1 - low, high - 1, 0.15)
            norm = TwoSlopeNorm(vmin=1 - spread, vcenter=1.0, vmax=1 + spread)
            image = ax.imshow(values, cmap="RdBu", norm=norm)
            label = "Lift (1 = chance; blue = bought together more often)"
        else:
            values = [
                [matrix.together[i][j] if i != j else float("nan") for j in range(n)]
                for i in range(n)
            ]
            image = ax.imshow(values, cmap="Blues")
            label = "Baskets containing both items"
        image.set_cmap(image.get_cmap().with_extremes(bad="#f1f5f9"))
        for i in range(n):
            for j in range(n):
                value = values[i][j]
                if i == j:
                    text, colour = "—", MUTED
                elif math.isnan(value):
                    text, colour = "·", "#94a3b8"
                else:
                    text = f"{value:.2f}" if measure == "lift" else f"{int(value):,}"
                    r, g, b, _ = image.cmap(image.norm(value))
                    colour = "white" if 0.299 * r + 0.587 * g + 0.114 * b < 0.55 else TEXT
                ax.text(j, i, text, ha="center", va="center", fontsize=7.5, color=colour)
        ax.set_xticks(range(n), items, rotation=45, ha="right", fontsize=9)
        ax.set_yticks(range(n), items, fontsize=9)
        for tick, group in zip(ax.get_xticklabels(), matrix.groups, strict=True):
            tick.set_color(group_colour(group))
        for tick, group in zip(ax.get_yticklabels(), matrix.groups, strict=True):
            tick.set_color(group_colour(group))
        ax.tick_params(length=0)
        for spine in ax.spines.values():
            spine.set_visible(False)
        ax.set_xticks([x - 0.5 for x in range(1, n)], minor=True)
        ax.set_yticks([y - 0.5 for y in range(1, n)], minor=True)
        ax.grid(which="minor", color="white", linewidth=1.5)
        ax.tick_params(which="minor", length=0)
        title = "Lift" if measure == "lift" else "Shared baskets"
        ax.set_title(
            f"{title} between the top {n} items",
            fontsize=13,
            color=TEXT,
            loc="left",
            fontweight="bold",
            pad=12,
        )
        bar = fig.colorbar(image, ax=ax, shrink=0.7, pad=0.02)
        bar.set_label(label, color=MUTED, fontsize=9)
        bar.outline.set_visible(False)
        fig.legend(
            handles=_group_legend(matrix.groups),
            loc="outside lower center",
            ncol=6,
            frameon=False,
            fontsize=8.5,
            title="Label colour = category group",
            title_fontsize=8.5,
        )
        return fig

    # -- forecasting and benchmarking charts -------------------------------------------

    @staticmethod
    def forecast_chart(history, forecast, title: str, unit: str) -> Figure:
        """History, forecast and 80% / 95% prediction intervals."""
        fig = Figure(figsize=(11, 4.6), layout="constrained")
        ax = fig.subplots()
        ax.plot(
            history["period"],
            history["baskets"],
            color=PRIMARY,
            linewidth=2.2,
            marker="o",
            markersize=3.5,
            label="Actual",
        )
        ax.fill_between(history["period"], history["baskets"], color=PRIMARY, alpha=0.08)
        joined_x = [history["period"].iloc[-1], *forecast["period"]]
        joined_y = [history["baskets"].iloc[-1], *forecast["forecast"]]
        ax.fill_between(
            forecast["period"],
            forecast["lo95"],
            forecast["hi95"],
            color=INDIGO,
            alpha=0.10,
            linewidth=0,
            label="95% interval",
        )
        ax.fill_between(
            forecast["period"],
            forecast["lo80"],
            forecast["hi80"],
            color=INDIGO,
            alpha=0.20,
            linewidth=0,
            label="80% interval",
        )
        ax.plot(
            joined_x,
            joined_y,
            color=INDIGO,
            linewidth=2.4,
            linestyle="--",
            marker="o",
            markersize=4,
            label="Forecast",
        )
        ax.axvline(history["period"].iloc[-1], color=MUTED, linewidth=1, linestyle=":")
        ax.annotate(
            "forecast →",
            (history["period"].iloc[-1], ax.get_ylim()[1]),
            xytext=(6, -14),
            textcoords="offset points",
            color=MUTED,
            fontsize=9,
        )
        _style(ax, title, unit.capitalize(), "Baskets")
        ax.set_ylim(bottom=0)
        ax.legend(frameon=False, loc="lower left", ncols=4, fontsize=9)
        return fig

    @staticmethod
    def model_error_chart(backtest) -> Figure:
        data = backtest.iloc[::-1]
        fig = Figure(figsize=(8, max(3.0, 0.5 * len(data) + 1.2)), layout="constrained")
        ax = fig.subplots()
        colours = [ACCENT if chosen else LIGHT for chosen in data["chosen"]]
        ax.barh(data["model"], data["MAE"], color=colours, height=0.65)
        for y, (mae, acc) in enumerate(zip(data["MAE"], data["accuracy %"], strict=True)):
            ax.text(
                mae, y, f"  {mae:,.1f}  ({acc:.0f}% accurate)", va="center", fontsize=9, color=MUTED
            )
        _style(ax, "Backtest error by model (lower is better)", "Mean absolute error", "")
        ax.grid(axis="y", visible=False)
        ax.set_xlim(right=data["MAE"].max() * 1.45)
        return fig

    @staticmethod
    def holdout_chart(holdout, chosen: str) -> Figure:
        fig = Figure(figsize=(11, 4.2), layout="constrained")
        ax = fig.subplots()
        for column in holdout.columns:
            if column in {"period", "actual", chosen}:
                continue
            ax.plot(holdout["period"], holdout[column], color=LIGHT, linewidth=1.3)
        ax.plot([], [], color=LIGHT, linewidth=1.3, label="Other models")
        ax.plot(
            holdout["period"],
            holdout[chosen],
            color=ACCENT,
            linewidth=2.4,
            linestyle="--",
            marker="o",
            markersize=4,
            label=f"{chosen} (chosen)",
        )
        ax.plot(
            holdout["period"],
            holdout["actual"],
            color=TEXT,
            linewidth=2.4,
            marker="o",
            markersize=4,
            label="Actual",
        )
        _style(ax, "Backtest: held-back periods against each model's prediction", "", "Baskets")
        ax.set_ylim(bottom=0)
        ax.legend(frameon=False, loc="lower left", ncols=3, fontsize=9)
        return fig

    @staticmethod
    def outlook_chart(frame, label: str, title: str) -> Figure:
        """Diverging bars of forecast change %: green rising, red falling, grey stable."""
        data = frame.sort_values("change %")
        fig = Figure(figsize=(9, max(3.5, 0.36 * len(data) + 1.2)), layout="constrained")
        ax = fig.subplots()
        colours = [GREEN if v > 5 else ROSE if v < -5 else LIGHT for v in data["change %"]]
        ax.barh(data[label].astype(str), data["change %"], color=colours, height=0.7)
        for y, value in enumerate(data["change %"]):
            ax.text(
                value,
                y,
                f" {value:+.1f}% " if value >= 0 else f" {value:+.1f}% ",
                va="center",
                ha="left" if value >= 0 else "right",
                fontsize=8.5,
                color=MUTED,
            )
        ax.axvline(0, color=MUTED, linewidth=1)
        _style(ax, title, "Forecast change vs the last equal period (%)", "")
        ax.grid(axis="y", visible=False)
        low, high = data["change %"].min(), data["change %"].max()
        pad = max(abs(low), abs(high), 5) * 0.25
        ax.set_xlim(min(low, 0) - pad, max(high, 0) + pad)
        return fig

    @staticmethod
    def seasonal_profile_chart(profile, title: str, xlabel: str) -> Figure:
        """Average baskets per season position; peak amber, trough rose."""
        fig = Figure(figsize=(9, 4), layout="constrained")
        ax = fig.subplots()
        values = list(profile.to_numpy())
        colours = [
            ACCENT if v == max(values) else ROSE if v == min(values) else PRIMARY for v in values
        ]
        ax.bar([str(i) for i in profile.index], values, color=colours, width=0.7)
        ax.axhline(
            sum(values) / len(values), color=MUTED, linestyle="--", linewidth=1, label="average"
        )
        _style(ax, title, xlabel, "Average baskets")
        ax.legend(frameon=False)
        return fig

    @staticmethod
    def timing_chart(summary) -> Figure:
        """Median heap and SQL times per ranking, with min-max whiskers (log scale)."""
        fig = Figure(figsize=(10, 4.2), layout="constrained")
        ax = fig.subplots()
        y = list(range(len(summary)))
        h = 0.36
        for offset, method, colour in ((-h / 2, "heap", PRIMARY), (h / 2, "SQL", INDIGO)):
            med = summary[f"{method} median ms"]
            err = [med - summary[f"{method} min ms"], summary[f"{method} max ms"] - med]
            ax.barh(
                [i + offset for i in y],
                med,
                height=h,
                color=colour,
                xerr=err,
                error_kw={"ecolor": MUTED, "elinewidth": 1, "capsize": 3},
                label=f"{'Heap (Python)' if method == 'heap' else 'SQL ORDER BY LIMIT'}",
            )
            for i, value in zip(y, med, strict=True):
                ax.text(
                    value * 1.15,
                    i + offset,
                    f"{value:,.2f} ms",
                    va="center",
                    fontsize=8.5,
                    color=MUTED,
                )
        ax.set_yticks(y, summary["ranking"])
        ax.set_xscale("log")
        ax.invert_yaxis()
        _style(ax, "Median time per ranking (log scale, whiskers = min to max)", "Milliseconds", "")
        ax.grid(axis="y", visible=False)
        ax.legend(frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.16), ncols=2)
        return fig

    @staticmethod
    def scaling_chart(frame) -> Figure:
        """Median time against k for both methods."""
        fig = Figure(figsize=(10, 4), layout="constrained")
        ax = fig.subplots()
        ax.plot(
            frame["k"],
            frame["heap ms"],
            color=PRIMARY,
            marker="o",
            linewidth=2.2,
            label="Heap (Python)",
        )
        ax.plot(
            frame["k"],
            frame["SQL ms"],
            color=INDIGO,
            marker="s",
            linewidth=2.2,
            label="SQL ORDER BY LIMIT",
        )
        _style(
            ax,
            "How time grows with k (top items by baskets)",
            "k (results requested)",
            "Median ms (log scale)",
        )
        ax.set_yscale("log")
        ax.legend(frameon=False)
        return fig

    # -- charts from any table (filtered views, recommendations) ------------------------

    @staticmethod
    def bar_chart(frame, label: str, value: str, title: str, xlabel: str) -> Figure:
        """Horizontal bar chart of ``value`` per ``label``, largest at the top."""
        data = frame.iloc[::-1]
        fig = Figure(figsize=(9, max(3.0, 0.42 * len(data) + 1.2)), layout="constrained")
        ax = fig.subplots()
        ax.barh(data[label].astype(str), data[value], color=_ramp(len(data)), height=0.7)
        for y, number in enumerate(data[value]):
            text = f" {number:,.2f}" if isinstance(number, float) else f" {number:,}"
            ax.text(number, y, text, va="center", fontsize=9, color=MUTED)
        _style(ax, title, xlabel, "")
        ax.grid(axis="y", visible=False)
        return fig

    @staticmethod
    def line_chart(frame, x: str, y: str, title: str, xlabel: str, ylabel: str) -> Figure:
        fig = Figure(figsize=(10, 4.2), layout="constrained")
        ax = fig.subplots()
        xs = frame[x].astype(str)
        ax.plot(xs, frame[y], marker="o", markersize=4, color=PRIMARY, linewidth=2.2)
        ax.fill_between(xs, frame[y], color=PRIMARY, alpha=0.12)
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
