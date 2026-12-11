"""Overview: the executive landing page (FR-20, FR-24).

Reads top to bottom like a briefing: headline KPIs with their year-on-year
change, the top recommendations, the trend charts, then how the analysed data
was produced (raw CSV -> cleaning -> analysed lines) and its integrity checks.
Every figure comes from the cleaned data in the database.
"""

from __future__ import annotations

from typing import Any

import streamlit as st

from basket_analytics.frontend.components import (
    chart,
    data_scope,
    guarded,
    insight_cards,
    kpi_cards,
    metric_row,
    page_header,
    pipeline_panel,
    section,
)
from basket_analytics.frontend.pages.recommendations import action_plan
from basket_analytics.frontend.state import services

TITLE = "Basket Insights"


def _quick_links(keys: list[str]) -> None:
    """Cards linking to other pages; only when the app runs under its navigation."""
    if not st.session_state.get("_nav_ready"):
        return
    from basket_analytics.frontend.navigation import quick_links  # avoids an import cycle

    quick_links(keys)


def _delta(change: float | None) -> str | None:
    return None if change is None else f"{change:+.1f}%"


def _kpis(trends: dict[str, Any]) -> list[dict[str, Any]]:
    kpis, window = trends["kpis"], trends["window"]
    compare = f"vs prior {window} mo"
    return [
        {
            "label": f"Baskets · {window} mo",
            "value": f"{kpis['baskets']['value']:,}",
            "delta": _delta(kpis["baskets"]["change_pct"]),
            "caption": compare,
            "series": kpis["baskets"]["series"],
            "help": "Shopping trips (one member, one day) in the latest months.",
        },
        {
            "label": f"Lines · {window} mo",
            "value": f"{kpis['lines']['value']:,}",
            "delta": _delta(kpis["lines"]["change_pct"]),
            "caption": compare,
            "series": kpis["lines"]["series"],
            "help": "Distinct items per basket, summed over all baskets.",
        },
        {
            "label": "Items / basket",
            "value": f"{kpis['items_per_basket']['value']:.2f}",
            "delta": _delta(kpis["items_per_basket"]["change_pct"]),
            "caption": compare,
            "series": kpis["items_per_basket"]["series"],
            "help": "Average distinct items in a basket over the latest months.",
        },
        {
            "label": "Members / month",
            "value": f"{kpis['monthly_members']['value']:,.0f}",
            "delta": _delta(kpis["monthly_members"]["change_pct"]),
            "caption": compare,
            "series": kpis["monthly_members"]["series"],
            "help": "Average number of members who shopped in a month.",
        },
    ]


def _quality(summary: dict[str, Any]) -> None:
    checks = {k.removeprefix("quality_"): v for k, v in summary.items() if k.startswith("quality_")}
    problems = {k: v for k, v in checks.items() if v and k != "uncategorised_items"}
    if problems:
        st.warning(
            "Found and excluded from every figure: "
            + ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in problems.items())
            + ". Review them under **Records**."
        )
    else:
        st.success(
            "All integrity checks pass: no empty baskets, orphan lines, unused items, "
            "members without baskets or inconsistent basket codes."
        )
    if checks.get("uncategorised_items"):
        st.caption(
            f"{checks['uncategorised_items']} item(s) have no category yet. "
            "Assign one under **Records > Items and categories**."
        )


def render() -> None:
    app = services()
    page_header(
        TITLE,
        "Supermarket basket analytics: demand trends, forecasts and a prioritised action "
        "plan, computed from cleaned and pseudonymised purchase data.",
    )
    with guarded("overview"):
        summary = app.analytics.summary()
        if not summary.get("basket_count"):
            st.info("The database is empty. Open **Data import** to load the CSV file.")
            _quick_links(["import"])
            return

        trends = app.analytics.headline_trends()
        section(
            "Performance",
            f"The latest {trends['window']} months compared with the "
            f"{trends['window']} before; sparklines show every month.",
        )
        kpi_cards(_kpis(trends))

        section("Top recommendations", "The highest-priority actions from the data.")
        with guarded("overview_plan"):
            plan = action_plan(app.baskets.data_version())
            insight_cards(plan[:2])
            if len(plan) > 2:
                st.caption(f"{len(plan) - 2} more in the action plan under **Recommendations**.")

        section("Trends")
        trend_tab, items_tab = st.tabs(["Monthly trend", "Top items"])
        with trend_tab:
            chart(app.charts.monthly_trend_chart())
        with items_tab:
            chart(app.charts.top_items_chart(10))

        section(
            "Data pipeline and quality",
            "How the raw file became the analysed data. Only the cleaned lines on the "
            "right feed the figures, forecasts and recommendations.",
        )
        scope = data_scope()
        pipeline_panel(app.analytics.provenance(), scope)
        with st.container(key="totals"):
            metric_row(
                {
                    "Baskets": summary["basket_count"],
                    "Members": summary["member_count"],
                    "Items": summary["item_count"],
                    "Units bought": summary["unit_count"],
                    "Avg basket size": f"{app.analytics.basket_size_stats()['mean_size']:.2f}",
                },
                per_row=5,
            )
        _quality(summary)

        section("Explore")
        _quick_links(["search", "analytics", "forecast", "recommendations"])
