from datetime import date

import pytest

from basket_analytics.exceptions import QueryRejectedError, ValidationError
from basket_analytics.models import LineFilter
from basket_analytics.repositories import AnalyticsQueries
from basket_analytics.repositories.query_catalogue import CATALOGUE
from basket_analytics.repositories.sqlite_analytics_queries import SORT_COLUMNS, escape_like

PARAMS = {
    "also_bought": {"item_name": "whole milk"},
    "item_month_public": {"year_month": "2015-01"},
}


def test_implements_the_port(queries):
    assert isinstance(queries, AnalyticsQueries)


@pytest.mark.parametrize("name", sorted(CATALOGUE))
def test_every_catalogue_query_runs_on_data(queries, loaded, name):
    result = queries.run(name, PARAMS.get(name))
    assert result.columns and result.sql.lstrip().upper().startswith(("SELECT", "WITH"))


@pytest.mark.parametrize("name", sorted(CATALOGUE))
def test_every_catalogue_query_runs_on_an_empty_database(queries, name):
    queries.run(name, PARAMS.get(name))


def test_catalogue_results(queries, loaded):
    top = queries.run("top_items", {"limit": 2})
    # tie on 2 baskets each, broken alphabetically
    assert [(r[0], r[1], r[2]) for r in top.rows] == [
        ("cream cheese", "Cheese", 2),
        ("whole milk", "Dairy and eggs", 2),
    ]
    assert len(top.rows) == 2 and "LIMIT :limit" in top.sql
    also = queries.run("also_bought", {"item_name": "  WHOLE  Milk "})
    assert {r[0] for r in also.rows} == {"tropical fruit", "cream cheese"}
    stats = queries.run("basket_size_stats").as_dicts()[0]
    assert (stats["min_size"], stats["max_size"]) == (1, 2)
    members = queries.run("most_active_members")
    assert "member_key" in members.columns and "member_number" not in members.columns


def test_unknown_query_and_parameters(queries):
    with pytest.raises(QueryRejectedError):
        queries.run("drop_everything")
    with pytest.raises(ValidationError, match="Unknown parameter"):
        queries.run("top_items", {"limit": 5, "order": "DROP TABLE"})
    with pytest.raises(ValidationError, match="whole number"):
        queries.run("top_items", {"limit": "5; DROP TABLE items"})
    with pytest.raises(ValidationError, match="between"):
        queries.run("top_items", {"limit": 0})
    with pytest.raises(ValidationError, match="required"):
        queries.run("also_bought")
    with pytest.raises(ValidationError, match="format"):
        queries.run("item_month_public", {"year_month": "2015-13"})
    with pytest.raises(ValidationError, match="date"):
        queries.run("daily_activity", {"date_from": "2015-01-01"})


def test_injection_in_text_parameter_is_just_a_value(queries, loaded):
    result = queries.run("also_bought", {"item_name": "x' OR '1'='1"})
    assert result.is_empty


def test_small_groups_are_suppressed(queries, loaded):
    rows = queries.run("item_month_public", {"year_month": "2015-07"}).as_dicts()
    assert rows and all(r["is_suppressed"] == 1 and r["basket_count"] is None for r in rows)
    loaded.update_settings(min_group_size=1)
    rows = queries.run("item_month_public", {"year_month": "2015-07"}).as_dicts()
    assert all(r["is_suppressed"] == 0 and r["basket_count"] >= 1 for r in rows)


def test_filters_combine(queries, loaded):
    criteria = LineFilter(item_text="milk", year=2015, month=7, min_basket_size=2)
    result = queries.filter_lines(criteria)
    assert [(r[0], r[3]) for r in result.rows] == [("1808_2015-07-21", "whole milk")]
    assert queries.count_lines(criteria) == 1
    assert criteria.active_criteria == 4


@pytest.mark.parametrize(
    ("criteria", "expected"),
    [
        (LineFilter(), 7),
        (LineFilter(member_number=2552), 3),
        (LineFilter(member_number=4242), 0),
        (LineFilter(on_date=date(2015, 1, 5)), 2),
        (LineFilter(date_from=date(2015, 1, 1), date_to=date(2015, 1, 31)), 3),
        (LineFilter(item_text="CHEESE"), 2),
        (LineFilter(item_text="%"), 0),
        (LineFilter(item_text="_"), 0),
        (LineFilter(max_basket_size=1), 3),
        (LineFilter(min_item_baskets=2), 4),
        (LineFilter(min_item_baskets=2, max_item_baskets=2), 4),
        (LineFilter(year=2014), 0),
    ],
)
def test_individual_filters_and_empty_results(queries, loaded, criteria, expected):
    assert queries.count_lines(criteria) == expected
    assert len(queries.filter_lines(criteria).rows) == expected


