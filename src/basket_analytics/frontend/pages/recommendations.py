"""Recommendations and the co-occurrence graph (FR-26, FR-29 to FR-32)."""

from __future__ import annotations

import io

import pandas as pd
import streamlit as st

from basket_analytics.frontend.components import chart, guarded, page_header, table
from basket_analytics.frontend.state import services

_RANKS = {
    "lift": "Lift: bought together more than chance",
    "count": "Count: baskets with both items (favours popular items)",
    "confidence": "Confidence: share of the item's baskets (same order as count)",
}


@st.cache_data(show_spinner="Drawing the network...", max_entries=20)
def _network_png(top_n: int, min_weight: int, version: tuple[int, ...]) -> bytes:
    """The network chart is the slowest to draw, so its PNG is cached per data version."""
    buffer = io.BytesIO()
    services().charts.network_chart(top_n, min_weight).savefig(
        buffer, format="png", dpi=150, facecolor="white"
    )
    return buffer.getvalue()


def render() -> None:
    page_header(
        "Recommendations and item graph",
        "Built on an in-memory co-occurrence graph (adjacency list) that is rebuilt "
        "automatically after any import or edit.",
    )
    recommend, explore, network, compare = st.tabs(
        ["Also bought", "Explore the graph", "Network chart", "Heap vs SQL"]
    )
    with recommend, guarded("recommend"):
        _recommend()
    with explore, guarded("graph_explore"):
        _explore()
    with network, guarded("network_chart"):
        _network()
    with compare, guarded("heap_vs_sql"):
        _compare()


def _items() -> list[str]:
    return services().algorithms.graph().nodes()


def _recommend() -> None:
    app = services()
    items = _items()
    if not items:
        st.info("Import data first.")
        return
    a, b = st.columns([2, 1])
    item = a.selectbox(
        "Customers who bought",
        items,
        index=items.index("whole milk") if "whole milk" in items else 0,
    )
    k = b.slider("Recommendations", 1, 20, 5)
    a, b = st.columns([2, 1])
    rank_by = a.radio("Rank by", list(_RANKS), format_func=_RANKS.get)
    min_together = b.number_input(
        "Seen together in at least N baskets",
        1,
        1000,
        20 if rank_by == "lift" else 1,
        help="Pairs seen only a few times get extreme lift by chance; a threshold removes them.",
    )
    recs = app.algorithms.recommend(item, k, rank_by, int(min_together))
    if not recs:
        st.info("No item meets the threshold. Lower it to see results.")
        return
    frame = pd.DataFrame(
        [
            {
                "item": r.item_name,
                "baskets together": r.together,
                "confidence": r.confidence,
                "lift": r.lift,
            }
            for r in recs
        ]
    )
    st.markdown(f"**Customers who bought {item} also bought:**")
    value = {"count": "baskets together", "confidence": "confidence", "lift": "lift"}[rank_by]
    chart(
        app.charts.bar_chart(
            frame, "item", value, f"Top {len(frame)} by {rank_by} for {item}", value.capitalize()
        )
    )
    table(
        frame,
        confidence=st.column_config.NumberColumn(format="%.3f"),
        lift=st.column_config.NumberColumn(format="%.3f"),
    )
    st.caption(
        "Found with a bounded min-heap over the item's neighbours: O(d log k) for d neighbours, "
        "instead of sorting all of them."
    )


def _explore() -> None:
    app = services()
    graph = app.algorithms.graph()
    st.caption(
        f"{graph.node_count:,} items, {graph.edge_count:,} item pairs, "
        f"from {graph.basket_count:,} baskets."
    )
    items = graph.nodes()
    if not items:
        return
    st.markdown("**Neighbourhood (breadth-first search)**")
    a, b, c = st.columns([2, 1, 1])
    item = a.selectbox(
        "Start item",
        items,
        index=items.index("whole milk") if "whole milk" in items else 0,
        key="bfs_item",
    )
    hops = b.number_input("Hops", 1, 10, 1)
    min_weight = c.number_input("Ignore pairs seen in fewer than N baskets", 1, 1000, 50)
    found = app.algorithms.neighbourhood(item, int(hops), int(min_weight))
    st.write(f"{len(found)} item(s) reachable.")
    table(pd.DataFrame(found, columns=["item", "hops"]), height=250)

    st.markdown("**Shortest chain between two items**")
    a, b, c = st.columns([2, 2, 1])
    start = a.selectbox("From", items, key="path_from")
    goal = b.selectbox("To", items, index=min(1, len(items) - 1), key="path_to")
    weight = c.number_input("Minimum pair count", 1, 1000, 5, key="path_weight")
    path = app.algorithms.path_between(start, goal, int(weight))
    if path is None:
        st.info("No chain exists with that minimum pair count.")
    else:
        st.success(" → ".join(path) + f"  ({len(path) - 1} hop(s))")

    st.markdown("**Most connected items**")
    a, b = st.columns(2)
    with a:
        st.caption("By number of distinct partners (degree)")
        table(pd.DataFrame(app.algorithms.most_connected(10), columns=["item", "partners"]))
    with b:
        st.caption("By shared baskets with all partners (weighted degree)")
        table(
            pd.DataFrame(
                app.algorithms.most_connected(10, weighted=True), columns=["item", "shared baskets"]
            )
        )


def _network() -> None:
    app = services()
    a, b = st.columns(2)
    top_n = a.slider("Items", 5, 30, 15)
    min_weight = b.slider("Hide pairs seen in fewer than N baskets", 1, 200, 50)
    st.image(_network_png(top_n, min_weight, app.baskets.data_version()))


def _compare() -> None:
    app = services()
    st.caption(
        "Each ranking is computed twice: with the bounded heap in Python and with SQL "
        "`ORDER BY ... LIMIT k`. Ties are broken the same way, so the two must match exactly. "
        "Heap times exclude loading the data; SQL times include scanning the tables."
    )
    k = st.slider("k", 1, 100, 10, key="compare_k")
    if st.button("Run the comparison", type="primary", icon=":material/compare_arrows:"):
        rows = []
        for comparison in (
            app.algorithms.compare_top_items(k),
            app.algorithms.compare_top_members(k),
            app.algorithms.compare_largest_baskets(k),
        ):
            rows.append(
                {
                    "ranking": comparison.what,
                    "k": comparison.k,
                    "results match": "yes" if comparison.matches else "NO",
                    "heap ms": round(comparison.heap_ms, 2),
                    "SQL ms": round(comparison.sql_ms, 2),
                    "first 3 (heap)": ", ".join(str(key) for key, _ in comparison.heap[:3]),
                }
            )
        table(pd.DataFrame(rows))
