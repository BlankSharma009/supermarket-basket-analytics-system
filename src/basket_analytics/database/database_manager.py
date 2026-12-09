"""SQLite connections, schema creation, transactions and read-only access.

This module and the repositories are the only places that import ``sqlite3``
(enforced by ``tests/unit/test_layer_boundaries.py``).
"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from basket_analytics.database import read_only
from basket_analytics.database.errors import translate
from basket_analytics.exceptions import ConcurrencyError, QueryRejectedError, SchemaError
from basket_analytics.logging_setup import get_logger

SCHEMA_VERSION = 1
SCHEMA_PATH = Path(__file__).with_name("schema.sql")

CORE_TABLES = frozenset(
    {
        "app_settings",
        "rejection_reasons",
        "members",
        "items",
        "transactions",
        "basket_items",
        "import_runs",
        "rejected_rows",
        "audit_log",
    }
)

_log = get_logger("database")


class DatabaseManager:
    """Owns the SQLite connection and every transaction boundary.

    One manager holds one read-write connection, opened lazily. Writes go
    through :meth:`transaction`, which uses ``BEGIN IMMEDIATE`` so that two
    writers are serialised by SQLite rather than failing half-way, and a lock
    so that threads sharing one manager (as Streamlit does) do not interleave.
    """

    def __init__(self, db_path: Path | str, busy_timeout_ms: int = 5000) -> None:
        self.db_path = str(db_path)
        self.busy_timeout_ms = busy_timeout_ms
        self._connection: sqlite3.Connection | None = None
        self._lock = threading.RLock()

    # -- connections ----------------------------------------------------------

    @property
    def is_memory(self) -> bool:
        return self.db_path == ":memory:" or "mode=memory" in self.db_path

    @property
    def connection(self) -> sqlite3.Connection:
        if self._connection is None:
            self._connection = self._open(self.db_path)
        return self._connection

    def _open(self, target: str, *, read_only_uri: bool = False) -> sqlite3.Connection:
        if not self.is_memory and not read_only_uri:
            Path(target).parent.mkdir(parents=True, exist_ok=True)
        uri = read_only_uri or target.startswith("file:")
        connection = sqlite3.connect(
            target,
            timeout=self.busy_timeout_ms / 1000,
            isolation_level=None,  # explicit BEGIN/COMMIT only
            check_same_thread=False,
            uri=uri,
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute(f"PRAGMA busy_timeout = {int(self.busy_timeout_ms)}")
        connection.execute("PRAGMA trusted_schema = OFF")
        connection.execute("PRAGMA secure_delete = ON")  # erased data is overwritten
        if not self.is_memory and not read_only_uri:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute("PRAGMA synchronous = NORMAL")
        return connection

    def close(self) -> None:
        if self._connection is not None:
            self._connection.close()
            self._connection = None

    def __enter__(self) -> DatabaseManager:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- schema ---------------------------------------------------------------

    def schema_version(self) -> int:
        return int(self.connection.execute("PRAGMA user_version").fetchone()[0])

    def tables(self) -> set[str]:
        rows = self.connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )
        return {row[0] for row in rows}

    def create_schema(
        self, min_group_size: int | None = None, min_purchase_date: str | None = None
    ) -> bool:
        """Create the schema on an empty database. Returns True if it was created.

        An existing database with the current version is left alone. Any other
        state (unknown version, missing tables, a non-empty unrelated database)
        raises :class:`SchemaError` rather than guessing.
        """
        with self._lock:
            version = self.schema_version()
            existing = self.tables()
            if version == SCHEMA_VERSION:
                missing = CORE_TABLES - existing
                if missing:
                    raise SchemaError(
                        "The database is incomplete; missing tables: " + ", ".join(sorted(missing))
                    )
                created = False
            elif version == 0 and not existing:
                script = SCHEMA_PATH.read_text(encoding="utf-8")
                try:
                    self.connection.executescript("BEGIN IMMEDIATE;\n" + script + "\nCOMMIT;")
                except sqlite3.Error:
                    if self.connection.in_transaction:
                        self.connection.rollback()
                    raise
                _log.info("schema created (version %s)", SCHEMA_VERSION)
                created = True
            elif version == 0:
                raise SchemaError(
                    "The database file contains tables that are not from this application."
                )
            else:
                raise SchemaError(
                    f"Unsupported schema version {version}; "
                    f"this application expects {SCHEMA_VERSION}."
                )
        if min_group_size is not None or min_purchase_date is not None:
            self.update_settings(min_group_size=min_group_size, min_purchase_date=min_purchase_date)
        return created

    def update_settings(
        self, *, min_group_size: int | None = None, min_purchase_date: str | None = None
    ) -> None:
        """Change database-level settings that differ from the current values (audited)."""
        current = self.connection.execute(
            "SELECT min_group_size, min_purchase_date FROM app_settings WHERE setting_id = 1"
        ).fetchone()
        with self.transaction() as conn:
            if min_group_size is not None and min_group_size != current["min_group_size"]:
                conn.execute(
                    "UPDATE app_settings SET min_group_size = ? WHERE setting_id = 1",
                    (min_group_size,),
                )
            if min_purchase_date is not None and min_purchase_date != current["min_purchase_date"]:
                conn.execute(
                    "UPDATE app_settings SET min_purchase_date = ? WHERE setting_id = 1",
                    (min_purchase_date,),
                )

    # -- transactions ---------------------------------------------------------

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Run a block of writes atomically.

        Nested calls use a SAVEPOINT, so an inner failure rolls back only the
        inner block. sqlite3 errors are translated into project exceptions.
        """
        with self._lock:
            connection = self.connection
            nested = connection.in_transaction
            savepoint = f"sp_{threading.get_ident()}_{id(connection)}"
            try:
                connection.execute(f"SAVEPOINT {savepoint}" if nested else "BEGIN IMMEDIATE")
            except sqlite3.OperationalError as error:
                raise translate(error) from error
            try:
                yield connection
            except BaseException as error:
                if nested:
                    connection.execute(f"ROLLBACK TO {savepoint}")
                    connection.execute(f"RELEASE {savepoint}")
                elif connection.in_transaction:
                    connection.rollback()
                if isinstance(error, sqlite3.Error):
                    raise translate(error) from error
                raise
            else:
                if nested:
                    connection.execute(f"RELEASE {savepoint}")
                else:
                    try:
                        connection.commit()
                    except sqlite3.OperationalError as error:
                        connection.rollback()
                        raise ConcurrencyError("The database is busy. Try again.") from error

    # -- read-only access -----------------------------------------------------

    @contextmanager
    def read_only(self, timeout_ms: int = 2000) -> Iterator[sqlite3.Connection]:
        """A connection that cannot write and hides direct identifiers.

        File databases get a separate ``mode=ro`` connection. In-memory
        databases cannot be reopened, so the main connection is used with
        ``query_only`` and the same authorizer, both removed afterwards.
        """
        deadline = read_only.Deadline(timeout_ms)
        if self.is_memory:
            with self._lock:
                connection = self.connection
                connection.execute("PRAGMA query_only = ON")
                connection.set_authorizer(read_only.authorizer)
                connection.set_progress_handler(deadline, 1000)
                try:
                    yield connection
                finally:
                    connection.set_progress_handler(None, 0)
                    connection.set_authorizer(None)
                    connection.execute("PRAGMA query_only = OFF")
        else:
            path = Path(self.db_path).resolve().as_posix()
            connection = self._open(f"file:{path}?mode=ro", read_only_uri=True)
            try:
                connection.execute("PRAGMA query_only = ON")
                connection.set_authorizer(read_only.authorizer)
                connection.set_progress_handler(deadline, 1000)
                yield connection
            finally:
                connection.close()

    def run_read_only(
        self, sql: str, params: tuple[Any, ...] = (), max_rows: int = 1000, timeout_ms: int = 2000
    ) -> tuple[tuple[str, ...], list[tuple[Any, ...]], bool]:
        """Run one SELECT through :meth:`read_only`. Returns (columns, rows, truncated)."""
        text = (sql or "").strip()
        if not text:
            raise QueryRejectedError("Enter a query to run.")
        if len(text) > 10_000:
            raise QueryRejectedError("The query is too long (limit 10,000 characters).")
        with self.read_only(timeout_ms) as connection:
            try:
                cursor = connection.execute(text, params)
                if cursor.description is None:
                    raise QueryRejectedError("Only SELECT queries can be run here.")
                rows = cursor.fetchmany(max_rows + 1)
            except sqlite3.DatabaseError as error:
                message = str(error)
                if "not authorized" in message or "readonly" in message or "query_only" in message:
                    raise QueryRejectedError(
                        "Only read-only SELECT queries are allowed here."
                    ) from error
                if "interrupted" in message:
                    raise QueryRejectedError(
                        f"The query took longer than {timeout_ms} ms and was stopped."
                    ) from error
                if "one statement at a time" in message:
                    raise QueryRejectedError("Run one statement at a time.") from error
                raise QueryRejectedError(f"The query could not run: {message}") from error
            columns = tuple(d[0] for d in cursor.description)
        truncated = len(rows) > max_rows
        return columns, [tuple(row) for row in rows[:max_rows]], truncated

    # -- health ---------------------------------------------------------------

    def check_integrity(self) -> dict[str, Any]:
        """Run SQLite's integrity and foreign-key checks plus the v_data_quality view."""
        connection = self.connection
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
        fk_violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        quality = dict(connection.execute("SELECT * FROM v_data_quality").fetchone())
        return {"integrity": integrity, "foreign_key_violations": len(fk_violations), **quality}
