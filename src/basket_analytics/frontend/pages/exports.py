"""Exports and the activity log (FR-35 to FR-37)."""

from __future__ import annotations

import io
import zipfile
from collections import deque

import streamlit as st

from basket_analytics.frontend.components import guarded, page_header
from basket_analytics.frontend.state import services

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def render() -> None:
    app = services()
    page_header(
        "Reports and exports",
        "Files are written under the configured output folder and can be downloaded here. "
        "Every export uses pseudonyms and neutralises spreadsheet formulas.",
    )
    st.subheader("Excel report")
    st.caption(
        "One workbook, one sheet per analytics table: summary, items, categories, "
        "members, trends, pairs."
    )
    if st.button("Build Excel report", type="primary", icon=":material/description:"):
        with guarded("export_report"), st.spinner("Building..."):
            st.session_state["report_xlsx"] = app.exports.export_report().read_bytes()
    if "report_xlsx" in st.session_state:
        st.download_button(
            "Download basket_analytics_report.xlsx",
            st.session_state["report_xlsx"],
            file_name="basket_analytics_report.xlsx",
            mime=XLSX,
            icon=":material/download:",
        )

    st.subheader("Charts")
    st.caption("All seven report charts as PNG files at 200 dpi.")
    if st.button("Save all charts", icon=":material/insert_chart:"):
        with guarded("save_charts"), st.spinner("Drawing charts..."):
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
                for path in app.charts.save_all():
                    archive.write(path, path.name)
            st.session_state["charts_zip"] = buffer.getvalue()
            st.success(f"Saved to {app.config.output_dir.name}/charts/.")
    if "charts_zip" in st.session_state:
        st.download_button(
            "Download charts.zip",
            st.session_state["charts_zip"],
            file_name="charts.zip",
            mime="application/zip",
            icon=":material/download:",
        )

    st.subheader("Activity log")
    st.caption(
        "Imports, queries, edits, exports and algorithm runs, with errors. Member numbers "
        "are never written; a redacting filter removes any that slip through."
    )
    log = app.config.log_file
    if log.exists():
        with log.open(encoding="utf-8", errors="replace") as handle:
            last = deque(handle, maxlen=40)
        st.code("".join(last) or "(empty)", language=None)
    else:
        st.info("No log file yet.")
