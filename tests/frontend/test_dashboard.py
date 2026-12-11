"""Dashboard pages run headless with Streamlit's AppTest on a small temporary database."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from basket_analytics.config import CONFIG_ENV
from basket_analytics.import_data import main as import_main
from basket_analytics.logging_setup import LOGGER_NAME

REPO = Path(__file__).resolve().parents[2]
ROWS = [
    ("1808", "21-07-2015", "tropical fruit"),
    ("1808", "21-07-2015", "whole milk"),
    ("2552", "05-01-2015", "whole milk"),
    ("2552", "05-01-2015", "yogurt"),
    ("2552", "05-01-2015", "rolls/buns"),
    ("2300", "19-09-2015", "pip fruit"),
    ("2300", "19-09-2015", "whole milk"),
    ("1187", "12-03-2014", "yogurt"),
    ("1187", "12-03-2014", "whole milk"),
    ("1187", "12-03-2014", "rolls/buns"),
]
MEMBERS = ("1808", "2552", "2300", "1187")


def _page(name: str) -> None:
    import importlib

    importlib.import_module(f"basket_analytics.frontend.pages.{name}").render()


def page(name: str) -> AppTest:
    return AppTest.from_function(_page, args=(name,), default_timeout=30)


def _write_config(tmp_path: Path, rows) -> Path:
    csv = "Member_number,Date,itemDescription\r\n" + "".join(f"{m},{d},{i}\r\n" for m, d, i in rows)
    (tmp_path / "data.csv").write_text(csv, encoding="utf-8", newline="")
    paths = {
        "raw_csv": "data.csv",
        "database": "basket.db",
        "cleaned_csv": "clean.csv",
        "pseudonym_key": "pseudonym.key",
        "log_file": "app.log",
        "output_dir": "out",
    }
    config = tmp_path / "settings.toml"
    config.write_text(
        "[paths]\n" + "".join(f'{k} = "{(tmp_path / v).as_posix()}"\n' for k, v in paths.items()),
        encoding="utf-8",
    )
    return config


@pytest.fixture(autouse=True)
def _isolate():
    yield
    st.cache_resource.clear()
    st.cache_data.clear()
    logger = logging.getLogger(LOGGER_NAME)
    for handler in list(logger.handlers):
        if getattr(handler, "_basket_analytics", False):
            logger.removeHandler(handler)
            handler.close()


@pytest.fixture
def empty_app(tmp_path, monkeypatch) -> Path:
    config = _write_config(tmp_path, ROWS)
    monkeypatch.setenv(CONFIG_ENV, str(config))
    return tmp_path


@pytest.fixture
def loaded_app(empty_app) -> Path:
    assert import_main(["--config", str(empty_app / "settings.toml")]) == 0
    return empty_app


def _button(at: AppTest, label: str):
    return next(b for b in at.button if b.label == label)


def _no_errors(at: AppTest) -> None:
    assert not at.exception, [e.value for e in at.exception]
    assert not at.error, [e.value for e in at.error]


ALL_PAGES = [
    "overview",
    "data_import",
    "records",
    "search",
    "sql",
    "analytics",
    "forecast",
    "recommendations",
    "exports",
]


@pytest.mark.parametrize("name", ALL_PAGES)
def test_every_page_renders_on_loaded_data(loaded_app, name):
    at = page(name).run()
    _no_errors(at)
    assert at.title, "every page has a title"


@pytest.mark.parametrize("name", ["overview", "analytics", "forecast", "recommendations", "search"])
def test_pages_cope_with_an_empty_database(empty_app, name):
    at = page(name).run()
    assert not at.exception, [e.value for e in at.exception]


def test_overview_shows_counts_and_quality(loaded_app):
    at = page("overview").run()
    metrics = {m.label: m.value for m in at.metric}
    assert metrics["Baskets"] == "4" and metrics["Members"] == "4"
    assert any(label.startswith("Baskets · ") for label in metrics)
    assert "Items / basket" in metrics and "Members / month" in metrics
    assert at.success and "integrity checks pass" in at.success[0].value


def test_entry_script_builds_navigation(loaded_app):
    at = AppTest.from_file(str(REPO / "app.py"), default_timeout=30).run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.title[0].value == "Basket Insights"


def test_import_page_runs_an_import(empty_app):
    at = page("data_import").run()
    _button(at, "Run import").click().run()
    _no_errors(at)
    assert "succeeded" in at.success[0].value
    steps = at.dataframe[0].value
    assert int(steps.loc[steps["Step"] == "Baskets", "Rows"].iloc[0]) == 4


def test_import_replace_needs_confirmation(loaded_app):
    at = page("data_import").run()
    at.radio[0].set_value("replace")
    _button(at, "Run import").click().run()
    assert "confirmation" in at.error[0].value


def test_records_find_and_add_item(loaded_app):
    at = page("records").run()
    at.text_input[0].set_value("1808_2015-07-21")
    _button(at, "Find").click().run()
    _no_errors(at)
    assert {m.value for m in at.metric} >= {"1808", "2015-07-21"}
    at.selectbox[0].set_value("yogurt")
    _button(at, "Add item").click().run()
    _no_errors(at)
    assert at.success[0].value == "Added yogurt."
    lines = at.dataframe[0].value
    assert set(lines["item"]) == {"tropical fruit", "whole milk", "yogurt"}


def test_records_delete_needs_confirmation(loaded_app):
    at = page("records").run()
    at.text_input[0].set_value("1")
    _button(at, "Find").click().run()
    _button(at, "Delete basket").click().run()
    assert any("Confirm" in e.value for e in at.error)


def test_records_create_basket_with_bad_member_shows_message(loaded_app):
    at = page("records").run()
    create_member = next(t for t in at.text_input if t.label == "Member number")
    create_member.set_value("abc")
    _button(at, "Create basket").click().run()
    assert not at.exception
    assert any("whole number" in e.value or "Member" in e.value for e in at.error)


def test_search_filters_and_hides_member_numbers(loaded_app):
    at = page("search").run()
    next(t for t in at.text_input if t.label == "Item name contains").set_value("milk")
    _button(at, "Search").click().run()
    _no_errors(at)
    assert any("**4** matching lines" in m.value for m in at.markdown)
    shown = at.dataframe[0].value
    assert "member_number" not in shown.columns and "member_key" in shown.columns
    assert not any(member in shown.to_string() for member in MEMBERS)


def test_search_rejects_inconsistent_filters(loaded_app):
    at = page("search").run()
    at.date_input[0].set_value(())
    next(t for t in at.text_input if t.label == "Member number").set_value("-4")
    _button(at, "Search").click().run()
    assert at.error and not at.exception


def test_own_sql_is_read_only(loaded_app):
    at = page("sql").run()
    at.text_area[0].set_value("DELETE FROM items")
    _button(at, "Run SQL").click().run()
    assert at.error and not at.exception
    at.text_area[0].set_value("SELECT member_number, member_key FROM members")
    _button(at, "Run SQL").click().run()
    _no_errors(at)
    frame = at.dataframe[0].value
    assert frame["member_number"].isna().all()  # the authorizer blanks member numbers


def test_named_query_with_parameters(loaded_app):
    at = page("sql").run()
    at.selectbox[0].set_value("also_bought")
    at.run()
    _button(at, "Run query").click().run()
    _no_errors(at)
    assert set(at.dataframe[0].value["item_name"]) == {
        "tropical fruit",
        "yogurt",
        "rolls/buns",
        "pip fruit",
    }


def test_recommendations_and_heap_vs_sql(loaded_app):
    at = page("recommendations").run()
    _no_errors(at)
    _button(at, "Run the benchmark").click().run()
    _no_errors(at)
    summary = next(df.value for df in at.dataframe if "all match" in df.value.columns)
    assert len(summary) == 3 and summary["all match"].all()
    side_by_side = next(df.value for df in at.dataframe if "same" in df.value.columns)
    assert side_by_side["same"].all()


def test_item_network_views(loaded_app):
    at = page("recommendations").run()
    _no_errors(at)
    at.number_input(key="net_min_item").set_value(1).run()
    _no_errors(at)
    links = next(df.value for df in at.dataframe if "baskets together" in df.value.columns)
    assert len(links) > 0 and "whole milk" not in set(links["partner"])
    for view in ("Category focus", "Pair matrix"):
        at.button_group(key="net_view").set_value(view).run()
        _no_errors(at)


def test_action_plan_and_forecast_pages(loaded_app):
    at = page("recommendations").run()
    _no_errors(at)
    assert any("Recommendations" == m.label for m in at.metric)
    at = page("forecast").run()
    _no_errors(at)
    assert at.title[0].value == "Demand forecast"
    assert any(m.label == "Accuracy" for m in at.metric)


def test_analytics_never_shows_member_numbers(loaded_app):
    at = page("analytics").run()
    _no_errors(at)
    text = " ".join(df.value.to_string() for df in at.dataframe)
    assert not any(member in text for member in MEMBERS)


def test_exports_build_report(loaded_app):
    at = page("exports").run()
    _button(at, "Build Excel report").click().run()
    _no_errors(at)
    assert (loaded_app / "out" / "exports" / "basket_analytics_report.xlsx").exists()
