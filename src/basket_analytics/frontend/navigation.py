"""Sidebar navigation and the guided flow between pages.

``PAGES`` feeds ``st.navigation``. ``FLOW`` is the suggested order through the
app (load, check, explore, analyse, recommend, share); each page ends with a
link to the next one, and the overview shows the main destinations as cards.
"""

from __future__ import annotations

import streamlit as st

from basket_analytics.frontend.pages import (
    analytics,
    data_import,
    exports,
    forecast,
    overview,
    recommendations,
    records,
    search,
    sql,
)

BLURBS = {
    "overview": "Headline figures and data health.",
    "import": "Load and clean the CSV into the database.",
    "records": "Fix baskets, items and categories.",
    "search": "Filter baskets and analyse any subset.",
    "sql": "Run saved queries or your own read-only SQL.",
    "analytics": "Items, members, trends and item pairs.",
    "forecast": "Backtested demand forecasts and outlook.",
    "recommendations": "Action plan, also-bought items and the item network.",
    "exports": "Excel report, chart pack and activity log.",
}

FLOW = [
    "overview",
    "import",
    "records",
    "search",
    "sql",
    "analytics",
    "forecast",
    "recommendations",
    "exports",
]

PAGES_BY_KEY = {
    "overview": st.Page(
        overview.render,
        title="Overview",
        icon=":material/dashboard:",
        url_path="overview",
        default=True,
    ),
    "import": st.Page(
        data_import.render, title="Data import", icon=":material/upload_file:", url_path="import"
    ),
    "records": st.Page(
        records.render, title="Records", icon=":material/edit_note:", url_path="records"
    ),
    "search": st.Page(
        search.render, title="Search", icon=":material/filter_alt:", url_path="search"
    ),
    "sql": st.Page(sql.render, title="SQL queries", icon=":material/terminal:", url_path="sql"),
    "analytics": st.Page(
        analytics.render, title="Analytics", icon=":material/bar_chart:", url_path="analytics"
    ),
    "forecast": st.Page(
        forecast.render, title="Forecast", icon=":material/trending_up:", url_path="forecast"
    ),
    "recommendations": st.Page(
        recommendations.render,
        title="Recommendations",
        icon=":material/hub:",
        url_path="recommendations",
    ),
    "exports": st.Page(
        exports.render, title="Reports and exports", icon=":material/download:", url_path="exports"
    ),
}

PAGES = {
    "Data": [PAGES_BY_KEY[k] for k in ("overview", "import", "records")],
    "Explore": [
        PAGES_BY_KEY[k] for k in ("search", "sql", "analytics", "forecast", "recommendations")
    ],
    "Share": [PAGES_BY_KEY["exports"]],
}


def quick_links(keys: list[str]) -> None:
    """A row of cards linking to the given pages, each with a one-line description."""
    for col, key in zip(st.columns(len(keys)), keys, strict=True):
        page = PAGES_BY_KEY[key]
        with col:
            st.page_link(page, label=page.title, icon=page.icon, width="stretch")
            st.html(f'<div class="quick-desc">{BLURBS[key]}</div>')


def next_step_footer(current: str) -> None:
    """Links to the previous and next page in the suggested flow."""
    if current not in FLOW:
        return
    index = FLOW.index(current)
    with st.container(key="next_step"):
        back, _, forward = st.columns([1, 1, 1])
        if index > 0:
            prev_page = PAGES_BY_KEY[FLOW[index - 1]]
            back.caption("Previous")
            back.page_link(prev_page, label=prev_page.title, icon=":material/arrow_back:")
        if index < len(FLOW) - 1:
            key = FLOW[index + 1]
            next_page = PAGES_BY_KEY[key]
            forward.caption(f"Up next · {BLURBS[key]}")
            forward.page_link(next_page, label=next_page.title, icon=":material/arrow_forward:")
