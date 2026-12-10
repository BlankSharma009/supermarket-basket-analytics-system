"""Data import: load or refresh the CSV and show the cleaning report (FR-01 to FR-10)."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from basket_analytics.frontend.components import guarded, page_header, table
from basket_analytics.frontend.state import services
from basket_analytics.models import LineFilter


def render() -> None:
    app = services()
    page_header(
        "Data import",
        "Load the configured CSV file, clean it and store it in SQLite in one transaction. "
        "If anything fails, the database is left exactly as it was.",
    )
    source = app.config.raw_csv
    if source.exists():
        st.write(f"Source file: `{source.name}` ({source.stat().st_size / 1_048_576:.1f} MB)")
    else:
        st.warning(
            f"`{source.name}` was not found. Put it in `data/raw/` or change `raw_csv` in "
            "`config/settings.toml`."
        )

    with st.form("import"):
        mode = st.radio(
            "Import mode",
            ["merge", "replace"],
            format_func=lambda m: {
                "merge": "Merge: add new baskets, keep existing data and manual edits",
                "replace": "Replace: delete every basket first, then load the file",
            }[m],
        )
        confirm = st.checkbox(
            "I understand that replace deletes all baskets, including manual edits"
        )
        submitted = st.form_submit_button("Run import", type="primary", icon=":material/upload:")
    if submitted:
        if mode == "replace" and not confirm:
            st.error("Tick the confirmation box to replace all data.")
        else:
            with guarded("import"), st.spinner("Loading, cleaning and storing..."):
                result = app.imports.run_import(mode)
                st.session_state["last_import"] = result
                st.success(f"Import run {result.run_id} {result.status}.")

    result = st.session_state.get("last_import")
    if result is not None:
        st.subheader("Cleaning report")
        st.caption(
            f"Run {result.run_id} from `{result.source.name}`, "
            f"SHA-256 {result.source.sha256[:12]}..."
        )
        table(pd.DataFrame(result.report.as_rows(), columns=["Step", "Rows"]))

    st.subheader("Rows rejected by the last import")
    with guarded("rejections"):
        table(app.queries.run_named("rejection_summary").to_dataframe())

    st.subheader("Database checks")
    with guarded("integrity"):
        checks = app.health()
        frame = pd.DataFrame(
            [(k.replace("_", " ").capitalize(), str(v)) for k, v in checks.items()],
            columns=["Check", "Result"],
        )
        table(frame)

    st.subheader("Cleaned data")
    st.caption(
        "Every cleaned line in the database, with member numbers replaced by pseudonyms. "
        "Browse and filter it under **Search**."
    )
    if st.button("Prepare cleaned CSV", icon=":material/table:"):
        with guarded("export_cleaned"), st.spinner("Writing..."):
            path = app.exports.export_filtered_lines(LineFilter(), "cleaned_baskets")
            st.session_state["cleaned_csv"] = path.read_bytes()
    if "cleaned_csv" in st.session_state:
        st.download_button(
            "Download cleaned_baskets.csv",
            st.session_state["cleaned_csv"],
            file_name="cleaned_baskets.csv",
            mime="text/csv",
            icon=":material/download:",
        )
