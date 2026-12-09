"""The schema itself enforces integrity, even for SQL that bypasses the repositories."""

import sqlite3

import pytest

MEMBER_KEY = "M" + "a" * 16


@pytest.fixture
def conn(db):
    c = db.connection
    c.execute(
        "INSERT INTO members (member_id, member_number, member_key) VALUES (1, 1808, ?)",
        (MEMBER_KEY,),
    )
    c.execute(
        "INSERT INTO items (item_id, item_name, item_key) VALUES (1, 'whole milk', 'whole milk')"
    )
    c.execute("INSERT INTO items (item_id, item_name, item_key) VALUES (2, 'UHT-milk', 'uht-milk')")
    c.execute(
        "INSERT INTO transactions (transaction_id, basket_code, member_id, purchase_date) "
        "VALUES (1, '1808_2015-07-21', 1, '2015-07-21')"
    )
    c.execute("INSERT INTO basket_items (basket_item_id, transaction_id, item_id) VALUES (1, 1, 1)")
    return c


def objects(conn, kind):
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = ?", (kind,))}


def test_schema_objects_exist(db):
    conn = db.connection
    assert {
        "members",
        "items",
        "transactions",
        "basket_items",
        "audit_log",
        "import_runs",
        "rejected_rows",
        "app_settings",
        "rejection_reasons",
    } <= objects(conn, "table")
    assert {
        "v_basket_lines",
        "v_basket_lines_pseudonymised",
        "v_item_popularity",
        "v_member_activity",
        "v_item_pairs",
        "v_item_monthly_public",
        "v_data_quality",
        "v_summary_counts",
        "v_repeat_purchases",
        "v_empty_baskets",
    } <= objects(conn, "view")
    assert len(objects(conn, "trigger")) >= 30
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 1
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO members (member_number, member_key) VALUES (0, 'M" + "b" * 16 + "')",
        "INSERT INTO members (member_number, member_key) VALUES ('12a', 'M" + "b" * 16 + "')",
        "INSERT INTO members (member_number, member_key) VALUES (5, 'X" + "b" * 16 + "')",
        "INSERT INTO members (member_number, member_key) VALUES (5, 'MZZZZ')",
        "INSERT INTO items (item_name, item_key) VALUES ('milk ', 'milk ')",
        "INSERT INTO items (item_name, item_key) VALUES ('a  b', 'a  b')",
        "INSERT INTO items (item_name, item_key) VALUES ('Milk', 'Milk')",
        "INSERT INTO items (item_name, item_key) VALUES ('', '')",
        "INSERT INTO items (item_name, item_key) VALUES ('tab' || char(9) || 'x', 'tab' || char(9) || 'x')",
        "INSERT INTO transactions (basket_code, member_id, purchase_date) VALUES ('1808_2015-02-30', 1, '2015-02-30')",
        "INSERT INTO transactions (basket_code, member_id, purchase_date) VALUES ('1808_21-07-2015', 1, '21-07-2015')",
        "INSERT INTO basket_items (transaction_id, item_id, quantity) VALUES (1, 2, 0)",
        "INSERT INTO basket_items (transaction_id, item_id, quantity) VALUES (1, 2, 1000)",
        "INSERT INTO basket_items (transaction_id, item_id, quantity) VALUES (1, 2, 'two')",
        "INSERT INTO basket_items (transaction_id, item_id, quantity) VALUES (1, 2, 1.5)",
        "INSERT INTO app_settings (setting_id) VALUES (2)",
        "UPDATE app_settings SET min_group_size = 0",
        "INSERT INTO import_runs (source_name, source_sha256) VALUES ('/home/me/x.csv', '"
        + "0" * 64
        + "')",
        "INSERT INTO import_runs (source_name, source_sha256) VALUES ('x.csv', 'abc')",
        "INSERT INTO audit_log (table_name, action, record_id, details) VALUES ('members', 'INSERT', 1, 'not json')",
    ],
)
def test_check_constraints_reject_bad_rows(conn, sql):
    with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
        conn.execute(sql)


