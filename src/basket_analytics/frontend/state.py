"""One set of services per Streamlit server process, shared by every session.

``build_services`` opens the database, checks the schema and loads the
pseudonym key, which is too slow to repeat on every rerun, so it is cached
with ``st.cache_resource``. The database manager serialises writes with a
lock and SQLite transactions, so sessions can share it safely.

The configuration file can be changed with the ``BASKET_CONFIG``
environment variable (the tests use this to point at a temporary database).
When the cache is cleared, ``on_release`` closes the database connection.
"""

from __future__ import annotations

from pathlib import Path

import streamlit as st

from basket_analytics.bootstrap import AppServices, build_services
from basket_analytics.config import AppConfig, config_path


def _close(app: AppServices) -> None:
    app.close()


@st.cache_resource(show_spinner="Opening the database...", on_release=_close)
def _services_for(config_path: str) -> AppServices:
    return build_services(AppConfig.load(Path(config_path)))


def services() -> AppServices:
    return _services_for(str(config_path()))
