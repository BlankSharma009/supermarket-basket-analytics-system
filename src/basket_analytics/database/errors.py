"""Translate sqlite3 errors and trigger codes into the project's exceptions."""

from __future__ import annotations

import sqlite3

from basket_analytics.exceptions import (
    BasketAnalyticsError,
    ConcurrencyError,
    DataIntegrityError,
    DuplicateRecordError,
    ValidationError,
)

# RAISE(ABORT, '<code>') messages from schema.sql -> (exception type, user message)
_TRIGGER_CODES: dict[str, tuple[type[BasketAnalyticsError], str]] = {
    "member_identity_immutable": (
        DataIntegrityError,
        "A member's number cannot be changed once stored.",
    ),
    "basket_code_mismatch": (
        DataIntegrityError,
        "The basket code must match the member number and purchase date.",
    ),
    "purchase_date_out_of_range": (
        ValidationError,
        "The purchase date is in the future or before the earliest allowed date.",
    ),
    "basket_line_cannot_move": (
        DataIntegrityError,
        "A basket line cannot be moved to another basket; remove it and add it there.",
    ),
    "basket_line_parent_missing": (
        DataIntegrityError,
        "The basket or item for this line does not exist.",
    ),
    "import_run_already_finished": (DataIntegrityError, "This import run is already finished."),
    "pseudonym_key_locked": (
        DataIntegrityError,
        "The pseudonym key cannot change while member data exists.",
    ),
    "audit_log_is_append_only": (DataIntegrityError, "The audit log cannot be changed."),
    "calendar_is_read_only": (DataIntegrityError, "Calendar dates cannot be edited."),
    "fallback_category_protected": (
        DataIntegrityError,
        "The 'Uncategorised' category cannot be renamed or deleted.",
    ),
    "alias_matches_item": (
        DuplicateRecordError,
        "That alias is already the name of an item.",
    ),
    "item_matches_alias": (
        DuplicateRecordError,
        "That name is already an alias of another item.",
    ),
    "provenance_immutable": (
        DataIntegrityError,
        "Where a basket or line came from cannot be changed.",
    ),
    "import_run_is_permanent": (DataIntegrityError, "Import history cannot be deleted."),
    "row_version_must_increment": (
        ConcurrencyError,
        "The record was updated without its version; reload it and try again.",
    ),
}

# UNIQUE constraint target -> user message
_UNIQUE_MESSAGES = {
    "transactions.member_id, transactions.purchase_date": (
        "This member already has a basket on that date."
    ),
    "transactions.basket_code": "This member already has a basket on that date.",
    "basket_items.transaction_id, basket_items.item_id": "That item is already in this basket.",
    "items.item_key": "An item with that name already exists.",
    "item_aliases.alias_key": "That alias is already in use.",
    "categories.category_name": "A category with that name already exists.",
    "members.member_number": "That member already exists.",
}


def translate(error: sqlite3.Error) -> BasketAnalyticsError:
    """Return the project exception for a sqlite3 error, with a user-safe message."""
    message = str(error)
    if message in _TRIGGER_CODES:
        kind, text = _TRIGGER_CODES[message]
        return kind(text)
    if message.startswith("UNIQUE constraint failed:"):
        target = message.split(":", 1)[1].strip()
        return DuplicateRecordError(_UNIQUE_MESSAGES.get(target, "That record already exists."))
    if message.startswith("FOREIGN KEY constraint failed"):
        return DataIntegrityError(
            "The record is still used by other records, or refers to one that does not exist."
        )
    if message.startswith(("CHECK constraint failed", "NOT NULL constraint failed")):
        column = message.split(":", 1)[1].strip() if ":" in message else "a value"
        return ValidationError(f"Invalid value for {column}.")
    if isinstance(error, sqlite3.OperationalError) and ("locked" in message or "busy" in message):
        return ConcurrencyError("The database is busy with another change. Try again.")
    return DataIntegrityError("The database refused the change.")
