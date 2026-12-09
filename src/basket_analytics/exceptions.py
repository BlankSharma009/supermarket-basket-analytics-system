"""Exceptions shared by every layer.

Adapters translate ``sqlite3`` and file errors into these, so services and the
user interface never depend on library-specific exceptions. Every message is
safe to show to a user: none contains SQL, file system paths or member numbers.
"""


class BasketAnalyticsError(Exception):
    """Base class for all errors raised by this application."""


class ConfigError(BasketAnalyticsError):
    """The configuration file is missing, malformed or has an invalid value."""


class DataSourceError(BasketAnalyticsError):
    """The input file cannot be used: missing, unreadable, wrong encoding or columns."""


class ValidationError(BasketAnalyticsError):
    """One or more input values break a validation rule."""

    def __init__(self, messages: list[str] | str) -> None:
        self.messages = [messages] if isinstance(messages, str) else list(messages)
        super().__init__("; ".join(self.messages))


class NotFoundError(BasketAnalyticsError):
    """The requested record does not exist."""


class DuplicateRecordError(BasketAnalyticsError):
    """The write would create a second basket, line, member or item with the same key."""


class DataIntegrityError(BasketAnalyticsError):
    """The write breaks a database constraint or trigger rule."""


class ConcurrencyError(BasketAnalyticsError):
    """The record changed after it was read, or the database is locked by another writer."""


class SchemaError(BasketAnalyticsError):
    """The database file has an unknown or incomplete schema."""


class QueryRejectedError(BasketAnalyticsError):
    """A read-only query was refused (it writes, has several statements, or runs too long)."""


class ImportFailedError(BasketAnalyticsError):
    """An import was rolled back; the database is unchanged."""
