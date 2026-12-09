from datetime import date

import pandas as pd
import pytest

from basket_analytics.ingestion import DataCleaner, normalise_item_name
from tests.conftest import SAMPLE_ROWS, TODAY, make_frame


def test_sample_report_counts(sample_clean):
    report = sample_clean.report
    assert report.rows_read == 12
    assert report.rows_rejected == 4
    assert report.rejected_by_reason == {
        "missing_member": 1,
        "invalid_member": 1,
        "invalid_date": 1,
        "missing_item": 1,
    }
    assert report.duplicate_rows_collapsed == 1
    assert report.line_count == 7
    assert report.basket_count == 5
    assert report.member_count == 4
    assert report.item_count == 5
    assert report.rows_kept == 8


def test_exact_duplicates_collapse_into_quantity(sample_clean):
    lines = sample_clean.lines
    milk = lines[(lines.basket_code == "1808_2015-07-21") & (lines.item_key == "whole milk")]
    assert milk["quantity"].tolist() == [2]


def test_case_and_space_variants_become_one_item(sample_clean):
    names = set(sample_clean.lines.loc[sample_clean.lines.item_key == "cream cheese", "item_name"])
    assert names == {"cream cheese"}
    assert sample_clean.report.names_standardised == 2


def test_basket_code_and_iso_date(sample_clean):
    row = sample_clean.lines.iloc[0]
    assert row.basket_code == f"{row.member_number}_{row.purchase_date}"
    assert set(sample_clean.lines.purchase_date) <= {
        "2015-07-21",
        "2015-01-05",
        "2015-01-19",
        "2015-09-19",
        "2015-03-12",
    }


def test_rejected_rows_keep_source_row_numbers(sample_clean):
    by_reason = {r.reason_code: r for r in sample_clean.rejected}
    assert by_reason["missing_member"].source_row_number == 9  # header is row 1
    assert by_reason["missing_member"].raw_member is None
    assert by_reason["invalid_date"].raw_date == "31-02-2015"


def test_input_frame_is_not_modified():
    frame = make_frame(SAMPLE_ROWS)
    before = frame.copy()
    DataCleaner(today=TODAY).clean(frame)
    pd.testing.assert_frame_equal(frame, before)


@pytest.mark.parametrize(
    ("member", "reason"),
    [
        ("", "missing_member"),
        ("  ", "missing_member"),
        ("-5", "invalid_member"),
        ("0", "invalid_member"),
        ("12.5", "invalid_member"),
        ("1e3", "invalid_member"),
        ("1234567890", "invalid_member"),
        ("١٢٣", "invalid_member"),
    ],
)
def test_bad_member_numbers(member, reason):
    result = DataCleaner(today=TODAY).clean(make_frame([(member, "01-01-2015", "milk")]))
    assert [r.reason_code for r in result.rejected] == [reason]


def test_member_number_with_spaces_and_leading_zeros_is_accepted():
    result = DataCleaner(today=TODAY).clean(make_frame([(" 0042 ", "01-01-2015", "milk")]))
    assert result.lines.member_number.tolist() == [42]


@pytest.mark.parametrize(
    ("raw_date", "reason"),
    [
        ("", "missing_date"),
        ("31-02-2015", "invalid_date"),
        ("2015-01-01", "invalid_date"),
        ("01/01/2015", "invalid_date"),
        ("13-13-2015", "invalid_date"),
        ("1-1-15", "invalid_date"),
        ("yesterday", "invalid_date"),
        ("29-02-2015", "invalid_date"),
        ("01-01-1999", "date_out_of_range"),
        ("10-12-2026", "date_out_of_range"),
    ],
)
def test_bad_dates(raw_date, reason):
    result = DataCleaner(today=TODAY).clean(make_frame([("1000", raw_date, "milk")]))
    assert [r.reason_code for r in result.rejected] == [reason]


def test_leap_day_unpadded_and_today_are_valid():
    rows = [
        ("1000", "29-02-2016", "milk"),
        ("1000", "1-3-2016", "milk"),
        ("1000", "09-12-2026", "milk"),
    ]
    result = DataCleaner(today=TODAY).clean(make_frame(rows))
    assert result.report.rows_rejected == 0
    assert sorted(result.lines.purchase_date) == ["2016-02-29", "2016-03-01", "2026-12-09"]


@pytest.mark.parametrize(
    ("item", "reason"),
    [
        ("", "missing_item"),
        ("\t \n", "missing_item"),
        ("x" * 101, "invalid_item"),
        ("milk\x00", "invalid_item"),
        ("bad\x7fname", "invalid_item"),
    ],
)
def test_bad_items(item, reason):
    result = DataCleaner(today=TODAY).clean(make_frame([("1000", "01-01-2015", item)]))
    assert [r.reason_code for r in result.rejected] == [reason]


def test_first_failing_rule_wins():
    result = DataCleaner(today=TODAY).clean(make_frame([("", "bad", "")]))
    assert [r.reason_code for r in result.rejected] == ["missing_member"]


def test_display_name_is_most_common_spelling_with_lower_case_tie_break():
    rows = [
        ("1", "01-01-2015", "UHT-milk"),
        ("2", "01-01-2015", "uht-milk"),
        ("3", "01-01-2015", "UHT-milk"),
        ("4", "01-01-2015", "Beef"),
        ("5", "01-01-2015", "beef"),
    ]
    lines = DataCleaner(today=TODAY).clean(make_frame(rows)).lines
    assert set(lines.item_name) == {"UHT-milk", "beef"}


def test_unicode_names_are_normalised():
    composed, decomposed = "café latte", "café latte"
    rows = [("1", "01-01-2015", composed), ("1", "01-01-2015", decomposed)]
    result = DataCleaner(today=TODAY).clean(make_frame(rows))
    assert result.lines.quantity.tolist() == [2]
    assert normalise_item_name("  a \t b  ") == "a b"


def test_empty_and_all_rejected_frames():
    empty = DataCleaner(today=TODAY).clean(make_frame([]))
    assert empty.lines.empty and empty.report.rows_read == 0
    bad = DataCleaner(today=TODAY).clean(make_frame([("", "", "")]))
    assert bad.lines.empty and bad.report.rows_rejected == 1
    assert bad.report.member_count == 0


def test_missing_cells_from_short_rows_are_rejected_not_crashing():
    frame = make_frame([("1", "01-01-2015", "milk")])
    frame.loc[3] = ["2", None, None]
    result = DataCleaner(today=TODAY).clean(frame)
    assert [r.reason_code for r in result.rejected] == ["missing_date"]


def test_minimum_date_is_configurable():
    cleaner = DataCleaner(min_date=date(2015, 1, 1), today=TODAY)
    result = cleaner.clean(make_frame([("1", "31-12-2014", "milk")]))
    assert result.rejected[0].reason_code == "date_out_of_range"


def test_report_rows_are_labelled(sample_clean):
    labels = [label for label, _ in sample_clean.report.as_rows()]
    assert labels[0] == "Rows read" and "Basket lines" in labels
