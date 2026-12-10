"""Typed, read-only application configuration loaded from ``config/settings.toml``."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from basket_analytics.exceptions import ConfigError

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "settings.toml"
CONFIG_ENV = "BASKET_CONFIG"  # environment variable naming another settings file


def config_path() -> Path:
    """The settings file to use: ``$BASKET_CONFIG`` if set, else config/settings.toml."""
    return Path(os.environ.get(CONFIG_ENV) or DEFAULT_CONFIG_PATH)


@dataclass(frozen=True)
class AppConfig:
    """All paths and tunable defaults. Built once by the composition root and injected."""

    raw_csv: Path
    database: Path
    cleaned_csv: Path
    pseudonym_key: Path
    log_file: Path
    output_dir: Path = PROJECT_ROOT / "outputs"
    busy_timeout_ms: int = 5000
    date_format: str = "%d-%m-%Y"
    min_purchase_date: date = date(2000, 1, 1)
    max_item_name_length: int = 100
    max_file_megabytes: int = 200
    min_group_size: int = 5
    default_limit: int = 100
    max_limit: int = 5000
    read_only_max_rows: int = 1000
    read_only_timeout_ms: int = 2000
    log_level: str = "INFO"
    log_max_bytes: int = 1_000_000
    log_backup_count: int = 3

    @classmethod
    def load(cls, path: Path = DEFAULT_CONFIG_PATH, base_dir: Path | None = None) -> AppConfig:
        """Read a TOML file and resolve relative paths against ``base_dir`` (default: repo root)."""
        try:
            with Path(path).open("rb") as handle:
                data = tomllib.load(handle)
        except FileNotFoundError as error:
            raise ConfigError(f"Configuration file not found: {Path(path).name}") from error
        except tomllib.TOMLDecodeError as error:
            raise ConfigError(f"Configuration file is not valid TOML: {error}") from error
        return cls.from_mapping(data, base_dir or PROJECT_ROOT)

    @classmethod
    def from_mapping(cls, data: dict[str, Any], base_dir: Path) -> AppConfig:
        def section(name: str) -> dict[str, Any]:
            value = data.get(name, {})
            if not isinstance(value, dict):
                raise ConfigError(f"[{name}] must be a table")
            return value

        def path(key: str, default: str | None = None) -> Path:
            raw = section("paths").get(key, default)
            if not isinstance(raw, str) or not raw.strip():
                raise ConfigError(f"[paths] {key} must be a non-empty string")
            candidate = Path(raw)
            return candidate if candidate.is_absolute() else base_dir / candidate

        def number(table: str, key: str, default: int, minimum: int = 1) -> int:
            value = section(table).get(key, default)
            if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
                raise ConfigError(f"[{table}] {key} must be a whole number >= {minimum}")
            return value

        cleaning = section("cleaning")
        try:
            min_date = date.fromisoformat(str(cleaning.get("min_purchase_date", "2000-01-01")))
        except ValueError as error:
            raise ConfigError("[cleaning] min_purchase_date must be YYYY-MM-DD") from error

        level = str(section("logging").get("level", "INFO")).upper()
        if level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ConfigError("[logging] level must be DEBUG, INFO, WARNING, ERROR or CRITICAL")

        config = cls(
            raw_csv=path("raw_csv"),
            database=path("database"),
            cleaned_csv=path("cleaned_csv"),
            pseudonym_key=path("pseudonym_key"),
            log_file=path("log_file"),
            output_dir=path("output_dir", "outputs"),
            busy_timeout_ms=number("database", "busy_timeout_ms", 5000, 0),
            date_format=str(cleaning.get("date_format", "%d-%m-%Y")),
            min_purchase_date=min_date,
            max_item_name_length=number("cleaning", "max_item_name_length", 100),
            max_file_megabytes=number("cleaning", "max_file_megabytes", 200),
            min_group_size=number("privacy", "min_group_size", 5),
            default_limit=number("queries", "default_limit", 100),
            max_limit=number("queries", "max_limit", 5000),
            read_only_max_rows=number("queries", "read_only_max_rows", 1000),
            read_only_timeout_ms=number("queries", "read_only_timeout_ms", 2000),
            log_level=level,
            log_max_bytes=number("logging", "max_bytes", 1_000_000),
            log_backup_count=number("logging", "backup_count", 3, 0),
        )
        if config.default_limit > config.max_limit:
            raise ConfigError("[queries] default_limit cannot exceed max_limit")
        if config.max_item_name_length > 100:
            raise ConfigError("[cleaning] max_item_name_length cannot exceed 100 (schema limit)")
        return config
