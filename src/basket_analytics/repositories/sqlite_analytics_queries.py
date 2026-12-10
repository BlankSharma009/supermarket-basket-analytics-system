"""Search, filters, predefined queries and read-only SQL (implements ``AnalyticsQueries``).

SQL injection defences used here:

* Values are always bound with placeholders (``?`` or ``:name``).
* Identifiers that cannot be bound (sort column and direction) are chosen
  from a fixed whitelist; anything else is rejected, not escaped.
* ``LIKE`` wildcards typed by the user (``%`` and ``_``) are escaped, so a
  search for "50%" finds "50%" and not everything.
* Predefined queries accept only their declared parameters, type-checked.
* Free-form SQL goes through ``DatabaseManager.run_read_only`` (read-only
  connection, authorizer, time limit, one statement).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date, datetime
from typing import Any

from basket_analytics.database import DatabaseManager
from basket_analytics.exceptions import QueryRejectedError, ValidationError
from basket_analytics.ingestion.data_cleaner import normalise_item_name
from basket_analytics.logging_setup import get_logger
from basket_analytics.models import LineFilter, QueryParameter, QueryResult
from basket_analytics.repositories._common import check_page
from basket_analytics.repositories.query_catalogue import CATALOGUE, Param

_log = get_logger("repositories.analytics")

# Public sort key -> SQL expression. The only way a sort reaches the SQL text.
SORT_COLUMNS: dict[str, str] = {
    "purchase_date": "l.purchase_date",
    "member_number": "l.member_number",
    "member_key": "m.member_key",
    "item_name": "l.item_name COLLATE NOCASE",
    "category": "l.category_name COLLATE NOCASE",
    "day_of_week": "l.day_of_week",
    "quantity": "l.quantity",
    "basket_size": "bs.basket_size",
    "item_frequency": "f.item_baskets",
    "basket_code": "l.basket_code",
}

_FILTER_BASE = """
WITH basket_sizes AS (
    SELECT transaction_id, COUNT(*) AS basket_size FROM basket_items GROUP BY transaction_id
),
item_frequency AS (
    SELECT item_id, COUNT(*) AS item_baskets FROM basket_items GROUP BY item_id
)
SELECT {columns}
FROM v_basket_lines l
JOIN members m ON m.member_id = l.member_id
JOIN basket_sizes bs ON bs.transaction_id = l.transaction_id
JOIN item_frequency f ON f.item_id = l.item_id
"""

_INTERNAL_COLUMNS = (
    "l.basket_code, l.member_number, l.purchase_date, l.item_name, l.quantity, "
    "bs.basket_size, f.item_baskets AS item_frequency, l.category_name, l.day_name, "
    "l.transaction_id, l.basket_item_id, l.line_version"
)
# For exports and anything leaving the system: pseudonym only, no basket code.
_PSEUDONYMISED_COLUMNS = (
    "m.member_key, l.purchase_date, l.item_name, l.quantity, bs.basket_size, "
    "f.item_baskets AS item_frequency, l.category_name, l.day_name, l.transaction_id"
)


def escape_like(text: str) -> str:
    """Escape LIKE wildcards so user text matches literally (used with ESCAPE '\\')."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class SqliteAnalyticsQueries:
    def __init__(
        self,
        db: DatabaseManager,
        default_limit: int = 100,
        max_limit: int = 5000,
        read_only_max_rows: int = 1000,
        read_only_timeout_ms: int = 2000,
    ) -> None:
        self.db = db
        self.default_limit = default_limit
        self.max_limit = max_limit
        self.read_only_max_rows = read_only_max_rows
        self.read_only_timeout_ms = read_only_timeout_ms

    # -- predefined queries -----------------------------------------------------

    def catalogue(self) -> Mapping[str, str]:
        return {name: spec.title for name, spec in CATALOGUE.items()}

    def query_parameters(self, query_name: str) -> list[QueryParameter]:
        spec = CATALOGUE.get(query_name)
        if spec is None:
            raise QueryRejectedError(f"Unknown query: {query_name!r}.")
        kinds = {int: "int", date: "date", str: "text"}
        return [
            QueryParameter(name, kinds[p.kind], p.default, p.minimum, p.maximum)
            for name, p in spec.params.items()
        ]

    def run(self, query_name: str, params: Mapping[str, Any] | None = None) -> QueryResult:
        spec = CATALOGUE.get(query_name)
        if spec is None:
            raise QueryRejectedError(f"Unknown query: {query_name!r}.")
        bound = self._bind(spec.params, dict(params or {}))
        cursor = self.db.connection.execute(spec.sql, bound)
        columns = tuple(d[0] for d in cursor.description)
        rows = tuple(tuple(row) for row in cursor.fetchall())
        _log.info("query %s returned %s rows", query_name, len(rows))
        return QueryResult(
            sql=_tidy(spec.sql), columns=columns, rows=rows, params=tuple(bound.items())
        )

    @staticmethod
    def _bind(declared: dict[str, Param], given: dict[str, Any]) -> dict[str, Any]:
        unknown = sorted(set(given) - set(declared))
        if unknown:
            raise ValidationError(f"Unknown parameter(s): {', '.join(unknown)}.")
        bound: dict[str, Any] = {}
        errors: list[str] = []
        for name, param in declared.items():
            value = given.get(name, param.default)
            if value is None:
                errors.append(f"{name} is required.")
                continue
            if param.kind is int:
                if isinstance(value, bool) or not isinstance(value, int):
                    errors.append(f"{name} must be a whole number.")
                    continue
                if (param.minimum is not None and value < param.minimum) or (
                    param.maximum is not None and value > param.maximum
                ):
                    errors.append(f"{name} must be between {param.minimum} and {param.maximum}.")
                    continue
            elif param.kind is date:
                if isinstance(value, datetime):
                    value = value.date()
                if not isinstance(value, date):
                    errors.append(f"{name} must be a date.")
                    continue
                value = value.isoformat()
            elif param.kind is str:
                if not isinstance(value, str):
                    errors.append(f"{name} must be text.")
                    continue
                value = normalise_item_name(value)
                if not value or len(value) > param.max_length:
                    errors.append(f"{name} must be 1 to {param.max_length} characters.")
                    continue
                if param.pattern and not re.fullmatch(param.pattern, value):
                    errors.append(f"{name} has the wrong format.")
                    continue
            bound[name] = value
        if errors:
            raise ValidationError(errors)
        return bound

    # -- search and filter (FR-18) ----------------------------------------------

    def _where(self, criteria: LineFilter) -> tuple[str, list[Any]]:
        criteria.validate()
        clauses: list[str] = []
        params: list[Any] = []

        def add(sql: str, *values: Any) -> None:
            clauses.append(sql)
            params.extend(values)

        if criteria.member_number is not None:
            add("l.member_number = ?", criteria.member_number)
        if criteria.item_text is not None and criteria.item_text.strip():
            add(
                "l.item_name LIKE ? ESCAPE '\\'",
                f"%{escape_like(normalise_item_name(criteria.item_text))}%",
            )
        if criteria.on_date is not None:
            add("l.purchase_date = ?", criteria.on_date.isoformat())
        if criteria.date_from is not None:
            add("l.purchase_date >= ?", criteria.date_from.isoformat())
        if criteria.date_to is not None:
            add("l.purchase_date <= ?", criteria.date_to.isoformat())
        if criteria.year is not None:
            add("l.purchase_year = ?", criteria.year)
        if criteria.month is not None:
            add("l.purchase_month = ?", criteria.month)
        if criteria.category is not None and criteria.category.strip():
            add("l.category_name = ? COLLATE NOCASE", criteria.category.strip())
        if criteria.day_of_week is not None:
            add("l.day_of_week = ?", criteria.day_of_week)
        if criteria.min_basket_size is not None:
            add("bs.basket_size >= ?", criteria.min_basket_size)
        if criteria.max_basket_size is not None:
            add("bs.basket_size <= ?", criteria.max_basket_size)
        if criteria.min_item_baskets is not None:
            add("f.item_baskets >= ?", criteria.min_item_baskets)
        if criteria.max_item_baskets is not None:
            add("f.item_baskets <= ?", criteria.max_item_baskets)
        return ("WHERE " + " AND ".join(clauses)) if clauses else "", params

    def filter_lines(
        self,
        criteria: LineFilter,
        sort_by: str = "purchase_date",
        descending: bool = False,
        limit: int | None = None,
        offset: int = 0,
        pseudonymise: bool = False,
    ) -> QueryResult:
        """Basket lines matching every given criterion, sorted by a whitelisted column."""
        if sort_by not in SORT_COLUMNS:
            raise ValidationError(
                f"Cannot sort by {sort_by!r}. Choose one of: {', '.join(sorted(SORT_COLUMNS))}."
            )
        if pseudonymise and sort_by in {"member_number", "basket_code"}:
            raise ValidationError(
                "Pseudonymised results cannot be sorted by member number or basket code."
            )
        if not isinstance(descending, bool):
            raise ValidationError("descending must be True or False.")
        limit = self.default_limit if limit is None else limit
        check_page(limit, offset, self.max_limit)
        where, params = self._where(criteria)
        direction = "DESC" if descending else "ASC"
        columns = _PSEUDONYMISED_COLUMNS if pseudonymise else _INTERNAL_COLUMNS
        sql = (
            _FILTER_BASE.format(columns=columns)
            + where
            + f"\nORDER BY {SORT_COLUMNS[sort_by]} {direction}, l.basket_item_id ASC"
            + "\nLIMIT ? OFFSET ?"
        )
        cursor = self.db.connection.execute(sql, [*params, limit, offset])
        names = tuple(d[0] for d in cursor.description)
        rows = tuple(tuple(row) for row in cursor.fetchall())
        _log.info("filter with %s criteria returned %s rows", criteria.active_criteria, len(rows))
        return QueryResult(
            sql=_tidy(sql), columns=names, rows=rows, params=tuple([*params, limit, offset])
        )

    def all_lines(self, criteria: LineFilter, pseudonymise: bool = True) -> QueryResult:
        """Every matching line, unpaged, for filtered analytics and exports (FR-28, FR-35).

        Pseudonymised by default because the result usually leaves the system.
        """
        where, params = self._where(criteria)
        columns = _PSEUDONYMISED_COLUMNS if pseudonymise else _INTERNAL_COLUMNS
        sql = (
            _FILTER_BASE.format(columns=columns)
            + where
            + "\nORDER BY l.purchase_date, l.transaction_id, l.basket_item_id"
        )
        cursor = self.db.connection.execute(sql, params)
        names = tuple(d[0] for d in cursor.description)
        rows = tuple(tuple(row) for row in cursor.fetchall())
        _log.info("unpaged filter returned %s rows", len(rows))
        return QueryResult(sql=_tidy(sql), columns=names, rows=rows, params=tuple(params))

    def count_lines(self, criteria: LineFilter) -> int:
        where, params = self._where(criteria)
        # Only fixed fragments are joined; every value is in params (see _where).
        inner = _FILTER_BASE.format(columns="l.basket_item_id") + where
        sql = "SELECT COUNT(*) FROM (" + inner + ")"  # noqa: S608
        return int(self.db.connection.execute(sql, params).fetchone()[0])

    # -- free-form read-only SQL ------------------------------------------------

    def run_read_only(self, sql: str) -> QueryResult:
        columns, rows, truncated = self.db.run_read_only(
            sql, max_rows=self.read_only_max_rows, timeout_ms=self.read_only_timeout_ms
        )
        _log.info("read-only query returned %s rows", len(rows))
        return QueryResult(sql=sql.strip(), columns=columns, rows=tuple(rows), truncated=truncated)


def _tidy(sql: str) -> str:
    lines = [line.rstrip() for line in sql.strip("\n").splitlines()]
    indent = min((len(x) - len(x.lstrip()) for x in lines if x.strip()), default=0)
    return "\n".join(line[indent:] for line in lines).strip()
