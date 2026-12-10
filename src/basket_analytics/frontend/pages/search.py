"""Search: combine filters, page through matching lines and analyse the subset (FR-18, FR-28)."""

from __future__ import annotations

from typing import Any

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

_FORM = "search_form"
_SORTS = {
    "purchase_date": "Date",
    "item_name": "Item",
    "category": "Category",
    "basket_size": "Basket size",
    "item_frequency": "Item frequency",
    "quantity": "Quantity",
    "day_of_week": "Day of week",
    "member_number": "Member",
}
_DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def _blank(value: Any) -> Any:
    return "" if value is None else value


def _filter_form() -> dict[str, Any] | None:
    app = services()
    categories = [c.category_name for c in app.baskets.categories()]
    with st.form("search"):
        a, b, c = st.columns(3)
        member = a.text_input("Member number")
        item = b.text_input("Item name contains", placeholder="for example milk")
        category = c.selectbox("Category", categories, index=None, placeholder="Any category")
        a, b, c = st.columns(3)
        date_range = a.date_input("Date range", value=(), format="YYYY-MM-DD")
        year = b.selectbox("Year", [2014, 2015], index=None, placeholder="Any year")
        month = c.selectbox("Month", list(range(1, 13)), index=None, placeholder="Any month")
        a, b, c = st.columns(3)
        weekday = a.selectbox(
            "Day of week",
            range(7),
            format_func=_DAYS.__getitem__,
            index=None,
            placeholder="Any day",
        )
        sizes = b.slider("Basket size (distinct items)", 1, 15, (1, 15))
        freq = c.number_input("Item bought in at least N baskets", 0, 100_000, 0, step=10)
        submitted = st.form_submit_button("Search", type="primary", icon=":material/search:")
    if not submitted:
        return None
    start, end = (tuple(date_range) + (None, None))[:2] if date_range else (None, None)
    return {
        "member_number": member,
        "item_text": item,
        "category": category or "",
        "date_from": start.isoformat() if start else "",
        "date_to": end.isoformat() if end else "",
        "year": _blank(year),
        "month": _blank(month),
        "day_of_week": _blank(weekday),
        "min_basket_size": "" if sizes[0] == 1 else sizes[0],
        "max_basket_size": "" if sizes[1] == 15 else sizes[1],
        "min_item_baskets": "" if not freq else int(freq),
    }


def render() -> None:
    app = services()
    page_header(
        "Search",
        "Combine any filters. Results show pseudonymised members unless you choose "
        "to show member numbers.",
    )
    form = _filter_form()
    if form is not None:
        with guarded("search_filter"):
            app.queries.build_filter(form)  # validate before keeping it
            st.session_state[_FORM] = form
            st.session_state["search_page"] = 1
            st.session_state.pop("search_csv", None)
    form = st.session_state.get(_FORM)
    if form is None:
        st.info("Choose filters and press **Search**. Leave everything blank to see all lines.")
        return

    with guarded("search"):
        criteria = app.queries.build_filter(form)
        a, b, c, d = st.columns([2, 1, 1, 1])
        sort_by = a.selectbox("Sort by", list(_SORTS), format_func=_SORTS.get)
        descending = b.toggle("Descending")
        show_members = c.toggle("Show member numbers")
        page_size = d.selectbox("Rows per page", [25, 50, 100, 250], index=1)
        if not show_members and sort_by == "member_number":
            sort_by = "member_key"
        page = app.queries.search(
            criteria,
            sort_by=sort_by,
            descending=descending,
            page=st.session_state.get("search_page", 1),
            page_size=page_size,
            pseudonymise=not show_members,
        )
        if page.page > page.page_count:  # fewer pages after a change of page size
            st.session_state["search_page"] = 1
            st.rerun()
        st.write(
            f"**{page.total_rows:,}** matching lines. Filters: "
            + (", ".join(k.replace("_", " ") for k, v in form.items() if v != "") or "none")
        )
        frame = page.result.to_dataframe()
        table(
            frame.drop(
                columns=[
                    c for c in ("transaction_id", "basket_item_id", "line_version") if c in frame
                ]
            )
        )
        st.number_input(
            f"Page (of {page.page_count:,})",
            1,
            page.page_count,
            key="search_page",
        )

        if st.button("Prepare CSV of all matching lines", icon=":material/table:"):
            path = app.exports.export_filtered_lines(criteria, "filtered_lines")
            st.session_state["search_csv"] = path.read_bytes()
        if "search_csv" in st.session_state:
            st.download_button(
                "Download filtered_lines.csv (pseudonymised)",
                st.session_state["search_csv"],
                file_name="filtered_lines.csv",
                mime="text/csv",
                icon=":material/download:",
            )

    st.subheader("Analytics for this selection")
    with guarded("search_analytics"):
        result = app.analytics.filtered(criteria)
        if not result.summary["line_count"]:
            st.info("Nothing to analyse: no lines match.")
            return
        metric_row(
            {
                "Lines": result.summary["line_count"],
                "Baskets": result.summary["basket_count"],
                "Members": result.summary["member_count"],
                "Items": result.summary["item_count"],
            }
        )
        left, right = st.columns(2)
        with left:
            chart(
                app.charts.bar_chart(
                    result.top_items,
                    "item_name",
                    "basket_count",
                    "Top items in this selection",
                    "Baskets",
                )
            )
        with right:
            chart(
                app.charts.line_chart(
                    result.monthly,
                    "purchase_year_month",
                    "basket_count",
                    "Baskets per month in this selection",
                    "Month",
                    "Baskets",
                )
            )
        left, right = st.columns(2)
        with left:
            st.markdown("**Categories**")
            table(result.top_categories)
            csv_download(result.top_categories, "selection_categories.csv")
        with right:
            st.markdown("**Basket sizes** (matching items per basket)")
            table(result.basket_sizes)
