"""Heap vs SQL and graph figures on the real coursework file (skipped without it)."""

from __future__ import annotations

import time
from datetime import date

import pytest

from basket_analytics.database import DatabaseManager
from basket_analytics.ingestion import CsvDataLoader, DataCleaner
from basket_analytics.logging_setup import ActivityLogger
from basket_analytics.privacy import Pseudonymiser
from basket_analytics.repositories import (
    SqliteAnalyticsQueries,
    SqliteBasketRepository,
    SqliteImportRepository,
)
from basket_analytics.services import AlgorithmService
from tests.integration.test_real_dataset import DATASET

pytestmark = [
    pytest.mark.dataset,
    pytest.mark.skipif(not DATASET.exists(), reason="Supermarket_dataset_PAI.csv not in data/raw/"),
]


@pytest.fixture(scope="module")
def algorithms(tmp_path_factory):
    raw = CsvDataLoader(DATASET).load()
    clean = DataCleaner(today=date(2026, 12, 9)).clean(raw.frame)
    db = DatabaseManager(tmp_path_factory.mktemp("real") / "basket.db")
    db.create_schema()
    pseudonymiser = Pseudonymiser(b"k" * 32)
    SqliteImportRepository(db, pseudonymiser).store(clean, raw.source.name, raw.source.sha256)
    service = AlgorithmService(
        SqliteBasketRepository(db, pseudonymiser), SqliteAnalyticsQueries(db), ActivityLogger()
    )
    yield service
    db.close()


def test_graph_shape_and_build_time(algorithms):
    started = time.perf_counter()
    graph = algorithms.graph()
    assert time.perf_counter() - started < 2
    assert graph.basket_count == 14_963
    assert graph.node_count == 167


@pytest.mark.parametrize(
    "method", ["compare_top_items", "compare_top_members", "compare_largest_baskets"]
)
@pytest.mark.parametrize("k", [1, 10, 100])
def test_heap_matches_sql(algorithms, method, k):
    comparison = getattr(algorithms, method)(k)
    assert comparison.matches
    assert len(comparison.heap) == k


def test_whole_milk_recommendations(algorithms):
    by_count = algorithms.recommend("whole milk", 3)
    assert [r.item_name for r in by_count] == ["other vegetables", "rolls/buns", "soda"]
    # Confidence for a fixed source item is count / constant, so the order is the same.
    assert algorithms.recommend("whole milk", 3, "confidence") == by_count
    assert all(r.lift < 1 for r in by_count)  # popular pairs are popularity-driven
