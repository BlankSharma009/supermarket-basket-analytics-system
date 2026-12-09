"""Read the basket CSV safely (implements the ``BasketSource`` port)."""

from __future__ import annotations

import csv
import hashlib
import io
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from basket_analytics.exceptions import DataSourceError
from basket_analytics.logging_setup import get_logger
from basket_analytics.models import SourceInfo

REQUIRED_COLUMNS = ("Member_number", "Date", "itemDescription")

_log = get_logger("ingestion.loader")


@dataclass(frozen=True)
class RawDataset:
    """The file's rows as untouched text, plus where they came from."""

    frame: pd.DataFrame
    source: SourceInfo


class CsvDataLoader:
    """Load the CSV as text only, so the cleaner sees exactly what the file contains.

    Edge cases handled here: missing file, a directory instead of a file, an
    empty file, a file too large, an encoding that is not UTF-8, a byte-order
    mark, header names with stray spaces or different case, missing required
    columns, duplicated header names, rows with too many fields (refused, with
    the row number), short rows (padded with blanks so the cleaner reports
    them), blank lines (skipped), and text such as "NA" or "NULL", which
    stays text. Extra columns are dropped so that no unexpected (possibly
    personal) field reaches the database.
    """

    def __init__(self, path: Path, max_megabytes: int = 200) -> None:
        self.path = Path(path)
        self.max_bytes = max_megabytes * 1024 * 1024

    def load(self) -> RawDataset:
        data = self._read_bytes()
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError as error:
            raise DataSourceError(
                f"{self.path.name} is not UTF-8 text (problem at byte {error.start})."
            ) from error
        if not text.strip():
            raise DataSourceError(f"{self.path.name} is empty.")

        reader = csv.reader(io.StringIO(text, newline=""))
        try:
            # (line number in the file, fields); line_num counts physical lines
            records = [(reader.line_num, record) for record in reader]
        except csv.Error as error:
            raise DataSourceError(f"{self.path.name} is not a well-formed CSV: {error}") from error
        header, body = records[0][1], records[1:]
        positions = self._map_columns(header)
        width = len(header)
        rows: list[list[str]] = []
        numbers: list[int] = []
        for number, record in body:
            if not record:  # a completely blank line is not a data row
                continue
            if len(record) > width:
                raise DataSourceError(
                    f"{self.path.name} is not a well-formed CSV: row {number} has "
                    f"{len(record)} fields but the header has {width}."
                )
            record = record + [""] * (width - len(record))  # short rows -> blanks
            rows.append([record[positions[name]] for name in REQUIRED_COLUMNS])
            numbers.append(number)
        # The index is the source row number (header = row 1) for the cleaning report.
        frame = pd.DataFrame(rows, columns=list(REQUIRED_COLUMNS), index=numbers, dtype=str)
        source = SourceInfo(
            name=self.path.name, sha256=hashlib.sha256(data).hexdigest(), size_bytes=len(data)
        )
        _log.info("loaded %s rows from %s", len(frame), source.name)
        return RawDataset(frame=frame, source=source)

    def _read_bytes(self) -> bytes:
        if not self.path.exists():
            raise DataSourceError(f"Data file not found: {self.path.name}")
        if not self.path.is_file():
            raise DataSourceError(f"{self.path.name} is not a file.")
        size = self.path.stat().st_size
        if size == 0:
            raise DataSourceError(f"{self.path.name} is empty.")
        if size > self.max_bytes:
            raise DataSourceError(
                f"{self.path.name} is {size / 1_048_576:.1f} MB; the limit is "
                f"{self.max_bytes // 1_048_576} MB."
            )
        try:
            return self.path.read_bytes()
        except OSError as error:
            raise DataSourceError(
                f"{self.path.name} could not be read: {error.strerror}"
            ) from error

    def _map_columns(self, header: list[str]) -> dict[str, int]:
        """Position of each required column, matching names ignoring spaces and case."""
        wanted = {name.lower(): name for name in REQUIRED_COLUMNS}
        positions: dict[str, int] = {}
        for index, raw in enumerate(header):
            key = raw.strip().lower()
            if key in wanted:
                if wanted[key] in positions:
                    raise DataSourceError(f"Column {wanted[key]} appears more than once.")
                positions[wanted[key]] = index
        missing = [name for name in REQUIRED_COLUMNS if name not in positions]
        if missing:
            raise DataSourceError("Missing required column(s): " + ", ".join(missing))
        return positions
