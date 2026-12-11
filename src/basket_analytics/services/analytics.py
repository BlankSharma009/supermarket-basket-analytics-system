"""Basket analytics for the whole dataset or a filtered subset (FR-20 to FR-28).

Whole-dataset figures come from the predefined SQL queries (aggregation in the
database, which is fastest). Filtered figures (FR-28) are computed with pandas
from the pseudonymised matching lines, so every filter combination works
without writing new SQL. Results are pandas DataFrames, ready for tables,
charts and exports.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

import pandas as pd

from basket_analytics.logging_setup import ActivityLogger
from basket_analytics.models import LineFilter
from basket_analytics.repositories.ports import AnalyticsQueries


@dataclass(frozen=True)
class FilteredAnalytics:
    """Analytics for the lines that match a filter."""

    summary: dict[str, Any]
    top_items: pd.DataFrame
    top_categories: pd.DataFrame
    monthly: pd.DataFrame
    basket_sizes: pd.DataFrame


class BasketAnalytics:
    def __init__(self, queries: AnalyticsQueries, activity: ActivityLogger) -> None:
        self.queries = queries
        self.activity = activity

    def _frame(self, name: str, **params: Any) -> pd.DataFrame:
        return self.queries.run(name, params or None).to_dataframe()

    # -- whole dataset --------------------------------------------------------------

    def summary(self) -> dict[str, Any]:
        """Headline counts of the cleaned data (FR-20) plus the data-quality checks."""
        counts = self._frame("summary_counts").iloc[0].to_dict()
        quality = self._frame("data_quality").iloc[0].to_dict()
        return {**counts, **{f"quality_{k}": v for k, v in quality.items()}}

    def provenance(self) -> dict[str, Any]:
        """The last successful import and what cleaning did to it ({} if nothing imported)."""
        rows = self._frame("data_provenance")
        return {} if rows.empty else rows.iloc[0].to_dict()

    def headline_trends(self, window: int = 12) -> dict[str, Any]:
        """Headline KPIs for the latest ``window`` months, compared with the window before.

        Returns ``{"window": months, "kpis": {...}}``. Each KPI has ``value``
        (latest window), ``change_pct`` (vs the previous window, None without
        enough history) and ``series`` (monthly values for a sparkline). Uses
        the cleaned monthly activity, so it shares the scope of every other
        figure. With fewer than two windows of history the window
        shrinks to half the months available.
        """
        monthly = self.monthly_activity()
        if monthly.empty:
            return {}
        months = len(monthly)
        span = min(window, max(months // 2, 1))
        recent = monthly.tail(span)
        prior = monthly.iloc[-2 * span : -span] if months >= 2 * span else monthly.iloc[0:0]

        def kpi(series: pd.Series, recent_value: float, prior_value: float | None) -> dict:
            change = (
                None
                if prior_value in (None, 0) or prior.empty
                else round((recent_value - prior_value) / prior_value * 100, 1)
            )
            return {"value": recent_value, "change_pct": change, "series": series.tolist()}

        def ratio(frame: pd.DataFrame) -> float | None:
            baskets = frame["basket_count"].sum()
            return float(frame["line_count"].sum() / baskets) if baskets else None

        per_basket = (monthly["line_count"] / monthly["basket_count"]).round(3)
        kpis = {
            "baskets": kpi(
                monthly["basket_count"],
                int(recent["basket_count"].sum()),
                int(prior["basket_count"].sum()) if not prior.empty else None,
            ),
            "lines": kpi(
                monthly["line_count"],
                int(recent["line_count"].sum()),
                int(prior["line_count"].sum()) if not prior.empty else None,
            ),
            "items_per_basket": kpi(per_basket, ratio(recent) or 0.0, ratio(prior)),
            "monthly_members": kpi(
                monthly["member_count"],
                round(float(recent["member_count"].mean()), 1),
                round(float(prior["member_count"].mean()), 1) if not prior.empty else None,
            ),
        }
        return {"window": span, "kpis": kpis}

    def top_items(self, n: int = 10) -> pd.DataFrame:
        return self._frame("top_items", limit=n)

    def least_items(self, n: int = 10) -> pd.DataFrame:
        return self._frame("least_items", limit=n)

    def active_members(self, n: int = 10) -> pd.DataFrame:
        return self._frame("most_active_members", limit=n)

    def monthly_activity(self) -> pd.DataFrame:
        return self._frame("monthly_activity")

    def daily_activity(
        self, date_from: date | None = None, date_to: date | None = None
    ) -> pd.DataFrame:
        params: dict[str, Any] = {}
        if date_from:
            params["date_from"] = date_from
        if date_to:
            params["date_to"] = date_to
        return self._frame("daily_activity", **params)

    def basket_size_distribution(self) -> pd.DataFrame:
        return self._frame("basket_size_distribution")

    def basket_size_stats(self) -> dict[str, Any]:
        return self._frame("basket_size_stats").iloc[0].to_dict()

    def item_pairs(self, n: int = 10, min_count: int = 1) -> pd.DataFrame:
        return self._frame("top_item_pairs", limit=n, min_count=min_count)

    def also_bought(self, item_name: str, n: int = 10) -> pd.DataFrame:
        return self._frame("also_bought", item_name=item_name, limit=n)

    def repeat_purchases(self, n: int = 10, min_buyers: int = 10) -> pd.DataFrame:
        return self._frame("repeat_purchases", limit=n, min_buyers=min_buyers)

    def categories(self) -> pd.DataFrame:
        return self._frame("category_popularity")

    def weekdays(self) -> pd.DataFrame:
        return self._frame("weekday_activity")

    # -- filtered subset (FR-28) -----------------------------------------------------

    def filtered(self, criteria: LineFilter, n: int = 10) -> FilteredAnalytics:
        """Summary, top items and categories, monthly trend and basket sizes for a filter.

        Basket size here means the number of distinct items of the basket that
        match the filter (a filter on "milk" sees only the milk lines).
        """
        lines = self.queries.all_lines(criteria, pseudonymise=True).to_dataframe()
        self.activity.record(
            "analytics_filtered", criteria=criteria.active_criteria, rows=len(lines)
        )
        if lines.empty:
            empty = pd.DataFrame()
            summary = {
                "line_count": 0,
                "basket_count": 0,
                "member_count": 0,
                "item_count": 0,
                "unit_count": 0,
            }
            return FilteredAnalytics(summary, empty, empty, empty, empty)

        baskets = lines.groupby("transaction_id")
        summary = {
            "line_count": int(len(lines)),
            "basket_count": int(baskets.ngroups),
            "member_count": int(lines["member_key"].nunique()),
            "item_count": int(lines["item_name"].nunique()),
            "unit_count": int(lines["quantity"].sum()),
            "first_purchase_date": lines["purchase_date"].min(),
            "last_purchase_date": lines["purchase_date"].max(),
        }
        top_items = (
            lines.groupby("item_name")
            .agg(basket_count=("transaction_id", "nunique"), total_quantity=("quantity", "sum"))
            .reset_index()
            .sort_values(["basket_count", "item_name"], ascending=[False, True])
            .head(n)
            .reset_index(drop=True)
        )
        top_categories = (
            lines.groupby("category_name")
            .agg(basket_count=("transaction_id", "nunique"), total_quantity=("quantity", "sum"))
            .reset_index()
            .sort_values(["basket_count", "category_name"], ascending=[False, True])
            .reset_index(drop=True)
        )
        monthly = (
            lines.assign(purchase_year_month=lines["purchase_date"].str[:7])
            .groupby("purchase_year_month")
            .agg(basket_count=("transaction_id", "nunique"), line_count=("item_name", "size"))
            .reset_index()
        )
        sizes = (
            baskets.size()
            .value_counts()
            .sort_index()
            .rename_axis("basket_size")
            .reset_index(name="basket_count")
        )
        return FilteredAnalytics(summary, top_items, top_categories, monthly, sizes)
