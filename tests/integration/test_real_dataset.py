"""End-to-end check on the real coursework file. Skipped if the file is not in data/raw/."""

import time
from datetime import date
from pathlib import Path

import pytest

from basket_analytics.database import DatabaseManager
from basket_analytics.ingestion import CsvDataLoader, DataCleaner
from basket_analytics.privacy import Pseudonymiser
from basket_analytics.repositories import SqliteAnalyticsQueries, SqliteImportRepository

DATASET = Path(__file__).resolve().parents[2] / "data" / "raw" / "Supermarket_dataset_PAI.csv"
pytestmark = [
    pytest.mark.dataset,
    pytest.mark.skipif(not DATASET.exists(), reason="Supermarket_dataset_PAI.csv not in data/raw/"),
]


def test_full_import_matches_known_figures_and_is_fast(tmp_path):
    started = time.perf_counter()
    raw = CsvDataLoader(DATASET).load()
    clean = DataCleaner(today=date(2026, 12, 9)).clean(raw.frame)
    with DatabaseManager(tmp_path / "basket.db") as db:
        db.create_schema()
        run = SqliteImportRepository(db, Pseudonymiser(b"k" * 32)).store(
            clean, raw.source.name, raw.source.sha256
        )
        elapsed = time.perf_counter() - started
        report = run.report
        assert (report.rows_read, report.rows_rejected) == (38_765, 0)
        assert report.duplicate_rows_collapsed == 759
        assert (report.member_count, report.item_count) == (3_898, 167)
        assert (report.basket_count, report.line_count) == (14_963, 38_006)
        assert elapsed < 10, f"import took {elapsed:.1f}s (NFR-06 limit 10 s)"

        integrity = db.check_integrity()
        assert integrity["integrity"] == "ok" and integrity["foreign_key_violations"] == 0
        assert integrity["empty_baskets"] == integrity["inconsistent_basket_codes"] == 0

        queries = SqliteAnalyticsQueries(db)
        sizes = dict(queries.run("basket_size_distribution").rows)
        assert sizes[1] == 205
        assert queries.run("summary_counts").as_dicts()[0]["unit_count"] == 38_765
        names = {r[0] for r in db.connection.execute("SELECT item_name FROM items")}
        assert "cream cheese" in names and "cream cheese " not in names
        assert integrity["uncategorised_items"] == 1  # 'organic products', by design
        calendar = db.connection.execute("SELECT COUNT(*) FROM calendar_dates").fetchone()[0]
        assert calendar == 728
        weekdays = queries.run("weekday_activity").rows
        assert len(weekdays) == 7
