"""Recommendations and the co-occurrence graph (FR-26, FR-29 to FR-32)."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from basket_analytics.frontend.components import (
    chart,
    csv_download,
    guarded,
    insight_cards,
    metric_row,
    page_header,
    summary_box,
    table,
)
from basket_analytics.frontend.state import services
from basket_analytics.services.visualisation import LIFT_BANDS

_RANKS = {
    "lift": "Lift: bought together more than chance",
    "count": "Count: baskets with both items (favours popular items)",
    "confidence": "Confidence: share of the item's baskets (same order as count)",
}


@st.cache_data(show_spinner="Reading the data for recommendations...", max_entries=5)
def action_plan(version: tuple[int, ...]):
    """The action plan runs dozens of queries and forecasts, so it is cached per data version."""
    return services().insights.action_plan()


def render() -> None:
    page_header(
        "Recommendations and item graph",
        "A prioritised action plan drawn from the data, item-to-item recommendations from an "
        "in-memory co-occurrence graph, and a benchmark of the heap against SQL.",
    )
    plan, recommend, network, explore, compare = st.tabs(
        ["Action plan", "Also bought", "Item network", "Explore the graph", "Heap vs SQL"]
    )
    with plan, guarded("action_plan"):
        _plan()
    with recommend, guarded("recommend"):
        _recommend()
    with explore, guarded("graph_explore"):
        _explore()
    with network, guarded("network_chart"):
        _network()
    with compare, guarded("heap_vs_sql"):
        _compare()


def _plan() -> None:
    app = services()
    insights = action_plan(app.baskets.data_version())
    if not insights:
        st.info("Import data first.")
        return
    by_priority = pd.Series([i.priority for i in insights]).value_counts()
    metric_row(
        {
            "Recommendations": len(insights),
            "High priority": int(by_priority.get("High", 0)),
            "Medium priority": int(by_priority.get("Medium", 0)),
            "Low priority": int(by_priority.get("Low", 0)),
        }
    )
    high = [i for i in insights if i.priority == "High"]
    if high:
        summary_box(
            "**Start here:** " + "; ".join(i.title.lower() for i in high[:3]) + ". "
            "Each card gives the action and the evidence behind it.",
            "plan",
        )
    areas = sorted({i.area for i in insights})
    chosen = st.pills("Filter by area", areas, selection_mode="multi", key="plan_areas")
    shown = [i for i in insights if not chosen or i.area in chosen]
    insight_cards(shown)
    frame = pd.DataFrame(
        [
            {
                "priority": i.priority,
                "area": i.area,
                "finding": i.title,
                "action": i.action,
                "evidence": i.evidence,
            }
            for i in shown
        ]
    )
    st.write("")
    csv_download(frame, "action_plan.csv", "Download action plan CSV")
    st.caption(
        "Rules use conservative thresholds: item forecasts count only at 80%+ backtest "
        "accuracy, and associations are flagged as weak when lift is close to 1."
    )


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


_VIEWS = ["Product focus", "Category focus", "Pair matrix"]
_RANK_CHOICES = {"Shared baskets": "count", "Lift": "lift"}


def _network() -> None:
    st.caption(
        "Which products are bought together, and how strongly. **Shared baskets** counts "
        "baskets with both; **lift** compares that with chance (1.0 = as often as two "
        "unrelated products would meet, above 1 = a real affinity, below 1 = less often)."
    )
    view = st.segmented_control("View", _VIEWS, default=_VIEWS[0], key="net_view") or _VIEWS[0]
    if view == "Pair matrix":
        _pair_matrix()
    else:
        _focus("item" if view == "Product focus" else "category")


def _focus_controls(kind: str) -> tuple[str, int, str, int, bool] | None:
    app = services()
    algorithms = app.algorithms
    if kind == "item":
        categories = ["All categories", *algorithms.categories()]
        a, b = st.columns([1, 2])
        category = a.selectbox("Category", categories, key="net_category")
        mapping = algorithms.item_categories()
        names = [
            name
            for name in algorithms.graph().nodes()
            if category == "All categories" or mapping.get(name, ("", ""))[0] == category
        ]
        if not names:
            st.info("No product in this category appears in a basket.")
            return None
        start = names.index("whole milk") if "whole milk" in names else 0
        centre = b.selectbox("Product", names, index=start, key=f"net_item_{category}")
        default_min = 10
    else:
        names = algorithms.categories()
        if not names:
            st.info("Import data first.")
            return None
        start = names.index("Dairy and eggs") if "Dairy and eggs" in names else 0
        centre = st.selectbox("Category", names, index=start, key="net_focus_category")
        default_min = 50
    a, b, c = st.columns([1.2, 1, 1])
    k = a.slider("Partners shown", 3, 12, 8, key=f"net_k_{kind}")
    rank_label = (
        b.segmented_control(
            "Rank partners by",
            list(_RANK_CHOICES),
            default="Shared baskets",
            key=f"net_rank_{kind}",
        )
        or "Shared baskets"
    )
    min_together = c.number_input(
        "Pairs in at least N baskets",
        1,
        1000,
        default_min,
        key=f"net_min_{kind}",
        help="Pairs seen only a few times get extreme lift by chance; this hides them.",
    )
    cross = st.toggle("Show links between partners", True, key=f"net_cross_{kind}")
    return centre, k, _RANK_CHOICES[rank_label], int(min_together), cross


def _focus(kind: str) -> None:
    app = services()
    controls = _focus_controls(kind)
    if controls is None:
        return
    centre, k, rank_by, min_together, cross = controls
    focus = app.algorithms.focus(
        centre, kind, k, rank_by, min_together, cross_links=8 if cross else 0
    )
    links = focus.links
    if not links:
        st.info(
            f"No partner of **{focus.centre}** appears in {min_together} or more of its baskets. "
            "Lower the threshold to see its links."
        )
        return
    above = [link for link in links if link.lift >= 1.1]
    strongest = max(links, key=lambda link: (link.lift, link.together))
    frequent = max(links, key=lambda link: (link.together, link.lift))
    cols = st.columns(4)
    cols[0].metric(
        "Baskets with it",
        f"{focus.centre_baskets:,}",
        f"{focus.centre_baskets / focus.basket_count:.1%} of all baskets",
        delta_color="off",
        delta_arrow="off",
        border=True,
    )
    cols[1].metric(
        "Links above chance",
        f"{len(above)} of {len(links)}",
        help="Partners with lift of 1.1 or more.",
        border=True,
    )
    cols[2].metric(
        "Most shared partner",
        f"{frequent.together:,} baskets",
        frequent.partner,
        delta_color="off",
        delta_arrow="off",
        border=True,
    )
    cols[3].metric(
        "Strongest lift",
        f"×{strongest.lift:.2f}",
        strongest.partner,
        delta_color="off",
        delta_arrow="off",
        border=True,
    )
    chart(app.charts.focus_chart(focus))
    reading = (
        f"**{focus.centre}** is in {focus.centre_baskets:,} baskets. Its most frequent partner "
        f"is **{frequent.partner}** ({frequent.together:,} shared baskets, lift "
        f"{frequent.lift:.2f})"
    )
    if frequent.lift < 0.9:
        reading += (
            ": they meet *less* often than chance, because both are popular on their own and "
            "most baskets are small"
        )
    reading += ". "
    if above:
        reading += (
            f"{len(above)} of the {len(links)} links shown are above chance; the strongest is "
            f"**{strongest.partner}** (lift {strongest.lift:.2f}), a candidate for "
            "co-location or a bundle."
        )
    else:
        reading += (
            "None of these links is above chance, so placement next to them is unlikely "
            "to lift sales. Try ranking by **Lift** to find real affinities."
        )
    summary_box(reading, f"net_{kind}")
    frame = pd.DataFrame(
        [
            {
                "partner": link.partner,
                "category": link.category,
                "group": link.group,
                "baskets together": link.together,
                f"share of {focus.centre} baskets": link.confidence,
                "lift": link.lift,
                "link": next(label for floor, _, label in LIFT_BANDS if link.lift >= floor).split(
                    ":"
                )[0],
            }
            for link in links
        ]
    )
    if kind == "category":
        frame = frame.drop(columns=["category"])
    table(
        frame,
        lift=st.column_config.NumberColumn(format="%.2f"),
        **{
            f"share of {focus.centre} baskets": st.column_config.ProgressColumn(
                format="percent", min_value=0.0, max_value=max(frame.iloc[:, 4].max(), 0.01)
            )
        },
    )
    csv_download(frame, f"links_{kind}.csv", "Download links CSV")


def _pair_matrix() -> None:
    app = services()
    a, b, c = st.columns([1.2, 1, 1])
    top_n = a.slider("Most popular items", 6, 25, 15, key="net_matrix_n")
    measure = (
        b.segmented_control(
            "Show", ["Lift", "Shared baskets"], default="Lift", key="net_matrix_measure"
        )
        or "Lift"
    )
    min_together = c.number_input(
        "Grey out pairs in fewer than N baskets",
        1,
        1000,
        10,
        key="net_matrix_min",
        disabled=measure != "Lift",
    )
    matrix = app.algorithms.pair_matrix(top_n)
    chart(
        app.charts.pair_matrix_chart(
            matrix, "lift" if measure == "Lift" else "together", int(min_together)
        )
    )
    st.caption(
        "Read across a row to see how one item relates to every other. Blue cells are pairs "
        "bought together more often than chance, red cells less often. The most popular "
        "items mostly sit below 1: they are in so many small baskets that they meet each "
        "other less often than chance would predict."
    )


def _compare() -> None:
    app = services()
    st.caption(
        "Each ranking is computed both ways: with a bounded min-heap in Python "
        "(O(n log k)) and with SQL `ORDER BY ... LIMIT k`. Ties are broken the same way, so "
        "the results must match exactly. Heap times exclude loading the data; SQL times "
        "include scanning the tables."
    )
    a, b, c = st.columns([1, 1, 1])
    k = a.slider("k (results per ranking)", 1, 100, 10, key="compare_k")
    repeats = b.slider("Repeats per method", 1, 20, 3, key="compare_repeats")
    c.markdown("&nbsp;")
    if c.button("Run the benchmark", type="primary", icon=":material/speed:", width="stretch"):
        with st.status("Timing both methods...", expanded=False) as status:
            status.update(label=f"Running each ranking {repeats} time(s)...")
            runs = app.algorithms.benchmark(k, repeats)
            status.update(label="Measuring how each method scales with k...")
            scaling = app.algorithms.scaling([1, 10, 50, 100, 500], 1)
            status.update(label="Benchmark complete", state="complete")
        st.session_state["benchmark"] = (runs, scaling)
    if "benchmark" not in st.session_state:
        st.info("Run the benchmark to compare speed and check that both methods agree.")
        return
    runs, scaling = st.session_state["benchmark"]

    frame = pd.DataFrame(
        [
            {"ranking": r.what, "k": r.k, "match": r.matches, "heap": r.heap_ms, "SQL": r.sql_ms}
            for r in runs
        ]
    )
    summary = (
        frame.groupby("ranking", sort=False)
        .agg(
            **{
                "runs": ("heap", "size"),
                "all match": ("match", "all"),
                "heap median ms": ("heap", "median"),
                "heap min ms": ("heap", "min"),
                "heap max ms": ("heap", "max"),
                "SQL median ms": ("SQL", "median"),
                "SQL min ms": ("SQL", "min"),
                "SQL max ms": ("SQL", "max"),
            }
        )
        .reset_index()
    )
    summary["speed-up"] = summary["SQL median ms"] / summary["heap median ms"]
    summary["faster"] = summary["speed-up"].map(lambda x: "Heap" if x > 1 else "SQL")

    matched = int(summary["all match"].sum())
    total_heap, total_sql = summary["heap median ms"].sum(), summary["SQL median ms"].sum()
    metric_row(
        {
            "Rankings that match": f"{matched} / {len(summary)}",
            "Total heap time": f"{total_heap:,.2f} ms",
            "Total SQL time": f"{total_sql:,.2f} ms",
            "Overall speed-up": f"{total_sql / total_heap:,.1f}x" if total_heap else "n/a",
        }
    )
    best = summary.loc[summary["speed-up"].idxmax()]
    summary_box(
        f"Across {repeats} run(s) of each ranking at k = {k}, "
        + (
            "**both methods returned identical results every time**. "
            if matched == len(summary)
            else "**some results differed; see the table below**. "
        )
        + f"The heap was fastest relative to SQL on *{best['ranking']}* "
        f"({best['speed-up']:,.1f}x), because it works on data already in memory, while SQL "
        "scans and sorts in the database on every call. SQL needs no data in memory, so "
        "it suits one-off queries; the heap suits repeated rankings over a cached graph.",
        "benchmark",
    )

    chart(app.charts.timing_chart(summary))
    table(
        summary.drop(columns=["heap min ms", "heap max ms", "SQL min ms", "SQL max ms"]).round(3),
        **{
            "all match": st.column_config.CheckboxColumn("results match"),
            "speed-up": st.column_config.NumberColumn(format="%.1fx"),
        },
    )

    scale = (
        pd.DataFrame([{"k": r.k, "heap ms": r.heap_ms, "SQL ms": r.sql_ms} for r in scaling])
        .groupby("k")
        .median()
        .reset_index()
    )
    chart(app.charts.scaling_chart(scale))
    with st.expander("Why the curves look like this", expanded=True):
        st.markdown(
            "- **Heap:** one pass over n items keeping the best k: *O(n log k)*. Growing k "
            "barely changes the time.\n"
            "- **SQL:** aggregates every basket line, then sorts the groups, on every call, "
            "so its time hardly depends on k.\n"
            "- **Trade-off:** the heap needs the data in memory first (the graph is built once "
            "per data version); SQL needs nothing cached. For *items by baskets* the counts "
            "are already in the graph, so the heap only ranks them, hence the very large "
            "speed-up."
        )

    st.markdown("**Side-by-side results (last run)**")
    last = runs[-3:]
    pick = st.selectbox("Ranking", [r.what for r in last], key="compare_pick")
    run = next(r for r in last if r.what == pick)
    rows = []
    for rank in range(max(len(run.heap), len(run.sql))):
        heap = run.heap[rank] if rank < len(run.heap) else (None, None)
        sql = run.sql[rank] if rank < len(run.sql) else (None, None)
        rows.append(
            {
                "rank": rank + 1,
                "heap key": str(heap[0]),
                "heap score": str(heap[1]),
                "SQL key": str(sql[0]),
                "SQL score": str(sql[1]),
                "same": heap == sql,
            }
        )
    table(pd.DataFrame(rows), height=300, same=st.column_config.CheckboxColumn("same"))
    csv_download(summary.round(4), "heap_vs_sql_benchmark.csv", "Download benchmark CSV")
