"""Dashboard entry point: ``streamlit run app.py`` from the repository root.

Sets up the page, opens the services once per server process and builds the
sidebar navigation. Each page lives in ``frontend/pages`` and exposes
``render()``.
"""

from __future__ import annotations

import streamlit as st

from basket_analytics.exceptions import BasketAnalyticsError
from basket_analytics.frontend.pages import (
    analytics,
    data_import,
    exports,
    overview,
    recommendations,
    records,
    search,
    sql,
)
from basket_analytics.frontend.state import services

PAGES = {
    "Data": [
        st.Page(
            overview.render,
            title="Overview",
            icon=":material/dashboard:",
            url_path="overview",
            default=True,
        ),
        st.Page(
            data_import.render,
            title="Data import",
            icon=":material/upload_file:",
            url_path="import",
        ),
        st.Page(records.render, title="Records", icon=":material/edit_note:", url_path="records"),
    ],
    "Explore": [
        st.Page(search.render, title="Search", icon=":material/filter_alt:", url_path="search"),
        st.Page(sql.render, title="SQL queries", icon=":material/terminal:", url_path="sql"),
        st.Page(
            analytics.render, title="Analytics", icon=":material/bar_chart:", url_path="analytics"
        ),
        st.Page(
            recommendations.render,
            title="Recommendations",
            icon=":material/hub:",
            url_path="recommendations",
        ),
    ],
    "Share": [
        st.Page(
            exports.render,
            title="Reports and exports",
            icon=":material/download:",
            url_path="exports",
        ),
    ],
}


def main() -> None:
    st.set_page_config(
        page_title="Basket analytics", page_icon=":material/shopping_basket:", layout="wide"
    )
    try:
        app = services()
    except BasketAnalyticsError as error:
        st.error(f"The application could not start: {error}")
        st.stop()
    page = st.navigation(PAGES)
    with st.sidebar:
        st.caption(
            f"Database: `{app.config.database.name}`  \n"
            "Members are pseudonymised outside the Records page."
        )
    page.run()


if __name__ == "__main__":  # also true under `streamlit run`
    main()
