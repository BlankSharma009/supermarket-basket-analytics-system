"""Dashboard entry point: ``streamlit run app.py`` from the repository root.

Sets up the page and theme, opens the services once per server process and
builds the sidebar navigation (``frontend/navigation.py``). Each page lives in
``frontend/pages`` and exposes ``render()``; after it runs, a footer links to
the next page in the suggested flow.
"""

from __future__ import annotations

import html
from pathlib import Path

import streamlit as st

from basket_analytics import __version__
from basket_analytics.exceptions import BasketAnalyticsError
from basket_analytics.frontend.components import data_scope
from basket_analytics.frontend.navigation import PAGES, next_step_footer
from basket_analytics.frontend.state import services
from basket_analytics.frontend.theme import apply_theme

ASSETS = Path(__file__).resolve().parent / "assets"
NAV_READY = "_nav_ready"


def _sidebar(database: str) -> None:
    """Data-scope card: what the figures are computed from, and the product version."""
    try:
        scope = data_scope()
    except BasketAnalyticsError:
        scope = {"baskets": 0}
    if scope["baskets"]:
        rows = [
            ("Baskets", f"{scope['baskets']:,}"),
            ("Lines", f"{scope['lines']:,}"),
            ("Period", scope["period"]),
        ]
        if scope.get("imported"):
            rows.append(("Last import", scope["imported"]))
        status = "Cleaned data"
    else:
        rows, status = [], "No data loaded"
    grid = "".join(f"<span>{html.escape(k)}</span><b>{html.escape(v)}</b>" for k, v in rows)
    with st.sidebar:
        st.html(
            f"""
            <div class="side-card">
              <div><span class="side-dot"></span><b>{html.escape(status)}</b> ·
                <code>{html.escape(database)}</code></div>
              <div class="side-grid">{grid}</div>
              <div class="side-note">Members are pseudonymised outside the Records page.</div>
            </div>
            <div class="side-ver">BASKET INSIGHTS · MVP v{html.escape(__version__)}</div>
            """
        )


def _footer() -> None:
    st.html(
        f"""
        <div class="app-footer">
          <span><b>Basket Insights</b> · MVP v{html.escape(__version__)} ·
            supermarket basket analytics</span>
          <span>Analyses cleaned data only · members pseudonymised ·
            Python, SQLite and Streamlit</span>
        </div>
        """
    )


def main() -> None:
    st.set_page_config(
        page_title="Basket Insights · Supermarket analytics",
        page_icon=str(ASSETS / "icon.svg"),
        layout="wide",
    )
    apply_theme()
    st.logo(str(ASSETS / "logo.svg"), size="large", icon_image=str(ASSETS / "icon.svg"))
    try:
        app = services()
    except BasketAnalyticsError as error:
        st.error(f"The application could not start: {error}")
        st.stop()
    page = st.navigation(PAGES)
    st.session_state[NAV_READY] = True
    _sidebar(app.config.database.name)
    page.run()
    next_step_footer(page.url_path or "overview")  # the default page has an empty path
    _footer()


if __name__ == "__main__":  # also true under `streamlit run`
    main()
