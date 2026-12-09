"""Records produced by loading and cleaning the source file."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class SourceInfo:
    """Where a dataset came from. ``name`` is a base file name, never a full path."""

    name: str
    sha256: str
    size_bytes: int


@dataclass(frozen=True)
class RejectedRow:
    """A source row the cleaner refused. ``source_row_number`` counts the header as row 1."""

    source_row_number: int
    reason_code: str
    raw_member: str | None
    raw_date: str | None
    raw_item: str | None


@dataclass(frozen=True)
class CleaningReport:
    """Counts for the cleaning report (FR-09)."""

    rows_read: int
    rows_rejected: int
    rejected_by_reason: dict[str, int] = field(default_factory=dict)
    duplicate_rows_collapsed: int = 0
    names_standardised: int = 0
    member_count: int = 0
    item_count: int = 0
    basket_count: int = 0
    line_count: int = 0

    @property
    def rows_kept(self) -> int:
        return self.rows_read - self.rows_rejected

    def as_rows(self) -> list[tuple[str, int]]:
        """Label/value pairs, ready for a table in the dashboard or report."""
        rows = [("Rows read", self.rows_read), ("Rows rejected", self.rows_rejected)]
        rows += [
            (f"  rejected: {reason}", n) for reason, n in sorted(self.rejected_by_reason.items())
        ]
        rows += [
            ("Duplicate rows collapsed into quantity", self.duplicate_rows_collapsed),
            ("Item names standardised", self.names_standardised),
            ("Members", self.member_count),
            ("Items", self.item_count),
            ("Baskets", self.basket_count),
            ("Basket lines", self.line_count),
        ]
        return rows