@pytest.mark.parametrize(
    ("sql", "code"),
    [
        (
            "UPDATE members SET member_number = 9999, row_version = 2 WHERE member_id = 1",
            "member_identity_immutable",
        ),
        (
            "INSERT INTO transactions (basket_code, member_id, purchase_date) VALUES ('1808_2015-07-22', 1, '2015-07-23')",
            "basket_code_mismatch",
        ),
        (
            "INSERT INTO transactions (basket_code, member_id, purchase_date) VALUES ('1808_2999-01-01', 1, '2999-01-01')",
            "purchase_date_out_of_range",
        ),
        (
            "INSERT INTO transactions (basket_code, member_id, purchase_date) VALUES ('1808_1999-12-31', 1, '1999-12-31')",
            "purchase_date_out_of_range",
        ),
        (
            "UPDATE transactions SET purchase_date = '2015-07-22', row_version = row_version + 1 WHERE transaction_id = 1",
            "basket_code_mismatch",
        ),
        (
            "UPDATE basket_items SET quantity = 5 WHERE basket_item_id = 1",
            "row_version_must_increment",
        ),
        (
            "UPDATE items SET item_name = 'milk', item_key = 'milk' WHERE item_id = 1",
            "row_version_must_increment",
        ),
        (
            "UPDATE basket_items SET quantity = 5, row_version = 7 WHERE basket_item_id = 1",
            "row_version_must_increment",
        ),
        ("UPDATE audit_log SET action = 'DELETE'", "audit_log_is_append_only"),
        ("DELETE FROM audit_log", "audit_log_is_append_only"),
    ],
)
def test_triggers_enforce_rules(conn, sql, code):
    conn.execute(
        "INSERT INTO audit_log (table_name, action, record_id, details) VALUES ('items', 'INSERT', 1, '{}')"
    )
    conn.execute(
        "INSERT INTO transactions (basket_code, member_id, purchase_date) VALUES ('1808_2015-07-25', 1, '2015-07-25')"
    )
    conn.execute("INSERT INTO basket_items (transaction_id, item_id) VALUES (2, 2)")
    with pytest.raises(sqlite3.IntegrityError, match=code):
        conn.execute(sql)


def test_line_cannot_move_between_baskets(conn):
    conn.execute(
        "INSERT INTO transactions (basket_code, member_id, purchase_date) VALUES ('1808_2015-07-25', 1, '2015-07-25')"
    )
    with pytest.raises(sqlite3.IntegrityError, match="basket_line_cannot_move"):
        conn.execute(
            "UPDATE basket_items SET transaction_id = 2, row_version = 2 WHERE basket_item_id = 1"
        )


def test_unique_keys(conn):
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        conn.execute("INSERT INTO items (item_name, item_key) VALUES ('Whole Milk', 'whole milk')")
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        conn.execute("INSERT INTO basket_items (transaction_id, item_id) VALUES (1, 1)")
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        conn.execute(
            "INSERT INTO transactions (basket_code, member_id, purchase_date) VALUES ('1808_2015-07-21', 1, '2015-07-21')"
        )


def test_foreign_keys_restrict_and_cascade(conn):
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        conn.execute("DELETE FROM items WHERE item_id = 1")  # still in a basket
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        conn.execute("DELETE FROM members WHERE member_id = 1")  # still has a basket
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO basket_items (transaction_id, item_id) VALUES (99, 1)")
    conn.execute("DELETE FROM transactions WHERE transaction_id = 1")
    assert conn.execute("SELECT COUNT(*) FROM basket_items").fetchone()[0] == 0  # cascaded


def test_orphan_line_blocked_even_with_foreign_keys_off(conn):
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        with pytest.raises(sqlite3.IntegrityError, match="basket_line_parent_missing"):
            conn.execute("INSERT INTO basket_items (transaction_id, item_id) VALUES (99, 1)")
    finally:
        conn.execute("PRAGMA foreign_keys = ON")


