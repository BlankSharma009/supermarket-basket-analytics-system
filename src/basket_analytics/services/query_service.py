"""Search, filters and SQL queries for the dashboard (FR-18, FR-19)."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from basket_analytics.exceptions import BasketAnalyticsError, ValidationError
from basket_analytics.logging_setup import ActivityLogger
from basket_analytics.models import LineFilter, QueryParameter, QueryResult
from basket_analytics.repositories.ports import AnalyticsQueries
from basket_analytics.services._parsing import (
    parse_int,
    parse_optional_date,
    parse_optional_int,
)


@dataclass(frozen=True)
class SearchPage:
    result: QueryResult
    total_rows: int
    page: int
    page_size: int

    @property
    def page_count(self) -> int:
        return max(1, math.ceil(self.total_rows / self.page_size))


_FILTER_FIELDS = {
    "member_number": ("Member number", 1, 999_999_999),
    "year": ("Year", 1900, 9999),
    "month": ("Month", 1, 12),
    "day_of_week": ("Day of week", 0, 6),
    "min_basket_size": ("Minimum basket size", 0, None),
    "max_basket_size": ("Maximum basket size", 0, None),
    "min_item_baskets": ("Minimum item frequency", 0, None),
    "max_item_baskets": ("Maximum item frequency", 0, None),
}


class QueryService:
    def __init__(self, queries: AnalyticsQueries, activity: ActivityLogger) -> None:
        self.queries = queries
        self.activity = activity

    @staticmethod
    def build_filter(form: Mapping[str, Any]) -> LineFilter:
        """Build a LineFilter from form values; blanks mean "any". Unknown fields are refused."""
        known = set(_FILTER_FIELDS) | {"item_text", "category", "on_date", "date_from", "date_to"}
        unknown = sorted(set(form) - known)
        if unknown:
            raise ValidationError(f"Unknown filter(s): {', '.join(unknown)}.")
        values: dict[str, Any] = {}
        for name, (label, low, high) in _FILTER_FIELDS.items():
            values[name] = parse_optional_int(form.get(name), label, low, high)
        for name, label in (
            ("on_date", "Date"),
            ("date_from", "Start date"),
            ("date_to", "End date"),
        ):
            values[name] = parse_optional_date(form.get(name), label)
        for name in ("item_text", "category"):
            text = form.get(name)
            values[name] = text.strip() if isinstance(text, str) and text.strip() else None
        criteria = LineFilter(**values)
        criteria.validate()
        return criteria

    def search(
        self,
        criteria: LineFilter | Mapping[str, Any],
        sort_by: str = "purchase_date",
        descending: bool = False,
        page: object = 1,
        page_size: object = 50,
        pseudonymise: bool = False,
    ) -> SearchPage:
        """One page of matching basket lines plus the total count."""
        if not isinstance(criteria, LineFilter):
            criteria = self.build_filter(criteria)
        size = parse_int(page_size, "Page size", 1, 1000)
        number = parse_int(page, "Page", 1)
        try:
            total = self.queries.count_lines(criteria)
            result = self.queries.filter_lines(
                criteria,
                sort_by=sort_by,
                descending=descending,
                limit=size,
                offset=(number - 1) * size,
                pseudonymise=pseudonymise,
            )
        except BasketAnalyticsError as error:
            self.activity.failure("search", error, criteria=criteria.active_criteria)
            raise
        self.activity.record("search", criteria=criteria.active_criteria, rows=total, sort=sort_by)
        return SearchPage(result, total, number, size)

    def catalogue(self) -> Mapping[str, str]:
        return self.queries.catalogue()

    def parameters(self, name: str) -> list[QueryParameter]:
        """The inputs a predefined query takes, for building its form."""
        return self.queries.query_parameters(name)

    def run_named(self, name: str, params: Mapping[str, Any] | None = None) -> QueryResult:
        try:
            result = self.queries.run(name, params)
        except BasketAnalyticsError as error:
            self.activity.failure("query", error, name=name)
            raise
        self.activity.record("query", name=name, rows=len(result.rows))
        return result

    def run_sql(self, sql: str) -> QueryResult:
        """Free-form read-only SQL. The SQL text is not logged (it may contain anything)."""
        try:
            result = self.queries.run_read_only(sql)
        except BasketAnalyticsError as error:
            self.activity.failure("sql", error, length=len(sql or ""))
            raise
        self.activity.record("sql", rows=len(result.rows), truncated=result.truncated)
        return result
