"""Small building blocks shared by the pages: error display, tables, charts, downloads,
the page hero with its data-scope chips, KPI cards and the data-pipeline panel."""

from __future__ import annotations

import html
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import date, datetime
from typing import Any

import pandas as pd
import streamlit as st
from matplotlib.figure import Figure

from basket_analytics.exceptions import (
    BasketAnalyticsError,
    ConcurrencyError,
    NotFoundError,
    ValidationError,
)
from basket_analytics.frontend.state import services
from basket_analytics.frontend.theme import apply_theme
from basket_analytics.logging_setup import ActivityLogger
from basket_analytics.services.report_exporter import neutralise_formulas


@contextmanager
def guarded(action: str) -> Iterator[None]:
    """Show errors from a block as a message instead of a stack trace (NFR-01).

    Expected errors (bad input, missing record, a concurrent change) show the
    service's own message, which says what to fix. Anything else is logged
    with its traceback and the user sees a short, generic message.
    """
    try:
        yield
    except ConcurrencyError as error:
        st.warning(f"{error} Reload the record and try again.")
    except (ValidationError, NotFoundError) as error:
        st.error(str(error))
    except BasketAnalyticsError as error:
        st.error(str(error))
    except Exception as error:  # noqa: BLE001 - last line of defence for the UI
        ActivityLogger().unexpected(action, error)
        st.error("Something went wrong. The details have been written to the log file.")


_EYEBROWS = {
    "Basket Insights": "Executive dashboard",
    "Data import": "Step 1 · Load",
    "Records": "Step 2 · Maintain",
    "Search": "Step 3 · Explore",
    "SQL queries": "Step 3 · Explore",
    "Analytics": "Step 4 · Analyse",
    "Demand forecast": "Step 5 · Forecast",
    "Recommendations and item graph": "Step 6 · Recommend",
    "Reports and exports": "Step 7 · Share",
}
# Pages whose figures come from the analysed (cleaned) data show the scope chips.
_SCOPED_PAGES = {
    "Basket Insights",
    "Search",
    "SQL queries",
    "Analytics",
    "Demand forecast",
    "Recommendations and item graph",
    "Reports and exports",
}
_CLEANED_HELP = (
    "Every figure is computed from cleaned basket lines only: rejected CSV rows, "
    "merged duplicates, empty baskets and catalogue items nobody bought are excluded."
)


def month_label(value: str | None) -> str:
    """'2015-12-30' -> 'Dec 2015' (empty for missing values)."""
    if not value:
        return ""
    return datetime.strptime(str(value)[:7], "%Y-%m").strftime("%b %Y")


@st.cache_data(show_spinner=False)
def _scope_for(version: tuple[int, ...]) -> dict[str, Any]:
    app = services()
    summary = app.analytics.summary()
    provenance = app.analytics.provenance()
    finished = str(provenance.get("finished_at") or "")[:10]
    return {
        "baskets": int(summary.get("basket_count") or 0),
        "lines": int(summary.get("line_count") or 0),
        "members": int(summary.get("member_count") or 0),
        "items": int(summary.get("item_count") or 0),
        "period": (
            f"{month_label(summary.get('first_purchase_date'))} – "
            f"{month_label(summary.get('last_purchase_date'))}"
        ),
        "imported": date.fromisoformat(finished).strftime("%d %b %Y") if finished else "",
        "run_id": provenance.get("run_id"),
    }


def data_scope() -> dict[str, Any]:
    """Size, period and import date of the analysed data (cached per data version)."""
    return _scope_for(services().baskets.data_version())


def _scope_bar() -> None:
    scope = data_scope()
    if not scope["baskets"]:
        chips = ['<span class="scope-chip scope-warn">No data loaded yet</span>']
    else:
        chips = [
            f'<span class="scope-chip scope-ok" title="{html.escape(_CLEANED_HELP)}">'
            '<span class="scope-dot"></span>Cleaned data only</span>',
            f'<span class="scope-chip">{scope["baskets"]:,} baskets · '
            f"{scope['lines']:,} lines</span>",
            f'<span class="scope-chip">{html.escape(scope["period"])}</span>',
        ]
        if scope["imported"]:
            chips.append(
                f'<span class="scope-chip">Import #{scope["run_id"]} · '
                f"{html.escape(scope['imported'])}</span>"
            )
    st.html(f'<div class="scope-bar">{"".join(chips)}</div>')


def page_header(title: str, caption: str) -> None:
    """Gradient banner: section label, title, caption and (on analysis pages) the data scope."""
    apply_theme()
    with st.container(key="hero"):
        eyebrow = _EYEBROWS.get(title, "Basket analytics")
        st.html(
            f'<div class="hero-top"><span class="hero-eyebrow">{html.escape(eyebrow)}</span>'
            '<span class="hero-tag">MVP</span></div>'
        )
        st.title(title, anchor=False)
        st.caption(caption)
        if title in _SCOPED_PAGES:
            try:
                _scope_bar()
            except Exception as error:  # noqa: BLE001 - the header must never break a page
                ActivityLogger().unexpected("scope_bar", error)


def section(title: str, subtitle: str | None = None) -> None:
    """A section heading with an optional one-line explanation under it."""
    st.subheader(title, anchor=False)
    if subtitle:
        st.html(f'<p class="section-sub">{html.escape(subtitle)}</p>')


