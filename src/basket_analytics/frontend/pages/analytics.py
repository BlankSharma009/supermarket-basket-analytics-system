"""Analytics: items, members, trends, basket sizes, associations, categories (FR-20 to FR-27)."""

from __future__ import annotations

from datetime import date

import streamlit as st

from basket_analytics.frontend.components import (
    chart,
    csv_download,
    guarded,
    metric_row,
    page_header,
    table,
)
from basket_analytics.frontend.state import services

_PCT = st.column_config.NumberColumn(format="%.2f%%")
_RATIO = st.column_config.NumberColumn(format="%.3f")


def render() -> None:
    page_header(
        "Analytics",
        "Every count is the number of baskets containing an item, so duplicates in the "
        "source file do not inflate it. Use **Search** to analyse a filtered subset.",
    )
    tabs = st.tabs(
        [
            "Items",
            "Members",
            "Trends",
            "Basket sizes",
            "Item pairs",
            "Repeat purchases",
            "Categories and weekdays",
        ]
    )
    renderers = [_items, _members, _trends, _sizes, _pairs, _repeat, _categories]
    for tab, renderer in zip(tabs, renderers, strict=True):
        with tab, guarded(f"analytics_{renderer.__name__.strip('_')}"):
            renderer()


def _items() -> None:
    app = services()
    n = st.slider("How many items", 5, 30, 10, key="items_n")
    chart(app.charts.top_items_chart(n))
    left, right = st.columns(2)
    with left:
        st.markdown("**Most frequent**")
        top = app.analytics.top_items(n)
        table(top, basket_share_pct=_PCT)
        csv_download(top, "top_items.csv")
    with right:
        st.markdown("**Least frequent**")
        least = app.analytics.least_items(n)
        table(least, basket_share_pct=_PCT)
        csv_download(least, "least_items.csv")


def _members() -> None:
    app = services()
    n = st.slider("How many members", 5, 30, 10, key="members_n")
    st.caption("Members are shown as pseudonyms (`member_key`), never as member numbers.")
    chart(app.charts.active_members_chart(n))
    frame = app.analytics.active_members(n)
    table(frame)
    csv_download(frame, "active_members.csv")


def _trends() -> None:
    app = services()
    chart(app.charts.monthly_trend_chart())
    st.markdown("**Daily activity**")
    a, b = st.columns(2)
    start = a.date_input("From", date(2015, 1, 1), format="YYYY-MM-DD")
    end = b.date_input("To", date(2015, 3, 31), format="YYYY-MM-DD")
    daily = app.analytics.daily_activity(start, end)
    if daily.empty:
        st.info("No baskets in that range.")
        return
    chart(
        app.charts.line_chart(
            daily, "purchase_date", "basket_count", "Baskets per day", "Date", "Baskets"
        )
    )
    csv_download(daily, "daily_activity.csv")


def _sizes() -> None:
    app = services()
    stats = app.analytics.basket_size_stats()
    metric_row(
        {
            "Baskets": int(stats["baskets"]),
            "Mean size": f"{stats['mean_size']:.2f}",
            "Median size": f"{stats['median_size']:g}",
            "Smallest / largest": f"{stats['min_size']:g} / {stats['max_size']:g}",
        }
    )
    chart(app.charts.basket_size_chart())
    table(app.analytics.basket_size_distribution())


def _pairs() -> None:
    app = services()
    st.caption(
        "Support: share of all baskets containing both items. Confidence: share of baskets "
        "with the first item that also contain the second. Lift above 1 means the pair is "
        "bought together more often than chance; below 1, less often."
    )
    a, b = st.columns(2)
    n = a.slider("How many pairs", 5, 50, 15)
    min_count = b.number_input("Seen together in at least N baskets", 1, 1000, 10)
    pairs = app.analytics.item_pairs(n, int(min_count))
    table(pairs, support=_RATIO, confidence_a_to_b=_RATIO, confidence_b_to_a=_RATIO, lift=_RATIO)
    csv_download(pairs, "item_pairs.csv")
    if not pairs.empty and (pairs["lift"] < 1).all():
        st.info(
            "Every pair shown has lift below 1: the most frequent pairs are driven by popular "
            "items, not by a real association. Rank by lift on **Recommendations** instead."
        )


def _repeat() -> None:
    app = services()
    a, b = st.columns(2)
    n = a.slider("How many items", 5, 30, 10, key="repeat_n")
    min_buyers = b.number_input("Bought by at least N members", 1, 2000, 50)
    frame = app.analytics.repeat_purchases(n, int(min_buyers))
    st.caption("A repeat buyer bought the item on more than one date.")
    table(frame, repeat_rate_pct=_PCT)
    csv_download(frame, "repeat_purchases.csv")


def _categories() -> None:
    app = services()
    left, right = st.columns(2)
    with left:
        chart(app.charts.category_chart())
    with right:
        chart(app.charts.weekday_chart())
    table(app.analytics.categories(), basket_share_pct=_PCT)
    table(app.analytics.weekdays())
