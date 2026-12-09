"""Shared fixtures: an in-memory database with the schema, and small sample datasets."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from basket_analytics.database import DatabaseManager
from basket_analytics.ingestion import DataCleaner
from basket_analytics.privacy import Pseudonymiser
from basket_analytics.repositories import (
    SqliteAnalyticsQueries,
    SqliteBasketRepository,
    SqliteImportRepository,
)

TODAY = date(2026, 12, 9)
KEY = b"test-key-0123456789abcdef0123456789"

# 12 rows: two exact duplicates, case/space variants, one bad row of each kind.
SAMPLE_ROWS = [
    ("1808", "21-07-2015", "tropical fruit"),
    ("1808", "21-07-2015", "whole milk"),
    ("1808", "21-07-2015", "whole milk"),  # duplicate -> quantity 2
    ("2552", "05-01-2015", "whole milk"),
    ("2552", "05-01-2015", "cream cheese "),  # trailing space
    ("2552", "19-01-2015", "Cream  Cheese"),  # case and double space
    ("2300", "19-09-2015", "pip fruit"),
    ("", "19-09-2015", "pip fruit"),  # missing member
    ("abc", "19-09-2015", "pip fruit"),  # invalid member
    ("1187", "31-02-2015", "yogurt"),  # impossible date
    ("1187", "12-03-2015", "   "),  # blank item
    ("1187", "12-03-2015", "yogurt"),
]


def make_frame(rows: list[tuple[str, str, str]]) -> pd.DataFrame:
    frame = pd.DataFrame(rows, columns=["Member_number", "Date", "itemDescription"], dtype=str)
    frame.index = pd.RangeIndex(start=2, stop=len(rows) + 2)
    return frame


@pytest.fixture
def pseudonymiser() -> Pseudonymiser:
    return Pseudonymiser(KEY)


@pytest.fixture
def db():
    manager = DatabaseManager(":memory:")
    manager.create_schema()
    yield manager
    manager.close()


@pytest.fixture
def file_db(tmp_path: Path):
    manager = DatabaseManager(tmp_path / "basket.db")
    manager.create_schema()
    yield manager
    manager.close()


@pytest.fixture
def cleaner() -> DataCleaner:
    return DataCleaner(today=TODAY)


@pytest.fixture
def sample_clean(cleaner):
    return cleaner.clean(make_frame(SAMPLE_ROWS))


@pytest.fixture
def repo(db, pseudonymiser) -> SqliteBasketRepository:
    return SqliteBasketRepository(db, pseudonymiser)


@pytest.fixture
def importer(db, pseudonymiser) -> SqliteImportRepository:
    return SqliteImportRepository(db, pseudonymiser)


@pytest.fixture
def queries(db) -> SqliteAnalyticsQueries:
    return SqliteAnalyticsQueries(db, read_only_timeout_ms=500)


@pytest.fixture
def loaded(db, importer, sample_clean):
    """The sample dataset imported into the in-memory database."""
    importer.store(sample_clean, "sample.csv", "0" * 64)
    return db