def kpi_cards(kpis: list[dict[str, Any]], key: str = "kpis") -> None:
    """Headline metric cards with a change badge and a sparkline.

    Each item: ``label``, ``value`` (already formatted), optional ``delta``
    (e.g. "+4.2%"), ``caption`` (what the delta compares), ``series`` and ``help``.
    """
    with st.container(key=key):
        for col, kpi in zip(st.columns(len(kpis)), kpis, strict=True):
            col.metric(
                kpi["label"],
                kpi["value"],
                delta=kpi.get("delta"),
                delta_description=kpi.get("caption"),
                help=kpi.get("help"),
                chart_data=kpi.get("series") or None,
                chart_type="area",
                border=True,
            )


def pipeline_panel(provenance: Mapping[str, Any], scope: Mapping[str, Any]) -> None:
    """Raw CSV -> cleaning steps -> analysed data, as a row of connected steps."""
    if not provenance:
        st.info("No import has run yet, so there is no cleaning report to show.")
        return
    steps = [
        ("Raw CSV rows", provenance["rows_read"], provenance["source_name"], "raw"),
        ("Rows rejected", provenance["rows_rejected"], "Bad member, date or item", "step"),
        (
            "Duplicates merged",
            provenance["duplicates_collapsed"],
            "Same member, day and item",
            "step",
        ),
        (
            "Names standardised",
            provenance["names_standardised"],
            "Case and spacing variants",
            "step",
        ),
        (
            "Lines analysed",
            scope["lines"],
            f"{scope['baskets']:,} baskets · {scope['members']:,} members · "
            f"{scope['items']:,} items",
            "final",
        ),
    ]
    parts = []
    for index, (label, value, sub, kind) in enumerate(steps):
        if index:
            parts.append('<div class="pipe-arrow">&rarr;</div>')
        parts.append(
            f'<div class="pipe-step pipe-{kind}">'
            f'<div class="pipe-label">{html.escape(label)}</div>'
            f'<div class="pipe-num">{int(value):,}</div>'
            f'<div class="pipe-sub">{html.escape(str(sub))}</div></div>'
        )
    st.html(f'<div class="pipe">{"".join(parts)}</div>')


def metric_row(values: Mapping[str, Any], per_row: int = 4) -> None:
    items = list(values.items())
    for start in range(0, len(items), per_row):
        chunk = items[start : start + per_row]
        for col, (label, value) in zip(st.columns(per_row)[: len(chunk)], chunk, strict=True):
            col.metric(label, f"{value:,}" if isinstance(value, int) else value, border=True)


def column_label(name: object) -> str:
    """Readable header for a data column: 'basket_share_pct' -> 'Basket share %'."""
    text = str(name)
    if text.endswith("_pct"):
        text = text[: -len("_pct")] + " %"
    text = text.replace("_a_to_b", " A → B").replace("_b_to_a", " B → A").replace("_", " ")
    return text[:1].upper() + text[1:]


def table(frame: pd.DataFrame, height: int | str = "auto", **column_config: Any) -> None:
    """A table with readable headers; the data (and its column names) stay unchanged."""
    if frame is None or frame.empty:
        st.info("No rows match.")
        return
    config: dict[str, Any] = {}
    for column in frame.columns:
        given = column_config.get(str(column))
        if given is None:
            config[str(column)] = st.column_config.Column(column_label(column))
        else:
            config[str(column)] = {**given, "label": given.get("label") or column_label(column)}
    st.dataframe(frame, hide_index=True, height=height, column_config=config)


def chart(figure: Figure) -> None:
    """A chart on a white card."""
    with st.container(border=True):
        st.pyplot(figure, width="stretch")


def csv_download(frame: pd.DataFrame, file_name: str, label: str = "Download CSV") -> None:
    """Download a table as CSV, with spreadsheet formulas neutralised."""
    data = neutralise_formulas(frame).to_csv(index=False).encode("utf-8")
    st.download_button(
        label, data, file_name=file_name, mime="text/csv", icon=":material/download:"
    )


_PRIORITY_CLASS = {"High": "high", "Medium": "medium", "Low": "low"}


def insight_cards(insights: list[Any], columns: int = 2) -> None:
    """Recommendation cards: priority badge, area, headline figure, action and evidence."""
    if not insights:
        st.info("No recommendations: there is not enough data yet.")
        return
    for start in range(0, len(insights), columns):
        row = insights[start : start + columns]
        for col, insight in zip(st.columns(columns), row, strict=False):
            level = _PRIORITY_CLASS.get(insight.priority, "low")
            metric = (
                f'<span class="ins-metric">{html.escape(insight.metric)}</span>'
                if insight.metric
                else ""
            )
            col.html(
                f"""
                <div class="ins-card ins-{level}">
                  <div class="ins-top">
                    <span class="ins-badge ins-badge-{level}">{html.escape(insight.priority)}</span>
                    <span class="ins-area">{html.escape(insight.area)}</span>
                    {metric}
                  </div>
                  <div class="ins-title">{html.escape(insight.title)}</div>
                  <div class="ins-action"><b>Action:</b> {html.escape(insight.action)}</div>
                  <div class="ins-evidence">{html.escape(insight.evidence)}</div>
                </div>
                """
            )


def summary_box(text: str, key: str) -> None:
    """A highlighted one-paragraph reading of the figures above it (markdown allowed)."""
    with st.container(key=f"summary_{key}"):
        st.markdown(text)


def percent(value: float) -> str:
    return f"{value * 100:.1f}%"
