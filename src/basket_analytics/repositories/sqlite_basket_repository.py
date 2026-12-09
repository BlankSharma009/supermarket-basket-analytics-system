"""CRUD for members, items, baskets and basket lines (implements ``BasketRepository``).

Every statement uses ``?`` placeholders; no value from a caller is ever
formatted into SQL text. Updates use optimistic locking: callers pass the
``row_version`` they read, and a stale version raises ``ConcurrencyError``
instead of silently overwriting another user's change.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from datetime import date

from basket_analytics.database import DatabaseManager
from basket_analytics.exceptions import ConcurrencyError, NotFoundError, ValidationError
from basket_analytics.ingestion.item_categories import category_for
from basket_analytics.logging_setup import get_logger
from basket_analytics.models import Basket, BasketLine, Category, Item, Member
from basket_analytics.privacy import Pseudonymiser
from basket_analytics.repositories._common import (
    check_date,
    check_id,
    check_item_name,
    check_member_number,
    check_page,
    check_quantity,
    ensure_pseudonym_key,
)

_log = get_logger("repositories.basket")

_BASKET_SELECT = """
SELECT t.transaction_id, t.basket_code, m.member_number, t.purchase_date, t.row_version,
       t.entry_source
FROM transactions t
JOIN members m ON m.member_id = t.member_id
"""

_ITEM_SELECT = """
SELECT i.item_id, i.item_name, i.row_version, c.category_name
FROM items i
JOIN categories c ON c.category_id = i.category_id
"""

_ITEM_BY_NAME_OR_ALIAS = """
SELECT i.item_id, i.item_name, i.row_version, c.category_name
FROM items i
JOIN categories c ON c.category_id = i.category_id
WHERE i.item_key = ?
   OR i.item_id = (SELECT item_id FROM item_aliases WHERE alias_key = ?)
