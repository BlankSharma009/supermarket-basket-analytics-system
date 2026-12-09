"""Privacy helpers: keyed pseudonyms for member numbers and log redaction.

Member numbers in the dataset are already pseudonymous loyalty-card numbers,
but they are the same numbers the supermarket uses internally. Exports and
privacy-safe views therefore use a second pseudonym, ``member_key``, made with
HMAC-SHA256 and a secret key that is kept outside the database and outside Git.
Without the key, a ``member_key`` cannot be turned back into a member number,
and a different key gives unlinkable keys for a different data release.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import re
import secrets
from pathlib import Path

KEY_ENV_VAR = "BASKET_PSEUDONYM_KEY"
_MIN_KEY_BYTES = 16


class Pseudonymiser:
    """Turn a member number into a stable, keyed pseudonym such as ``M3fa9c0d1e2b4a6c8``."""

    def __init__(self, key: bytes) -> None:
        if len(key) < _MIN_KEY_BYTES:
            raise ValueError(f"Pseudonym key must be at least {_MIN_KEY_BYTES} bytes")
        self._key = key

    @property
    def fingerprint(self) -> str:
        """First 16 hex characters of SHA-256(key). Safe to store; reveals nothing usable."""
        return hashlib.sha256(b"fingerprint:" + self._key).hexdigest()[:16]

    def member_key(self, member_number: int) -> str:
        digest = hmac.new(self._key, str(int(member_number)).encode("ascii"), hashlib.sha256)
        return "M" + digest.hexdigest()[:16]

    def __repr__(self) -> str:  # never print the key
        return f"Pseudonymiser(fingerprint={self.fingerprint!r})"


def load_or_create_key(path: Path) -> bytes:
    """Return the pseudonym key from the environment, or from ``path`` (created if missing)."""
    from_env = os.environ.get(KEY_ENV_VAR)
    if from_env:
        return from_env.encode("utf-8")
    if path.exists():
        key = path.read_text(encoding="utf-8").strip().encode("utf-8")
        if len(key) < _MIN_KEY_BYTES:
            raise ValueError("Pseudonym key file is too short")
        return key
    path.parent.mkdir(parents=True, exist_ok=True)
    key_text = secrets.token_hex(32)
    # Create with owner-only permissions where the OS supports it.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(key_text)
    return key_text.encode("utf-8")


# --- Log redaction ---------------------------------------------------------

_REDACTIONS: tuple[tuple[re.Pattern[str], str], ...] = (
    # Basket codes embed the member number: 1808_2015-07-21
    (re.compile(r"\b\d+_\d{4}-\d{2}-\d{2}\b"), "<basket>"),
    # member_number=1808, member 1808, Member_number: 1808
    (re.compile(r"(?i)\b(member(?:_number)?)(\s*[=:]\s*|\s+)\d+\b"), r"\1\2<redacted>"),
    # Absolute paths can contain the user's name
    (re.compile(r"(?:[A-Za-z]:\\|/)(?:[^\s/\\]+[/\\])+([^\s/\\]+)"), r"<path>/\1"),
)


def redact(text: str) -> str:
    """Remove member numbers, basket codes and absolute paths from a message."""
    for pattern, replacement in _REDACTIONS:
        text = pattern.sub(replacement, text)
    return text


class RedactingFilter(logging.Filter):
    """Logging filter that applies :func:`redact` to every record before it is written."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        record.msg = redact(message)
        record.args = None
        if record.exc_text:
            record.exc_text = redact(record.exc_text)
        return True
