"""Reference tables, provenance and the key/relationship structure of the schema."""

import sqlite3

import pytest

from basket_analytics.ingestion.item_categories import CATEGORIES

KEY = "M" + "a" * 16

# (child table, child column) -> (parent table, parent column, ON DELETE)
EXPECTED_FOREIGN_KEYS = {
    ("items", "category_id"): ("categories", "category_id", "RESTRICT"),
    ("item_aliases", "item_id"): ("items", "item_id", "CASCADE"),
    ("transactions", "member_id"): ("members", "member_id", "RESTRICT"),
    ("transactions", "purchase_date"): ("calendar_dates", "calendar_date", "RESTRICT"),
    ("transactions", "import_run_id"): ("import_runs", "run_id", "RESTRICT"),
    ("basket_items", "transaction_id"): ("transactions", "transaction_id", "CASCADE"),
    ("basket_items", "item_id"): ("items", "item_id", "RESTRICT"),
    ("basket_items", "import_run_id"): ("import_runs", "run_id", "RESTRICT"),
    ("rejected_rows", "run_id"): ("import_runs", "run_id", "CASCADE"),
    ("rejected_rows", "reason_code"): ("rejection_reasons", "reason_code", "RESTRICT"),
}


def tables(conn):
    return [
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )
    ]


def test_exactly_the_documented_tables(db):
    assert sorted(tables(db.connection)) == sorted(
        [
            "app_settings",
            "rejection_reasons",
            "categories",
            "calendar_dates",
            "import_runs",
            "rejected_rows",
            "members",
            "items",
            "item_aliases",
            "transactions",
            "basket_items",
            "audit_log",
        ]
    )


def test_foreign_keys_match_the_er_diagram(db):
    conn = db.connection
    found = {}
    for table in tables(conn):
        for fk in conn.execute(f"PRAGMA foreign_key_list({table})"):
            found[(table, fk["from"])] = (fk["table"], fk["to"], fk["on_delete"])
    assert found == EXPECTED_FOREIGN_KEYS


def test_every_foreign_key_column_is_indexed(db):
    conn = db.connection
    for table, column in EXPECTED_FOREIGN_KEYS:
        leading = set()
        for index in conn.execute(f"PRAGMA index_list({table})"):
            cols = conn.execute(f"PRAGMA index_info({index['name']})").fetchall()
            leading.add(cols[0]["name"])
        assert column in leading, f"{table}.{column} has no index"


def test_every_table_has_a_primary_key(db):
    conn = db.connection
    for table in tables(conn):
        assert any(col["pk"] for col in conn.execute(f"PRAGMA table_info({table})")), table


def test_category_seed_matches_python_mapping(db):
    rows = db.connection.execute(
        "SELECT category_name, category_group FROM categories ORDER BY category_id"
    ).fetchall()
    assert [tuple(r) for r in rows] == list(CATEGORIES.items())
    assert rows[0][0] == "Uncategorised"


@pytest.fixture
def conn(db):
    c = db.connection
    c.execute(
        "INSERT INTO members (member_id, member_number, member_key) VALUES (1, 1808, ?)", (KEY,)
    )
    c.execute("INSERT INTO items (item_id, item_name, item_key) VALUES (1, 'yogurt', 'yogurt')")
    c.execute(
        "INSERT INTO transactions (transaction_id, basket_code, member_id, purchase_date) "
        "VALUES (1, '1808_2015-07-25', 1, '2015-07-25')"
    )
    return c


def test_calendar_row_is_created_with_correct_attributes(conn):
    row = conn.execute("SELECT * FROM calendar_dates WHERE calendar_date = '2015-07-25'").fetchone()
    assert dict(row) == {
        "calendar_date": "2015-07-25",
        "year": 2015,
        "quarter": 3,
        "month": 7,
        "month_name": "Jul",
        "day_of_month": 25,
        "day_of_week": 5,
        "day_name": "Sat",
        "week_of_year": 29,
        "is_weekend": 1,
    }


def test_moving_a_basket_date_adds_the_new_calendar_row(conn):
    conn.execute(
        "UPDATE transactions SET purchase_date = '2016-02-29', basket_code = '1808_2016-02-29', "
        "row_version = row_version + 1 WHERE transaction_id = 1"
    )
    row = conn.execute(
        "SELECT day_name, quarter FROM calendar_dates WHERE calendar_date = '2016-02-29'"
    ).fetchone()
    assert tuple(row) == ("Mon", 1)


@pytest.mark.parametrize(
    "values",
    [
        "('2015-07-25', 2015, 3, 7, 'Jul', 25, 4, 'Fri', 29, 0)",  # wrong weekday
        "('2015-07-26', 2015, 2, 7, 'Jul', 26, 6, 'Sun', 29, 1)",  # wrong quarter
        "('2015-07-26', 2015, 3, 7, 'Aug', 26, 6, 'Sun', 29, 1)",  # wrong month name
        "('2015-07-26', 2015, 3, 7, 'Jul', 26, 6, 'Sun', 29, 0)",  # Sunday not weekend
        "('2015-02-30', 2015, 1, 2, 'Feb', 30, 0, 'Mon', 9, 0)",  # impossible date
    ],
)
def test_calendar_attributes_cannot_disagree_with_the_date(db, values):
    with pytest.raises(sqlite3.IntegrityError):
        db.connection.execute(f"INSERT OR REPLACE INTO calendar_dates VALUES {values}")


