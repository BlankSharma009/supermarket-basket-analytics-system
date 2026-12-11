"""Forecast: demand forecasts with model backtesting, outlook and seasonality."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from basket_analytics.frontend.components import (
    chart,
    csv_download,
    guarded,
    metric_row,
    page_header,
    summary_box,
    table,
)
from basket_analytics.frontend.state import services
from basket_analytics.services.forecasting import MAX_HORIZON, MODEL_NOTES

_UNITS = {"month": "Monthly", "week": "Weekly"}
_TARGETS = {"all": "All baskets", "item": "One item", "category": "One category"}
_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


@st.cache_data(show_spinner="Forecasting the most popular lines...", max_entries=20)
def _outlook(granularity: str, horizon: int, by: str, top: int, version: tuple[int, ...]):
    """Dozens of forecasts at once, so cached per data version."""
    return services().forecasts.outlook(granularity, horizon, by, top)


def render() -> None:
    page_header(
        "Demand forecast",
        "Six forecasting models are backtested on the most recent periods; the most accurate "
        "one produces the forecast, with 80% and 95% prediction intervals.",
    )
    app = services()
    with guarded("forecast"):
        if not app.analytics.summary().get("basket_count"):
            st.info("The database is empty. Open **Data import** to load the CSV file.")
            return
        settings = _controls()
        if settings is None:
            return
        granularity, horizon, target, name, model = settings
        result = app.forecasts.forecast(granularity, horizon, target, name, model)
        _headline(result)
        tabs = st.tabs(["Forecast", "Model comparison", "Demand outlook", "Seasonality"])
        with tabs[0]:
            _forecast_tab(result)
        with tabs[1]:
            _models_tab(result)
        with tabs[2], guarded("forecast_outlook"):
            _outlook_tab(granularity)
        with tabs[3], guarded("forecast_seasonality"):
            _seasonality_tab(target, name)


def _controls():
    app = services()
    with st.container(border=True):
        a, b, c = st.columns([1.6, 1.8, 1])
        target = (
            a.segmented_control(
                "Forecast", list(_TARGETS), format_func=_TARGETS.get, default="all", key="fc_target"
            )
            or "all"
        )
        name = None
        if target == "item":
            items = app.forecasts.items()
            name = b.selectbox("Item", items, key="fc_item")
        elif target == "category":
            name = b.selectbox("Category", app.forecasts.categories(), key="fc_category")
        else:
            b.markdown("&nbsp;")
            b.caption("Forecasting every basket. Pick an item or category to drill down.")
        granularity = (
            c.segmented_control(
                "Granularity", list(_UNITS), format_func=_UNITS.get, default="month", key="fc_unit"
            )
            or "month"
        )
        a, b = st.columns([2, 1])
        limit = MAX_HORIZON[granularity]
        horizon = a.slider(
            f"Horizon ({granularity}s ahead)",
            1,
            limit,
            6 if granularity == "month" else 12,
            key=f"fc_h_{granularity}",
        )
        model = b.selectbox(
            "Model",
            ["auto", *MODEL_NOTES],
            format_func=lambda m: "Auto: best backtest" if m == "auto" else m,
            key="fc_model",
        )
    return granularity, horizon, target, name, model


def _headline(result) -> None:
    s, f = result.stats, result.forecast
    unit = result.granularity
    next_value = f["forecast"].iloc[0]
    delta_next = (next_value / s["last_period"] - 1) * 100 if s["last_period"] else 0
    cols = st.columns(5)
    cols[0].metric(
        f"Next {unit}",
        f"{next_value:,.0f}",
        f"{delta_next:+.1f}%",
        help=f"Forecast for the next {unit}; the change is against the last full {unit}.",
        border=True,
    )
    cols[1].metric(
        f"Next {result.horizon} {unit}s",
        f"{s['forecast_total']:,.0f}",
        f"{s['change_pct']:+.1f}%",
        help=f"Total over the horizon; the change is against the previous {result.horizon} "
        f"{unit}s.",
        border=True,
    )
    yoy = s["yoy_pct"]
    cols[2].metric(
        "Year on year",
        "n/a" if pd.isna(yoy) else f"{yoy:+.1f}%",
        help=f"Last {result.horizon} {unit}s against the same {unit}s a year earlier.",
        border=True,
    )
    cols[3].metric(
        "Accuracy",
        f"{s['accuracy_pct']:.1f}%",
        result.model,
        delta_color="off",
        help="100% minus the weighted absolute percentage error on the held-back periods.",
        border=True,
    )
    cols[4].metric(
        "Volatility",
        f"{s['volatility_pct']:.1f}%",
        help=f"Standard deviation of baskets per {unit} as a share of the mean.",
        border=True,
    )
    direction = "up" if s["change_pct"] > 1 else "down" if s["change_pct"] < -1 else "about flat"
    band = f["hi80"].sum() - f["forecast"].sum()
    summary_box(
        f"**{result.target}:** about **{s['forecast_total']:,.0f} baskets** over the next "
        f"{result.horizon} {unit}s, **{direction}** {abs(s['change_pct']):.1f}% on the previous "
        f"{result.horizon}. The **{result.model.lower()}** model won the backtest with "
        f"{s['accuracy_pct']:.0f}% accuracy; the 80% interval is roughly ±{band:,.0f} "
        f"baskets on the total. Busiest {unit} on record: {_period_label(s['peak_period'], unit)}.",
        "forecast",
    )


def _period_label(iso_date: str, unit: str) -> str:
    stamp = pd.Timestamp(iso_date)
    return stamp.strftime("%B %Y") if unit == "month" else f"week of {stamp:%d %b %Y}"


def _forecast_tab(result) -> None:
    app = services()
    chart(
        app.charts.forecast_chart(
            result.history,
            result.forecast,
            f"{result.target}: baskets per {result.granularity} with {result.horizon}-"
            f"{result.granularity} forecast",
            result.granularity,
        )
    )
    frame = result.forecast.assign(period=result.forecast["period"].dt.date).round(1)
    shown = result.forecast.assign(
        period=[_period_label(str(p), result.granularity) for p in result.forecast["period"]]
    )
    number = st.column_config.NumberColumn(format="%.0f")
    table(
        shown.rename(
            columns={
                "period": "Period",
                "forecast": "Forecast",
                "lo80": "80% low",
                "hi80": "80% high",
                "lo95": "95% low",
                "hi95": "95% high",
            }
        ),
        **{name: number for name in ["Forecast", "80% low", "80% high", "95% low", "95% high"]},
    )
    csv_download(frame, "forecast.csv", "Download forecast CSV")


def _models_tab(result) -> None:
    app = services()
    st.caption(
        f"Every model was fitted without the last {result.horizon} {result.granularity}s and "
        "scored on them. Accuracy is 100% minus the weighted absolute percentage error; bias "
        "above zero means the model over-forecasts."
    )
    chart(app.charts.model_error_chart(result.backtest))
    chart(app.charts.holdout_chart(result.holdout, result.model))
    frame = result.backtest.assign(how=result.backtest["model"].map(MODEL_NOTES))
    table(
        frame.round(2),
        chosen=st.column_config.CheckboxColumn("used"),
        **{
            "accuracy %": st.column_config.ProgressColumn(
                "accuracy %", min_value=0, max_value=100, format="%.1f%%"
            )
        },
    )


def _outlook_tab(granularity: str) -> None:
    app = services()
    a, b, c = st.columns(3)
    by = (
        a.segmented_control(
            "Outlook for",
            ["item", "category"],
            default="item",
            key="ol_by",
            format_func=lambda v: "Items" if v == "item" else "Categories",
        )
        or "item"
    )
    top = b.slider("How many (most popular first)", 5, 40, 20, key="ol_top")
    horizon = c.slider(
        f"Compare the next N {granularity}s", 1, MAX_HORIZON[granularity] // 2, 3, key="ol_h"
    )
    frame = _outlook(granularity, horizon, by, top, app.baskets.data_version())
    if frame.empty:
        st.info("Not enough history for an outlook.")
        return
    counts = frame["trend"].value_counts()
    metric_row(
        {
            "Rising (>+5%)": int(counts.get("Rising", 0)),
            "Stable": int(counts.get("Stable", 0)),
            "Falling (<-5%)": int(counts.get("Falling", 0)),
            "Median accuracy": f"{frame['accuracy %'].median():.0f}%",
        }
    )
    chart(
        app.charts.outlook_chart(
            frame, by, f"Forecast change, next {horizon} {granularity}s vs the last {horizon}"
        )
    )
    table(
        frame,
        **{
            "accuracy %": st.column_config.ProgressColumn(
                "accuracy %", min_value=0, max_value=100, format="%.0f%%"
            ),
            "change %": st.column_config.NumberColumn(format="%+.1f%%"),
            "year on year %": st.column_config.NumberColumn(format="%+.1f%%"),
        },
    )
    st.caption(
        "Treat lines with accuracy below 80% as indicative only. The action plan on "
        "**Recommendations** uses only forecasts at 80% or better."
    )
    csv_download(frame, f"{by}_outlook.csv")


def _seasonality_tab(target: str, name: str | None) -> None:
    app = services()
    monthly = app.forecasts.series("month", target, name)
    if len(monthly) < 12:
        st.info("At least a year of data is needed for a seasonal profile.")
        return
    profile = (
        monthly.assign(month=monthly["period"].dt.month)
        .groupby("month")["baskets"]
        .mean()
        .reindex(range(1, 13))
    )
    profile.index = _MONTHS
    label = "all baskets" if target == "all" else name
    swing = (profile.max() / profile.min() - 1) * 100 if profile.min() else 0
    metric_row(
        {
            "Peak month": profile.idxmax(),
            "Quietest month": profile.idxmin(),
            "Peak-to-trough swing": f"{swing:.0f}%",
            "Monthly average": f"{profile.mean():,.0f}",
        }
    )
    left, right = st.columns(2)
    with left:
        chart(
            app.charts.seasonal_profile_chart(
                profile, f"Average baskets by month: {label}", "Month"
            )
        )
    with right:
        by_year = monthly.assign(
            year=monthly["period"].dt.year.astype(str), month=monthly["period"].dt.month
        ).pivot_table(index="month", columns="year", values="baskets")
        by_year.index = [_MONTHS[m - 1] for m in by_year.index]
        st.markdown("**Month by year**")
        st.dataframe(
            by_year.style.background_gradient(cmap="BuGn", axis=None).format("{:,.0f}"),
            width="stretch",
        )
    if target == "all":
        st.markdown("**Day of week**")
        days = app.analytics.weekdays().set_index("day_name")["baskets_per_day"]
        chart(app.charts.seasonal_profile_chart(days, "Average baskets per trading day", "Day"))
