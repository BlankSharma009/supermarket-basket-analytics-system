"""Services wired to the SQLite adapters on an in-memory database."""

from __future__ import annotations

import logging
from datetime import date

import pandas as pd
import pytest
from openpyxl import load_workbook

from basket_analytics.exceptions import (
    DuplicateRecordError,
    NotFoundError,
    QueryRejectedError,
    ValidationError,
)
from basket_analytics.logging_setup import ActivityLogger
from basket_analytics.models import LineFilter
from basket_analytics.services import (
    AlgorithmService,
    BasketAnalytics,
    BasketService,
    QueryService,
    ReportExporter,
    VisualisationService,
)
from basket_analytics.services.report_exporter import neutralise_formulas


@pytest.fixture
def activity() -> ActivityLogger:
    return ActivityLogger()


@pytest.fixture
def baskets(loaded, repo, activity) -> BasketService:
    return BasketService(repo, activity)


@pytest.fixture
def query_service(loaded, queries, activity) -> QueryService:
    return QueryService(queries, activity)


@pytest.fixture
def analytics(loaded, queries, activity) -> BasketAnalytics:
    return BasketAnalytics(queries, activity)


@pytest.fixture
def algorithms(loaded, repo, queries, activity) -> AlgorithmService:
    return AlgorithmService(repo, queries, activity)


# -- BasketService ----------------------------------------------------------------------


def test_create_basket_with_items_sums_repeats(baskets):
    basket = baskets.create_basket("4000", "2015-03-02", ["Whole Milk", "whole milk ", "yogurt"])
    lines = {line.item_name: line.quantity for line in basket.lines}
    assert lines == {"whole milk": 2, "yogurt": 1}


def test_create_basket_accepts_day_first_dates(baskets):
    basket = baskets.create_basket(4001, "02-03-2015")
    assert basket.purchase_date == date(2015, 3, 2)


def test_create_basket_rolls_back_when_an_item_is_invalid(baskets, repo):
    before = repo.data_version()
    with pytest.raises(ValidationError):
        baskets.create_basket("4002", "2015-03-02", ["yogurt", "x" * 500])
    assert repo.data_version()[:2] == before[:2]  # no basket or line left behind


@pytest.mark.parametrize(
    ("member", "day"),
    [("abc", "2015-01-01"), ("-5", "2015-01-01"), ("1808", "31-02-2015"), ("1808", "soon")],
)
def test_create_basket_rejects_bad_input(baskets, member, day):
    with pytest.raises(ValidationError):
        baskets.create_basket(member, day)


def test_duplicate_line_is_refused(baskets):
    basket = baskets.create_basket("4003", "2015-03-02", ["yogurt"])
    with pytest.raises(DuplicateRecordError):
        baskets.add_item(basket.transaction_id, "Yogurt")


def test_get_basket_by_id_or_code(baskets):
    basket = baskets.create_basket("4004", "2015-03-02", ["yogurt"])
    assert baskets.get_basket(str(basket.transaction_id)).transaction_id == basket.transaction_id
    assert baskets.get_basket(basket.basket_code).transaction_id == basket.transaction_id
    with pytest.raises(NotFoundError):
        baskets.get_basket(999_999)


@pytest.mark.parametrize("call", ["remove_item", "delete_basket", "erase_member"])
def test_deletes_need_confirmation(baskets, call):
    with pytest.raises(ValidationError, match="Confirm"):
        getattr(baskets, call)(1)


def test_delete_with_confirmation(baskets):
    basket = baskets.create_basket("4005", "2015-03-02", ["yogurt"])
    baskets.delete_basket(basket.transaction_id, confirm=True)
    with pytest.raises(NotFoundError):
        baskets.get_basket(basket.transaction_id)


def test_correct_basket_needs_a_change(baskets):
    with pytest.raises(ValidationError, match="Give a new"):
        baskets.correct_basket(1, 1)


def test_quantity_limits(baskets):
    basket = baskets.create_basket("4006", "2015-03-02", ["yogurt"])
    line = basket.lines[0]
    for bad in (0, 1000, "two"):
        with pytest.raises(ValidationError):
            baskets.change_quantity(line.basket_item_id, bad, line.row_version)
    updated = baskets.change_quantity(line.basket_item_id, "3", line.row_version)
    assert updated.quantity == 3


def test_erase_member_does_not_log_the_number(baskets, caplog):
    with caplog.at_level(logging.INFO, logger="basket_analytics"):
        removed = baskets.erase_member("1808", confirm=True)
    assert removed == 1
    assert "1808" not in caplog.text
    assert "member_erase" in caplog.text


def test_failures_are_logged(baskets, caplog):
    with caplog.at_level(logging.INFO, logger="basket_analytics"), pytest.raises(NotFoundError):
        baskets.delete_basket(999_999, confirm=True)
    assert "basket_delete" in caplog.text and "WARNING" in caplog.text.upper()


# -- QueryService -------------------------------------------------------------------------