def test_calendar_is_read_only_and_used_dates_cannot_be_deleted(conn):
    with pytest.raises(sqlite3.IntegrityError, match="calendar_is_read_only"):
        conn.execute("UPDATE calendar_dates SET is_weekend = 0")
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        conn.execute("DELETE FROM calendar_dates WHERE calendar_date = '2015-07-25'")


def test_items_default_to_uncategorised_and_categories_in_use_are_kept(conn):
    assert conn.execute("SELECT category_id FROM items WHERE item_id = 1").fetchone()[0] == 1
    conn.execute(
        "UPDATE items SET category_id = 6, row_version = row_version + 1 WHERE item_id = 1"
    )
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        conn.execute("DELETE FROM categories WHERE category_id = 6")
    with pytest.raises(sqlite3.IntegrityError, match="row_version_must_increment"):
        conn.execute("UPDATE items SET category_id = 7 WHERE item_id = 1")
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        conn.execute(
            "UPDATE items SET category_id = 99, row_version = row_version + 1 WHERE item_id = 1"
        )


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM categories WHERE category_id = 1",
        "UPDATE categories SET category_name = 'Misc' WHERE category_id = 1",
    ],
)
def test_fallback_category_is_protected(db, sql):
    with pytest.raises(sqlite3.IntegrityError, match="fallback_category_protected"):
        db.connection.execute(sql)


def test_unused_categories_can_be_added_renamed_and_removed(db):
    conn = db.connection
    conn.execute("INSERT INTO categories (category_name, category_group) VALUES ('Baby', 'Other')")
    conn.execute(
        "UPDATE categories SET category_name = 'Baby and toddler' WHERE category_name = 'Baby'"
    )
    conn.execute("DELETE FROM categories WHERE category_name = 'Baby and toddler'")
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        conn.execute("INSERT INTO categories (category_name, category_group) VALUES ('X', 'Toys')")
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        conn.execute(
            "INSERT INTO categories (category_name, category_group) VALUES ('fish', 'Other')"
        )


def test_aliases_and_items_cannot_share_a_name(conn):
    conn.execute(
        "INSERT INTO item_aliases (item_id, alias_name, alias_key) VALUES (1, 'Yoghurt', 'yoghurt')"
    )
    with pytest.raises(sqlite3.IntegrityError, match="item_matches_alias"):
        conn.execute("INSERT INTO items (item_name, item_key) VALUES ('yoghurt', 'yoghurt')")
    with pytest.raises(sqlite3.IntegrityError, match="alias_matches_item"):
        conn.execute(
            "INSERT INTO item_aliases (item_id, alias_name, alias_key) VALUES (1, 'yogurt', 'yogurt')"
        )
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        conn.execute(
            "INSERT INTO item_aliases (item_id, alias_name, alias_key) VALUES (1, 'YOGHURT', 'yoghurt')"
        )
    conn.execute("DELETE FROM items WHERE item_id = 1")  # not in a basket yet
    assert conn.execute("SELECT COUNT(*) FROM item_aliases").fetchone()[0] == 0  # cascaded


def test_provenance_rules(conn):
    conn.execute(
        "INSERT INTO import_runs (run_id, source_name, source_sha256) VALUES (1, 'a.csv', ?)",
        ("0" * 64,),
    )
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        conn.execute(
            "INSERT INTO basket_items (transaction_id, item_id, entry_source) VALUES (1, 1, 'import')"
        )
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        conn.execute(
            "INSERT INTO basket_items (transaction_id, item_id, import_run_id) VALUES (1, 1, 1)"
        )
    conn.execute(
        "INSERT INTO basket_items (transaction_id, item_id, entry_source, import_run_id) VALUES (1, 1, 'import', 1)"
    )
    with pytest.raises(sqlite3.IntegrityError, match="provenance_immutable"):
        conn.execute(
            "UPDATE basket_items SET entry_source = 'manual', import_run_id = NULL, row_version = row_version + 1"
        )
    with pytest.raises(sqlite3.IntegrityError, match="provenance_immutable"):
        conn.execute("UPDATE transactions SET entry_source = 'import', import_run_id = 1")
    with pytest.raises(sqlite3.IntegrityError, match="import_run_is_permanent"):
        conn.execute("DELETE FROM import_runs")
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        conn.execute("INSERT INTO items (item_id, item_name, item_key) VALUES (2, 'milk', 'milk')")
        conn.execute(
            "INSERT INTO basket_items (transaction_id, item_id, entry_source, import_run_id) VALUES (1, 2, 'import', 42)"
        )
