import sqlite3
from contextlib import closing

import pytest

from basket_analytics.database import DatabaseManager
from basket_analytics.exceptions import (
    ConcurrencyError,
    DuplicateRecordError,
    QueryRejectedError,
    SchemaError,
    ValidationError,
)


def test_create_schema_is_idempotent(tmp_path):
    path = tmp_path / "nested" / "dir" / "basket.db"  # parent folders are created
    with DatabaseManager(path) as db:
        assert db.create_schema() is True
        assert db.create_schema() is False
        assert db.connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    with DatabaseManager(path) as again:
        assert again.create_schema() is False


def test_unknown_version_foreign_tables_and_incomplete_schema(tmp_path):
    foreign = tmp_path / "foreign.db"
    with closing(sqlite3.connect(foreign)) as raw:
        raw.executescript("CREATE TABLE something (x); ")
    with (
        DatabaseManager(foreign) as db,
        pytest.raises(SchemaError, match="not from this application"),
    ):
        db.create_schema()

    future = tmp_path / "future.db"
    with closing(sqlite3.connect(future)) as raw:
        raw.execute("PRAGMA user_version = 99")
    with (
        DatabaseManager(future) as db,
        pytest.raises(SchemaError, match="Unsupported schema version 99"),
    ):
        db.create_schema()

    broken = tmp_path / "broken.db"
    with DatabaseManager(broken) as db:
        db.create_schema()
        db.connection.execute("DROP VIEW v_data_quality")
        db.connection.execute("DROP TABLE audit_log")
    with DatabaseManager(broken) as db, pytest.raises(SchemaError, match="audit_log"):
        db.create_schema()


def test_settings_are_applied_and_audited(db):
    db.update_settings(min_group_size=3, min_purchase_date="2014-01-01")
    row = db.connection.execute(
        "SELECT min_group_size, min_purchase_date FROM app_settings"
    ).fetchone()
    assert tuple(row) == (3, "2014-01-01")
    assert (
        db.connection.execute(
            "SELECT COUNT(*) FROM audit_log WHERE table_name = 'app_settings'"
        ).fetchone()[0]
        == 2
    )


def test_transaction_rolls_back_everything_on_error(db):
    with pytest.raises(RuntimeError), db.transaction() as conn:
        conn.execute("INSERT INTO items (item_name, item_key) VALUES ('bread', 'bread')")
        raise RuntimeError("boom")
    assert db.connection.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 0
    assert not db.connection.in_transaction


def test_nested_transaction_rolls_back_only_inner_block(db):
    with db.transaction() as conn:
        conn.execute("INSERT INTO items (item_name, item_key) VALUES ('bread', 'bread')")
        with pytest.raises(DuplicateRecordError), db.transaction() as inner:
            inner.execute("INSERT INTO items (item_name, item_key) VALUES ('Bread', 'bread')")
        conn.execute("INSERT INTO items (item_name, item_key) VALUES ('milk', 'milk')")
    names = {r[0] for r in db.connection.execute("SELECT item_name FROM items")}
    assert names == {"bread", "milk"}


def test_sqlite_errors_become_project_errors(db):
    with pytest.raises(ValidationError, match="Invalid value"), db.transaction() as conn:
        conn.execute("INSERT INTO items (item_name, item_key) VALUES ('', '')")


def test_second_writer_waits_then_reports_busy(tmp_path):
    path = tmp_path / "busy.db"
    first = DatabaseManager(path, busy_timeout_ms=50)
    first.create_schema()
    second = DatabaseManager(path, busy_timeout_ms=50)
    with first.transaction() as conn:
        conn.execute("INSERT INTO items (item_name, item_key) VALUES ('bread', 'bread')")
        with pytest.raises(ConcurrencyError, match="busy"), second.transaction():
            pass
    with second.transaction() as conn:  # free again once the first commits
        conn.execute("INSERT INTO items (item_name, item_key) VALUES ('milk', 'milk')")
    first.close(), second.close()


@pytest.mark.parametrize("use_file", [False, True])
@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO items (item_name, item_key) VALUES ('x', 'x')",
        "UPDATE app_settings SET min_group_size = 1",
        "DELETE FROM members",
        "DROP TABLE members",
        "CREATE TABLE evil (x)",
        "PRAGMA foreign_keys = OFF",
        "ATTACH DATABASE ':memory:' AS other",
        "BEGIN",
        "SELECT 1; DROP TABLE members",
        "SELECT load_extension('evil')",
        "WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM r) SELECT COUNT(*) FROM r",
        "   ",
        "SELEC nonsense",
    ],
)
def test_read_only_sql_refuses_writes_and_runaway_queries(db, file_db, use_file, sql):
    manager = file_db if use_file else db
    with pytest.raises(QueryRejectedError):
        manager.run_read_only(sql, timeout_ms=200)
    assert manager.connection.execute("SELECT COUNT(*) FROM members").fetchone()[0] == 0
    manager.connection.execute(
        "INSERT INTO items (item_name, item_key) VALUES ('ok', 'ok')"
    )  # main connection still writable


@pytest.mark.parametrize("use_file", [False, True])
def test_read_only_sql_hides_direct_identifiers(
    loaded, file_db, use_file, importer, sample_clean, pseudonymiser
):
    manager = loaded
    if use_file:
        from basket_analytics.repositories import SqliteImportRepository

        SqliteImportRepository(file_db, pseudonymiser).store(sample_clean, "s.csv", "0" * 64)
        manager = file_db
    columns, rows, truncated = manager.run_read_only(
        "SELECT member_number, basket_code, member_key FROM v_basket_summary ORDER BY member_key"
    )
    assert columns == ("member_number", "basket_code", "member_key")
    assert all(r[0] is None and r[1] is None and r[2].startswith("M") for r in rows)
    assert not truncated
    _, rows, truncated = manager.run_read_only("SELECT * FROM basket_items", max_rows=2)
    assert len(rows) == 2 and truncated


def test_check_integrity_on_clean_database(loaded):
    report = loaded.check_integrity()
    assert report["integrity"] == "ok" and report["foreign_key_violations"] == 0
    assert report["orphan_lines"] == 0
