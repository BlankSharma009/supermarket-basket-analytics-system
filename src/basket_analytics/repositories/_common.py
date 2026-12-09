"""Validation and helpers shared by the SQLite repositories."""

from __future__ import annotations

import re
import sqlite3
from datetime import date, datetime

from basket_analytics.exceptions import DataIntegrityError, ValidationError
from basket_analytics.ingestion.data_cleaner import item_key, normalise_item_name
from basket_analytics.privacy import Pseudonymiser

MAX_QUANTITY = 999
MAX_ITEM_NAME = 100
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def check_member_number(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0 or value > 999_999_999:
        raise ValidationError("Member number must be a positive whole number.")
    return value


def check_quantity(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= MAX_QUANTITY:
        raise ValidationError(f"Quantity must be a whole number from 1 to {MAX_QUANTITY}.")
    return value


def check_date(value: object) -> str:
    if isinstance(value, datetime):
        value = value.date()
    if not isinstance(value, date):
        raise ValidationError("Purchase date must be a date.")
    return value.isoformat()


def check_item_name(value: object) -> tuple[str, str]:
    """Return (display name, matching key) for a user-entered item name."""
    if not isinstance(value, str):
        raise ValidationError("Item name must be text.")
    name = normalise_item_name(value)
    if not name:
        raise ValidationError("Item name cannot be blank.")
    if len(name) > MAX_ITEM_NAME:
        raise ValidationError(f"Item name must be at most {MAX_ITEM_NAME} characters.")
    if _CONTROL.search(name):
        raise ValidationError("Item name cannot contain control characters.")
    return name, item_key(name)


def check_id(value: object, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValidationError(f"{label} must be a positive whole number.")
    return value


def check_page(limit: int, offset: int, max_limit: int) -> tuple[int, int]:
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= max_limit:
        raise ValidationError(f"Limit must be between 1 and {max_limit}.")
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise ValidationError("Offset cannot be negative.")
    return limit, offset


def ensure_pseudonym_key(connection: sqlite3.Connection, pseudonymiser: Pseudonymiser) -> None:
    """Record the key fingerprint on first use; refuse a different key afterwards.

    Call inside a write transaction, before inserting members.
    """
    stored = connection.execute(
        "SELECT pseudonym_key_fingerprint FROM app_settings WHERE setting_id = 1"
    ).fetchone()[0]
    if stored is None:
        connection.execute(
            "UPDATE app_settings SET pseudonym_key_fingerprint = ? WHERE setting_id = 1",
            (pseudonymiser.fingerprint,),
        )
    elif stored != pseudonymiser.fingerprint:
        raise DataIntegrityError(
            "This database was built with a different pseudonym key. "
            "Use the original key file or rebuild the database."
        )
