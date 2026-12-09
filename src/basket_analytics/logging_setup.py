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


def get_logger(name: str) -> logging.Logger:
    """Child logger under the application logger, e.g. ``get_logger("repositories")``."""
    logger = logging.getLogger(f"{LOGGER_NAME}.{name}")
    if not any(isinstance(f, RedactingFilter) for f in logger.filters):
        logger.addFilter(RedactingFilter())
    return logger
