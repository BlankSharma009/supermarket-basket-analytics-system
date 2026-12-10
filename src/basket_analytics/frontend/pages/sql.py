"""SQL: run the predefined queries with parameters, or read-only SQL of your own (FR-19)."""

from __future__ import annotations

from datetime import date

import streamlit as st

from basket_analytics.frontend.components import csv_download, guarded, page_header, table
from basket_analytics.frontend.state import services

EXAMPLES = {
    "Top 10 items in 2015": (
        "SELECT item_name, COUNT(DISTINCT transaction_id) AS baskets\n"
        "FROM v_basket_lines_pseudonymised\nWHERE purchase_date LIKE '2015-%'\n"
        "GROUP BY item_name\nORDER BY baskets DESC, item_name\nLIMIT 10"
    ),
    "Baskets per weekday": "SELECT * FROM v_weekday_activity",
    "Strongest pairs by lift (at least 30 baskets)": (
        "SELECT item_a, item_b, pair_count, ROUND(lift, 3) AS lift\n"
        "FROM v_item_pairs\nWHERE pair_count >= 30\nORDER BY lift DESC\nLIMIT 10"
    ),
}


def _named_queries() -> None:
    app = services()
    catalogue = app.queries.catalogue()
    name = st.selectbox("Query", list(catalogue), format_func=lambda n: f"{catalogue[n]}  ({n})")
    params = {}
    parameters = app.queries.parameters(name)
    if parameters:
        cols = st.columns(len(parameters))
        for col, p in zip(cols, parameters, strict=True):
            label = p.name.replace("_", " ").capitalize()
            if p.kind == "int":
                params[p.name] = int(
                    col.number_input(label, p.minimum, p.maximum, p.default, key=f"{name}_{p.name}")
                )
            elif p.kind == "date":
                default = {"date_from": date(2015, 1, 1), "date_to": date(2015, 1, 31)}.get(
                    p.name, p.default
                )
                params[p.name] = col.date_input(
                    label, default, format="YYYY-MM-DD", key=f"{name}_{p.name}"
                )
            else:
                hint = {"item_name": "whole milk", "year_month": "2015-07"}.get(p.name, "")
                params[p.name] = col.text_input(label, value=hint, key=f"{name}_{p.name}")
    if st.button("Run query", type="primary", icon=":material/play_arrow:"):
        with guarded("query"):
            frame = app.queries.run_named(name, params).to_dataframe()
            st.caption(f"{len(frame):,} rows")
            table(frame)
            csv_download(frame, f"{name}.csv")


def _own_sql() -> None:
    app = services()
    st.caption(
        "Read-only: one SELECT statement, on a separate read-only connection with a time "
        "limit and a row cap. Member numbers and basket codes come back empty; use the "
        "`member_key` pseudonym. Views starting with `v_` are the easiest to query."
    )
    example = st.selectbox(
        "Start from an example", list(EXAMPLES), index=None, placeholder="Optional"
    )
    sql = st.text_area(
        "SQL", value=EXAMPLES.get(example, "SELECT * FROM v_summary_counts"), height=160
    )
    if st.button("Run SQL", type="primary", icon=":material/play_arrow:"):
        with guarded("sql"):
            result = app.queries.run_sql(sql)
            frame = result.to_dataframe()
            st.caption(
                f"{len(frame):,} rows" + (" (truncated at the row cap)" if result.truncated else "")
            )
            table(frame)
            csv_download(frame, "query_result.csv")


def render() -> None:
    page_header("SQL queries", "Predefined parameterised queries, or your own read-only SQL.")
    named, own = st.tabs(["Predefined queries", "Your own SQL"])
    with named:
        _named_queries()
    with own:
        _own_sql()