def test_build_filter_parses_form_text():
    criteria = QueryService.build_filter(
        {"year": "2015", "month": " 7 ", "item_text": " milk ", "category": "", "date_from": ""}
    )
    assert (criteria.year, criteria.month, criteria.item_text) == (2015, 7, "milk")
    assert criteria.category is None and criteria.date_from is None


@pytest.mark.parametrize(
    "form",
    [
        {"month": "13"},
        {"year": "twenty"},
        {"date_from": "2015-02-30"},
        {"date_from": "2015-05-01", "date_to": "2015-01-01"},
        {"min_basket_size": "5", "max_basket_size": "2"},
        {"sort; DROP TABLE items": "1"},
    ],
)
def test_build_filter_rejects_bad_values(form):
    with pytest.raises(ValidationError):
        QueryService.build_filter(form)


def test_search_pages(query_service):
    page = query_service.search({}, page=1, page_size=2)
    assert page.total_rows == 7 and page.page_count == 4 and len(page.result.rows) == 2
    last = query_service.search({}, page=4, page_size=2)
    assert len(last.result.rows) == 1


def test_search_refuses_unknown_sort_column(query_service):
    with pytest.raises(ValidationError):
        query_service.search({}, sort_by="purchase_date; DROP TABLE items")


def test_injection_text_is_treated_as_data(query_service):
    page = query_service.search({"item_text": "' OR 1=1 --"})
    assert page.total_rows == 0


def test_run_sql_is_read_only_and_not_logged(query_service, caplog):
    with caplog.at_level(logging.INFO, logger="basket_analytics"):
        result = query_service.run_sql("SELECT COUNT(*) AS n FROM items")
        with pytest.raises(QueryRejectedError):
            query_service.run_sql("DELETE FROM items")
    assert result.rows[0][0] > 0
    assert "SELECT COUNT" not in caplog.text and "DELETE FROM" not in caplog.text


# -- BasketAnalytics ------------------------------------------------------------------------


def test_filtered_analytics_matches_search(analytics, query_service):
    criteria = LineFilter(item_text="milk")
    result = analytics.filtered(criteria)
    assert result.summary["line_count"] == query_service.search(criteria).total_rows
    assert list(result.top_items["item_name"]) == ["whole milk"]


def test_filtered_analytics_with_no_match_is_empty(analytics):
    result = analytics.filtered(LineFilter(item_text="caviar"))
    assert result.summary["line_count"] == 0
    assert result.top_items.empty and result.monthly.empty


