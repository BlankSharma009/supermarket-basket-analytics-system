"""SQLite infrastructure: connections, schema, transactions and read-only access."""

from basket_analytics.database.database_manager import SCHEMA_VERSION, DatabaseManager

__all__ = ["SCHEMA_VERSION", "DatabaseManager"]
