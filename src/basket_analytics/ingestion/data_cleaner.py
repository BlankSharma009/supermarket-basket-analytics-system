"""Cleaning rules for the basket CSV (FR-03 to FR-09).

The cleaner is pure: it takes the raw text frame and returns a new frame, the
rows it rejected and a report. It never changes its input and never touches
the database, so every rule can be unit-tested on a few hand-written rows.

Rules, applied in this order (a row is rejected for the first rule it fails):

1. Member_number: required; digits only (surrounding spaces allowed); > 0.
2. Date: required; a real calendar date in ``dd-mm-yyyy``; not before the
   minimum date and not after today.
3. itemDescription: required after trimming; at most 100 characters; no
   control characters. Internal runs of whitespace collapse to one space.
4. Item names that differ only by case or spacing are one item. Its display
   name is the most common spelling (ties: the lower-case spelling, then
   alphabetical, so the result never depends on row order).
5. Exact duplicate member-date-item rows collapse into one line with
   ``quantity`` = number of copies.
6. Basket code = ``<member_number>_<YYYY-MM-DD>``.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from datetime import date

import pandas as pd

from basket_analytics.models import CleaningReport, RejectedRow

LINE_COLUMNS = (
    "basket_code",
    "member_number",
    "purchase_date",
    "item_key",
    "item_name",
    "quantity",
)

_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
_CONTROL_CHARS = r"[\x00-\x1f\x7f]"
_MEMBER_PATTERN = r"[0-9]{1,9}"  # ASCII digits only; \d would accept other scripts
_DATE_PATTERN = r"[0-9]{1,2}-[0-9]{1,2}-[0-9]{4}"


def item_key(name: str) -> str:
    """Matching key for an item. Mirrors SQLite ``lower()`` (ASCII only) used by the schema."""
    return name.translate(_ASCII_LOWER)


def normalise_item_name(raw: str) -> str:
    """NFC-normalise, collapse whitespace runs and trim: '  cream  cheese ' -> 'cream cheese'."""
    return " ".join(unicodedata.normalize("NFC", raw).split())


@dataclass(frozen=True)
class CleanResult:
    """Output of :meth:`DataCleaner.clean`."""

    lines: pd.DataFrame  # columns: LINE_COLUMNS, one row per basket line
    rejected: tuple[RejectedRow, ...]
    report: CleaningReport


class DataCleaner:
    def __init__(
        self,
        min_date: date = date(2000, 1, 1),
        today: date | None = None,
        date_format: str = "%d-%m-%Y",
        max_item_name_length: int = 100,
    ) -> None:
        self.min_date = min_date
        self.today = today or date.today()
        self.date_format = date_format
        self.max_item_name_length = max_item_name_length

    def clean(self, raw: pd.DataFrame) -> CleanResult:
        frame = (
            raw.reindex(columns=["Member_number", "Date", "itemDescription"]).fillna("").astype(str)
        )
        rows_read = len(frame)
        member_text = frame["Member_number"].str.strip()
        date_text = frame["Date"].str.strip()
        raw_items = frame["itemDescription"]

        reason = pd.Series(pd.NA, index=frame.index, dtype="object")

        def reject(mask: pd.Series, code: str) -> None:
            reason.loc[mask & reason.isna()] = code

        # 1. members
        reject(member_text == "", "missing_member")
        member_ok = member_text.str.fullmatch(_MEMBER_PATTERN)
        member_number = pd.to_numeric(member_text.where(member_ok), errors="coerce")
        reject(~member_ok | (member_number <= 0), "invalid_member")

        # 2. dates
        reject(date_text == "", "missing_date")
        shaped = date_text.str.fullmatch(_DATE_PATTERN)
        parsed = pd.to_datetime(date_text.where(shaped), format=self.date_format, errors="coerce")
        reject(parsed.isna(), "invalid_date")
        out_of_range = (parsed < pd.Timestamp(self.min_date)) | (parsed > pd.Timestamp(self.today))
        reject(out_of_range, "date_out_of_range")

        # 3. items
        names = raw_items.map(normalise_item_name)
        reject(names == "", "missing_item")
        too_long = names.str.len() > self.max_item_name_length
        has_control = names.str.contains(_CONTROL_CHARS, regex=True)
        reject(too_long | has_control, "invalid_item")

        rejected_mask = reason.notna()
        rejected = tuple(
            RejectedRow(
                source_row_number=int(index),
                reason_code=str(reason.at[index]),
                raw_member=_clip(frame.at[index, "Member_number"]),
                raw_date=_clip(frame.at[index, "Date"]),
                raw_item=_clip(frame.at[index, "itemDescription"]),
            )
            for index in frame.index[rejected_mask]
        )

        kept = pd.DataFrame(
            {
                "member_number": member_number[~rejected_mask].astype("int64"),
                "purchase_date": parsed[~rejected_mask].dt.strftime("%Y-%m-%d"),
                "raw_item": raw_items[~rejected_mask],
                "item_name": names[~rejected_mask],
            }
        )
        kept["item_key"] = kept["item_name"].map(item_key)

        # 4. one display name per item key: most common spelling; ties prefer
        #    the all-lower-case spelling (the dataset's convention), then alphabetical
        if len(kept):
            spelling_counts = kept.groupby(["item_key", "item_name"]).size().reset_index(name="n")
            spelling_counts["not_lower"] = (
                spelling_counts["item_name"] != spelling_counts["item_key"]
            )
            spelling_counts = spelling_counts.sort_values(
                ["item_key", "n", "not_lower", "item_name"], ascending=[True, False, True, True]
            )
            display = spelling_counts.drop_duplicates("item_key").set_index("item_key")["item_name"]
            kept["item_name"] = kept["item_key"].map(display)
        names_standardised = int((kept["raw_item"] != kept["item_name"]).sum())

        # 5. collapse exact duplicates into quantity; 6. basket code
        lines = (
            kept.groupby(["member_number", "purchase_date", "item_key", "item_name"], sort=True)
            .size()
            .reset_index(name="quantity")
        )
        lines["basket_code"] = (
            lines["member_number"].astype(str) + "_" + lines["purchase_date"].astype(str)
        )
        lines = lines.loc[:, list(LINE_COLUMNS)].reset_index(drop=True)

        rejected_by_reason = reason[rejected_mask].value_counts().to_dict()
        report = CleaningReport(
            rows_read=rows_read,
            rows_rejected=len(rejected),
            rejected_by_reason={str(k): int(v) for k, v in rejected_by_reason.items()},
            duplicate_rows_collapsed=int(len(kept) - len(lines)),
            names_standardised=names_standardised,
            member_count=int(lines["member_number"].nunique()),
            item_count=int(lines["item_key"].nunique()),
            basket_count=int(lines["basket_code"].nunique()),
            line_count=int(len(lines)),
        )
        return CleanResult(lines=lines, rejected=rejected, report=report)


def _clip(value: object, limit: int = 100) -> str | None:
    text = "" if value is None else str(value)
    return text[:limit] if text else None
