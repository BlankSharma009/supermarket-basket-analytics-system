import re

import pytest

from basket_analytics.exceptions import DataSourceError
from basket_analytics.ingestion import CsvDataLoader


def write(tmp_path, content: bytes | str, name="data.csv"):
    path = tmp_path / name
    path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
    return path


def test_loads_text_columns_and_source_info(tmp_path):
    path = write(
        tmp_path, "Member_number,Date,itemDescription\r\n1808,21-07-2015,tropical fruit\r\n"
    )
    dataset = CsvDataLoader(path).load()
    assert dataset.frame.to_dict("records") == [
        {"Member_number": "1808", "Date": "21-07-2015", "itemDescription": "tropical fruit"}
    ]
    assert dataset.frame.index[0] == 2
    assert dataset.source.name == "data.csv" and len(dataset.source.sha256) == 64
    assert str(tmp_path) not in repr(dataset.source)


def test_header_with_bom_spaces_case_and_extra_columns(tmp_path):
    content = "﻿ member_NUMBER , date,ITEMdescription,email\n1,01-01-2015,milk,a@b.com\n"
    frame = CsvDataLoader(write(tmp_path, content)).load().frame
    assert list(frame.columns) == [
        "Member_number",
        "Date",
        "itemDescription",
    ]  # extra column dropped


def test_header_only_file_gives_empty_frame(tmp_path):
    frame = CsvDataLoader(write(tmp_path, "Member_number,Date,itemDescription\n")).load().frame
    assert frame.empty


def test_blank_values_are_kept_as_empty_strings(tmp_path):
    frame = (
        CsvDataLoader(write(tmp_path, "Member_number,Date,itemDescription\n,,\nNA,NULL,nan\n"))
        .load()
        .frame
    )
    assert frame.iloc[0].tolist() == ["", "", ""]
    assert frame.iloc[1].tolist() == ["NA", "NULL", "nan"]  # not silently turned into missing


def test_blank_lines_skipped_and_short_rows_padded(tmp_path):
    content = "Member_number,Date,itemDescription\n1,01-01-2015,milk\n\n2,01-01-2015\n"
    frame = CsvDataLoader(write(tmp_path, content)).load().frame
    assert frame.index.tolist() == [2, 4]  # source row numbers survive the skipped line
    assert frame.loc[4].tolist() == ["2", "01-01-2015", ""]


def test_quoted_commas_in_item_names(tmp_path):
    frame = (
        CsvDataLoader(
            write(tmp_path, 'Member_number,Date,itemDescription\n1,01-01-2015,"nuts, salted"\n')
        )
        .load()
        .frame
    )
    assert frame.iloc[0]["itemDescription"] == "nuts, salted"


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("", "empty"),
        ("   \n\n", "empty"),
        ("Member_number,itemDescription\n1,milk\n", "Missing required column(s): Date"),
        ("a,b,c\n1,2,3\n", "Missing required column(s): Member_number, Date, itemDescription"),
        ("Member_number,Date,Date,itemDescription\n1,2,3,4\n", "appears more than once"),
        (
            "Member_number,Date,itemDescription\n1,01-01-2015,milk,extra,more\n",
            "row 2 has 5 fields",
        ),
    ],
)
def test_unusable_files(tmp_path, content, message):
    with pytest.raises(DataSourceError, match=re.escape(message)):
        CsvDataLoader(write(tmp_path, content)).load()


def test_missing_file_and_directory(tmp_path):
    with pytest.raises(DataSourceError, match="not found: nope.csv"):
        CsvDataLoader(tmp_path / "nope.csv").load()
    with pytest.raises(DataSourceError, match="not a file"):
        CsvDataLoader(tmp_path).load()


def test_non_utf8_file_is_rejected(tmp_path):
    path = write(
        tmp_path, "Member_number,Date,itemDescription\n1,01-01-2015,caf\xe9\n".encode("latin-1")
    )
    with pytest.raises(DataSourceError, match="not UTF-8"):
        CsvDataLoader(path).load()


def test_file_size_limit(tmp_path, monkeypatch):
    path = write(tmp_path, "Member_number,Date,itemDescription\n" + "1,01-01-2015,milk\n" * 10)
    loader = CsvDataLoader(path, max_megabytes=1)
    loader.max_bytes = 50
    with pytest.raises(DataSourceError, match="limit"):
        loader.load()