def test_like_wildcards_are_escaped(repo, queries):
    basket = repo.create_basket(1, date(2015, 1, 1))
    repo.add_line(basket.transaction_id, "50% off bread")
    repo.add_line(basket.transaction_id, "500 g rice")
    found = queries.filter_lines(LineFilter(item_text="50%")).rows
    assert [r[3] for r in found] == ["50% off bread"]
    assert escape_like("a_b%c\\") == "a\\_b\\%c\\\\"


def test_sorting_is_whitelisted(queries, loaded):
    by_quantity = queries.filter_lines(LineFilter(), sort_by="quantity", descending=True)
    assert by_quantity.rows[0][4] == 2
    for bad in ("purchase_date; DROP TABLE items", "1", "random()", "item_name DESC --"):
        with pytest.raises(ValidationError, match="Cannot sort"):
            queries.filter_lines(LineFilter(), sort_by=bad)
    with pytest.raises(ValidationError):
        queries.filter_lines(LineFilter(), descending="yes")
    assert set(SORT_COLUMNS) >= {"purchase_date", "item_name", "basket_size"}


def test_paging_limits(queries, loaded):
    first = queries.filter_lines(LineFilter(), limit=3)
    second = queries.filter_lines(LineFilter(), limit=3, offset=3)
    assert len(first.rows) == 3 and not set(first.rows) & set(second.rows)
    assert queries.filter_lines(LineFilter(), offset=100).is_empty
    for limit in (0, -1, 10_000):
        with pytest.raises(ValidationError):
            queries.filter_lines(LineFilter(), limit=limit)


def test_pseudonymised_results_have_no_member_numbers(queries, loaded):
    result = queries.filter_lines(LineFilter(member_number=1808), pseudonymise=True)
    assert "member_number" not in result.columns and "basket_code" not in result.columns
    assert all(r[0].startswith("M") for r in result.rows)
    with pytest.raises(ValidationError):
        queries.filter_lines(LineFilter(), sort_by="member_number", pseudonymise=True)


def test_read_only_sql(queries, loaded):
    result = queries.run_read_only("SELECT item_name FROM items ORDER BY item_name")
    assert result.rows[0] == ("cream cheese",)
    with pytest.raises(QueryRejectedError):
        queries.run_read_only("DELETE FROM items")


def test_category_and_weekday_queries(queries, loaded):
    categories = queries.run("category_popularity").as_dicts()
    by_name = {r["category_name"]: r for r in categories}
    assert by_name["Dairy and eggs"]["basket_count"] == 3  # whole milk x2 baskets, yogurt x1
    assert by_name["Uncategorised"]["item_count"] == 0 and len(categories) == 18
    days = queries.run("weekday_activity").as_dicts()
    assert sum(d["basket_count"] for d in days) == 5
    assert {d["day_name"] for d in days} <= {"Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"}


def test_filter_by_category_and_weekday(queries, loaded):
    assert queries.count_lines(LineFilter(category="cheese")) == 2
    assert queries.count_lines(LineFilter(category="Pet care")) == 0
    monday = queries.filter_lines(LineFilter(day_of_week=0))  # 2015-01-05 and 2015-01-19
    assert {r[2] for r in monday.rows} == {"2015-01-05", "2015-01-19"}
    columns = monday.columns
    assert {r[columns.index("day_name")] for r in monday.rows} == {"Mon"}
    by_category = queries.filter_lines(LineFilter(), sort_by="category")
    assert by_category.rows[0][by_category.columns.index("category_name")] == "Cheese"
    with pytest.raises(ValidationError):
        LineFilter(day_of_week=7).validate()


# Queries whose results must not change when non-analysable rows are added.
_SCOPED = (
    "summary_counts",
    "top_items",
    "least_items",
    "category_popularity",
    "weekday_activity",
    "most_active_members",
    "largest_baskets",
    "monthly_activity",
    "daily_activity",
    "basket_size_distribution",
    "basket_size_stats",
    "top_item_pairs",
    "repeat_purchases",
)


def test_analysis_uses_only_cleaned_lines(queries, loaded, repo):
    """Empty baskets, unbought items and members without baskets never reach a figure."""
    before = {name: queries.run(name, PARAMS.get(name)).rows for name in _SCOPED}
    repo.create_basket(999_001, date(2015, 1, 7))  # new member with an empty basket
    repo.get_or_create_member(999_002)  # member without baskets
    repo.get_or_create_item("never bought")  # catalogue item nobody bought
    after = {name: queries.run(name, PARAMS.get(name)).rows for name in _SCOPED}
    assert after == before
    quality = queries.run("data_quality").as_dicts()[0]
    assert (quality["empty_baskets"], quality["unused_items"]) == (1, 1)
    assert quality["members_without_baskets"] == 1


def test_data_provenance_reports_the_cleaning(queries, loaded):
    row = queries.run("data_provenance").as_dicts()[0]
    assert row["rows_read"] >= row["lines_loaded"] > 0
    assert row["baskets_loaded"] == queries.run("summary_counts").as_dicts()[0]["basket_count"]
