"""Activity and error logging with a rotating file handler and privacy redaction."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler

from basket_analytics.config import AppConfig
from basket_analytics.privacy import RedactingFilter

LOGGER_NAME = "basket_analytics"
_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"


def configure_logging(config: AppConfig) -> logging.Logger:
    """Attach one rotating, redacting file handler to the application logger."""
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(config.log_level)
    for handler in list(logger.handlers):
        if getattr(handler, "_basket_analytics", False):
            logger.removeHandler(handler)
            handler.close()
    config.log_file.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        config.log_file,
        maxBytes=config.log_max_bytes,
        backupCount=config.log_backup_count,
        encoding="utf-8",
    )
    handler._basket_analytics = True  # type: ignore[attr-defined]
    handler.setFormatter(logging.Formatter(_FORMAT))
    handler.addFilter(RedactingFilter())
    logger.addHandler(handler)
    return logger


class ActivityLogger:
    """Records user activity and errors (FR-37) as one structured line each.

    Call sites pass ids, counts and names, never member numbers; the
    redacting filter is a second line of defence.
    """

    def __init__(self, logger: logging.Logger | None = None) -> None:
        self._log = logger or get_logger("activity")

    @staticmethod
    def _format(action: str, details: dict[str, object]) -> str:
        parts = " ".join(f"{key}={value}" for key, value in sorted(details.items()))
        return f"{action} {parts}".strip()

    def record(self, action: str, **details: object) -> None:
        self._log.info(self._format(action, details))

    def failure(self, action: str, error: BaseException, **details: object) -> None:
        """An expected, handled failure (validation, not found, conflict)."""
        details["error"] = type(error).__name__
        self._log.warning(self._format(action, details) + f" message={error}")

    def unexpected(self, action: str, error: BaseException) -> None:
        """A bug or environment problem: logged with its traceback."""
        self._log.error(self._format(action, {"error": type(error).__name__}), exc_info=error)


def get_logger(name: str) -> logging.Logger:
    """Child logger under the application logger, e.g. ``get_logger("repositories")``."""
    logger = logging.getLogger(f"{LOGGER_NAME}.{name}")
    if not any(isinstance(f, RedactingFilter) for f in logger.filters):
        logger.addFilter(RedactingFilter())
    return logger
