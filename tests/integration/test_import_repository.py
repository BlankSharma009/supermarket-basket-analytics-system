import pytest

from basket_analytics.exceptions import ImportFailedError, ValidationError
from basket_analytics.privacy import Pseudonymiser
from basket_analytics.repositories import ImportRepository, SqliteImportRepository
from tests.conftest import SAMPLE_ROWS, make_frame

SHA = "a" * 64


def counts(db):
    row = db.connection.execute("SELECT * FROM v_summary_counts").fetchone()
    return (
        row["member_count"],
        row["item_count"],
        row["basket_count"],
        row["line_count"],
        row["unit_count"],
    )


def test_implements_the_port(importer):
    assert isinstance(importer, ImportRepository)


def test_import_stores_clean_data_and_report(db, importer, sample_clean):
    run = importer.store(sample_clean, "sample.csv", SHA)
    assert run.status == "succeeded" and run.finished_at and run.error_message is None
    assert counts(db) == (4, 5, 5, 7, 8)
    assert run.report.rows_rejected == 4 and run.report.duplicate_rows_collapsed == 1
    assert run.report.rejected_by_reason["invalid_date"] == 1
    assert db.connection.execute("SELECT COUNT(*) FROM rejected_rows").fetchone()[0] == 4
    assert db.check_integrity()["foreign_key_violations"] == 0
    assert importer.last_successful_run().run_id == run.run_id


def test_bulk_load_does_not_flood_audit_log_and_restores_auditing(db, importer, sample_clean):
    importer.store(sample_clean, "sample.csv", SHA)
    tables = {r[0] for r in db.connection.execute("SELECT DISTINCT table_name FROM audit_log")}
    assert tables == {"app_settings"}  # the bulk-mode switch is on record, rows are not
    assert db.connection.execute("SELECT audit_enabled FROM app_settings").fetchone()[0] == 1
    versions = {r[0] for r in db.connection.execute("SELECT row_version FROM transactions")}
    assert versions == {1}


def test_reimport_is_idempotent(db, importer, sample_clean):
    importer.store(sample_clean, "sample.csv", SHA)
    before = counts(db)
    second = importer.store(sample_clean, "sample.csv", SHA)
    assert second.status == "succeeded" and counts(db) == before
    assert db.connection.execute("SELECT COUNT(*) FROM import_runs").fetchone()[0] == 2


def test_merge_updates_quantities_and_replace_removes_stale_rows(db, importer, cleaner):
    importer.store(cleaner.clean(make_frame(SAMPLE_ROWS)), "v1.csv", SHA)
    smaller = cleaner.clean(make_frame([("1808", "21-07-2015", "whole milk")]))
    importer.store(smaller, "v2.csv", SHA)  # merge: quantity 2 -> 1, nothing removed
    assert counts(db)[3] == 7
    qty = db.connection.execute(
        "SELECT quantity FROM v_basket_lines WHERE basket_code = '1808_2015-07-21' AND item_name = 'whole milk'"
    ).fetchone()[0]
    assert qty == 1
    importer.store(smaller, "v2.csv", SHA, mode="replace")
    assert counts(db)[:4] == (1, 5, 1, 1)


def test_empty_result_is_refused_without_touching_the_database(db, importer, cleaner):
    with pytest.raises(ValidationError, match="no valid rows"):
        importer.store(cleaner.clean(make_frame([("", "", "")])), "bad.csv", SHA)
    assert db.connection.execute("SELECT COUNT(*) FROM import_runs").fetchone()[0] == 0


def test_failed_import_rolls_back_and_is_recorded(db, importer, sample_clean, cleaner):
    importer.store(sample_clean, "sample.csv", SHA)
    before = counts(db)
    wrong_key = SqliteImportRepository(db, Pseudonymiser(b"some-other-key-123456"))
    more = cleaner.clean(make_frame([("7777", "01-01-2015", "brand new item")]))
    with pytest.raises(ImportFailedError, match="rolled back"):
        wrong_key.store(more, "more.csv", SHA)
    assert counts(db) == before
    failed = db.connection.execute(
        "SELECT status, error_message FROM import_runs ORDER BY run_id DESC LIMIT 1"
    ).fetchone()
    assert failed["status"] == "failed" and "pseudonym key" in failed["error_message"]
    assert db.connection.execute("SELECT audit_enabled FROM app_settings").fetchone()[0] == 1


def test_invalid_mode(importer, sample_clean):
    with pytest.raises(ValidationError):
        importer.store(sample_clean, "s.csv", SHA, mode="append")


def test_source_name_must_not_be_a_path(importer, sample_clean):
    with pytest.raises(ValidationError):
        importer.store(sample_clean, "/home/someone/data.csv", SHA)


def test_imported_rows_record_their_run_and_category(db, importer, sample_clean, repo):
    run = importer.store(sample_clean, "sample.csv", SHA)
    manual = repo.create_basket(9999, make_date())
    sources = dict(
        db.connection.execute(
            "SELECT entry_source, COUNT(*) FROM transactions GROUP BY entry_source"
        ).fetchall()
    )
    assert sources == {"import": 5, "manual": 1}
    runs = {r[0] for r in db.connection.execute("SELECT DISTINCT import_run_id FROM basket_items")}
    assert runs == {run.run_id}
    importer.store(sample_clean, "sample.csv", SHA)  # re-import keeps original provenance
    assert repo.get_basket(manual.transaction_id).entry_source == "manual"
    assert {
        r[0]
        for r in db.connection.execute(
            "SELECT DISTINCT import_run_id FROM transactions WHERE import_run_id IS NOT NULL"
        )
    } == {run.run_id}
    assert (
        db.connection.execute("SELECT uncategorised_items FROM v_data_quality").fetchone()[0] == 0
    )
    assert repo.get_item("cream cheese").category_name == "Cheese"


def test_alias_spellings_in_the_file_join_the_real_item(db, importer, cleaner, repo):
    repo.get_or_create_item("yogurt")
    repo.add_alias("yoghurt", "yogurt")
    rows = [
        ("1", "01-01-2015", "yogurt"),
        ("1", "01-01-2015", "Yoghurt"),
        ("2", "01-01-2015", "yoghurt"),
    ]
    importer.store(cleaner.clean(make_frame(rows)), "aliases.csv", SHA)
    assert [i.item_name for i in repo.list_items()] == ["yogurt"]
    quantities = db.connection.execute(
        "SELECT basket_code, quantity FROM v_basket_lines ORDER BY basket_code"
    ).fetchall()
    assert [tuple(r) for r in quantities] == [("1_2015-01-01", 2), ("2_2015-01-01", 1)]


def make_date():
    from datetime import date

    return date(2015, 3, 3)
