"""Interfaces the application services depend on (the "ports" in docs/02_architecture.md).

Services import only these Protocols. The SQLite and CSV classes implement
them structurally, and tests can pass in-memory fakes instead.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from datetime import date
from typing import TYPE_CHECKING, Any, Literal, Protocol, runtime_checkable

from basket_analytics.models import (
    Basket,
    BasketLine,
    Category,
    Item,
    LineFilter,
    Member,
    QueryParameter,
    QueryResult,
)

if TYPE_CHECKING:
    from basket_analytics.ingestion import CleanResult, RawDataset
    from basket_analytics.repositories.sqlite_import_repository import ImportRun


@runtime_checkable
class BasketSource(Protocol):
    def load(self) -> RawDataset: ...


@runtime_checkable
class ImportRepository(Protocol):
    def store(
        self,
        clean: CleanResult,
        source_name: str,
        source_sha256: str,
        rows_read: int,
        mode: Literal["merge", "replace"] = "merge",
    ) -> ImportRun: ...

    def last_successful_run(self) -> ImportRun | None: ...


@runtime_checkable
class BasketRepository(Protocol):
    # members and items
    def get_member(self, member_number: int) -> Member: ...
    def get_or_create_member(self, member_number: int) -> Member: ...
    def get_item(self, item_name: str) -> Item: ...
    def get_or_create_item(self, item_name: str) -> Item: ...
    def list_items(self, category_name: str | None = None) -> list[Item]: ...
    def rename_item(self, item_id: int, new_name: str, expected_version: int) -> Item: ...

    # categories and aliases
    def list_categories(self) -> list[Category]: ...
    def set_item_category(
        self, item_id: int, category_name: str, expected_version: int
    ) -> Item: ...
    def add_alias(self, alias_name: str, item_name: str) -> None: ...
    def list_aliases(self, item_name: str) -> list[str]: ...
    def remove_alias(self, alias_name: str) -> None: ...

    # baskets
    def create_basket(self, member_number: int, purchase_date: date) -> Basket: ...
    def get_basket(self, transaction_id: int) -> Basket: ...
    def get_basket_by_code(self, basket_code: str) -> Basket: ...
    def list_baskets(
        self, member_number: int, limit: int = 100, offset: int = 0
    ) -> list[Basket]: ...
    def update_basket(
        self,
        transaction_id: int,
        expected_version: int,
        *,
        member_number: int | None = None,
        purchase_date: date | None = None,
    ) -> Basket: ...
    def delete_basket(self, transaction_id: int, expected_version: int | None = None) -> int: ...

    # lines
    def add_line(self, transaction_id: int, item_name: str, quantity: int = 1) -> BasketLine: ...
    def update_line_quantity(
        self, basket_item_id: int, quantity: int, expected_version: int
    ) -> BasketLine: ...
    def replace_line_item(
        self, basket_item_id: int, item_name: str, expected_version: int
    ) -> BasketLine: ...
    def delete_line(self, basket_item_id: int, expected_version: int | None = None) -> None: ...

    # privacy and algorithms
    def erase_member(self, member_number: int) -> int: ...
    def basket_item_sets(self) -> Iterator[frozenset[str]]: ...
    def data_version(self) -> tuple[int, ...]: ...


@runtime_checkable
class AnalyticsQueries(Protocol):
    def catalogue(self) -> Mapping[str, str]: ...
    def query_parameters(self, query_name: str) -> list[QueryParameter]: ...
    def run(self, query_name: str, params: Mapping[str, Any] | None = None) -> QueryResult: ...
    def filter_lines(
        self,
        criteria: LineFilter,
        sort_by: str = "purchase_date",
        descending: bool = False,
        limit: int | None = None,
        offset: int = 0,
        pseudonymise: bool = False,
    ) -> QueryResult: ...
    def all_lines(self, criteria: LineFilter, pseudonymise: bool = True) -> QueryResult: ...
    def count_lines(self, criteria: LineFilter) -> int: ...
    def run_read_only(self, sql: str) -> QueryResult: ...