def test_headline_trends_compare_two_windows(analytics):
    trends = analytics.headline_trends()
    monthly = analytics.monthly_activity()
    window = trends["window"]
    assert window == max(len(monthly) // 2, 1)
    baskets = trends["kpis"]["baskets"]
    assert baskets["value"] == monthly["basket_count"].tail(window).sum()
    assert baskets["series"] == monthly["basket_count"].tolist()
    assert set(trends["kpis"]) == {"baskets", "lines", "items_per_basket", "monthly_members"}


def test_provenance_is_the_last_import(analytics):
    provenance = analytics.provenance()
    assert provenance["lines_loaded"] == analytics.summary()["line_count"]
    assert provenance["rows_read"] >= provenance["lines_loaded"]


# -- AlgorithmService ------------------------------------------------------------------------


def test_graph_is_cached_and_rebuilt_after_changes(algorithms, baskets):
    algorithms.graph()
    algorithms.graph()
    assert algorithms.build_count == 1
    baskets.create_basket("4100", "2015-04-01", ["yogurt", "pip fruit"])
    graph = algorithms.graph()
    assert algorithms.build_count == 2
    assert graph.edge_weight("yogurt", "pip fruit") == 1


def test_recommend_resolves_case_and_aliases(algorithms, baskets):
    first = algorithms.recommend("Whole Milk", k=3)
    assert [r.item_name for r in first] == ["cream cheese", "tropical fruit"]
    baskets.add_alias("full fat milk", "whole milk")
    assert algorithms.recommend("full fat milk", k=3) == first


def test_focus_graph_for_an_item_and_a_category(algorithms):
    focus = algorithms.focus("  WHOLE milk ", k=5, rank_by="count", min_together=1)
    assert focus.centre == "whole milk" and focus.centre_baskets == 2
    assert {link.partner for link in focus.links} == {"tropical fruit", "cream cheese"}
    milk_and_fruit = next(link for link in focus.links if link.partner == "tropical fruit")
    assert milk_and_fruit.together == 1 and milk_and_fruit.confidence == 0.5
    assert milk_and_fruit.category == "Fruit and vegetables"
    assert milk_and_fruit.group == "Fresh food"
    assert focus.cross_links == []  # tropical fruit and cream cheese never share a basket
    assert algorithms.focus("whole milk", min_together=2).links == []
    category = algorithms.focus("Dairy and eggs", kind="category", min_together=1)
    assert category.kind == "category" and category.centre_group == "Chilled and frozen"
    assert {link.partner for link in category.links} == {"Fruit and vegetables", "Cheese"}


def test_focus_validation(algorithms):
    with pytest.raises(ValidationError):
        algorithms.focus("whole milk", kind="aisle")
    with pytest.raises(ValidationError):
        algorithms.focus("whole milk", rank_by="price")
    with pytest.raises(ValidationError):
        algorithms.focus("whole milk", min_together=0)
    with pytest.raises(ValidationError):
        algorithms.focus("Caviar", kind="category")


def test_pair_matrix_is_symmetric(algorithms):
    matrix = algorithms.pair_matrix(4)
    n = len(matrix.items)
    assert matrix.items[0] == "cream cheese" and len(matrix.groups) == n
    for i in range(n):
        assert matrix.together[i][i] == 0
        for j in range(n):
            assert matrix.together[i][j] == matrix.together[j][i]
            assert matrix.lift[i][j] == matrix.lift[j][i]
    with pytest.raises(ValidationError):
        algorithms.pair_matrix(1)


def test_recommend_validation(algorithms):
    with pytest.raises(ValidationError):
        algorithms.recommend("whole milk", k=0)
    with pytest.raises(ValidationError):
        algorithms.recommend("whole milk", rank_by="price")
    with pytest.raises(ValidationError):
        algorithms.recommend("whole milk", min_together=0)
    with pytest.raises(NotFoundError):
        algorithms.recommend("caviar")


def test_neighbourhood_validation(algorithms):
    with pytest.raises(ValidationError):
        algorithms.neighbourhood("whole milk", hops=11)
    assert ("tropical fruit", 1) in algorithms.neighbourhood("whole milk", 1)


@pytest.mark.parametrize("method", ["compare_top_items", "compare_top_members"])
def test_heap_matches_sql(algorithms, method):
    comparison = getattr(algorithms, method)(3)
    assert comparison.matches, (comparison.heap, comparison.sql)


def test_heap_matches_sql_for_largest_baskets(algorithms):
    comparison = algorithms.compare_largest_baskets(5)
    assert comparison.matches, (comparison.heap, comparison.sql)


# -- charts and exports -------------------------------------------------------------------------


def test_charts_are_saved_with_safe_names(analytics, algorithms, activity, tmp_path):
    charts = VisualisationService(analytics, algorithms, tmp_path, activity)
    path = charts.save(charts.top_items_chart(5), "top-items_1")
    assert path.parent == tmp_path / "charts" and path.stat().st_size > 0
    for bad in ("../evil", "a/b", "", "x" * 65, "name.png"):
        with pytest.raises(ValidationError):
            charts.save(charts.weekday_chart(), bad)
    with pytest.raises(ValidationError):
        charts.network_chart(top_n=1)


def test_focus_and_matrix_charts(analytics, algorithms, activity, tmp_path):
    charts = VisualisationService(analytics, algorithms, tmp_path, activity)
    focus = algorithms.focus("whole milk", min_together=1)
    assert charts.save(charts.focus_chart(focus), "focus").stat().st_size > 0
    empty = algorithms.focus("whole milk", min_together=50)
    assert charts.save(charts.focus_chart(empty), "focus_empty").stat().st_size > 0
    matrix = algorithms.pair_matrix(4)
    for measure in ("lift", "together"):
        path = charts.save(charts.pair_matrix_chart(matrix, measure, 1), f"matrix_{measure}")
        assert path.stat().st_size > 0
    with pytest.raises(ValidationError):
        charts.pair_matrix_chart(matrix, "price")


def test_save_all_writes_every_chart(analytics, algorithms, activity, tmp_path):
    charts = VisualisationService(analytics, algorithms, tmp_path, activity)
    paths = charts.save_all()
    assert len(paths) == 7 and all(p.exists() for p in paths)


def test_neutralise_formulas():
    frame = pd.DataFrame({"text": ["=HYPERLINK(1)", "+1", "-2", "@x", "safe", None], "n": range(6)})
    clean = neutralise_formulas(frame)
    assert list(clean["text"][:5]) == ["'=HYPERLINK(1)", "'+1", "'-2", "'@x", "safe"]
    assert list(clean["n"]) == list(range(6))


@pytest.fixture
def exporter(analytics, queries, activity, tmp_path) -> ReportExporter:
    return ReportExporter(analytics, queries, tmp_path, activity)


def test_export_paths_stay_inside_output_folder(exporter, tmp_path):
    frame = pd.DataFrame({"a": ["=1+1"]})
    path = exporter.export_frame(frame, "safe_name")
    assert path.parent == (tmp_path / "exports").resolve()
    assert path.read_text(encoding="utf-8").splitlines()[1] == "'=1+1"
    for bad in ("../../etc/passwd", "..", "a\\b", "x.csv"):
        with pytest.raises(ValidationError):
            exporter.export_frame(frame, bad)


def test_filtered_export_is_pseudonymised(exporter):
    path = exporter.export_filtered_lines(LineFilter())
    text = path.read_text(encoding="utf-8")
    assert "member_key" in text
    for number in ("1808", "2552", "2300", "1187"):
        assert number not in text


def test_excel_report_has_every_sheet(exporter):
    workbook = load_workbook(exporter.export_report())
    assert workbook.sheetnames == list(exporter.analytics_tables())
