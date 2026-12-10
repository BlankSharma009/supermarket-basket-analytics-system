"""Search criteria and query results passed between services and repositories."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, fields
from datetime import date
from typing import Any

from basket_analytics.exceptions import ValidationError


@dataclass(frozen=True)
class QueryParameter:
    """Describes one parameter of a predefined query, so a form can be built for it."""

    name: str
    kind: str  # "int", "date" or "text"
    default: Any = None
    minimum: int | None = None
    maximum: int | None = None


@dataclass(frozen=True)
class LineFilter:
    """Combinable search criteria for basket lines (FR-18). ``None`` means "any".

    Every value is passed to SQL as a bound parameter; none is ever pasted into
    the SQL text.
    """

    member_number: int | None = None
    item_text: str | None = None
    on_date: date | None = None
    date_from: date | None = None
    date_to: date | None = None
    year: int | None = None
    month: int | None = None
    min_basket_size: int | None = None
    max_basket_size: int | None = None
    min_item_baskets: int | None = None
    max_item_baskets: int | None = None
    category: str | None = None
    day_of_week: int | None = None  # 0 = Monday ... 6 = Sunday

    def validate(self) -> None:
        errors: list[str] = []
        for f in fields(self):
            value = getattr(self, f.name)
            if f.name in {"item_text", "category"} or value is None:
                continue
            if f.name in {"on_date", "date_from", "date_to"}:
                if not isinstance(value, date):
                    errors.append(f"{f.name} must be a date")
            elif isinstance(value, bool) or not isinstance(value, int):
                errors.append(f"{f.name} must be a whole number")
        if errors:
            raise ValidationError(errors)
        if self.member_number is not None and self.member_number <= 0:
            errors.append("Member number must be a positive whole number")
        if self.item_text is not None:
            if not isinstance(self.item_text, str):
                errors.append("Item text must be text")
            elif len(self.item_text) > 100:
                errors.append("Item text must be at most 100 characters")
        if self.date_from and self.date_to and self.date_from > self.date_to:
            errors.append("Start date must be on or before end date")
        if self.category is not None and (
            not isinstance(self.category, str) or len(self.category) > 60
        ):
            errors.append("Category must be text of at most 60 characters")
        if self.day_of_week is not None and not 0 <= self.day_of_week <= 6:
            errors.append("Day of week must be 0 (Monday) to 6 (Sunday)")
        if self.month is not None and not 1 <= self.month <= 12:
            errors.append("Month must be between 1 and 12")
        if self.year is not None and not 1900 <= self.year <= 9999:
            errors.append("Year must be between 1900 and 9999")
        for low, high, label in (
            ("min_basket_size", "max_basket_size", "basket size"),
            ("min_item_baskets", "max_item_baskets", "item frequency"),
        ):
            lo, hi = getattr(self, low), getattr(self, high)
            if (lo is not None and lo < 0) or (hi is not None and hi < 0):
                errors.append(f"The {label} range cannot be negative")
            if lo is not None and hi is not None and lo > hi:
                errors.append(f"The minimum {label} must not exceed the maximum")
        if errors:
            raise ValidationError(errors)

    @property
    def active_criteria(self) -> int:
        return sum(
            1
            for f in fields(self)
            if getattr(self, f.name) is not None
            and not (f.name in {"item_text", "category"} and not str(getattr(self, f.name)).strip())
        )


@dataclass(frozen=True)
class QueryResult:
    """Rows from a query together with the SQL that produced them (FR-19)."""

    sql: str
    columns: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]
    params: Sequence[Any] = ()
    truncated: bool = False

    @property
    def is_empty(self) -> bool:
        return not self.rows

    def as_dicts(self) -> list[dict[str, Any]]:
        return [dict(zip(self.columns, row, strict=True)) for row in self.rows]

    def to_dataframe(self):  # pandas is imported lazily so models stay I/O free
        import pandas as pd

        return pd.DataFrame(list(self.rows), columns=list(self.columns))
