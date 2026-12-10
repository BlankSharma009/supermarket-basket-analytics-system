"""Import pipeline: load -> clean -> store (FR-01 to FR-13)."""

from __future__ import annotations

import csv
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from basket_analytics.exceptions import BasketAnalyticsError, ValidationError
from basket_analytics.ingestion import CleanResult, DataCleaner
from basket_analytics.logging_setup import ActivityLogger
from basket_analytics.models import CleaningReport, SourceInfo
from basket_analytics.repositories.ports import BasketSource, ImportRepository


@dataclass(frozen=True)
class ImportResult:
    run_id: int
    status: str
    source: SourceInfo
    report: CleaningReport


class ImportService:
    def __init__(
        self,
        source: BasketSource,
        cleaner: DataCleaner,
        repository: ImportRepository,
        activity: ActivityLogger,
    ) -> None:
        self.source = source
        self.cleaner = cleaner
        self.repository = repository
        self.activity = activity
        self._last_clean: CleanResult | None = None

    def run_import(self, mode: Literal["merge", "replace"] = "merge") -> ImportResult:
        """Load, clean and store the configured file in one database transaction.

        On any failure the database is unchanged and the error is re-raised
        as one of the project's exceptions, after being logged.
        """
        try:
            raw = self.source.load()
            clean = self.cleaner.clean(raw.frame)
            run = self.repository.store(clean, raw.source.name, raw.source.sha256, mode=mode)
        except BasketAnalyticsError as error:
            self.activity.failure("import", error, mode=mode)
            raise
        self._last_clean = clean
        report = clean.report
        self.activity.record(
            "import",
            run=run.run_id,
            mode=mode,
            rows=report.rows_read,
            rejected=report.rows_rejected,
            duplicates=report.duplicate_rows_collapsed,
            baskets=report.basket_count,
            lines=report.line_count,
        )
        return ImportResult(run.run_id, run.status, raw.source, report)

    def export_cleaned(self, path: Path, member_key: Callable[[int], str] | None = None) -> Path:
        """Write the last cleaned dataset to CSV (FR-10).

        With ``member_key`` (the pseudonymiser), member numbers are replaced
        by pseudonyms and basket codes by ``<member_key>_<date>``; this is the
        default used by the application.
        """
        if self._last_clean is None:
            raise ValidationError("Run an import first; there is no cleaned data to export.")
        lines = self._last_clean.lines
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            if member_key is None:
                writer.writerow(
                    ["basket_code", "member_number", "purchase_date", "item_name", "quantity"]
                )
                for row in lines.itertuples(index=False):
                    writer.writerow(
                        [
                            row.basket_code,
                            row.member_number,
                            row.purchase_date,
                            row.item_name,
                            row.quantity,
                        ]
                    )
            else:
                writer.writerow(
                    ["basket_id", "member_key", "purchase_date", "item_name", "quantity"]
                )
                for row in lines.itertuples(index=False):
                    key = member_key(int(row.member_number))
                    writer.writerow(
                        [
                            f"{key}_{row.purchase_date}",
                            key,
                            row.purchase_date,
                            row.item_name,
                            row.quantity,
                        ]
                    )
        self.activity.record(
            "export_cleaned", rows=len(lines), pseudonymised=member_key is not None
        )
        return path
