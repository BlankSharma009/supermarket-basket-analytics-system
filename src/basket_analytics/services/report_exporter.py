"""CSV and Excel exports of filtered records and analytics tables (FR-35).

Two protections apply to every export:

* **Path safety.** Callers give a short name, not a path. Names are limited to
  letters, digits, '-' and '_', and files are written only inside the
  configured output folder.
* **Formula (CSV) injection.** A text cell that starts with ``=``, ``+``,
  ``-``, ``@``, tab or carriage return is prefixed with an apostrophe, so a
  spreadsheet shows it as text instead of running it. Item names come from
  data files and user input, so they cannot be trusted.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path

import pandas as pd

from basket_analytics.exceptions import ValidationError
from basket_analytics.logging_setup import ActivityLogger
from basket_analytics.models import LineFilter, QueryResult
from basket_analytics.repositories.ports import AnalyticsQueries
from basket_analytics.services.analytics import BasketAnalytics

_SAFE_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def neutralise_formulas(frame: pd.DataFrame) -> pd.DataFrame:
    """Copy of ``frame`` with formula-like text cells made inert."""

    def clean(value: object) -> object:
        if isinstance(value, str) and value.startswith(_FORMULA_START):
            return "'" + value
        return value

    def is_text(column: pd.Series) -> bool:
        # pandas 3 stores text as the "str" dtype, older versions as object.
        return column.dtype == object or pd.api.types.is_string_dtype(column.dtype)

    return frame.apply(lambda column: column.map(clean) if is_text(column) else column)


class ReportExporter:
    def __init__(
        self,
        analytics: BasketAnalytics,
        queries: AnalyticsQueries,
        output_dir: Path,
        activity: ActivityLogger,
    ) -> None:
        self.analytics = analytics
        self.queries = queries
        self.output_dir = Path(output_dir)
        self.activity = activity

    def _target(self, name: str, suffix: str) -> Path:
        if not isinstance(name, str) or not _SAFE_NAME.fullmatch(name):
            raise ValidationError("File name may use letters, digits, '-' and '_' only (max 64).")
        path = (self.output_dir / "exports" / f"{name}{suffix}").resolve()
        root = (self.output_dir / "exports").resolve()
        if root not in path.parents:  # defence in depth; the pattern already prevents this
            raise ValidationError("Exports must stay inside the output folder.")
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def export_frame(self, frame: pd.DataFrame, name: str) -> Path:
        path = self._target(name, ".csv")
        neutralise_formulas(frame).to_csv(path, index=False, encoding="utf-8")
        self.activity.record("export_csv", name=name, rows=len(frame))
        return path

    def export_result(self, result: QueryResult, name: str) -> Path:
        return self.export_frame(result.to_dataframe(), name)

    def export_filtered_lines(self, criteria: LineFilter, name: str = "filtered_lines") -> Path:
        """Matching lines with pseudonymised members only (NFR-13)."""
        return self.export_result(self.queries.all_lines(criteria, pseudonymise=True), name)

    def analytics_tables(self) -> Mapping[str, pd.DataFrame]:
        summary = pd.DataFrame(
            [{"measure": k, "value": v} for k, v in self.analytics.summary().items()]
        )
        return {
            "Summary": summary,
            "Top items": self.analytics.top_items(20),
            "Least items": self.analytics.least_items(20),
            "Categories": self.analytics.categories(),
            "Active members": self.analytics.active_members(20),
            "Monthly": self.analytics.monthly_activity(),
            "Weekdays": self.analytics.weekdays(),
            "Basket sizes": self.analytics.basket_size_distribution(),
            "Item pairs": self.analytics.item_pairs(30, min_count=10),
            "Repeat purchases": self.analytics.repeat_purchases(20),
        }

    def export_report(self, name: str = "basket_analytics_report") -> Path:
        """One Excel workbook with one sheet per analytics table."""
        path = self._target(name, ".xlsx")
        with pd.ExcelWriter(path, engine="openpyxl") as writer:
            for sheet, frame in self.analytics_tables().items():
                neutralise_formulas(frame).to_excel(writer, sheet_name=sheet[:31], index=False)
                worksheet = writer.sheets[sheet[:31]]
                for column_cells in worksheet.columns:
                    width = max(len(str(cell.value or "")) for cell in column_cells)
                    worksheet.column_dimensions[column_cells[0].column_letter].width = min(
                        width + 2, 45
                    )
        self.activity.record("export_report", name=name)
        return path