"""

_LINE_SELECT = """
SELECT bi.basket_item_id, bi.transaction_id, bi.item_id, i.item_name, bi.quantity, bi.row_version
FROM basket_items bi
JOIN items i ON i.item_id = bi.item_id
"""


class SqliteBasketRepository:
    def __init__(
        self, db: DatabaseManager, pseudonymiser: Pseudonymiser, max_limit: int = 5000
    ) -> None:
        self.db = db
        self.pseudonymiser = pseudonymiser
        self.max_limit = max_limit

    # -- mapping --------------------------------------------------------------

    @staticmethod
    def _to_line(row: sqlite3.Row) -> BasketLine:
        return BasketLine(
            basket_item_id=row["basket_item_id"],
            item_id=row["item_id"],
            item_name=row["item_name"],
            quantity=row["quantity"],
            row_version=row["row_version"],
        )

    def _to_basket(self, row: sqlite3.Row) -> Basket:
        lines = self.db.connection.execute(
            _LINE_SELECT + " WHERE bi.transaction_id = ? ORDER BY i.item_name COLLATE NOCASE",
            (row["transaction_id"],),
        ).fetchall()
        return Basket(
            transaction_id=row["transaction_id"],
            basket_code=row["basket_code"],
            member_number=row["member_number"],
            purchase_date=date.fromisoformat(row["purchase_date"]),
            row_version=row["row_version"],
            lines=tuple(self._to_line(line) for line in lines),
            entry_source=row["entry_source"],
        )

    # -- members --------------------------------------------------------------

    def get_member(self, member_number: int) -> Member:
        check_member_number(member_number)
        row = self.db.connection.execute(
            "SELECT member_id, member_number, member_key, row_version FROM members "
            "WHERE member_number = ?",
            (member_number,),
        ).fetchone()
        if row is None:
            raise NotFoundError("No member with that number.")
        return Member(**dict(row))

    def get_or_create_member(self, member_number: int) -> Member:
        check_member_number(member_number)
        with self.db.transaction() as conn:
            self._ensure_member(conn, member_number)
        return self.get_member(member_number)

    def _ensure_member(self, conn: sqlite3.Connection, member_number: int) -> int:
        row = conn.execute(
            "SELECT member_id FROM members WHERE member_number = ?", (member_number,)
        ).fetchone()
        if row:
            return row[0]
        ensure_pseudonym_key(conn, self.pseudonymiser)
        cursor = conn.execute(
            "INSERT INTO members (member_number, member_key) VALUES (?, ?)",
            (member_number, self.pseudonymiser.member_key(member_number)),
        )
        _log.info("member created")
        return int(cursor.lastrowid)

    def erase_member(self, member_number: int) -> int:
        """Right to erasure: delete a member, their baskets and lines. Returns baskets removed.

        Lines go by ``ON DELETE CASCADE``. The audit log keeps only the
        pseudonymous ``member_key``, and ``secure_delete`` overwrites freed pages.
        """
        member = self.get_member(member_number)
        with self.db.transaction() as conn:
            removed = conn.execute(
                "DELETE FROM transactions WHERE member_id = ?", (member.member_id,)
            ).rowcount
            conn.execute("DELETE FROM members WHERE member_id = ?", (member.member_id,))
        _log.info("member erased with %s baskets", removed)
        return removed

    # -- items ----------------------------------------------------------------

    def get_item(self, item_name: str) -> Item:
        """Find an item by name, ignoring case and spacing, or by one of its aliases."""
        _, key = check_item_name(item_name)
        row = self.db.connection.execute(_ITEM_BY_NAME_OR_ALIAS, (key, key)).fetchone()
        if row is None:
            raise NotFoundError("No item with that name.")
        return Item(**dict(row))

    def get_or_create_item(self, item_name: str) -> Item:
        name, key = check_item_name(item_name)
        with self.db.transaction() as conn:
            self._ensure_item(conn, name, key)
        return self.get_item(name)

    @staticmethod
    def _ensure_item(conn: sqlite3.Connection, name: str, key: str) -> int:
        """Return the item for a name or alias, creating it in its mapped category if new."""
        row = conn.execute(
            "SELECT item_id FROM items WHERE item_key = ? "
            "UNION ALL SELECT item_id FROM item_aliases WHERE alias_key = ?",
            (key, key),
        ).fetchone()
        if row:
            return row[0]
        cursor = conn.execute(
            "INSERT INTO items (item_name, item_key, category_id) "
            "VALUES (?, ?, (SELECT category_id FROM categories WHERE category_name = ?))",
            (name, key, category_for(key)),
        )
        _log.info("item created: %s", name)
        return int(cursor.lastrowid)

    def list_items(self, category_name: str | None = None) -> list[Item]:
        if category_name is None:
            rows = self.db.connection.execute(_ITEM_SELECT + " ORDER BY i.item_name COLLATE NOCASE")
        else:
            rows = self.db.connection.execute(
                _ITEM_SELECT
                + " WHERE c.category_name = ? COLLATE NOCASE ORDER BY i.item_name COLLATE NOCASE",
                (category_name,),
            )
        return [Item(**dict(row)) for row in rows]

    # -- categories and aliases ----------------------------------------------

    def list_categories(self) -> list[Category]:
        rows = self.db.connection.execute(
            "SELECT category_id, category_name, category_group FROM categories ORDER BY category_id"
        )
        return [Category(**dict(row)) for row in rows]

    def set_item_category(self, item_id: int, category_name: str, expected_version: int) -> Item:
        """Move an item to another category (optimistic locking as for other edits)."""
        check_id(item_id, "Item id")
        if not isinstance(category_name, str) or not category_name.strip():
            raise ValidationError("Choose a category.")
        with self.db.transaction() as conn:
            category = conn.execute(
                "SELECT category_id FROM categories WHERE category_name = ? COLLATE NOCASE",
                (category_name.strip(),),
            ).fetchone()
            if category is None:
                raise NotFoundError("No category with that name.")
            cursor = conn.execute(
                "UPDATE items SET category_id = ?, row_version = row_version + 1 "
                "WHERE item_id = ? AND row_version = ?",
                (category[0], item_id, expected_version),
            )
            self._require_one(conn, cursor, "items", "item_id", item_id)
        row = self.db.connection.execute(_ITEM_SELECT + " WHERE i.item_id = ?", (item_id,))
        return Item(**dict(row.fetchone()))

    def add_alias(self, alias_name: str, item_name: str) -> None:
        """Make ``alias_name`` another name for an existing item (e.g. 'yoghurt' -> 'yogurt')."""
        alias, alias_key = check_item_name(alias_name)
        item = self.get_item(item_name)
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO item_aliases (item_id, alias_name, alias_key) VALUES (?, ?, ?)",
                (item.item_id, alias, alias_key),
            )

    def list_aliases(self, item_name: str) -> list[str]:
        item = self.get_item(item_name)
        rows = self.db.connection.execute(
            "SELECT alias_name FROM item_aliases WHERE item_id = ? ORDER BY alias_key",
            (item.item_id,),
        )
        return [row[0] for row in rows]

    def remove_alias(self, alias_name: str) -> None:
        _, alias_key = check_item_name(alias_name)
        with self.db.transaction() as conn:
            if not conn.execute(
                "DELETE FROM item_aliases WHERE alias_key = ?", (alias_key,)
            ).rowcount:
                raise NotFoundError("No alias with that name.")

    def rename_item(self, item_id: int, new_name: str, expected_version: int) -> Item:
        check_id(item_id, "Item id")
        name, key = check_item_name(new_name)
        with self.db.transaction() as conn:
            cursor = conn.execute(
                "UPDATE items SET item_name = ?, item_key = ?, row_version = row_version + 1 "
                "WHERE item_id = ? AND row_version = ?",
                (name, key, item_id, expected_version),
            )
            self._require_one(conn, cursor, "items", "item_id", item_id)
        row = self.db.connection.execute(_ITEM_SELECT + " WHERE i.item_id = ?", (item_id,))
        return Item(**dict(row.fetchone()))

    # -- baskets --------------------------------------------------------------

    def create_basket(self, member_number: int, purchase_date: date) -> Basket:
        """Create an empty basket, creating the member if new (FR-14)."""
        check_member_number(member_number)
        iso = check_date(purchase_date)
        with self.db.transaction() as conn:
            member_id = self._ensure_member(conn, member_number)
            cursor = conn.execute(
                "INSERT INTO transactions (basket_code, member_id, purchase_date) VALUES (?, ?, ?)",
                (f"{member_number}_{iso}", member_id, iso),
            )
            transaction_id = int(cursor.lastrowid)
        _log.info("basket %s created", transaction_id)
        return self.get_basket(transaction_id)

    def get_basket(self, transaction_id: int) -> Basket:
        check_id(transaction_id, "Basket id")
        row = self.db.connection.execute(
            _BASKET_SELECT + " WHERE t.transaction_id = ?", (transaction_id,)
        ).fetchone()
        if row is None:
            raise NotFoundError("No basket with that id.")
        return self._to_basket(row)

    def get_basket_by_code(self, basket_code: str) -> Basket:
        if not isinstance(basket_code, str) or len(basket_code) > 40:
            raise NotFoundError("No basket with that code.")
        row = self.db.connection.execute(
            _BASKET_SELECT + " WHERE t.basket_code = ?", (basket_code.strip(),)
        ).fetchone()
        if row is None:
            raise NotFoundError("No basket with that code.")
        return self._to_basket(row)

    def list_baskets(self, member_number: int, limit: int = 100, offset: int = 0) -> list[Basket]:
        """Baskets for a member, newest first. Unknown members give an empty list (FR-15)."""
        check_member_number(member_number)
        check_page(limit, offset, self.max_limit)
        rows = self.db.connection.execute(
            _BASKET_SELECT
            + " WHERE m.member_number = ? ORDER BY t.purchase_date DESC, t.transaction_id"
            " LIMIT ? OFFSET ?",
            (member_number, limit, offset),
        ).fetchall()
        return [self._to_basket(row) for row in rows]

    def update_basket(
        self,
        transaction_id: int,
        expected_version: int,
        *,
        member_number: int | None = None,
        purchase_date: date | None = None,
    ) -> Basket:
        """Correct a basket's member or date (FR-16). The basket code follows automatically."""
        current = self.get_basket(transaction_id)
        new_member = (
            current.member_number if member_number is None else check_member_number(member_number)
        )
        new_date = check_date(current.purchase_date if purchase_date is None else purchase_date)
        with self.db.transaction() as conn:
            member_id = self._ensure_member(conn, new_member)
            cursor = conn.execute(
                "UPDATE transactions SET member_id = ?, purchase_date = ?, basket_code = ?, "
                "row_version = row_version + 1 WHERE transaction_id = ? AND row_version = ?",
                (member_id, new_date, f"{new_member}_{new_date}", transaction_id, expected_version),
            )
            self._require_one(conn, cursor, "transactions", "transaction_id", transaction_id)
        return self.get_basket(transaction_id)

    def delete_basket(self, transaction_id: int, expected_version: int | None = None) -> int:
        """Delete a basket and, by cascade, its lines (FR-17). Returns how many lines went."""
        check_id(transaction_id, "Basket id")
        with self.db.transaction() as conn:
            lines = conn.execute(
                "SELECT COUNT(*) FROM basket_items WHERE transaction_id = ?", (transaction_id,)
            ).fetchone()[0]
            if expected_version is None:
                cursor = conn.execute(
                    "DELETE FROM transactions WHERE transaction_id = ?", (transaction_id,)
                )
            else:
                cursor = conn.execute(
                    "DELETE FROM transactions WHERE transaction_id = ? AND row_version = ?",
                    (transaction_id, expected_version),
                )
            self._require_one(conn, cursor, "transactions", "transaction_id", transaction_id)
        _log.info("basket %s deleted with %s lines", transaction_id, lines)
        return int(lines)

    # -- lines ----------------------------------------------------------------

    def get_line(self, basket_item_id: int) -> BasketLine:
        check_id(basket_item_id, "Line id")
        row = self.db.connection.execute(
            _LINE_SELECT + " WHERE bi.basket_item_id = ?", (basket_item_id,)
        ).fetchone()
        if row is None:
            raise NotFoundError("No basket line with that id.")
        return self._to_line(row)

    def add_line(self, transaction_id: int, item_name: str, quantity: int = 1) -> BasketLine:
        """Add an item to a basket, creating the item if new (FR-14).

        Adding an item that is already in the basket raises
        ``DuplicateRecordError``; change its quantity instead.
        """
        check_id(transaction_id, "Basket id")
        name, key = check_item_name(item_name)
        check_quantity(quantity)
        with self.db.transaction() as conn:
            if (
                conn.execute(
                    "SELECT 1 FROM transactions WHERE transaction_id = ?", (transaction_id,)
                ).fetchone()
                is None
            ):
                raise NotFoundError("No basket with that id.")
            item_id = self._ensure_item(conn, name, key)
            cursor = conn.execute(
                "INSERT INTO basket_items (transaction_id, item_id, quantity) VALUES (?, ?, ?)",
                (transaction_id, item_id, quantity),
            )
            line_id = int(cursor.lastrowid)
        return self.get_line(line_id)

    def update_line_quantity(
        self, basket_item_id: int, quantity: int, expected_version: int
    ) -> BasketLine:
        check_id(basket_item_id, "Line id")
        check_quantity(quantity)
        with self.db.transaction() as conn:
            cursor = conn.execute(
                "UPDATE basket_items SET quantity = ?, row_version = row_version + 1 "
                "WHERE basket_item_id = ? AND row_version = ?",
                (quantity, basket_item_id, expected_version),
            )
            self._require_one(conn, cursor, "basket_items", "basket_item_id", basket_item_id)
        return self.get_line(basket_item_id)

    def replace_line_item(
        self, basket_item_id: int, item_name: str, expected_version: int
    ) -> BasketLine:
        """Swap the item on a line, keeping its quantity (FR-16)."""
        check_id(basket_item_id, "Line id")
        name, key = check_item_name(item_name)
        with self.db.transaction() as conn:
            item_id = self._ensure_item(conn, name, key)
            cursor = conn.execute(
                "UPDATE basket_items SET item_id = ?, row_version = row_version + 1 "
                "WHERE basket_item_id = ? AND row_version = ?",
                (item_id, basket_item_id, expected_version),
            )
            self._require_one(conn, cursor, "basket_items", "basket_item_id", basket_item_id)
        return self.get_line(basket_item_id)

    def delete_line(self, basket_item_id: int, expected_version: int | None = None) -> None:
        check_id(basket_item_id, "Line id")
        with self.db.transaction() as conn:
            if expected_version is None:
                cursor = conn.execute(
                    "DELETE FROM basket_items WHERE basket_item_id = ?", (basket_item_id,)
                )
            else:
                cursor = conn.execute(
                    "DELETE FROM basket_items WHERE basket_item_id = ? AND row_version = ?",
                    (basket_item_id, expected_version),
                )
            self._require_one(conn, cursor, "basket_items", "basket_item_id", basket_item_id)

    # -- algorithms support -----------------------------------------------------

    def basket_item_sets(self) -> Iterator[frozenset[str]]:
        """One set of item names per non-empty basket, streamed in id order (for the graph)."""
        cursor = self.db.connection.execute(
            "SELECT bi.transaction_id, i.item_name FROM basket_items bi "
            "JOIN items i ON i.item_id = bi.item_id ORDER BY bi.transaction_id"
        )
        current_id: int | None = None
        items: set[str] = set()
        for transaction_id, item_name in cursor:
            if transaction_id != current_id and items:
                yield frozenset(items)
                items = set()
            current_id = transaction_id
            items.add(item_name)
        if items:
            yield frozenset(items)

    def data_version(self) -> tuple[int, ...]:
        """Changes whenever baskets or lines change, so cached results can be refreshed."""
        row = self.db.connection.execute(
            "SELECT (SELECT COUNT(*) FROM transactions), (SELECT COUNT(*) FROM basket_items), "
            "(SELECT COALESCE(SUM(row_version), 0) FROM basket_items), "
            "(SELECT COALESCE(SUM(row_version), 0) FROM transactions), "
            "(SELECT COALESCE(MAX(audit_id), 0) FROM audit_log), "
            "(SELECT COALESCE(MAX(run_id), 0) FROM import_runs)"
        ).fetchone()
        return tuple(int(v) for v in row)

    # -- helpers --------------------------------------------------------------

    _ID_QUERIES = {
        ("items", "item_id"): "SELECT 1 FROM items WHERE item_id = ?",
        ("transactions", "transaction_id"): "SELECT 1 FROM transactions WHERE transaction_id = ?",
        ("basket_items", "basket_item_id"): "SELECT 1 FROM basket_items WHERE basket_item_id = ?",
    }

    def _require_one(
        self, conn: sqlite3.Connection, cursor: sqlite3.Cursor, table: str, column: str, key: int
    ) -> None:
        """Turn "0 rows changed" into NotFoundError or ConcurrencyError."""
        if cursor.rowcount == 1:
            return
        exists = conn.execute(self._ID_QUERIES[(table, column)], (key,)).fetchone()
        if exists is None:
            raise NotFoundError("The record no longer exists; it may have been deleted.")
        raise ConcurrencyError(
            "Someone else changed this record after you opened it. Reload it and try again."
        )
