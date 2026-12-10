"""Turn raw user input (usually strings from the dashboard) into typed values.

Every function raises ``ValidationError`` with a message that tells the user
what to fix (NFR-01).
"""

from __future__ import annotations

from datetime import date, datetime

from basket_analytics.exceptions import ValidationError

_DATE_FORMATS = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y")


def parse_int(
    value: object, label: str, minimum: int | None = None, maximum: int | None = None
) -> int:
    if isinstance(value, bool):
        raise ValidationError(f"{label} must be a whole number.")
    if isinstance(value, int):
        number = value
    elif isinstance(value, float) and value.is_integer():
        number = int(value)
    elif isinstance(value, str) and value.strip().isascii() and value.strip().lstrip("-").isdigit():
        number = int(value.strip())
    else:
        raise ValidationError(f"{label} must be a whole number.")
    if minimum is not None and number < minimum:
        raise ValidationError(f"{label} must be at least {minimum}.")
    if maximum is not None and number > maximum:
        raise ValidationError(f"{label} must be at most {maximum}.")
    return number


def parse_optional_int(
    value: object, label: str, minimum: int | None = None, maximum: int | None = None
) -> int | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return parse_int(value, label, minimum, maximum)


def parse_member_number(value: object) -> int:
    return parse_int(value, "Member number", 1, 999_999_999)


def parse_date(value: object, label: str = "Date") -> date:
    """Accept a date, a datetime, or text as YYYY-MM-DD, dd-mm-yyyy or dd/mm/yyyy."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        text = value.strip()
        for fmt in _DATE_FORMATS:
            try:
                return datetime.strptime(text, fmt).date()
            except ValueError:
                continue
    raise ValidationError(f"{label} must be a real date, for example 2015-07-21 or 21-07-2015.")


def parse_optional_date(value: object, label: str = "Date") -> date | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return parse_date(value, label)


def require_confirmation(confirm: bool, what: str) -> None:
    """Destructive actions need an explicit confirmation from the UI (FR-17)."""
    if confirm is not True:
        raise ValidationError(f"Confirm that you want to {what}.")
