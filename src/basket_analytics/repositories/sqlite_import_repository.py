"""Bulk storage of a cleaned dataset (implements ``ImportRepository``, FR-11 to FR-13).

An import is one ``BEGIN IMMEDIATE`` transaction: either every member, item,
basket, line and rejected row is stored, or nothing is. The attempt itself is
recorded in ``import_runs`` in a separate transaction first, so a failed
import still leaves a trace with its error.

Re-importing the same file is idempotent: members, items and baskets use
``INSERT ... ON CONFLICT DO NOTHING`` and lines use an upsert that sets (not
adds) the quantity. ``mode="replace"`` first removes all baskets, so lines
that are no longer in the file disappear too.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Literal

from basket_analytics.database import DatabaseManager
from basket_analytics.database.errors import translate
from basket_analytics.exceptions import (
    BasketAnalyticsError,
    ImportFailedError,
    NotFoundError,
    ValidationError,
)
from basket_analytics.ingestion.data_cleaner import CleanResult
from basket_analytics.ingestion.item_categories import category_for
from basket_analytics.logging_setup import get_logger
from basket_analytics.models import CleaningReport
from basket_analytics.privacy import Pseudonymiser, redact
from basket_analytics.repositories._common import ensure_pseudonym_key

_log = get_logger("repositories.import")


@dataclass(frozen=True)
class ImportRun:
    run_id: int
    status: str
    source_name: str
    source_sha256: str
    report: CleaningReport
    started_at: str
    finished_at: str | None
    error_message: str | None = None


class SqliteImportRepository:
    def __init__(self, db: DatabaseManager, pseudonymiser: Pseudonymiser) -> None:
        self.db = db
        self.pseudonymiser = pseudonymiser

    def store(
        self,
        clean: CleanResult,
        source_name: str,
        source_sha256: str,
        rows_read: int | None = None,
        mode: Literal["merge", "replace"] = "merge",
    ) -> ImportRun:
        if mode not in ("merge", "replace"):
            raise ValidationError("Import mode must be 'merge' or 'replace'.")
        if clean.lines.empty:
            raise ValidationError(
                "The file has no valid rows to import; the database was not changed."
            )
        report = clean.report
        rows_read = report.rows_read if rows_read is None else rows_read

        with self.db.transaction() as conn:
            run_id = int(
                conn.execute(
                    "INSERT INTO import_runs (source_name, source_sha256, rows_read) "
                    "VALUES (?, ?, ?)",
                    (source_name, source_sha256, rows_read),
                ).lastrowid
            )

        try:
            with self.db.transaction() as conn:
                self._load(conn, run_id, clean, mode)
                conn.execute(
                    """
                    UPDATE import_runs
                    SET status = 'succeeded', rows_rejected = ?, duplicates_collapsed = ?,
                        names_standardised = ?, members_loaded = ?, items_loaded = ?,
                        baskets_loaded = ?, lines_loaded = ?,
                        finished_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                    WHERE run_id = ?
                    """,
                    (
                        report.rows_rejected,
                        report.duplicate_rows_collapsed,
                        report.names_standardised,
                        report.member_count,
                        report.item_count,
                        report.basket_count,
                        report.line_count,
                        run_id,
                    ),
                )
                if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
                    raise ImportFailedError("The import would leave records without a parent.")
        except (BasketAnalyticsError, sqlite3.Error) as error:
            message = redact(str(translate(error) if isinstance(error, sqlite3.Error) else error))[
                :500
            ]
            with self.db.transaction() as conn:
                conn.execute(
                    "UPDATE import_runs SET status = 'failed', error_message = ?, "
                    "finished_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE run_id = ?",
                    (message or "Import failed", run_id),
                )
            _log.error("import run %s failed: %s", run_id, message)
            raise ImportFailedError(
                f"The import failed and was rolled back; the database is unchanged. {message}"
            ) from error

        _log.info(
            "import run %s succeeded: %s lines, %s baskets, %s rejected rows",
            run_id,
            report.line_count,
            report.basket_count,
            report.rows_rejected,
        )
        return self.get_run(run_id)

    def _load(self, conn: sqlite3.Connection, run_id: int, clean: CleanResult, mode: str) -> None:
        lines = clean.lines
        # Bulk-load mode: row-level audit and basket version bumps are off for
        # this transaction only; import_runs is the record of the load. The
        # settings change is itself audited, and a rollback restores it.
        conn.execute("UPDATE app_settings SET audit_enabled = 0 WHERE setting_id = 1")
        ensure_pseudonym_key(conn, self.pseudonymiser)

        if mode == "replace":
            conn.execute("DELETE FROM transactions")
            conn.execute(
                "DELETE FROM members WHERE NOT EXISTS "
                "(SELECT 1 FROM transactions t WHERE t.member_id = members.member_id)"
            )

        members = sorted({int(n) for n in lines["member_number"]})
        conn.executemany(
            "INSERT INTO members (member_number, member_key) VALUES (?, ?) "
            "ON CONFLICT (member_number) DO NOTHING",
            ((n, self.pseudonymiser.member_key(n)) for n in members),
        )
        # Names that are registered aliases join their item instead of
        # becoming new items (inserting them would also break a trigger).
        alias_ids = dict(conn.execute("SELECT alias_key, item_id FROM item_aliases"))
        category_ids = dict(conn.execute("SELECT category_name, category_id FROM categories"))
        items = lines.drop_duplicates("item_key")[["item_name", "item_key"]]
        conn.executemany(
            "INSERT INTO items (item_name, item_key, category_id) VALUES (?, ?, ?) "
            "ON CONFLICT (item_key) DO NOTHING",
            (
                (name, key, category_ids[category_for(key)])
                for name, key in items.itertuples(index=False, name=None)
                if key not in alias_ids
            ),
        )
        member_ids = dict(conn.execute("SELECT member_number, member_id FROM members"))
        item_ids = dict(conn.execute("SELECT item_key, item_id FROM items")) | alias_ids

        baskets = lines.drop_duplicates("basket_code")[
            ["basket_code", "member_number", "purchase_date"]
        ]
        conn.executemany(
            "INSERT INTO transactions (basket_code, member_id, purchase_date, entry_source, "
            "import_run_id) VALUES (?, ?, ?, 'import', ?) ON CONFLICT (basket_code) DO NOTHING",
            (
                (code, member_ids[int(member)], day, run_id)
                for code, member, day in baskets.itertuples(index=False, name=None)
            ),
        )
        basket_ids = dict(conn.execute("SELECT basket_code, transaction_id FROM transactions"))
        # An alias and its item in one basket would be two lines for one item:
        # add their quantities together first.
        resolved = lines.assign(item_id=lines["item_key"].map(item_ids))
        resolved = resolved.groupby(["basket_code", "item_id"], as_index=False)["quantity"].sum()
        conn.executemany(
            """
            INSERT INTO basket_items
                (transaction_id, item_id, quantity, entry_source, import_run_id)
            VALUES (?, ?, ?, 'import', ?)
            ON CONFLICT (transaction_id, item_id) DO UPDATE
                SET quantity = excluded.quantity, row_version = row_version + 1
                WHERE quantity <> excluded.quantity
            """,
            (
                (basket_ids[code], int(item_id), int(quantity), run_id)
                for code, item_id, quantity in resolved.itertuples(index=False, name=None)
            ),
        )
        conn.executemany(
            "INSERT INTO rejected_rows (run_id, source_row_number, reason_code, raw_member, "
            "raw_date, raw_item) VALUES (?, ?, ?, ?, ?, ?)",
            (
                (run_id, r.source_row_number, r.reason_code, r.raw_member, r.raw_date, r.raw_item)
                for r in clean.rejected
            ),
        )
        conn.execute("UPDATE app_settings SET audit_enabled = 1 WHERE setting_id = 1")

    # -- reads ----------------------------------------------------------------

    def get_run(self, run_id: int) -> ImportRun:
        row = self.db.connection.execute(
            "SELECT * FROM import_runs WHERE run_id = ?", (run_id,)
        ).fetchone()
        if row is None:
            raise NotFoundError("No import run with that id.")
        rejected = dict(
            self.db.connection.execute(
                "SELECT reason_code, COUNT(*) FROM rejected_rows "
                "WHERE run_id = ? GROUP BY reason_code",
                (run_id,),
            ).fetchall()
        )
        report = CleaningReport(
            rows_read=row["rows_read"],
            rows_rejected=row["rows_rejected"],
            rejected_by_reason=rejected,
            duplicate_rows_collapsed=row["duplicates_collapsed"],
            names_standardised=row["names_standardised"],
            member_count=row["members_loaded"],
            item_count=row["items_loaded"],
            basket_count=row["baskets_loaded"],
            line_count=row["lines_loaded"],
        )
        return ImportRun(
            run_id=row["run_id"],
            status=row["status"],
            source_name=row["source_name"],
            source_sha256=row["source_sha256"],
            report=report,
            started_at=row["started_at"],
            finished_at=row["finished_at"],
            error_message=row["error_message"],
        )

    def last_successful_run(self) -> ImportRun | None:
        row = self.db.connection.execute(
            "SELECT run_id FROM import_runs WHERE status = 'succeeded' ORDER BY run_id DESC LIMIT 1"
        ).fetchone()
        return self.get_run(row[0]) if row else None
