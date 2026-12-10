"""Small building blocks shared by the pages: error display, tables, charts, downloads."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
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


def page_header(title: str, caption: str) -> None:
    st.title(title)
    st.caption(caption)


def metric_row(values: Mapping[str, Any], per_row: int = 4) -> None:
    items = list(values.items())
    for start in range(0, len(items), per_row):
        chunk = items[start : start + per_row]
        for col, (label, value) in zip(st.columns(per_row)[: len(chunk)], chunk, strict=True):
            col.metric(label, f"{value:,}" if isinstance(value, int) else value, border=True)


def table(frame: pd.DataFrame, height: int | str = "auto", **column_config: Any) -> None:
    if frame is None or frame.empty:
        st.info("No rows match.")
        return
    st.dataframe(frame, hide_index=True, height=height, column_config=column_config or None)


def chart(figure: Figure) -> None:
    st.pyplot(figure)


def csv_download(frame: pd.DataFrame, file_name: str, label: str = "Download CSV") -> None:
    """Download a table as CSV, with spreadsheet formulas neutralised."""
    data = neutralise_formulas(frame).to_csv(index=False).encode("utf-8")
    st.download_button(
        label, data, file_name=file_name, mime="text/csv", icon=":material/download:"
    )


def percent(value: float) -> str:
    return f"{value * 100:.1f}%"