def test_correct_versioned_update_touches_timestamp_and_is_audited(conn):
    before = conn.execute(
        "SELECT updated_at FROM basket_items WHERE basket_item_id = 1"
    ).fetchone()[0]
    conn.execute(
        "UPDATE basket_items SET quantity = 3, row_version = row_version + 1 WHERE basket_item_id = 1"
    )
    row = conn.execute(
        "SELECT quantity, row_version, updated_at FROM basket_items WHERE basket_item_id = 1"
    ).fetchone()
    assert (row[0], row[1]) == (3, 2) and row[2] >= before
    audit = conn.execute(
        "SELECT details FROM audit_log WHERE table_name = 'basket_items' AND action = 'UPDATE'"
    ).fetchone()
    assert '"new_quantity":3' in audit[0]


def test_adding_a_line_bumps_the_basket_version(conn):
    conn.execute("INSERT INTO basket_items (transaction_id, item_id) VALUES (1, 2)")
    assert (
        conn.execute("SELECT row_version FROM transactions WHERE transaction_id = 1").fetchone()[0]
        == 3
    )


def test_audit_log_has_no_member_numbers(conn):
    conn.execute("DELETE FROM transactions WHERE transaction_id = 1")
    details = " ".join(r[0] for r in conn.execute("SELECT details FROM audit_log"))
    assert "1808" not in details and MEMBER_KEY in details


def test_audit_switch_is_itself_audited(conn):
    conn.execute("UPDATE app_settings SET audit_enabled = 0")
    conn.execute("INSERT INTO items (item_name, item_key) VALUES ('bread', 'bread')")
    conn.execute("UPDATE app_settings SET audit_enabled = 1")
    rows = conn.execute(
        "SELECT table_name, details FROM audit_log WHERE table_name IN ('items', 'app_settings') ORDER BY audit_id"
    ).fetchall()
    tables = [r[0] for r in rows]
    assert tables.count("app_settings") == 2
    assert not any("bread" in r[1] for r in rows)


def test_pseudonym_key_cannot_change_once_members_exist(conn):
    conn.execute("UPDATE app_settings SET pseudonym_key_fingerprint = ?", ("0" * 16,))
    with pytest.raises(sqlite3.IntegrityError, match="pseudonym_key_locked"):
        conn.execute("UPDATE app_settings SET pseudonym_key_fingerprint = ?", ("1" * 16,))


def test_import_run_status_only_moves_forward(db):
    conn = db.connection
    conn.execute(
        "INSERT INTO import_runs (source_name, source_sha256) VALUES ('a.csv', ?)", ("0" * 64,)
    )
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        conn.execute(
            "UPDATE import_runs SET status = 'failed', finished_at = '2030-01-01T00:00:00Z'"
        )  # no error message
    conn.execute(
        "UPDATE import_runs SET status = 'succeeded', finished_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')"
    )
    with pytest.raises(sqlite3.IntegrityError, match="import_run_already_finished"):
        conn.execute("UPDATE import_runs SET status = 'running', finished_at = NULL")


def test_data_quality_view_flags_problems(conn):
    conn.execute("INSERT INTO items (item_name, item_key) VALUES ('bread', 'bread')")
    conn.execute("INSERT INTO members (member_number, member_key) VALUES (2, ?)", ("M" + "c" * 16,))
    conn.execute(
        "INSERT INTO transactions (basket_code, member_id, purchase_date) VALUES ('1808_2015-07-25', 1, '2015-07-25')"
    )
    row = conn.execute("SELECT * FROM v_data_quality").fetchone()
    assert (row["empty_baskets"], row["unused_items"], row["members_without_baskets"]) == (1, 2, 1)
    assert row["orphan_lines"] == 0 and row["inconsistent_basket_codes"] == 0


def test_views_on_empty_database_return_no_rows_or_zeros(db):
    conn = db.connection
    assert conn.execute("SELECT * FROM v_item_pairs").fetchall() == []
    assert conn.execute("SELECT * FROM v_basket_size_distribution").fetchall() == []
    summary = conn.execute("SELECT * FROM v_summary_counts").fetchone()
    assert summary["basket_count"] == 0 and summary["first_purchase_date"] is None
