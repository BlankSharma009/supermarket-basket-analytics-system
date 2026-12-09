"""Guard for free-form, read-only SQL (the "SQL queries" screen, FR-19, NFR-05).

Three independent layers stop a typed query from changing data or leaking
direct identifiers:

1. The connection is opened read-only (``mode=ro`` URI and ``PRAGMA query_only``).
2. An SQLite *authorizer* allows only SELECT, reads and functions. Writes,
   PRAGMA, ATTACH, schema changes and transactions are denied before the
   statement runs. Reads of direct identifiers (member numbers, basket codes,
   raw rejected values) return NULL instead of the value.
3. A progress handler aborts queries that run longer than the time limit.

``sqlite3`` itself refuses to run more than one statement per ``execute``.
"""

from __future__ import annotations

import sqlite3
import time

# Columns that identify a member directly. Reading them through the read-only
# connection yields NULL, also when they are read through a view.
REDACTED_COLUMNS: frozenset[tuple[str, str]] = frozenset(
    {
        ("members", "member_number"),
        ("transactions", "basket_code"),
        ("rejected_rows", "raw_member"),
        ("rejected_rows", "raw_date"),
        ("rejected_rows", "raw_item"),
    }
)

_ALLOWED_ACTIONS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_FUNCTION,
    getattr(sqlite3, "SQLITE_RECURSIVE", 33),
}

_DENIED_FUNCTIONS = {"load_extension", "readfile", "writefile", "fts3_tokenizer"}


def authorizer(action: int, arg1: str | None, arg2: str | None, db_name: str | None, _src):
    """sqlite3 authorizer callback for read-only, privacy-safe queries."""
    if action not in _ALLOWED_ACTIONS:
        return sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_FUNCTION and (arg2 or "").lower() in _DENIED_FUNCTIONS:
        return sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_READ:
        if db_name not in (None, "main", "temp"):
            return sqlite3.SQLITE_DENY
        if (arg1, arg2) in REDACTED_COLUMNS:
            return sqlite3.SQLITE_IGNORE  # the column reads as NULL
    return sqlite3.SQLITE_OK


class Deadline:
    """Progress handler that interrupts a statement after ``timeout_ms``."""

    def __init__(self, timeout_ms: int) -> None:
        self._limit = time.monotonic() + timeout_ms / 1000
        self.expired = False

    def __call__(self) -> int:
        if time.monotonic() > self._limit:
            self.expired = True
            return 1  # non-zero aborts the statement
        return 0
