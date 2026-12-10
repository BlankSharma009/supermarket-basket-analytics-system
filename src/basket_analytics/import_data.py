"""Command-line import: ``python -m basket_analytics.import_data [--replace] [--charts]``.

Rebuilds the database from the configured CSV without opening the dashboard,
prints the cleaning report, and optionally writes the cleaned CSV, the
charts and the Excel report. Exit codes: 0 success, 1 data or import error,
2 configuration error.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from basket_analytics.bootstrap import build_services
from basket_analytics.config import AppConfig, config_path
from basket_analytics.exceptions import BasketAnalyticsError, ConfigError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Import the supermarket basket CSV into SQLite.")
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="settings file (default: $BASKET_CONFIG or config/settings.toml)",
    )
    parser.add_argument("--replace", action="store_true", help="remove existing baskets first")
    parser.add_argument("--export-cleaned", action="store_true", help="write the cleaned CSV")
    parser.add_argument("--charts", action="store_true", help="save all charts as PNG")
    parser.add_argument("--report", action="store_true", help="write the Excel report")
    args = parser.parse_args(argv)

    try:
        config = AppConfig.load(args.config or config_path())
    except ConfigError as error:
        print(f"Configuration error: {error}", file=sys.stderr)
        return 2

    app = build_services(config)
    try:
        result = app.imports.run_import("replace" if args.replace else "merge")
        print(f"Import run {result.run_id} {result.status} ({result.source.name})")
        for label, value in result.report.as_rows():
            print(f"  {label:<42} {value:>8,}")
        if args.export_cleaned:
            path = app.imports.export_cleaned(config.cleaned_csv, app.pseudonymiser.member_key)
            print(f"Cleaned data: {path}")
        if args.charts:
            for path in app.charts.save_all():
                print(f"Chart: {path}")
        if args.report:
            print(f"Report: {app.exports.export_report()}")
    except BasketAnalyticsError as error:
        print(f"Import failed: {error}", file=sys.stderr)
        return 1
    finally:
        app.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
