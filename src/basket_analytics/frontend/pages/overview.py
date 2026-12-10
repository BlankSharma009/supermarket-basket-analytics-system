"""Overview: headline figures, data quality and the two key charts (FR-20, FR-24)."""

from __future__ import annotations

import streamlit as st

from basket_analytics.frontend.components import chart, guarded, metric_row, page_header
from basket_analytics.frontend.state import services


def render() -> None:
    app = services()
    page_header(
        "Supermarket basket analytics",
        "Headline figures for the cleaned data in the database. Members are shown "
        "only as pseudonyms outside the record screens.",
    )
    with guarded("overview"):
        summary = app.analytics.summary()
        if not summary.get("basket_count"):
            st.info("The database is empty. Open **Data import** to load the CSV file.")
            return
        metric_row(
            {
                "Baskets": summary["basket_count"],
                "Members": summary["member_count"],
                "Items": summary["item_count"],
                "Basket lines": summary["line_count"],
                "Units bought": summary["unit_count"],
                "First purchase": summary["first_purchase_date"],
                "Last purchase": summary["last_purchase_date"],
                "Mean basket size": f"{app.analytics.basket_size_stats()['mean_size']:.2f}",
            }
        )

        st.subheader("Data quality")
        checks = {
            k.removeprefix("quality_"): v for k, v in summary.items() if k.startswith("quality_")
        }
        problems = {k: v for k, v in checks.items() if v and k != "uncategorised_items"}
        if problems:
            st.error(
                "Problems found: "
                + ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in problems.items())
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

        left, right = st.columns(2)
        with left:
            chart(app.charts.top_items_chart(10))
        with right:
            chart(app.charts.monthly_trend_chart())
